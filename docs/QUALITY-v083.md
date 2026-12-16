# EchoForge v0.8.3 reliability audit — 2026-11-27

Status: bounded repairs implemented and tested; **not a claim that all reported
live-conversation failures are fixed**. Original audible noise, false microphone
input and unexpected Chinese output remain unreplicated. User acceptance is pending.

## 1. Initial inspection and actual architecture

No Git repository exists, so there is no branch/index/uncommitted diff to inspect.
Existing backups and v081/v082 checkpoints were present. A complete pre-edit source,
web and test checkpoint is at local_data/checkpoints/v083-before/, with .env and
hashes of every saved reference recording and exact transcript. Existing docs were
read and compared against code. No dependency or configuration edit was made.

Both existing services were listening at inspection; fast service health reported
model_loaded=true. Main health actually reported external runtime, auto TTS,
Whisper small on CPU, Ollama, and version 0.7.0. Main packages: torch 2.11.0+cu128,
Transformers 4.57.3, faster-whisper 1.2.1. Accelerated packages: torch 2.11.0+cu128,
Transformers 5.15.1, faster-qwen3-tts 0.5.4.

Actual flow:

1. voice-session.js obtains a mono microphone stream with browser echo cancellation,
   noise suppression and automatic gain control. RMS heuristic onset/continuation
   thresholds control MediaRecorder. The original WebM header is retained. Silence
   thresholds are 3/3.5/4 seconds; fillers count only if acoustically detected.
2. Turn-scoped tokens reject stale callbacks. MediaRecorder finalizes a WebM/MP4
   blob; files under 900 bytes are rejected. This is not proof of speech content.
3. /api/transcribe delegates to audio.transcribe_sync. Temporary input files are
   deleted. Whisper uses int8 CPU, beam_size=1, vad_filter=True and
   condition_on_previous_text=False. A separate STT lock serializes recognition;
   models are cached in _MODELS. The measured model was not repeatedly reloaded.
4. Browser sends recognized text to /api/chat/stream with selected conversation
   language, history and mode. Ollama streams deltas and terminal done metadata.
   Prompt says to respond in the selected language unless the user switches it.
5. Browser splits English external TTS at existing punctuation/word boundaries,
   up to 80 characters. It sends sequential /api/speak/stream requests. The proxy
   passes saved original audio/transcript to port 8765, reading JSON-line PCM.
6. Fast service loads its singleton model lazily, serializes generation and emits
   PCM16 chunks, done or error. A 16-second safety cap can produce an error after
   HTTP 200. Generation exceptions also occur after HTTP 200. Model EOS or the
   token cap does not itself establish that every requested word was spoken.
7. Browser converts PCM into AudioBuffers and schedules sources; punctuation gaps
   and the existing volume compressor are unchanged. Automatic interruption aborts
   fetch and stops browser sources; it cannot promise instant GPU cancellation.

The served app.js and voice-session.js matched disk byte-for-byte at inspection.
UI 07.1 and backend 0.7.0 labels were confirmed stale metadata, not evidence of
mismatched served files. Historical local logs show weight loading/CUDA capture
and HTTP 200, but no request-scoped trace of the reported failing conversation.
The user's original microphone recording was not available or captured.

## 2. Confirmed defects and repairs

**Misclassified failures:** `_external_audio_events` caught all httpx.HTTPError
as service unavailable. Injected ReadTimeout reproduced that exact misleading
message before edits. Errors now distinguish service_unreachable, audio_timeout,
service_rejected, transport_failed, invalid_stream and incomplete_stream. Forwarded
service error events retain their message and get generation_failed if no code exists.
The nonexistent start-fast-tts.ps1 recommendation was removed. The 90-second read
inactivity timeout is unchanged. A timeout says initialization/queueing/generation
may be running; it does not falsely declare a healthy model unavailable.

**False EOF success:** speakFastReply ignored done and marked any EOF complete.
Each phrase now requires nonempty audio plus a terminal done whose chunk count
matches delivery. Audio after done, changed sample rate and unexpected events fail.
Proxy validates base64/PCM byte alignment, bounded size, sample rate and done counts.
This catches framing/protocol failures, not semantic omissions or perceptual noise.

**Unsafe failure cleanup:** the old catch resumed microphone listening while
previously queued PCM nodes remained scheduled. Failure now aborts the request,
stops queued sources, releases/cancels the stream reader and stops voice mode on
unintentional failure. Intentional cancellation is reported separately. The user
can explicitly resume; no hidden synthesis retry is added. DOMException AbortError
is no longer replaced by a generic connection error in the fetch helper.
Simulated lifecycle tests verify incomplete EOF and upstream error cleanup, and
verify successful playback rearming only after the final source ends.

**Diagnostics/metadata:** health and UI identify 0.8.3; app.js uses a new asset query.
A separate stream-contract script loads before app.js. The first-audio button says
it may include model loading rather than asserting an unobserved initialization
state. Streaming server logs record request ID, character count, language, terminal
category, chunk count and elapsed time, without transcripts/reference data. Iterator
cleanup is explicit. Browser logs a playback-completed event. Initialization timing
inside fast TTS is not separately instrumented in this release.

