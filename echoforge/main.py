"""EchoForge's local API and web app. Bound to 127.0.0.1 by the documented startup command."""
from __future__ import annotations
from pathlib import Path
import importlib.util
from typing import Literal
import logging
import time
import json
from uuid import uuid4

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from .config import settings
from . import storage
from .brain import answer, stream_answer
from .languages import SUPPORTED_LANGUAGES, capability_summary, language_catalog, speech_capabilities, tts_engine_for
from .audio import to_wav, MAX_AUDIO_BYTES, transcribe, synthesize, forget_voice_prompt, fast_audio_events, qwen_runtime

# Inherit Uvicorn's configured level/handler; the root logger defaults to WARNING.
logger = logging.getLogger('uvicorn.error.echoforge')
BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title='EchoForge AI', version='0.8.3', docs_url='/api/docs', redoc_url=None)
app.mount('/assets', StaticFiles(directory=str(BASE_DIR / 'web')), name='assets')

class HistoryItem(BaseModel):
    role: Literal['user', 'assistant']
    content: str = Field(min_length=1, max_length=3000)

class LanguageRequest(BaseModel):
    @field_validator('language', check_fields=False)
    @classmethod
    def valid_language(cls, value: str) -> str:
        if value not in SUPPORTED_LANGUAGES:
            raise ValueError('Choose a language from the EchoForge language catalog')
        return value

class ChatRequest(LanguageRequest):
    mode: Literal['personal', 'accessible', 'business'] = 'personal'
    language: str = 'en'
    message: str = Field(min_length=1, max_length=3000)
    history: list[HistoryItem] = Field(default_factory=list, max_length=20)
    knowledge: str = Field(default='', max_length=4000)
    realtime: bool = False  # Brevity for voice turns, never for typed conversations.

class SpeakRequest(LanguageRequest):
    text: str = Field(min_length=1, max_length=500)
    voice_id: str = Field(min_length=3, max_length=70)
    language: str = 'en'

class SimulatedCallRequest(LanguageRequest):
    language: str = 'en'
    customer_message: str = Field(min_length=1, max_length=1500)
    knowledge: str = Field(default='', max_length=4000)
    recipient_opted_in: bool = False

@app.get('/', include_in_schema=False)
async def index():
    return FileResponse(BASE_DIR / 'web' / 'index.html')

@app.get('/api/health')
async def health():
    c = settings()
    return {'status': 'ok', 'version': '0.8.3', 'diagnostic_revision': '0.8.3a', 'llm_backend': c.llm_backend,
            'tts_backend': c.tts_backend, 'stt_installed': importlib.util.find_spec('faster_whisper') is not None,
            'languages': SUPPORTED_LANGUAGES, 'stt_backend': c.stt_backend,
            'stt_device': c.stt_device, 'stt_model': c.stt_model, 'telephony': 'simulation_only',
            'network': 'local_only_by_default',
            'qwen_runtime': qwen_runtime(),
            'fast_tts_installed': importlib.util.find_spec('faster_qwen3_tts') is not None,
            'external_fast_tts': qwen_runtime() == 'external'}

@app.get('/api/capabilities')
async def capabilities():
    c = settings()
    return {'languages': SUPPORTED_LANGUAGES,
            'language_catalog': language_catalog(),
            'speech_by_language': speech_capabilities(c.tts_backend),
            'capabilities': capability_summary(c.tts_backend, c.stt_backend),
            'indian_language_support': 'preview; requires actual on-device benchmarks',
            'worldwide_support': 'text selection only; 10 Qwen + 25 Volt spoken-language targets are documented, not quality-tested',
            'status': 'configuration_only; model load is not verified'}

@app.post('/api/chat')
async def chat(body: ChatRequest):
    try:
        reply, is_demo = await answer(body.mode, body.language, body.message,
                                      [h.model_dump() for h in body.history], body.knowledge)
        return {'reply': reply, 'is_demo': is_demo, 'language': body.language, 'mode': body.mode}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc

