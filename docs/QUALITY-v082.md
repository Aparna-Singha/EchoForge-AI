# EchoForge v0.8.2 — GPU readiness and safe manual switching

## Architecture and decision

Read-only inspection found no Git repository, existing release/checkpoint backups,
an independent fast TTS service with no unload/ownership protocol, and a shared
Ollama daemon. The main application owns its HQ worker children only. A process
listening on a known port is not proof that EchoForge owns its lifecycle or that
an Ollama model belongs exclusively to EchoForge. Therefore this release deliberately
retains manual switching. No stop/unload/kill/restart control is implemented.
There is no risk of the new code stopping unrelated applications because it only
reads resource state. The main development server was restarted during installation
to load code; this is not an automatic mode-switching feature.

The existing HQ background thread/subprocess and exclusive 8766 socket remain.
Slow pre-generation checks now run outside the shared ASGI request-state mutex,
which avoids blocking the event loop's health requests behind resource probes.
The final request-state check and lock acquisition still serialize inference.
Neither generation implementation changed, including the v0.8 CLI.

## Files and checkpoint

Modified: echoforge/quality_api.py, web/quality-studio.js, web/index.html.
Added: echoforge/gpu_preflight.py, tests/test_v082_preflight.py,
docs/QUALITY-v082.md.
Checkpoint: local_data/checkpoints/v082-before/ (private, ignored by Git).
No dependency/environment changes. quality_tts.py, fast_tts_server.py,
voice-session.js and .env match the checkpoint byte-for-byte.
No recordings, references, exports, model caches or older backups were deleted.

## Preflight

GET /api/hq/preflight uses the existing local Host/Origin/client restrictions.
The panel refreshes on HQ selection, on Refresh readiness, and before each explicit
Generate request. It shows:

- Fast TTS port 8765 listener state. On Windows, read-only Get-NetTCPConnection
  avoids ambiguous loopback connection timeouts. Any listener on this port blocks HQ.
- The exact loaded model names from loopback Ollama /api/ps (the same instance the
  frozen HQ worker checks). No model is automatically unloaded.
- Single-GPU nvidia-smi free/total memory, measured before CUDA initialization.
  Invalid readings, unavailable commands, timeouts, multiple GPUs or ambiguous CUDA
  mapping produce unknown rather than invented memory values.
- Readiness/blocking reasons, a timestamp, and safe preparation/return instructions.
  Running jobs, a held HQ socket, active API requests and retained main-process
  speech models also block readiness. The current browser's active call blocks submission.

Unknown or less than 6.5 GiB device memory blocks Studio's preflight. A positive
snapshot is not a reservation or promise: CUDA initialization consumes memory,
and the unchanged worker rechecks its actual CUDA free memory before model loading.
Direct API/CLI requests retain their authoritative v0.8.1 worker checks. No CUDA
model is loaded by preflight. Polling and health requests remain responsive.

## PowerShell startup and use

Main server, single worker, no --reload:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& .\.venv\Scripts\python.exe -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Fast remains the default for live conversation.
For Fast speech, start the existing service in another terminal if it is not
already running:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& ..\fast-tts-env\Scripts\python.exe -m echoforge.fast_tts_server
```

For HQ:

1. End voice conversations in every tab. Do not interrupt a call to prepare HQ.
2. Select High Quality in Voice studio > Speech export and inspect GPU readiness.
3. If fast TTS is running, stop it with Ctrl+C in its own terminal after work ends.
   Keep the main server open.
4. Run `ollama ps`. Only for a listed model you recognize and know is idle, run
   `ollama stop <exact-model-name>`. Otherwise wait for its owner. Nothing is
   stopped or unloaded automatically. Do not use these instructions to stop
   another application's workload.
5. Refresh readiness. Select My Chinese Voice, English, and up to 152 characters.
   Generate, preview and Download WAV. Do not launch competing GPU work while HQ runs.
6. When generation finishes, use the Fast startup command above only if its
   service is stopped. No main-server restart is needed unless it retains models
   from earlier speech work. Ollama loads normally on subsequent conversation.

The v0.8 CLI instructions in QUALITY-v08.md remain valid with both servers stopped.

## Preservation and limitations

Approved WAV SHA256:
29e683e914cec6f53719cbbed6dd3bc50a90311a1949f2ed5eb0c2254e87f740

Manifest: local_data/quality-baselines/approved-1.7B-20261125-221331/manifest.json
Verify originals, copies and exact saved transcript:

```powershell
& .\.venv\Scripts\python.exe -m echoforge.quality_tts --baseline local_data/quality-baselines/approved-1.7B-20261125-221331/manifest.json --verify-only
```

Memory and service status can change immediately after a check. Independent apps
can start GPU work; preflight cannot reserve VRAM or stop them. Idle calls in other
tabs are not centrally registered: end them manually. No cancellation or automatic
switching is claimed. Existing API guards protect in-flight work and reject conflicting
requests during HQ. A failed worker safely releases its job lock and reports an error.
Live microphone/barge-in hardware tests remain pending. No new human similarity
comparison is claimed; no inference/audio change was made that would require one.
The existing user-approved voice quality configuration remains frozen.

## Rollback

Wait for HQ completion and stop the main server. Restore the three modified files:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
Copy-Item -LiteralPath local_data/checkpoints/v082-before/echoforge/quality_api.py -Destination echoforge/quality_api.py
Copy-Item -LiteralPath local_data/checkpoints/v082-before/web/quality-studio.js -Destination web/quality-studio.js
Copy-Item -LiteralPath local_data/checkpoints/v082-before/web/index.html -Destination web/index.html
```

Restart the main server and refresh the browser. New unreferenced files can remain.
Do not delete local_data or undo unrelated work. Nothing was pushed or merged.

## v0.8.2 validation results (2026-11-25)

75 automated tests passed, 0 failed, 0 skipped. Both Python environments passed
pip check, with no installations. One existing Starlette/httpx deprecation warning.
Coverage includes all 58 prior tests plus readiness states, malformed/unavailable
GPU readings, ambiguous GPU mapping, listener inventory failures, loaded unrelated
Ollama names, busy-job protection and byte-for-byte frozen-file checks.

Live browser checks: Fast was the default after refresh. The readiness panel
reported the measured GPU memory and stopped fast service, and accepted the full
approved sentence with My Chinese Voice + English. Generation completed; the audio
preview reached readyState 4 with 11.20 s duration. Browser WAV download matched
its source bytes. A readiness request during inference reported the occupied HQ
lock while the main API remained responsive. No live microphone test was performed.

New export: local_data/quality-exports/6208111e36fa4229994622bfdcb4350f/speech.wav
Download/source SHA256:
1a8e2327d22831a3e86af9a91bbd49090207f87f9a6bf4cfb94c722390f73084
Initialization 16.991 s; first audio after initialization 4.500 s; synthesis
12.801 s; duration 11.200 s; CLI RTF 0.875 (audio duration / synthesis time).
Peak CUDA allocated 4.81 GiB, reserved 5.68 GiB. Zero clipped samples.
These measurements are observations, not performance guarantees or similarity scores.
Original baseline and exact reference/transcript verified unchanged after the run.

The Windows browser check initially returned an unknown port state because loopback
connect attempts silently timed out. The implementation now reads listener inventory;
it does not interpret timeouts as stopped. No inference or audio code changed.
The final test suite was run after that correction.

Real return-to-Fast check passed: the unchanged 0.6B service was started after HQ, preflight detected it and blocked HQ, and real streaming returned audio plus done. The test-owned fast service was then stopped. The main server remains running for Studio. No unrelated process or Ollama workload was stopped.
