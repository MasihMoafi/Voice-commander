#!/usr/bin/env python3
"""Voice transcription through approved online providers."""

import os
import subprocess
import sys
import threading
import time
from functools import partial
from typing import Callable, NamedTuple

import pyperclip
import sounddevice as sd
from pynput import keyboard

import cloud_transcribe
import codex_transcribe
from engine_selection import accept_selections
from desktop_input import (
    StreamingWavWriter,
    listen_for_hotkeys,
    new_recording_path,
    open_audio_input,
    recordings_directory,
    send_wayland_paste,
    write_engine_state,
)

BACKEND = os.environ.get("WHISPERTYPE_BACKEND", "openrouter").strip().lower()
if BACKEND not in {"openrouter", "codex"}:
    raise RuntimeError("Local transcription is disabled; use Codex/ChatGPT or OpenRouter online transcription.")
cloud = codex_transcribe if BACKEND == "codex" else cloud_transcribe

HOTKEYS = [keyboard.Key.f8, keyboard.Key.f9, keyboard.Key.ctrl_r]
SAMPLERATE = 16000


def send_paste(controller: keyboard.Controller = None):
    import time
    time.sleep(0.05)
    mode = os.environ.get("VC_PASTE_MODE", "auto").strip().lower()
    if mode not in {"auto","ctrl_v","ctrl_shift_v"}:
        mode = "auto"

    use_shift = False
    if mode == "ctrl_shift_v":
        use_shift = True
    elif mode == "auto" and sys.platform.startswith("linux") and os.environ.get("XDG_SESSION_TYPE") == "x11":
        try:
            active = subprocess.check_output(["xprop", "-root", "_NET_ACTIVE_WINDOW"], text=True)
            win_id = active.strip().split()[-1]
            if win_id != "0x0":
                wm_class = subprocess.check_output(["xprop", "-id", win_id, "WM_CLASS"], text=True).lower()
                terminals = {"gnome-terminal", "alacritty", "kitty", "konsole", "terminator", "xfce4-terminal", "tilix", "wezterm", "xterm", "urxvt"}
                if any(t in wm_class for t in terminals):
                    use_shift = True
        except Exception:
            pass

    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return send_wayland_paste(use_shift)

    # 1. Try kernel-level uinput injection via evdev (works on Wayland and X11)
    try:
        from evdev import UInput, ecodes
        cap = {ecodes.EV_KEY: [ecodes.KEY_LEFTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.KEY_V]}
        with UInput(cap, name="whispertype-virtual-keyboard") as ui:
            ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 1)
            if use_shift:
                ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1)
            ui.syn()
            time.sleep(0.01)

            ui.write(ecodes.EV_KEY, ecodes.KEY_V, 1)
            ui.syn()
            time.sleep(0.01)
            ui.write(ecodes.EV_KEY, ecodes.KEY_V, 0)
            ui.syn()
            time.sleep(0.01)

            if use_shift:
                ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 0)
            ui.write(ecodes.EV_KEY, ecodes.KEY_LEFTCTRL, 0)
            ui.syn()
            return
    except Exception:
        pass

    # 2. Try ydotool if installed
    try:
        env = os.environ.copy()
        uid = os.getuid()
        for sock in [f"/run/user/{uid}/ydotoold.socket", "/tmp/.ydotool_socket"]:
            if os.path.exists(sock):
                env["YDOTOOL_SOCKET"] = sock
                break
        keys = ["29:1", "42:1", "47:1", "47:0", "42:0", "29:0"] if use_shift else ["29:1", "47:1", "47:0", "29:0"]
        if subprocess.run(["ydotool", "key"] + keys, capture_output=True, env=env).returncode == 0:
            return
    except Exception:
        pass

    # 3. Fallback to pynput
    if controller is None:
        controller = keyboard.Controller()
    if use_shift:
        with controller.pressed(keyboard.Key.ctrl, keyboard.Key.shift):
            controller.press('v')
            controller.release('v')
    else:
        with controller.pressed(keyboard.Key.ctrl):
            controller.press('v')
            controller.release('v')


class Provider(NamedTuple):
    backend: str
    model: str
    warm: Callable[[], None]
    transcribe: Callable[[str], str]


def provider(backend, model):
    if backend == "codex":
        return Provider(backend, codex_transcribe.MODEL, codex_transcribe.warm, codex_transcribe.transcribe)
    if backend == "openrouter":
        return Provider(backend, model, cloud_transcribe.warm, partial(cloud_transcribe.transcribe, model=model))
    raise ValueError("Choose Codex or OpenRouter.")