**ASR measurement only:** added lock wait, model readiness and combined
preprocessing/VAD/inference timing to transcription responses. No ASR threshold,
framework, hardware choice or inference parameter was changed. Decode/VAD and model
inference are reported together, not falsely claimed as independently measured.
Capture silence wait and MediaRecorder finalization remain unmeasured without a
live microphone run. No speed optimization is claimed without a comparable baseline.

Modified files:
- echoforge/audio.py: proxy classification/framing/completion checks; ASR timing.
- echoforge/main.py: version and request-scoped bounded diagnostics/iterator cleanup.
- web/app.js: stream completion, reader/source cleanup, cancellation preservation,
  first-audio status, playback completion log.
- web/index.html: build label, app asset query, stream-contract script include.
- tests/test_v05_stream.py: expected version updated from 0.7.0 to 0.8.3.

Added files:
- web/stream-contract.js
- tests/test_v083_reliability.py
- tests/test_v083_stream.cjs
- docs/QUALITY-v083.md (this report)

Private local audit artifacts: local_data/audit-v083/verify_live.py,
warm-results.json, silence.json, quiet-synthetic.json and generated case WAVs.
These are synthesized test speech, not microphone diagnostic recordings.

## 3. Findings that remain hypotheses / not fixed

The original Newton noise and missing final clause were not reproduced. The exact
reported text splits after “action,” in the existing browser code, making the next
request/queue boundary a relevant diagnostic point, but not proof of root cause.
Both segments completed in this audit. No token-limit, chunk-size or model change
was made. The delivered done event cannot guarantee word-level completeness.

False “Thank you” was not reproduced. VAD already rejects synthetic digital silence;
5 seconds returned empty text. An attenuated synthetic utterance retained all words.
RMS microphone detection is not semantic speech detection, and AEC is best effort.
The confirmed failed-playback/listening overlap could cause leakage, but is not
established as the cause of that particular false input. No phrase blacklist or
new amplitude cutoff was added; quiet speakers were not sacrificed speculatively.

Chinese output was not reproduced with English selected. Existing prompts deliberately
allow explicit user language switches. History influence, actual selected language,
auto-detected STT and LLM instruction compliance remain possible explanations. Tests
cover English/Chinese/Hindi/Bengali prompt routing; no global prompt rewrite occurred.

The 22-second ASR observation was not reproduced. Whisper reuses the cached model;
CPU choice is configured, not a discovered bug. Capture/finalization/lock/loading/
inference must be distinguished in a real microphone trace. No GPU ASR switch made.

## 4. Tests and measurements

Final Python suite: **83 passed, 0 failed, 0 skipped**, one existing Starlette/httpx
warning. Node: **6 stream-contract scenarios + 3 simulated browser lifecycle
scenarios passed**. These are not microphone tests. Both pip checks passed.
The initial regression run had 82 passes and one stale version assertion; the
assertion was updated to match the intentional version correction, then rerun.

