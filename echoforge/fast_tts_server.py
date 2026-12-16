"""EchoForge v0.7 isolated, loopback-only streaming Qwen3 voice service.

Start with C:/Users/<user>/EchoForge/fast-tts-env/Scripts/python.exe
This file has NO imports from the EchoForge main Python environment.
It deliberately uses the voice-quality settings verified on the user's machine.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

_LOG = logging.getLogger('uvicorn.error.echoforge.fast_tts')
_PROJECT = Path(__file__).resolve().parent.parent
_ALLOWED = (Path(os.getenv('ECHO_VOICES_DIR', str(_PROJECT/'local_data'/'voices')))
            .expanduser().resolve())
_MODEL = None
_INFERENCE_LOCK = threading.Lock()
_LOAD_LOCK = threading.Lock()
_MODEL_LOADING = threading.Event()
MODEL_ID = 'Qwen/Qwen3-TTS-12Hz-0.6B-Base'
MAX_NEW_TOKENS = 180
MAX_TEXT = 120  # UI sends <=80 chars; fail closed for unexpectedly large requests.
MAX_AUDIO_SECONDS = 16.0

app = FastAPI(title='EchoForge Isolated Fast TTS', docs_url=None, redoc_url=None)

class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    language: str = Field(min_length=2, max_length=40)
    ref_audio: str = Field(min_length=4, max_length=1024)
    ref_text: str = Field(min_length=4, max_length=1000)
    request_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{32}$')


def _reference_path(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    # Only read voice recordings saved by EchoForge; no arbitrary local files.
    if path.parent != _ALLOWED or path.suffix.lower() != '.wav' or not path.is_file():
        raise ValueError('Reference WAV must be a saved EchoForge voice recording')
    if not 5000 <= path.stat().st_size <= 15_000_000:
        raise ValueError('Unexpected reference audio file size')
    return path


def _get_model():
    global _MODEL
    if _MODEL is None:
        with _LOAD_LOCK:
            if _MODEL is None:
                import torch
                if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
                    raise RuntimeError('CUDA with BF16 is required for this accelerated service')
                from faster_qwen3_tts import FasterQwen3TTS
                _LOG.info('Loading accelerated Qwen model into %s',torch.cuda.get_device_name(0))
                _MODEL = FasterQwen3TTS.from_pretrained(
                    MODEL_ID, device='cuda', dtype=torch.bfloat16,
                    attn_implementation='sdpa', max_seq_len=768)
    return _MODEL


@app.get('/health')
def health():
    return {'status':'ok','runtime':'isolated-faster-qwen3-tts',
            'status_scope':'liveness','diagnostic_revision':'0.8.3a',
            'model_loaded':_MODEL is not None,
            'model_state':('loading' if _MODEL_LOADING.is_set() else
                           'ready' if _MODEL is not None else 'unloaded'),
            'max_new_tokens':MAX_NEW_TOKENS,'non_streaming_mode':True,
            'temperature':0.7,'repetition_penalty':1.12,
            'bound_network':'127.0.0.1 (launcher)', 'reference_dir':str(_ALLOWED)}


def _observed_model(request_id: str):
    """Observe initialization without changing the approved model loader."""
    initializing = _MODEL is None
    started = time.perf_counter()
    if initializing:
        _MODEL_LOADING.set()
        _LOG.info('tts request=%s phase=init_begin', request_id)
    try:
        model = _get_model()
    except Exception as exc:
        _LOG.warning('tts request=%s phase=model_failed failure_type=%s elapsed_ms=%.1f',
                     request_id, type(exc).__name__, (time.perf_counter()-started)*1000)
        raise
    else:
        _LOG.info('tts request=%s phase=%s elapsed_ms=%.1f', request_id,
                  'init_complete' if initializing else 'model_ready',
                  (time.perf_counter()-started)*1000)
        return model
    finally:
        if initializing:
            _MODEL_LOADING.clear()


def pcm_events(body: SpeakRequest, ref_path: Path, request_id: str | None = None):
    started = time.perf_counter()
    request_id = request_id or body.request_id or uuid4().hex
    _LOG.info('tts request=%s phase=queue_wait', request_id)
    # One active CUDA TTS job: prevents model cache races / 8GB VRAM pressure.
    with _INFERENCE_LOCK:
        _LOG.info('tts request=%s phase=queue_acquired wait_ms=%.1f',
                  request_id, (time.perf_counter()-started)*1000)
        model = _observed_model(request_id)
        _LOG.info('tts request=%s phase=synthesis_begin', request_id)
        total_samples = 0
        emitted = 0
        stream = model.generate_voice_clone_streaming(
            text=body.text, language=body.language,
            ref_audio=str(ref_path), ref_text=body.ref_text,
            xvec_only=False, non_streaming_mode=True,
            max_new_tokens=MAX_NEW_TOKENS,
            temperature=0.7, repetition_penalty=1.12,
            chunk_size=6)
        try:
            for chunk, sr, _timing in stream:
                data = np.asarray(chunk, dtype=np.float32).reshape(-1)
                if not data.size: continue
                sr = int(sr)
                if sr < 16000 or sr > 48000: raise RuntimeError('Unexpected sample rate')
                remaining = int(MAX_AUDIO_SECONDS*sr)-total_samples
                if remaining <= 0:
                    yield {'event':'error','message':'Speech exceeded safety duration; output stopped'}
                    break
                if data.size > remaining:
                    data = data[:remaining]
                data = np.nan_to_num(data, nan=0, posinf=0, neginf=0)
                pcm = (np.clip(data,-1,1)*32767).astype('<i2')
                total_samples += pcm.size
                emitted += 1
                yield {'event':'audio','sample_rate':sr,
                       'pcm16':base64.b64encode(pcm.tobytes()).decode('ascii'),
                       'chunk':emitted,'elapsed_ms':round((time.perf_counter()-started)*1000)}
                if total_samples >= int(MAX_AUDIO_SECONDS*sr):
                    yield {'event':'error','message':'Speech exceeded safety duration; output stopped'}
                    break
            else:
                yield {'event':'done','chunks':emitted,
                       'elapsed_ms':round((time.perf_counter()-started)*1000)}
        finally:
            # Close the CUDA generation iterator after cancellations / duration caps.
            close = getattr(stream,'close',None)
            if close: close()


@app.post('/speak/stream')
def speak_stream(body: SpeakRequest):
    if body.language not in {'English','Chinese','Spanish','French','German',
                              'Japanese','Korean','Russian','Portuguese','Italian'}:
        raise HTTPException(status_code=422,detail='Unsupported accelerated Qwen language')
    try: reference=_reference_path(body.ref_audio)
    except ValueError as exc: raise HTTPException(status_code=422,detail=str(exc)) from exc
    request_id = body.request_id or uuid4().hex
    _LOG.info('tts request=%s phase=accepted chars=%d language=%s',
              request_id, len(body.text), body.language)

    def messages():
        started = time.perf_counter()
        chunks = 0
        terminal = 'cancelled_or_disconnected'
        iterator = pcm_events(body, reference, request_id)
        try:
            for event in iterator:
                if event['event'] == 'audio':
                    chunks += 1
                    if chunks == 1:
                        _LOG.info('tts request=%s phase=first_audio elapsed_ms=%.1f',
                                  request_id, (time.perf_counter()-started)*1000)
                elif event['event'] in ('done', 'error'):
                    terminal = event['event']
                yield json.dumps(dict(event, request_id=request_id),ensure_ascii=False)+'\n'
        except Exception as exc:
            terminal = 'failed'
            _LOG.warning('tts request=%s phase=failure failure_type=%s',
                         request_id, type(exc).__name__)
            yield json.dumps({'event':'error','code':'generation_failed','request_id':request_id,
                              'message':f'Speech inference failed: {type(exc).__name__}. See fast-TTS terminal.'})+'\n'
        finally:
            try:
                iterator.close()
            except Exception as exc:
                _LOG.warning('tts request=%s phase=close_failed failure_type=%s',
                             request_id, type(exc).__name__)
            finally:
                _LOG.info('tts request=%s phase=terminal outcome=%s chunks=%d elapsed_ms=%.1f',
                          request_id, terminal, chunks, (time.perf_counter()-started)*1000)
    return StreamingResponse(messages(),media_type='application/x-ndjson',
                             headers={'Cache-Control':'no-store','X-Accel-Buffering':'no',
                                      'X-Echo-Request-ID':request_id})

if __name__=='__main__':
    import uvicorn
    # Never bind to 0.0.0.0 or external interfaces: voice recordings are local data.
    uvicorn.run(app,host='127.0.0.1',port=8765,log_level='info',workers=1)