class Recorder:
    def __init__(self):
        self.selected = provider(BACKEND, cloud.MODEL)
        self.recording = False
        self.lock = threading.Lock()
        self.writer = None
        self.wav_path = None
        self.record_thread = None

    def select(self, backend, model):
        selected = provider(backend, model)
        if backend == "codex":
            codex_transcribe.headers()
        elif not model:
            raise RuntimeError("Select an OpenRouter model in vc.")
        elif not cloud_transcribe.openrouter_key():
            raise RuntimeError("OpenRouter is unavailable. Configure a key or choose Codex.")

        with self.lock:
            write_engine_state(selected.backend, selected.model)
            self.selected = selected
            message = f"{selected.backend} ({selected.model}) - Ready for the next recording"
            if self.recording:
                message += f"\nCurrent recording still uses {self.active.backend} ({self.active.model})."
            print(message)
            return message

    def start(self):
        with self.lock:
            if self.recording:
                return
            wav_path = new_recording_path()
            try:
                writer = StreamingWavWriter(wav_path, SAMPLERATE)
            except OSError as error:
                print(f"Could not create the recording file: {error}")
                return
            self.active = self.selected
            print(f">>> Recording with {self.active.backend}... Press F8/F9/Right Ctrl to stop.")
            self.recording = True
            self.writer = writer
            self.wav_path = wav_path
            threading.Thread(target=self.active.warm, daemon=True).start()
            record_thread = threading.Thread(target=self._record, args=(writer,), daemon=True)
            self.record_thread = record_thread
            record_thread.start()

    def stop(self):
        with self.lock:
            if not self.recording:
                return
            print(">>> Processing...")
            self.recording = False
            writer = self.writer
            wav_path = self.wav_path
            record_thread = self.record_thread
            active = self.active

        def run_transcription():
            record_thread.join()
            if writer is not None:
                try:
                    writer.close()
                except OSError as error:
                    print(f"Could not finish the recording file cleanly: {error}")
                with self.lock:
                    if self.writer is writer:
                        self.writer = None
                        self.wav_path = None
            if writer is None or writer.frames == 0:
                print("No audio.")
                if wav_path:
                    try:
                        os.remove(wav_path)
                    except OSError:
                        pass
                return
            self._transcribe(wav_path, active)

        threading.Thread(target=run_transcription, daemon=True).start()

    def _record(self, writer):
        chunk_size = 1600  # 100ms chunks at 16000Hz to reduce latency on stop
        try:
            with open_audio_input(samplerate=SAMPLERATE, channels=1, dtype='int16') as stream:
                while True:
                    with self.lock:
                        if not self.recording:
                            break
                    chunk, _ = stream.read(chunk_size)
                    writer.write(chunk)
        except Exception as error:
            print(f"Recording input failed: {error}")
            print("Press the hotkey again to transcribe the audio already saved.")

    def _transcribe(self, wav_path, active=None):
        active = active or self.selected
        started = time.time()
        try:
            text = active.transcribe(wav_path)
        except Exception as error:
            print(f"Error: {active.backend} transcription failed: {error}")
            text = ""
        if not text:
            print(f"Transcription failed; audio kept locally at: {wav_path}")
            return
        print(f"[{active.backend} {time.time() - started:.2f}s]")
        print(f"Transcribed: {text}")
        pyperclip.copy(text)

        ctrl = keyboard.Controller()
        if send_paste(ctrl) is not False:
            print("Pasted.")


recorder = Recorder()
_last_toggle_time = 0
_toggle_lock = threading.Lock()


def toggle_recording():
    global _last_toggle_time
    import time
    with _toggle_lock:
        now = time.time()
        if now - _last_toggle_time < 0.3:
            return
        _last_toggle_time = now
        if recorder.recording:
            recorder.stop()
        else:
            recorder.start()


def is_hotkey(key):
    """Accept only explicitly configured pynput keys.

    Avoid raw numeric virtual-key fallbacks: on Linux, mouse/media devices
    can expose keyboard-like key codes and accidentally trigger recording.
    """
    return key in HOTKEYS


def on_press(key):
    if is_hotkey(key):
        toggle_recording()


def main():
    try:
        with accept_selections(recorder.select, BACKEND, cloud.MODEL):
            print("  F8/F9/Right Ctrl: Start/Stop recording")
            print("  Transcribed text auto-pastes at cursor")
            print(f"  Recordings stay private in: {recordings_directory()}")
            print("  Ctrl+C to exit")
            listen_for_hotkeys(on_press)
    except RuntimeError as error:
        print(f"ERROR: {error}")
        sys.exit(1)


if __name__ == "__main__":
    main()