@app.post('/api/chat/stream')
async def chat_stream(body: ChatRequest):
    """Local Ollama output as JSON Lines; tokens reach the UI as they arrive.

    Uses the same validation and conversation prompts as /api/chat.
    GPU-heavy voice synthesis is deliberately not started in this endpoint.
    """
    async def generate():
        try:
            async for event, payload in stream_answer(
                body.mode, body.language, body.message,
                [h.model_dump() for h in body.history], body.knowledge, realtime=body.realtime
            ):
                yield json.dumps({'event': event, **payload}, ensure_ascii=False) + '\n'
        except Exception:
            logger.exception('Streaming chat failed')
            yield json.dumps({'event': 'error',
                              'message': 'Local language model failed. Check EchoForge server logs.'}) + '\n'
    return StreamingResponse(generate(), media_type='application/x-ndjson',
                             headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})

@app.get('/api/voices')
async def voices():
    return {'voices': storage.list_voices()}

@app.post('/api/voices')
async def enroll_voice(name: str = Form(..., min_length=1, max_length=70),
                       reference_text: str = Form(..., min_length=4, max_length=1000),
                       consent: bool = Form(False),
                       audio: UploadFile = File(...)):
    if not consent:
        raise HTTPException(403, 'Explicit speaker permission must be attested')
    if (audio.content_type or '').split(';')[0] not in ('audio/wav', 'audio/x-wav', 'audio/wave',
                                  'audio/webm', 'audio/mp4', 'audio/x-m4a', 'audio/ogg',
                                  'video/webm', 'application/octet-stream'):
        raise HTTPException(415, 'Unsupported recording type')
    raw = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(raw) > MAX_AUDIO_BYTES:
        raise HTTPException(413, 'Audio must be below 12 MB')
    ext = Path(audio.filename or '').suffix.lower()
    if ext not in ('.webm', '.wav', '.ogg', '.m4a', '.mp4', '.oga'):
        ext = '.webm' if 'webm' in (audio.content_type or '') else '.wav'
    try:
        wav, duration = to_wav(raw, ext)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if duration < 8 or duration > 90:
        raise HTTPException(422, 'Provide between 8 and 90 seconds of clean speech')
    voice_id = storage.add_voice(name.strip(), reference_text.strip(), wav)
    return {'id': voice_id, 'name': name.strip(), 'duration_seconds': round(duration, 1),
            'note': 'Reference saved locally; no voice model is trained during enrollment.'}

@app.delete('/api/voices/{voice_id}')
async def delete_voice(voice_id: str):
    if not storage.delete_voice(voice_id):
        raise HTTPException(404, 'Voice not found')
    forget_voice_prompt(voice_id)
    return {'deleted': True}

@app.post('/api/transcribe')
async def transcribe_upload(audio: UploadFile = File(...),
                            language: str = Form('auto')):
    if language not in SUPPORTED_LANGUAGES and language != 'auto':
        raise HTTPException(422, 'Unsupported transcription language')
    raw = await audio.read(MAX_AUDIO_BYTES + 1)
    if not raw or len(raw) > MAX_AUDIO_BYTES:
        raise HTTPException(413, 'Provide a recording below 12 MB')
    ext = Path(audio.filename or 'audio.webm').suffix.lower()
    if ext not in ('.wav', '.webm', '.ogg', '.m4a', '.mp4'):
        raise HTTPException(415, 'Unsupported audio extension')
    try:
        started = time.perf_counter()
        result = await transcribe(raw, ext, language)
        result.setdefault('transcription_seconds', round(time.perf_counter()-started, 3))
        return result
    except ImportError as exc:
        raise HTTPException(503, 'Install requirements-speech.txt to use local transcription') from exc
    except Exception as exc:
        logger.exception('Transcription failed')
        raise HTTPException(503, 'Transcription unavailable. Verify faster-whisper and CUDA/CPU setup.') from exc

