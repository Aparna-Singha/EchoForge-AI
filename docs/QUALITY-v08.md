# Optional high-quality English export

The browser remains on its existing fast 0.6B path. The optional command below
uses Qwen/Qwen3-TTS-12Hz-1.7B-Base with the original saved My Chinese Voice
profile. It does not enroll a new voice or replace a recording. This staged
release requires human comparison before any browser integration.

## Inspection and preservation

This directory has no Git repository; no branch was created. Earlier version
backups exist under backups/. The unchanged main FastAPI service uses port
8000 and the isolated fast TTS service uses 8765. Runtime is external, TTS is
auto, and Ollama uses qwen2.5:3b. Main Transformers is 4.57.3 with qwen-tts
0.1.1; accelerated Transformers is 5.15.1 with faster-qwen3-tts 0.5.4. Both
environments use torch 2.11.0+cu128. No packages or configurations were changed.

The fast service has a singleton 0.6B model and no unload/switch protocol.
With 8 GB VRAM, live switching would need coordinated changes to both services.
The separate process provides reliable model release on exit and preserves the
existing streaming, barge-in, microphone, silence, filler, punctuation,
smoothing, Hindi and Bengali code paths.

Baseline folder, relative to the project:
`local_data/quality-baselines/approved-1.7B-20261125-221331/`

It contains manifest.json, approved.wav, reference.wav, the exact UTF-8
reference-transcript.txt and project-before/ source/configuration backups.
The manifest records source paths, hashes, all installed package versions,
known inference arguments, inferred installed CLI defaults and cached revision.
The historical model revision and random seed are not independently known.
Bit-for-bit inference reproducibility is not claimed.

Approved WAV SHA256:
`29e683e914cec6f53719cbbed6dd3bc50a90311a1949f2ed5eb0c2254e87f740`

All references, transcripts, logs and outputs stay under the already ignored
local_data/ directory. Do not publish that directory or its manifest.

## Generate and export

Stop both EchoForge server terminals with Ctrl+C. Do not launch either server
while HQ generation is running. Check `ollama ps`; unload any listed model with
`ollama stop <model>`. No services are stopped automatically by this command.

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
$baseline = 'local_data/quality-baselines/approved-1.7B-20261125-221331/manifest.json'
& .\.venv\Scripts\python.exe -m echoforge.quality_tts --baseline $baseline --verify-only
& .\.venv\Scripts\python.exe -m echoforge.quality_tts --baseline $baseline
```

The default is the complete approved test sentence. For a shorter utterance:

```powershell
& .\.venv\Scripts\python.exe -m echoforge.quality_tts --baseline $baseline --text 'Hello, my name is Xiaoming.'
```

The manifest selects the exact saved voice ID; there is no speaker fallback.
The main environment resolves the profile through storage.voice_path, then
launches the isolated accelerated environment. The pinned locally cached model
revision is fd4b254389122332181a7c3db7f27e918eec64e3. Network model downloads
are disabled. Missing cache files cause failure rather than a model change.

Each run prints a new `local_data/quality-exports/<unique-id>/` folder.
`speech.wav` is the WAV export, ready to play or copy. `metrics.json` records
initialization, first generated audio, synthesis, duration, GPU memory and RTF.
`request.json` and `private-worker.log` contain private local diagnostics.
Failed runs retain diagnostics and do not substitute another voice.

Generation uses streaming plus non_streaming_mode, max_new_tokens=180,
temperature=0.7, repetition_penalty=1.12, ICL conditioning, original audio and
the exact transcript. Installed CLI defaults are chunk_size=8, top_k=50,
do_sample=True, BF16, SDPA, max_seq_len=2048. These extra defaults are inferred
from the installed CLI, not asserted as a recovered historical command.
No normalization, trimming, or resampling is added. WAV uses PCM16 as the CLI
does. Audio chunks are collected for export; this command is not live playback.

## Return to fast mode

Wait for the HQ command to exit. In terminal 1:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& ..\fast-tts-env\Scripts\python.exe -m echoforge.fast_tts_server
```

In terminal 2:

