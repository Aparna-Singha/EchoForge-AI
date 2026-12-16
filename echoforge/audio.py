"""Optional offline ASR and clone-TTS adapters. Lazy load to avoid GPU OOM."""
from __future__ import annotations
import asyncio
import io
import gc
import subprocess
import tempfile
import threading
import logging
import time
import os
import base64
import json
from pathlib import Path
from .config import settings
from .storage import voice_path
from .languages import SUPPORTED_LANGUAGES, SCHEDULED_INDIAN_LANGUAGES, VOLT_LANGUAGE_NAMES, QWEN_LANGUAGE_NAMES, tts_engine_for

MAX_AUDIO_BYTES = 12 * 1024 * 1024
TTS_LOCK = threading.Lock()
_ASR_TIMINGS = threading.local()
STT_LOCK = threading.Lock()  # Speech recognition must not wait for a long TTS segment.
_MODELS: dict[str, object] = {}
_VOICE_PROMPTS: dict[tuple[str, str, str], object] = {}
_LOG = logging.getLogger("echoforge.audio")


def to_wav(source: bytes, suffix: str='.webm') -> tuple[bytes, float]:
    if not source or len(source) > MAX_AUDIO_BYTES:
        raise ValueError('Audio must be under 12 MB')
    with tempfile.TemporaryDirectory() as d:
        infile = Path(d) / ('input' + suffix)
        outfile = Path(d) / 'output.wav'
        infile.write_bytes(source)
        try:
            proc = subprocess.run(
                ['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                 '-i', str(infile), '-ac', '1', '-ar', '24000', '-c:a', 'pcm_s16le', str(outfile)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise ValueError('ffmpeg is required to decode the recording') from exc
        if proc.returncode != 0 or not outfile.exists():
            raise ValueError('Could not decode audio. Try WAV or WebM.')
        wav = outfile.read_bytes()
    import wave
    with wave.open(io.BytesIO(wav), 'rb') as f:
        seconds = f.getnframes() / f.getframerate()
    return wav, seconds


def _whisper(force_cpu=False):
    key = 'stt_cpu' if force_cpu else 'stt'
    if key not in _MODELS:
        from faster_whisper import WhisperModel
        c = settings()
        device = 'cpu' if force_cpu else c.stt_device
        compute_type = 'int8' if device == 'cpu' else 'int8_float16'
        _MODELS[key] = WhisperModel(c.stt_model, device=device,
                                   compute_type=compute_type)
    return _MODELS[key]


def _recognize_with_whisper(path: str, requested: str | None, force_cpu=False):
    started = time.perf_counter()
    model = _whisper(force_cpu=force_cpu)
    ready = time.perf_counter()
    try:
        segments, info = model.transcribe(
            path, beam_size=1, language=requested, vad_filter=True,
            condition_on_previous_text=False)
    except ValueError:
        # Some selected languages are not in faster-whisper's language catalog.
        segments, info = model.transcribe(
            path, beam_size=1, language=None, vad_filter=True,
            condition_on_previous_text=False)
    # Iterating forces the inference to complete and exposes runtime errors.
    text = ' '.join(seg.text.strip() for seg in segments).strip()
    _ASR_TIMINGS.value = {'model_ready_seconds': round(ready-started, 4), 'decode_vad_inference_seconds': round(time.perf_counter()-ready, 4)}
    return text, info.language

def transcribe_sync(audio_bytes: bytes, suffix: str, language: str='auto') -> dict:
    if language != 'auto' and language not in SUPPORTED_LANGUAGES:
        raise ValueError('Unsupported transcription language')
    c = settings()
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / ('user' + suffix)
        f.write_bytes(audio_bytes)
        # IndicConformer requires the language explicitly; auto uses Whisper.
        if c.stt_backend == 'indicconformer' and language != 'auto' and language in SCHEDULED_INDIAN_LANGUAGES:
            import torchaudio
            import torch
            from transformers import AutoModel
            wav_bytes, _ = to_wav(audio_bytes, suffix)
            wavfile = Path(d) / 'mono.wav'
            wavfile.write_bytes(wav_bytes)
            wave, sr = torchaudio.load(str(wavfile))
            if sr != 16000:
                wave = torchaudio.functional.resample(wave, sr, 16000)
            with STT_LOCK:
                if 'indic_asr' not in _MODELS:
                    _MODELS['indic_asr'] = AutoModel.from_pretrained(
                        c.indicconformer_model, trust_remote_code=True).eval()
                with torch.inference_mode():
                    text = _MODELS['indic_asr'](wave, language, 'ctc')
            if not isinstance(text, str):
                raise RuntimeError('IndicConformer returned an unexpected output')
            return {'text': text.strip(), 'detected_language': language, 'backend': 'indicconformer'}
        if c.stt_backend not in ('whisper', 'indicconformer'):
            raise ValueError('Unknown ASR backend')
        # Recognition and synthesis have independent locks, so interruptions can
        # be transcribed while a slow voice segment is still finishing on GPU.
        started = time.perf_counter()
        requested = None if language == 'auto' else language
        cpu_while_tts = c.stt_device == 'cuda' and TTS_LOCK.locked()
        backend = 'whisper-cpu-during-tts' if cpu_while_tts else 'whisper'
        lock_started = time.perf_counter()
        with STT_LOCK:
            lock_wait = time.perf_counter()-lock_started
            _ASR_TIMINGS.value = {}
            try:
                text, detected_language = _recognize_with_whisper(
                    str(f), requested, force_cpu=cpu_while_tts)
            except (RuntimeError, OSError, ValueError) as exc:
                if c.stt_device != 'cuda' or cpu_while_tts:
                    raise
                _LOG.warning('CUDA ASR failed; retrying with CPU (int8): %s', exc)
                _MODELS.pop('stt', None)
                text, detected_language = _recognize_with_whisper(str(f), requested, force_cpu=True)
                backend = 'whisper-cpu-fallback'
    return {'text': text, 'detected_language': detected_language,
            'backend': backend, 'transcription_seconds': round(time.perf_counter()-started, 3),
            'timings': {'lock_wait_seconds': round(lock_wait, 4), **getattr(_ASR_TIMINGS, 'value', {})}}


def _release_other_tts(keep: str):
    # Prevent simultaneous retention of two large CUDA TTS models.
    removed = False
    for key in ('qwen', 'fast_qwen', 'indic', 'volt'):
        if key != keep and key in _MODELS:
            del _MODELS[key]
            removed = True
    if removed:
        # Conditioning tensors belong to their original model/device.
        _VOICE_PROMPTS.clear()
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


def _qwen():
    if 'qwen' not in _MODELS:
        _release_other_tts('qwen')
        import torch
        from qwen_tts import Qwen3TTSModel
        if not torch.cuda.is_available():
            raise RuntimeError('Qwen3-TTS adapter requires CUDA GPU in this starter.')
        if not torch.cuda.is_bf16_supported():
            raise RuntimeError('This GPU does not report BF16 support; review the TTS model configuration.')
        _MODELS['qwen'] = Qwen3TTSModel.from_pretrained(
            settings().qwen_tts_model, device_map='cuda:0', dtype=torch.bfloat16)
    return _MODELS['qwen']


def _fast_qwen():
    """Optional native CUDA-graph inference; never loaded unless explicitly enabled.

    This is a DIFFERENT inference runtime for the same Qwen3-TTS Base weights,
    not a different voice model. Uses the existing Hugging Face model cache.
    """
    if 'fast_qwen' not in _MODELS:
        _release_other_tts('fast_qwen')
        import torch
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError('Accelerated Qwen voice synthesis requires a BF16 CUDA GPU')
        try:
            from faster_qwen3_tts import FasterQwen3TTS
        except ImportError as exc:
            raise ImportError('Optional faster-qwen3-tts is not installed. Set ECHO_QWEN_RUNTIME=standard to roll back.') from exc
        _MODELS['fast_qwen'] = FasterQwen3TTS.from_pretrained(
            settings().qwen_tts_model, device='cuda', dtype=torch.bfloat16,
            attn_implementation='sdpa', max_seq_len=768)
    return _MODELS['fast_qwen']


def qwen_runtime() -> str:
    runtime = os.getenv('ECHO_QWEN_RUNTIME', 'standard').strip().lower()
    if runtime not in ('standard', 'faster', 'external'):
        raise ValueError('ECHO_QWEN_RUNTIME must be standard, faster, or external')
    return runtime


def _external_audio_events(text: str, voice_id: str, language: str, request_id: str | None = None):
    """Proxy genuine PCM events from the separate Python 3.11 fast TTS process.

    Uses httpx streaming so the first audio packet is not buffered into a WAV.
    The regular EchoForge process never imports transformers 5.x.
    """
    import httpx
    url = os.getenv('ECHO_FAST_TTS_URL', 'http://127.0.0.1:8765').rstrip('/')
    if url != 'http://127.0.0.1:8765':
        raise RuntimeError('For this local build, ECHO_FAST_TTS_URL must be http://127.0.0.1:8765')
    ref_path, ref_text = voice_path(voice_id)
    payload = {'text': text, 'language': QWEN_LANGUAGE_NAMES[language],
               'ref_audio': str(ref_path), 'ref_text': ref_text}
    if request_id is not None:
        payload['request_id'] = request_id
    timeout = httpx.Timeout(connect=3,read=90,write=10,pool=5)
    delivered = 0
    sample_rate = None
    try:
        with httpx.Client(timeout=timeout,trust_env=False) as client:
            with client.stream('POST',url+'/speak/stream',json=payload) as response:
                response.raise_for_status()
                received_done = False
                for line in response.iter_lines():
                    if not line: continue
                    event = json.loads(line)
                    if not isinstance(event, dict) or event.get('event') not in ('audio','done','error'):
                        raise ValueError('Unknown response from fast TTS service')
                    if event['event'] == 'audio':
                        pcm = base64.b64decode(event['pcm16'], validate=True)
                        sr = event['sample_rate']
                        if not pcm or len(pcm) % 2 or len(pcm) > 3_000_000 or not isinstance(sr, int) or not 16000 <= sr <= 48000:
                            raise ValueError('Invalid PCM framing')
                        if sample_rate is not None and sample_rate != sr:
                            raise ValueError('Sample rate changed within segment')
                        sample_rate = sr
                        delivered += 1
                    elif event['event'] == 'done':
                        if not delivered or event.get('chunks') != delivered:
                            raise ValueError('Completion count does not match delivered audio')
                    elif event['event'] == 'error':
                        event.setdefault('code', 'generation_failed')
                    yield event
                    if event['event'] in ('done','error'):
                        received_done = True
                        break
                if not received_done:
                    yield {'event':'error','code':'incomplete_stream','message':'Fast TTS disconnected before completing speech'}
    except (httpx.ConnectError, httpx.ConnectTimeout):
        yield {'event':'error','code':'service_unreachable','message':'Cannot connect to fast TTS at 127.0.0.1:8765. Check its terminal and listener; no server was started automatically.'}
    except httpx.ReadTimeout:
        yield {'event':'error','code':'audio_timeout','message':f'Fast TTS sent no data for 90 seconds ({delivered} audio chunks received). Initialization, queueing or generation may still be running; service availability is not established by this timeout.'}
    except httpx.HTTPStatusError as exc:
        yield {'event':'error','code':'service_rejected','message':f'Fast TTS rejected this request (HTTP {exc.response.status_code}).'}
    except httpx.HTTPError:
        yield {'event':'error','code':'transport_failed','message':f'Fast TTS transport interrupted after {delivered} chunks; speech is incomplete.'}
    except (ValueError, KeyError, TypeError):
        yield {'event':'error','code':'invalid_stream','message':'Invalid or incomplete PCM stream from fast TTS; playback stopped.'}



def fast_audio_events(text: str, voice_id: str, language: str, request_id: str | None = None):
    """Synchronous generator of genuine incremental PCM16 chunks.

    FastAPI wraps this with StreamingResponse, which consumes the generator in
    a worker thread rather than blocking the event loop. TTS_LOCK still
    prevents competing GPU voice jobs. STT_LOCK is separate for interruptions.
    """
    if qwen_runtime() == 'external':
        if tts_engine_for(language, settings().tts_backend) != 'qwen':
            raise ValueError('Accelerated service supports Qwen languages only')
        yield from _external_audio_events(text, voice_id, language, request_id=request_id)
        return
    import numpy as np
    if qwen_runtime() != 'faster':
        raise RuntimeError('Enable ECHO_QWEN_RUNTIME=faster to use streamed voice output')
    if tts_engine_for(language, settings().tts_backend) != 'qwen':
        raise ValueError('Accelerated Qwen streaming is available only in its 10 voice languages')
    ref_path, ref_text = voice_path(voice_id)
    lang_name = QWEN_LANGUAGE_NAMES[language]
    xvec_only = os.getenv('ECHO_QWEN_CLONE_MODE','icl').strip().lower() == 'xvector'
    started = time.perf_counter()
    with TTS_LOCK:
        model = _fast_qwen()
        chunk_size = max(2, min(12, int(os.getenv('ECHO_FAST_CHUNK_SIZE','4'))))
        stream = model.generate_voice_clone_streaming(
            text=text, language=lang_name, ref_audio=str(ref_path),
            ref_text='' if xvec_only else ref_text, xvec_only=xvec_only,
            chunk_size=chunk_size, max_new_tokens=512)
        index = 0
        for chunk, sample_rate, timing in stream:
            arr = np.asarray(chunk, dtype=np.float32).reshape(-1)
            if not arr.size:
                continue
            arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
            pcm = (np.clip(arr, -1.0, 1.0) * 32767).astype('<i2')
            index += 1
            yield {'event': 'audio', 'sample_rate': int(sample_rate),
                   'pcm16': base64.b64encode(pcm.tobytes()).decode('ascii'),
                   'chunk': index, 'elapsed_ms': round((time.perf_counter()-started)*1000)}
    yield {'event': 'done', 'chunks': index,
           'elapsed_ms': round((time.perf_counter()-started)*1000)}


def _volt():
    """Opt-in Volt-TTS preview: Qwen3 Base fine-tuned for Indian languages.

    This is NOT the English-only GGUF model. It uses the installed qwen-tts
    Python interface and may require nearly the entire 8 GB VRAM budget.
    """
    if 'volt' not in _MODELS:
        _release_other_tts('volt')
        import torch
        from qwen_tts import Qwen3TTSModel
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError('Volt-TTS needs a BF16-capable CUDA GPU in this adapter')
        _MODELS['volt'] = Qwen3TTSModel.from_pretrained(
            settings().volt_tts_model, device_map='cuda:0', dtype=torch.bfloat16)
    return _MODELS['volt']


def forget_voice_prompt(voice_id: str) -> None:
    """Drop an enrolled speaker's cached prompt when its profile is deleted."""
    with TTS_LOCK:
        for key in list(_VOICE_PROMPTS):
            if key[0] == voice_id:
                del _VOICE_PROMPTS[key]


def _prepared_qwen_prompt(voice_id: str, ref_path: Path, ref_text: str, provider: str = 'qwen'):
    """ICL prompt extraction is expensive. Reuse it between speech segments.

    Caller must hold TTS_LOCK. Only one voice is cached to conserve VRAM.
    """
    mode = os.getenv('ECHO_QWEN_CLONE_MODE', 'icl').lower()
    if mode not in ('icl', 'xvector'):
        raise ValueError('ECHO_QWEN_CLONE_MODE must be icl or xvector')
    key = (voice_id, mode, provider)
    if key not in _VOICE_PROMPTS:
        started = time.perf_counter()
        model = _volt() if provider == 'volt' else _qwen()
        prompt = model.create_voice_clone_prompt(
            ref_audio=str(ref_path),
            ref_text=ref_text if mode == 'icl' else None,
            x_vector_only_mode=(mode == 'xvector'))
        _VOICE_PROMPTS.clear()
        _VOICE_PROMPTS[key] = prompt
        _LOG.info('Voice conditioning (%s/%s) prepared in %.2fs', provider, mode, time.perf_counter() - started)
    return _VOICE_PROMPTS[key]


def _indic():
    if 'indic' not in _MODELS:
        _release_other_tts('indic')
        from transformers import AutoModel
        _MODELS['indic'] = AutoModel.from_pretrained('ai4bharat/IndicF5', trust_remote_code=True)
        if hasattr(_MODELS['indic'], 'cuda'):
            _MODELS['indic'] = _MODELS['indic'].cuda()
        if hasattr(_MODELS['indic'], 'eval'):
            _MODELS['indic'].eval()
    return _MODELS['indic']


def synthesize_sync(text: str, voice_id: str, language: str) -> bytes:
    import numpy as np
    import soundfile as sf
    c = settings()
    ref_path, ref_text = voice_path(voice_id)
    if c.tts_backend == 'none':
        raise RuntimeError('TTS disabled. Set ECHO_TTS_BACKEND=qwen, volt, indic or auto.')
    backend = tts_engine_for(language, c.tts_backend)
    with TTS_LOCK:
        if backend == 'qwen' and qwen_runtime() == 'faster':
            started = time.perf_counter()
            xvec = os.getenv('ECHO_QWEN_CLONE_MODE','icl').strip().lower() == 'xvector'
            wavs, sr = _fast_qwen().generate_voice_clone(
                text=text, language=QWEN_LANGUAGE_NAMES[language], ref_audio=str(ref_path),
                ref_text='' if xvec else ref_text, xvec_only=xvec, max_new_tokens=512)
            _LOG.info('fast Qwen TTS: %s, %d chars, %.2fs', language,
                      len(text), time.perf_counter() - started)
            result = np.asarray(wavs[0], dtype=np.float32)
        elif backend in ('qwen', 'volt'):
            started = time.perf_counter()
            # Preview model: its 25-language model card explicitly documents these values.
            lang_name = VOLT_LANGUAGE_NAMES[language] if backend == 'volt' else QWEN_LANGUAGE_NAMES[language]
            prompt = _prepared_qwen_prompt(voice_id, ref_path, ref_text, provider=backend)
            voice_text = text
            if backend == 'volt':
                try:
                    from openarcane import normalize
                except ImportError as exc:
                    raise RuntimeError(
                        'Install the Volt text normalizer: pip install git+https://github.com/openarcane-ai/openarcane'
                    ) from exc
                voice_text = normalize(text, lang_name)
            model = _volt() if backend == 'volt' else _qwen()
            wavs, sr = model.generate_voice_clone(
                text=voice_text, language=lang_name, voice_clone_prompt=prompt,
                max_new_tokens=1024)
            _LOG.info('%s TTS: %s, %d chars, %.2fs', backend, language,
                      len(text), time.perf_counter() - started)
            result = np.asarray(wavs[0], dtype=np.float32)
        elif backend == 'indic':
            result = _indic()(text, ref_audio_path=str(ref_path), ref_text=ref_text)
            result = np.asarray(result)
            if result.dtype == np.int16:
                result = result.astype(np.float32) / 32768.0
            result = result.astype(np.float32)
            sr = 24000
        else:
            raise RuntimeError('No voice cloning engine configured for this language')
    if result.size == 0:
        raise RuntimeError('Speech model returned empty audio')
    f = io.BytesIO()
    sf.write(f, result, sr, format='WAV')
    return f.getvalue()


async def transcribe(audio_bytes: bytes, suffix: str, language: str='auto'):
    return await asyncio.to_thread(transcribe_sync, audio_bytes, suffix, language)


async def synthesize(text: str, voice_id: str, language: str):
    return await asyncio.to_thread(synthesize_sync, text, voice_id, language)
