# EchoForge AI — self-hosted three-mode voice assistant

**Status: working local MVP foundation, not a production telephone service.**

EchoForge provides **Personal**, **Easy Access**, and **Business Voice** workspaces around a common assistant API. The starter runs locally, exposes a testable web UI, and can use **Ollama** for local intelligence, **faster-whisper** for microphone transcription, **Qwen3-TTS Base** for English reference-voice synthesis, and **IndicF5** for Hindi/Bengali reference-conditioned speech. These speech dependencies and pretrained model weights are **not bundled**; install them separately and benchmark on your hardware.

This starter contains **our own code**; it does not copy or vendor LiveKit/Dograh. It has clean API seams for future integration with **LiveKit Agents** (real-time browser transport) and **Dograh** (business telephony). No calls to real phone numbers are possible from this build.

## What works today

| Capability | With base install | After optional setup |
|---|---|---|
| Three-mode responsive web UI | Yes | — |
| Text conversation | Clearly labeled *demo* text | Real local responses with Ollama |
| Business call script simulator | Yes, no dialing | Local Ollama answers using supplied FAQ |
| Enroll/delete a permissioned reference voice | Yes, locally | — |
| Record mic and transcribe | UI recording | Faster-Whisper installed |
| Speak assistant text in enrolled voice | UI playback | Qwen3-TTS and/or IndicF5 installed |
| WebRTC streaming / interruption | No | Phase 2 with self-hosted LiveKit |
| Real inbound/outbound phone calls | No | Phase 3 with Dograh + SIP carrier, consent/compliance |
| Multi-user accounts, verified consent, encrypted recordings | No | Production hardening required |

### Quick start — Windows (recommended Python 3.11)

1. Install Python 3.11, [FFmpeg](https://ffmpeg.org/download.html), and (optional for real AI) [Ollama](https://ollama.com/download/windows).
2. Extract this ZIP, open PowerShell in the `echoforge-starter` directory, and run:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

3. Open **http://127.0.0.1:8000**. The demo brain works without downloading an LLM.
4. To enable real local chat, install Ollama, then run in a separate terminal:

```powershell
ollama pull qwen2.5:3b
ollama serve  # Only if Ollama isn't already running as a service
```

Edit `.env`: change `ECHO_LLM_BACKEND=demo` to `ECHO_LLM_BACKEND=ollama`, and restart the FastAPI process. No LLM API key is required.

**Do not** launch with `--host 0.0.0.0` or expose port 8000 to the public internet. This starter intentionally does not contain production authentication, tenant isolation, or encrypted voice-profile storage.

### Quick start — Ubuntu / WSL2

```bash
sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

Use Windows + WSL2 on the RTX 5050 laptop for CUDA speech dependencies. Set `ECHO_STT_DEVICE=cpu` for a memory-conservative first run; see [speech setup](docs/MODELS.md).

### API & tests

- API documentation: `http://127.0.0.1:8000/api/docs`
- `GET /api/health` — report configured backends and support
- `POST /api/chat` — common conversation engine
- `POST /api/voices` / `GET /api/voices` / `DELETE /api/voices/{id}` — local reference profiles
- `POST /api/transcribe` — optional speech recognition
- `POST /api/speak` — optional cloned-voice WAV response
- `POST /api/business/simulate` — authorized test-only simulated call

Run tests:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## Design decisions

- **One product, three modes:** share the same backend; customize prompts, interface, permissions, and tooling per mode.
- **Indian language focus:** English, Hindi, Bengali initially. Indian-language TTS must be tested individually; do **not** treat English Qwen3-TTS as proven for Bengali/Hindi.
- **No paid AI inference:** Ollama and open-weight models can be operated on your own computer; initial model downloads require internet.
- **Consent:** an enrollee must attest to authorization; this is not identity verification. Restrict voice cloning to authorized voices.
- **Transparency:** AI company agents introduce themselves as AI assistants. Avoid deceptive human impersonation.
- **Telephone regulation:** no real calling in MVP. Only add compliant, consented customer-contact workflows with a telecom provider.

## Project structure

```
echoforge/
  main.py          FastAPI routes
  brain.py         mode prompts + optional Ollama
  audio.py         optional Whisper and voice TTS adapters
  storage.py       local SQLite voice references
  config.py        environment settings
web/
  index.html       3-mode app
  styles.css       responsive UI
  app.js           microphone, chat, voice profiles, call simulation
tests/             API and brain tests
docs/
  ARCHITECTURE.md
  MODELS.md
  ROADMAP.md
```

## Upstream projects

- [LiveKit Agents](https://github.com/livekit/agents) (Apache-2.0 SDK; self-hosted server available)
- [Dograh AI](https://github.com/dograh-hq/dograh) (BSD-2-Clause, telephony/workflows)
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)
- [AI4Bharat IndicF5](https://huggingface.co/ai4bharat/IndicF5)

Review the individual code, model, and dependency licenses before a commercial launch. The LiveKit SDK and separate LiveKit turn-detection weights have different licenses.