```powershell
Set-Location C:\Users\aparn\EchoForge\echoforge-starter
& .\.venv\Scripts\python.exe -m uvicorn echoforge.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 and select the existing saved voice normally.
These commands avoid start-windows.ps1's automatic pip install step.

## Verification and limitations

The hash verification command above checks both originals, backup copies, the
current saved profile and the exact transcript. Run it before and after a
comparison. Listen to approved.wav and the new speech.wav with the speaker:
check identity, complete final words, repetition, clipping, unnatural pauses
and trailing noise. Automatic transcription and amplitude metrics cannot
establish voice identity. Keep this path optional if similarity deteriorates.

CLI RTF means audio_seconds / synthesis_seconds. conventional_rtf records the
inverse. Both exclude model initialization. First audio means the first
nonempty generated chunk after initialization, not audible browser latency.
CUDA allocated/reserved peaks measure this PyTorch process, not all Windows
GPU usage. Cold loading/compilation can be much slower than synthesis.

The preflight requires idle servers, unloaded Ollama and 6.5 GiB CUDA free
memory. It cannot guarantee allocation success or prevent another application
from starting afterward. Run HQ alone. A loopback socket on 8766 excludes
concurrent HQ commands; no listening HTTP service is added. On OOM the worker
exits and releases its model, reports failure and leaves fast mode restartable.
No intentional full-GPU exhaustion test is performed. The 180-token cap can
truncate text; inputs are limited to the approved sentence length, but even
shorter sentences require listening validation. No automatic retry changes
quality parameters. Each invocation reloads the model; hot reuse is deferred.

The main environment does not have pytest installed. To use the already
installed system pytest without installing or changing either environment:

```powershell
$testLib = python -c "import site; print(site.getsitepackages()[-1])"
$oldBackend = $env:ECHO_LLM_BACKEND
$env:ECHO_LLM_BACKEND = 'demo'
try {
  & .\.venv\Scripts\python.exe -c "import sys; sys.path.append(sys.argv[1]); import pytest; raise SystemExit(pytest.main(['tests','-q']))" $testLib
} finally { $env:ECHO_LLM_BACKEND = $oldBackend }
& .\.venv\Scripts\python.exe -m pip check
& ..\fast-tts-env\Scripts\python.exe -m pip check
```

Only the test invocation appends the system test runner path, after the main
environment's packages. The application environments remain separate. Always
target tests/ explicitly: root discovery collects historical backup tests.

## Rollback

Stop using the optional command and restart the original services as above.
No old application file, .env, model cache or dependency needs restoring.
The added files are echoforge/quality_tts.py, tests/test_v08_quality.py and
docs/QUALITY-v08.md. They can be removed after stopping HQ, if desired.
Keep local_data/quality-baselines/ and quality-exports/ for comparison. Original
source/configuration copies remain under the baseline's project-before/ folder.

## Validation results (2026-11-25)

Final automated suite: **44 passed, 0 failed, 0 skipped**. Includes original
API/language/streaming tests and new checksum, exact-transcript, chunk assembly,
invalid-audio, active-service, low-memory, unsupported-device and generation
failure cleanup tests. One existing Starlette/httpx deprecation warning remains.
Both environment pip checks passed. All 27 backed-up original source/config
files match byte-for-byte, including .env and frontend interruption controls.

Real local GPU generation passed; output and diagnostics:
`local_data/quality-exports/90142e49e2754663aed3a883081d469c/`

| Measurement | HQ result |
| --- | ---: |
| Model initialization | 45.233 s |
| First generated audio after initialization | 4.518 s |
| Total synthesis excluding initialization | 12.895 s |
| WAV duration | 11.280 s |
| CLI RTF (duration / synthesis) | 0.875 |
| Conventional RTF (synthesis / duration) | 1.143 |
| Peak CUDA allocated | 4.81 GiB |
| Peak CUDA reserved | 5.68 GiB |
| Clipped samples | 0 |

CPU Whisper recovered the complete test sentence, including its final words,
without repeated text. Its last speech segment ends at 11.24 s. This supports
completeness but does not establish absence of audible artifacts or identity
similarity. The original approved waveform is 10.48 s; stochastic output differs.

After HQ exited, the unchanged real 0.6B service generated 9 streaming chunks
and a completed 4.16-second WAV. Cold first audio including model load took
24.843 s; total request time was 27.700 s. Main server startup/health and a real
Ollama chat request also passed. Test-owned servers were stopped afterward.
Approved audio, original reference, backup audio and exact transcript hashes
were verified again after generation.

Not performed: human speaker-similarity/listening approval, live microphone
barge-in and sensitivity/silence-control interaction, deliberate physical GPU
exhaustion. Interruption code is unchanged; automated checks cover independent
STT/TTS locks, not a microphone end-to-end session. Low-memory and OOM handling
were simulated; a real preflight refusal was also observed. HQ remains optional.

Earlier verification attempts: unrestricted pytest collection hit duplicate
historical backup modules; system-interpreter tests had 4 failures due to its
missing SoundFile. Running tests/ with main dependencies resolved both. The
initial 7-GiB guard refused the idle laptop (6.90 GiB free after CUDA context),
so it was adjusted to 6.5 GiB before the successful run. A snapshot metadata
check requested uncached README/.gitattributes; resolving the pinned cached
config instead avoided any download. No packages were installed to fix these.