Exact repeatable commands (no installation):

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
$testLib = python -c "import site; print(site.getsitepackages()[-1])"
$previousBackend = $env:ECHO_LLM_BACKEND
$env:ECHO_LLM_BACKEND = 'demo'
try {
  & .\.venv\Scripts\python.exe -c "import sys; sys.path.append(sys.argv[1]); import pytest; raise SystemExit(pytest.main(['tests','-q']))" $testLib
} finally { $env:ECHO_LLM_BACKEND = $previousBackend }
node --check web/app.js
node tests/test_v083_stream.cjs
& .\.venv\Scripts\python.exe -m pip check
& ..\fast-tts-env\Scripts\python.exe -m pip check
```

The existing system pytest is appended for test invocation only; main environment
libraries retain precedence. Neither environment was merged or upgraded.

Real service test command (requires idle, already-running fast service):
`& .\.venv\Scripts\python.exe -m local_data.audit-v083.verify_live`
Repeat runs create a new UUID subfolder under local_data/audit-v083, preserving
previous test audio and results. The initial measured run is in the parent audit folder.

Four cases / seven sequential phrase requests returned valid done counts on their
first attempts, no retries. The service already reported model_loaded=true; the
first measurement is NOT a cold model-load test.

| Case | Audio duration | First-packet time per phrase | Result |
|---|---:|---|---|
| Required short Newton sentence | 5.12 s | 6.555 s | all words recovered by ASR |
| Reported full Newton sentence | 8.08 s | 0.824 / 0.937 s | both clauses recovered |
| Three-sentence explanation | 12.00 s | 0.944 / 0.809 / 1.023 s | all sentences recovered |
| Repeated short sentence | 4.72 s | 0.859 s | all words recovered |

Service timings include existing warm service behavior, not a before/after speedup.
Whisper first run: 3.2046 s model readiness, 2.0440 s decode/VAD/inference,
5.251 s total. Later inference: 1.7383 / 2.3133 / 1.8352 s, zero model-readiness
and lock-wait time. Digital silence: 0.051 s, empty text. Attenuated synthetic
speech (5% amplitude, separate in-memory derivative): all words recovered;
4.7917 s cold ASR readiness and 2.0649 s inference in a separate process.
No conclusion about real quiet microphones or background speech follows from this.

Real browser: isolated test server at 8001, English selected, My Chinese Voice,
typed explicit English repeat request. Ollama returned the exact requested English
sentence. Clicking Speak once delivered 11 packets in 3.7 s; Replay full reply
appeared and Web Audio emitted `[EchoForge playback] completed`. Microphone stayed
off. This verifies scheduling completion, not a human noise/similarity listening test.
The test page and test-owned 8001 server were closed afterward. Existing 8000/8765
services were not stopped; they need a normal main-server restart to load new Python.

Acceptance coverage:
- A: actual full sentence delivered and recognized, real browser playback ended;
  human no-noise listening still pending.
- B: multi-sentence transport + ASR verified; full browser multi-sentence listening pending.
- C: seven sequential warm phrases, zero transport/generation failures, no retries.
- D: cold TTS initialization pending (existing service was already loaded).
- E: connection-failure classification injected; controlled real stop/restart pending.
- F: injected timeout, transport interruption, missing done, malformed PCM, upstream
  error and browser source cleanup verified.
- G: digital silence and quiet synthetic speech tested; real speech/background mic pending.
- H: actual interruption, noise, speaker echo, 2-second pause, 3.5-second silence,
  fillers and manual interrupt remain hardware acceptance tests. Thresholds unchanged.
- I: English real browser + multilingual prompt/routing regressions; live Chinese,
  Hindi and Bengali conversations not repeated in this audit.
- J: baseline and all saved voice/reference transcript hashes verified unchanged;
  new synthesized tests have no human voice-quality approval.
- K: HQ code preserved and regression tests pass; fresh HQ-to-Fast GPU switching
  not run because the existing fast service was not test-owned. Previous v0.8.2
  verification is historical evidence, not a fresh result.
- L: regression suite and new cases passed as reported above.

## 5. Voice preservation and safety

Approved baseline SHA256:
29e683e914cec6f53719cbbed6dd3bc50a90311a1949f2ed5eb0c2254e87f740

Baseline/original Chinese audio/exact transcript verified through the existing
manifest. Hashes of ALL saved voices and exact transcripts match the checkpoint.
fast_tts_server.py, quality_tts.py, voice-session.js, brain.py, quality_api.py,
gpu_preflight.py and .env are unchanged byte-for-byte. Existing audio.py TTS model
loaders, conditioning, fast generation and synthesize_sync match their old ASTs.
Model/checkpoint/revision, temperature .7, repetition penalty 1.12, token cap 180,
chunk sizes, sampling, PCM conversion, output sample rates, volume smoothing and
punctuation gaps were not altered. Invalid transport now fails closed; no waveform
normalization or voice enhancement was added. No recorded diagnostic mic audio.
No unrelated processes stopped, no workloads unloaded, no model cache deletion.
Nothing pushed, merged or deployed to a remote service.

## 6. Startup and remaining manual acceptance

Check listeners first; do not launch duplicate servers:

```powershell
Get-NetTCPConnection -State Listen | Where-Object LocalPort -in 8000,8765 | Select-Object LocalAddress,LocalPort,OwningProcess
```

End any active conversation. To load the new Python, stop ONLY your main EchoForge
terminal with Ctrl+C and restart it (do not kill arbitrary Python processes):

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& .\.venv\Scripts\python.exe -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

Fast service is unchanged. Only if it is absent, in a separate terminal:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& ..\fast-tts-env\Scripts\python.exe -m echoforge.fast_tts_server
```

Refresh http://127.0.0.1:8000; verify health 0.8.3 and UI label 0.8.3. Do not use
a stale open page to assess new diagnostics. Fast remains default; HQ preparation
continues to use the manual ownership-safe steps in QUALITY-v082.md.

With headphones, repeat A/B and listen for final words/noise. In a controlled idle
session, cold-start the fast service from its own terminal and record first-packet
and completion timing; test stopped-service error/recovery. Then test all H cases
using real hardware, both balanced/sensitive settings as appropriate, without
changing thresholds. Compare selected English and Chinese sessions; test explicit
translation. Do not save microphone diagnostic audio without explicit approval.
Perform HQ export and then return to Fast using the established manual procedure.
Report request IDs and event types on failures, not private reference transcripts.

## 7. Rollback

End active work and stop the main server. Restore ONLY these modified files from
the checkpoint; preserve exports, profiles and any later unrelated edits:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
$checkpoint = 'local_data/checkpoints/v083-before'
$restoreFiles = @('echoforge/audio.py','echoforge/main.py','web/app.js','web/index.html','tests/test_v05_stream.py')
foreach ($relative in $restoreFiles) {
  Copy-Item -LiteralPath (Join-Path $checkpoint $relative) -Destination $relative
}
```

New unreferenced stream-contract/test/report files may remain. Restart the main
server and refresh the browser. No environment, configuration, cache or voice-data
rollback is necessary. Review later edits before restoring over them.
