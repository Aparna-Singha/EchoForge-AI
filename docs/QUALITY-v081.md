# EchoForge v0.8.1 Voice Studio

## Inspection and scope

No Git repository exists, so no branch was created. Existing historical backups
and the v0.8 baseline were inspected before changes. v0.8 had no HQ API, required
both servers stopped, and used an isolated worker with frozen generation settings.
The external 0.6B service has no safe unload protocol. This update therefore keeps
manual resource preparation rather than stopping services or active calls.
The user reports the v0.8 output has approximately the approved voice quality.

Modified: echoforge/main.py (router and ASGI guard), echoforge/quality_tts.py
(resource preflight only), web/index.html (isolated export panel).
Added: echoforge/quality_api.py, web/quality-studio.js,
tests/test_v081_studio.py, docs/QUALITY-v081.md.
No .env, dependency, model, existing app.js, voice-session.js, audio.py,
fast_tts_server.py or styles.css changes. Model loading, collect(), conditioning,
sampling, sample-rate handling and WAV writing were checked against the checkpoint
using Python AST comparison. The only worker change allows port 8000 to remain
open for an explicitly launched Studio worker. CLI preflight remains unchanged.

## Start and use

Main browser server (single worker only; no --reload):

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& .\.venv\Scripts\python.exe -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. For HQ, end the live conversation first. Stop the
fast TTS terminal using Ctrl+C. Check `ollama ps`, and explicitly unload listed
models with `ollama stop qwen2.5:3b` (or the actual listed name). Nothing is
terminated automatically. If the main server previously loaded speech models,
restart it before HQ. Keep other GPU workloads idle.

In Voice studio > Speech export, choose High Quality — 1.7B, choose My Chinese
Voice, leave English selected, enter up to 152 characters and click Generate
High-Quality Audio. Progress is coarse-grained, without invented percentages.
When ready, use the audio player and Download WAV. Other saved voices are selectable
but only My Chinese Voice has the reported human approval. Text is passed unchanged.
English alone is exposed because changing language would change frozen inference.

Do not start the fast service or another GPU workload during generation. The
main app temporarily rejects conversation, transcription, synthesis and profile
mutations while HQ is running. Health, voice listing, status, preview and download
remain responsive. Existing in-flight API requests prevent a new HQ job. An active
voice conversation in this page is rejected without being stopped automatically.
Do not leave an idle live call active in another tab while starting HQ.

After HQ finishes, Fast remains the live conversation default. Restart fast TTS
in a separate PowerShell terminal:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& ..\fast-tts-env\Scripts\python.exe -m echoforge.fast_tts_server
```

The main server need not restart. Normal conversation requests load Ollama normally.
The existing v0.8 CLI still works with both servers stopped; see QUALITY-v08.md.

## API and privacy

POST /api/hq/jobs accepts {voice_id, language: "en", text}, returns 202 with an ID
and status. GET /api/hq/jobs/{id} returns status and, on completion, download_url
and metrics. GET /api/hq/jobs/{id}/audio serves only that completed job's speech.wav.
No arbitrary paths are accepted and extra body fields are rejected. Job IDs are
random and validated. Local client, Host and Origin checks restrict this API;
this is a local single-user app, not multi-user authentication. Only exports made
in this server session can be downloaded through it. Logs, reference recordings
and transcripts are never exposed by these routes. Private request/log/WAV files
stay in local_data/quality-exports/<id>/, which is already ignored by Git.

A lock on loopback port 8766 excludes simultaneous UI/CLI HQ workers. Background
execution keeps ordinary health/status requests responsive. A failed worker marks
its job failed, releases the lock and does not fall back to another voice/model.
There is no immediate cancellation. A page reload resumes polling using session
storage. A server restart loses the job registry; files remain locally available.
Run a single main-server worker. Independently starting external services during
HQ cannot be prevented by this app's local guard. The CUDA free-memory preflight
remains 6.5 GiB; OOM still can occur and is reported without crashing the main app.

## Verification, 2026-11-25

Final suite: 58 passed, 0 failed, 0 skipped. Both environments pass pip check.
One existing Starlette/httpx deprecation warning remains. New tests cover validation,
exact text/reference passing, unsupported language rejection, duplicate jobs,
request guard/recovery, worker failure cleanup, completed-only downloads, traversal,
unknown IDs, cross-origin access and Host rebinding. Earlier test execution during
the real GPU job correctly encountered its exclusive lock; final run was idle.
The browser initially exposed a 148/152-character mismatch; corrected and regression-tested.

Real browser workflow: selected My Chinese Voice and English/HQ, submitted the
full approved sentence, observed disabled controls and generation status, then
previewed the audio (readyState 4, paused false) and downloaded the WAV. Download
bytes match the server export SHA256:
cb3ccbedbe77fea8d1d4deecec650a1a3287fc057e10352f7a59cf0dd3c6b15c

Export: local_data/quality-exports/e08b3ee7e96a47b1a0b9cceb816a0339/speech.wav
Metrics: initialization 17.995 s, first audio after initialization 4.441 s,
synthesis 12.322 s, audio 10.880 s, CLI RTF 0.883 (audio/synthesis), conventional
RTF 1.133. Peak allocated 4.81 GiB; reserved 5.68 GiB. Zero clipped samples.
These are observed, not guaranteed. No new voice-similarity claim is made from
these metrics or browser playback. Live microphone hardware/barge-in was not tested;
existing regression tests pass and the implementation remains unchanged.
Physical GPU exhaustion was not intentionally triggered; failure handling is mocked.

The original approved WAV and reference/transcript checksums verify unchanged.
Baseline: local_data/quality-baselines/approved-1.7B-20261125-221331/manifest.json
Approved SHA256: 29e683e914cec6f53719cbbed6dd3bc50a90311a1949f2ed5eb0c2254e87f740

## Rollback

Wait for any HQ job to finish and stop the main server. Restore only the three
modified files from local_data/checkpoints/v081-before/:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
Copy-Item -LiteralPath local_data/checkpoints/v081-before/echoforge/main.py -Destination echoforge/main.py
Copy-Item -LiteralPath local_data/checkpoints/v081-before/echoforge/quality_tts.py -Destination echoforge/quality_tts.py
Copy-Item -LiteralPath local_data/checkpoints/v081-before/web/index.html -Destination web/index.html
```

New unreferenced API/JS/test/doc files may remain. Preserve all local_data exports,
baselines and profiles. Restart using the commands above. No dependency rollback
or model/cache changes are needed. Use QUALITY-v08.md for the test runner commands.

The unchanged real 0.6B service was restarted after the browser HQ job and successfully returned streaming audio followed by a done event. The test-owned fast service was then stopped; the main browser server remains running.