@app.post('/api/speak')
async def speak(body: SpeakRequest):
    # Reject text-only languages before loading models or looking up a voice.
    try:
        tts_engine_for(body.language, settings().tts_backend)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if storage.get_voice(body.voice_id) is None:
        raise HTTPException(404, 'Voice profile not found')
    started = time.perf_counter()
    try:
        wav = await synthesize(body.text, body.voice_id, body.language)
    except (ImportError, ModuleNotFoundError) as exc:
        raise HTTPException(503, 'Install the optional TTS model dependencies first') from exc
    except Exception as exc:
        logger.exception('Voice synthesis failed')
        raise HTTPException(503, f'Voice synthesis unavailable: {type(exc).__name__}. See server logs.') from exc
    seconds = time.perf_counter() - started
    logger.info('Speech request completed in %.2fs', seconds)
    return Response(wav, media_type='audio/wav',
                    headers={'Cache-Control': 'no-store',
                             'X-Echo-TTS-Seconds': f'{seconds:.3f}'})

@app.post('/api/speak/stream')
async def speak_stream(body: SpeakRequest):
    """Streaming PCM16 over JSON Lines; used only with the opt-in fast backend.

    This response sends waveform chunks as inference produces them. It does
    not pretend that a completed WAV split after synthesis is streaming.
    """
    try:
        if qwen_runtime() not in ('faster','external'):
            raise ValueError('Accelerated Qwen runtime is not enabled')
        if tts_engine_for(body.language, settings().tts_backend) != 'qwen':
            raise ValueError('This language has no accelerated Qwen speech route')
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if qwen_runtime() == 'faster' and not importlib.util.find_spec('faster_qwen3_tts'):
        raise HTTPException(503, 'Native faster-qwen3-tts unavailable. Select external or standard runtime.')
    if storage.get_voice(body.voice_id) is None:
        raise HTTPException(404, 'Voice profile not found')

    request_id = uuid4().hex
    logger.info('tts request=%s accepted chars=%d language=%s', request_id, len(body.text), body.language)

    def messages():
        started = time.perf_counter()
        count = 0
        terminal = 'cancelled_or_disconnected'
        iterator = fast_audio_events(body.text, body.voice_id, body.language, request_id=request_id)
        try:
            for item in iterator:
                item = dict(item, request_id=request_id)
                if item.get('event') == 'audio':
                    count += 1
                    if count == 1:
                        logger.info('tts request=%s first_audio elapsed_ms=%d', request_id, (time.perf_counter()-started)*1000)
                if item.get('event') in ('done', 'error'):
                    terminal = item.get('code', item['event'])
                yield json.dumps(item) + '\n'
        except Exception as exc:
            terminal = 'proxy_failed'
            logger.warning('tts request=%s failure_type=%s', request_id, type(exc).__name__)
            yield json.dumps({'event':'error', 'code':terminal, 'request_id':request_id,
                              'message':'Speech proxy failed; see the matching request ID in local logs.'}) + '\n'
        finally:
            close = getattr(iterator, 'close', None)
            if close: close()
            logger.info('tts request=%s terminal=%s chunks=%d elapsed_ms=%d',
                        request_id, terminal, count, (time.perf_counter()-started)*1000)

    return StreamingResponse(messages(), media_type='application/x-ndjson',
                             headers={'Cache-Control':'no-store', 'X-Accel-Buffering':'no',
                                      'X-Echo-Request-ID':request_id})

@app.post('/api/business/simulate')
async def simulate_call(body: SimulatedCallRequest):
    if not body.recipient_opted_in:
        raise HTTPException(403, 'Customer consent must be confirmed for call simulation')
    try:
        reply, is_demo = await answer('business', body.language, body.customer_message,
                                      [], body.knowledge)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {'simulation': True, 'outbound_call_placed': False,
            'caller_disclosure': 'This is an AI assistant, not a human employee.',
            'reply': reply, 'is_demo': is_demo,
            'note': 'No phone number was dialed. Telephony requires a separate provider, legal review and opt-in.'}

# Optional HQ studio; inference remains in the isolated v0.8 worker.
from .quality_api import router as quality_router, StudioGuard
app.include_router(quality_router)
app.add_middleware(StudioGuard)
