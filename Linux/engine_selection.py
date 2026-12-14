"""Change the next recording's provider in the running Linux hotkey listener."""

import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from contextlib import contextmanager


def address(pid):
    # Linux abstract sockets disappear when the listener exits, even on Ctrl+C.
    return f"\0whispertype-{os.getuid()}-{pid}"


def peer(connection):
    return struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))


def serve(listener, select):
    while True:
        try:
            connection, _ = listener.accept()
        except OSError:
            return
        with connection:
            if peer(connection)[1] != os.getuid():
                continue
            connection.settimeout(2)
            try:
                request = json.loads(connection.recv(4096))
                if not isinstance(request, list):
                    raise ValueError("Invalid selection")
                backend, model = request
                if not isinstance(backend, str) or not isinstance(model, str):
                    raise ValueError("Invalid selection")
                message = select(backend, model)
            except (ValueError, RuntimeError, OSError) as error:
                message = f"ERROR: {error}"
            try:
                connection.sendall(message.encode())
            except OSError:
                pass


@contextmanager
def accept_selections(select, backend, model):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(address(os.getpid()))
        listener.listen()
        select(backend, model)
        threading.Thread(target=serve, args=(listener, select), daemon=True).start()
        try:
            yield
        finally:
            listener.shutdown(socket.SHUT_RDWR)


def connect(connection):
    # The launcher holds its lock while Python loads the audio libraries.
    # Retry only the connection, never a request that may already have run.
    pid_file = Path(os.environ["WHISPERTYPE_STATE_DIR"]) / "pid"
    deadline = time.monotonic() + 3
    while True:
        try:
            pid = int(pid_file.read_text())
            connection.connect(address(pid))
            return pid
        except (FileNotFoundError, ValueError, ConnectionRefusedError):
            if time.monotonic() >= deadline:
                raise TimeoutError("Dictation session did not become ready") from None
            time.sleep(0.05)


def switch():
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
        connection.settimeout(3)
        pid = connect(connection)
        if peer(connection)[:2] != (pid, os.getuid()):
            raise OSError("Unexpected dictation session")
        request = [os.environ["WHISPERTYPE_BACKEND"], os.getenv("WHISPERTYPE_CLOUD_MODEL", "")]
        connection.sendall(json.dumps(request).encode())
        message = connection.recv(4096).decode()
        if not message or message.startswith("ERROR:"):
            sys.exit(message or "The session closed without confirming the switch.")
        print(message)


if __name__ == "__main__":
    try:
        switch()
    except OSError:
        sys.exit("Could not confirm the switch. Check status before recording. "
                 "For an older session, finish recording and choose 5 to stop it first.")
