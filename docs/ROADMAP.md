# EchoForge development roadmap

## Sprint 1 — delivered foundation

- [x] Three workspaces in one local web application
- [x] Local Ollama adapter and explicit demo fallback
- [x] Consent-attested sample voice reference and deletion
- [x] Speech model adapter code (optional dependencies)
- [x] Speech recording UI and local STT endpoint
- [x] Local business support script simulator (no real calls)
- [x] HTTP API, tests, installation and architecture documentation

## Sprint 2 — verified local intelligence

- [ ] Install STT on RTX 5050/WSL2 and record Hindi/Bengali/English results
- [ ] Run Qwen3-TTS English clone and record similarity/latency
- [ ] Run IndicF5 Bengali and Hindi clone and record similarity/latency
- [ ] Quantize/memory-manage models; prevent GPU OOM on language changes
- [ ] 30-case benchmark set; decide per-language TTS models

## Sprint 3 — true real-time voice

- [ ] LiveKit self-hosted WebRTC and Agents integration
- [ ] Streaming ASR/LLM/TTS pipeline; VAD and barge-in
- [ ] Accessible controls, spoken confirmations, stop/cancel handling
- [ ] Performance dashboard for first response audio and failure rates

## Sprint 4 — enterprise-grade calling

- [ ] Test Dograh with self-hosted TTS/STT/LLM adapters
- [ ] Authentication and per-business tenant isolation
- [ ] Secure consent enrollment with identity/authority checks
- [ ] Encrypted storage, retention/deletion controls, audit logs
- [ ] Telecom provider integration for compliant inbound first
- [ ] Human handoff, authorized outbound opt-in flows, DNC and rate limits
- [ ] Indian telecom/data protection legal review before production release

## Hackathon demo scope

Demo a clear benefit rather than overbuild: a consenting speaker registers a voice, asks a Bengali or Hindi question in the personal mode, switches to easy-access mode, and tests a shop FAQ through the simulated business mode. Do **not** claim real telephone dialing or instantaneous voice training in this MVP. Adjust submission to the official problem statement when published.
