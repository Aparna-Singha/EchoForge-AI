# Offline speech and voice model adapters

**Model binaries are not bundled**. Downloads may be multiple gigabytes; they are installed directly on your system, not sent through EchoForge's servers.

## 1. Local STT with faster-whisper

```bash
pip install -r requirements-speech.txt
```

In `.env`, set `ECHO_STT_MODEL=small`, `ECHO_STT_DEVICE=cpu` for the first reliable run. If your CUDA/CTranslate2 libraries work, change to `ECHO_STT_DEVICE=cuda`. `faster-whisper` accepts English, Hindi and Bengali; test code-switching. In the UI, click 🎙, stop, then click Send after reviewing the transcript.

## 2. Local reasoning with Ollama

[Ollama install](https://ollama.com/download) and `ollama pull qwen2.5:3b`. Set `ECHO_LLM_BACKEND=ollama` and `OLLAMA_MODEL=qwen2.5:3b` in `.env`. This is a practical starting model, **not a validated best Bengali/Hindi language model**. Benchmark others later.

## 3. Qwen3-TTS English voice clone

[Official code & installation](https://github.com/QwenLM/Qwen3-TTS).

Install a supported CUDA-enabled PyTorch first, then:

```bash
pip install -r requirements-tts.txt
```

Use `ECHO_TTS_BACKEND=qwen` for **English only**, or `auto` after installing both TTS models. Qwen3-TTS Base requires a reference WAV **and its accurate transcript**. The code chooses `Qwen/Qwen3-TTS-12Hz-0.6B-Base` to minimize GPU needs. CUDA GPU required by the starter adapter. Test actual memory consumption; the 8 GB laptop may need a different runtime, quantization, or serial model loading.

## 4. IndicF5 Hindi/Bengali reference TTS

[Official model card](https://huggingface.co/ai4bharat/IndicF5).

IndicF5 model card documents reference audio and transcript conditioning for 11 Indian languages, including Hindi and Bengali. Official instructions use:

```bash
pip install git+https://github.com/ai4bharat/IndicF5.git
```

Set `ECHO_TTS_BACKEND=indic` for Hindi/Bengali or `auto` if both are configured. The starter uses the model card's `AutoModel.from_pretrained(..., trust_remote_code=True)` integration. **Only use trusted verified model code**; this instructs Python to execute repository-hosted model code. Model downloads may be gated by Hugging Face terms. Follow the upstream install and compatibility guidance. IndicF5 is not yet performance-tested by this starter.

## 5. Voice reference requirements

- 8–90 seconds clean speech, clear transcript of the **same exact spoken words**.
- The speaker must be you or someone who specifically authorized this voice use; don't clone strangers or employees without permission.
- The save action simply stores WAV + transcript. It does **not** train or fine-tune a new model.
- Voice transfer between different reference and target languages may be imperfect. Enrollment and synthetic output should be evaluated separately for each language.
- Speech generation returns an entire WAV utterance in this MVP; it is **not** low-latency streaming or real-time barge-in yet.

## GPU caution

Your RTX 5050 8 GB is a plausible *development and benchmarking* target, not a guaranteed single-device production deployment. These model adapters load lazily, but the GPU memory strategy still needs refinement (explicit unload, quantization and/or separate workers). To avoid crashes, initially test one speech model per process. For higher quality, move speech inference to a dedicated GPU on infrastructure you control.
