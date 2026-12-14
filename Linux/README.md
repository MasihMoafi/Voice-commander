# WhisperType - Linux Edition

Online voice transcription with cursor paste.

## Run

```bash
whispertype
# Or: vc
```

You can also open **WhisperType** from the desktop Applications menu.

## Usage

- **F8/F9** — start/stop recording
- Speech is transcribed through Codex/ChatGPT or OpenRouter
- Transcribed text auto-pastes at the cursor
- Local Whisper and Parakeet transcription are disabled

## Check setup

```bash
./Linux/test_setup.sh
```

The check verifies Python dependencies and that at least one online transcription backend is configured.
