# EchoForge — technical architecture

## System components

```mermaid
flowchart TD
  UI[Responsive web UI] --> API[EchoForge FastAPI gateway]
  API --> AUTH[Future: user / tenant authentication]
  API --> MODE{Experience mode}
  MODE --> P[Personal]
  MODE --> E[Easy Access]
  MODE --> B[Business Voice]
  P --> BRAIN[Shared dialog and tool orchestration]
  E --> BRAIN
  B --> BRAIN
  BRAIN --> LLM[Local Ollama LLM]
  UI --> ASR[Local faster-whisper STT]
  ASR --> BRAIN
  BRAIN --> TTS[Language routing: Qwen3-TTS / IndicF5]
  TTS --> UI
  V[Consented local reference WAV + transcript] --> TTS
  FUTURE[Future: LiveKit WebRTC, Dograh telephony] -.-> API
```

### Phase 1 — included

- **Frontend**: browser native media recording and chat; no cloud JS dependency.
- **API**: FastAPI with request validation, locally isolated persistence, basic bounds on audio size and length.
- **ASR**: `faster-whisper` optional; model downloaded locally.
- **Dialog**: Ollama `/api/chat` non-streaming; demo backend explicitly labeled.
- **TTS**: batch/utterance WAV synthesis with licensed reference voice. English routed to Qwen3-TTS Base; Hindi/Bengali to IndicF5. No cross-language voice fidelity guarantees.
- **Simulation**: business support FAQ, explicit AI disclosure, consent gate and zero dialing capability.

### Phase 2 — real-time audio

Integrate **self-hosted LiveKit Server + Agents SDK**. Replace the current record/stop/answer flow with:

1. WebRTC browser client, separate participant tracks.
2. VAD, endpointing, partial ASR, partial LLM tokens, chunked speech synthesis.
3. Barge-in detection: cancel current synthesis/playback when the user starts speaking.
4. Audio queue, bounded backpressure, metrics (p50/p95 first-audio latency), reconnect logic.
5. Language change in-session; swap TTS model or GPU worker cleanly.

Do **not** run both TTS models simultaneously on an unbenchmarked 8 GB GPU. For initial testing, reserve the GPU for one model at a time and offload STT to CPU if necessary.

### Phase 3 — business telephony

Evaluate **Dograh** as a separately deployed telephony/workflow service, rather than copying and merging its application code. Keep the integration explicit:

- `POST /internal/agents/{agent_id}/respond` -> model-independent EchoForge conversation service;
- phone routing, SIP trunks, agent state and human transfer handled by telephony service;
- tenant-specific knowledge/voice profiles in future authenticated API;
- actual telephone minutes paid to a carrier, despite self-hosted AI inference.

This phase requires authentication, tenant isolation, role-based permissions, opt-in records, do-not-call management, local telecom legal review and logging/retention policy before production calling.

## Security and privacy constraints

- MVP is **local development only**, with no login: bind to `127.0.0.1`. Never publish it publicly.
- Existing voice enrollment is only an **attestation**, not cryptographic proof of identity or biometric verification.
- Consent may be revoked by deleting the profile. No raw reference-voice download endpoint exists.
- Reference recordings reside in `local_data/voices`; SQLite metadata in `local_data/echoforge.sqlite3`; these are **not encrypted at rest**.
- The business knowledge supplied to the LLM is explicitly marked untrusted reference text; no model prompt is a guaranteed prompt-injection defense.
- AI voice disclosure is included in the business system prompt and a server-side disclosure prefix; that is not a comprehensive production safety control.
- Never claim the calls are human-operated; retain accessible human-escalation paths.

## Model evaluation plan

Track **Hindi, Bengali and English separately**:

- Naturalness via blinded human listening scores and representative accents.
- Speaker similarity via human pairs and measured embedding cosine scores, not only TTS model claims.
- ASR WER/CER on code-switching and real noisy phone audio.
- p50/p95 time-to-first-audio, end-of-turn latency, TTS throughput.
- Interruptions successfully stopping speech, retries, call transfers.
- 30+ scenario regression set: regional accents, dates, order IDs, Bengali/Hindi code-switching, accessibility requests, consent refusal.
