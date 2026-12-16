"""Local, explicit HQ jobs. No inference implementation lives here."""
import json
import os
import re
import socket
import subprocess
import threading
from uuid import uuid4
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ConfigDict
from . import quality_tts as hq, storage, audio
from .config import settings

router = APIRouter(prefix='/api/hq')
BASELINE = hq.PROJECT / 'local_data/quality-baselines/approved-1.7B-20261125-221331/manifest.json'
MAX_TEXT = 152
mutex = threading.RLock()
jobs = {}
active = None
requests_running = 0

class StudioGuard:
    def __init__(self, app): self.app = app
    async def __call__(self, scope, receive, send):
        global requests_running
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        path = scope['path']
        guarded = path.startswith('/api/') and not (path.startswith('/api/hq/') or path in ['/api/hq','/api/health','/api/capabilities'] or (path == '/api/voices' and scope['method']=='GET'))
        with mutex:
            busy = guarded and active is not None
            if guarded and not busy: requests_running += 1
        if busy:
            return await JSONResponse({'detail':'HQ export is running. Conversation and profile changes are temporarily unavailable.'},409)(scope,receive,send)
        try: await self.app(scope,receive,send)
        finally:
            if guarded:
                with mutex: requests_running -= 1

class Generate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    voice_id: str = Field(min_length=3,max_length=70)
    language: Literal['en'] = 'en'
    text: str = Field(min_length=1,max_length=MAX_TEXT)

def local_request(request):
    if request.client.host not in ('127.0.0.1','::1','testclient'):
        raise HTTPException(403,'Local access only')
    if request.headers.get('host') not in ('127.0.0.1:8000','localhost:8000','testserver'):
        raise HTTPException(403,'Invalid local host')
    origin=request.headers.get('origin')
    if origin and origin not in ('http://127.0.0.1:8000','http://localhost:8000','http://testserver'):
        raise HTTPException(403,'Cross-origin HQ access denied')

def execute(job_id, run, lock):
    global active
    try:
        env=os.environ.copy();env['ECHO_HQ_STUDIO_WORKER']='1'
        with (run/'private-worker.log').open('x',encoding='utf-8') as log:
            result=subprocess.run([str(hq.PROJECT.parent/'fast-tts-env/Scripts/python.exe'),'-m','echoforge.quality_tts','--worker',str(run/'request.json')],cwd=hq.PROJECT,env=env,stdout=log,stderr=subprocess.STDOUT)
        hq.verify(BASELINE)
        if result.returncode or not (run/'speech.wav').is_file():
            raise RuntimeError('HQ generation failed. Check local private-worker.log; free GPU memory and retry. No alternate voice or model was used.')
        metrics=json.loads((run/'metrics.json').read_text())
        with mutex: jobs[job_id].update(status='complete',metrics=metrics)
    except Exception:
        with mutex: jobs[job_id].update(status='failed',error='HQ generation failed. Check the local export log, free GPU memory and retry. No fallback was used.')
    finally:
        lock.close()
        with mutex: active=None

@router.post('/jobs',status_code=202)
def generate(body: Generate, request: Request):
    global active
    local_request(request)
    if not body.text.strip(): raise HTTPException(422,'Enter text to speak')
    # Slow read-only checks must not hold the ASGI request-state mutex.
    try:
        hq.verify(BASELINE)
        hq.require_idle(studio=True)
    except Exception as exc: raise HTTPException(409,str(exc)) from exc
    with mutex:
        if active or requests_running: raise HTTPException(409,'Finish current work before starting HQ')
        if audio._MODELS: raise HTTPException(409,'Restart the main server to release previously loaded models before HQ')
        voice=storage.get_voice(body.voice_id)
        if not voice: raise HTTPException(404,'Saved voice not found')
        ref,transcript=storage.voice_path(body.voice_id)
        if not ref.is_file() or not transcript: raise HTTPException(422,'Voice needs its original recording and exact transcript')
        lock=socket.socket()
        try:
            if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):lock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            lock.bind(('127.0.0.1',8766))
        except OSError:
            lock.close();raise HTTPException(409,'Another HQ job is running')
        try:
            job_id=uuid4().hex
            run=settings().data_dir/'quality-exports'/job_id
            run.mkdir(parents=True,exist_ok=False)
            (run/'request.json').write_text(json.dumps(dict(text=body.text,ref_audio=str(ref),ref_text=transcript,voice_id=body.voice_id)),encoding='utf-8')
            jobs[job_id]=dict(id=job_id,status='running',run=run)
            active=job_id
            threading.Thread(target=execute,args=(job_id,run,lock),daemon=False).start()
        except Exception:
            active=None;lock.close();raise
        return public(jobs[job_id])

def public(job):
    result={k:v for k,v in job.items() if k!='run'}
    if job['status']=='complete': result['download_url']=f"/api/hq/jobs/{job['id']}/audio"
    return result

def find(job_id):
    if not re.fullmatch('[0-9a-f]{32}',job_id) or job_id not in jobs: raise HTTPException(404,'Export not found in this server session')
    return jobs[job_id]

@router.get('/jobs/{job_id}')
def status(job_id: str, request: Request):
    local_request(request)
    with mutex:return public(find(job_id))

@router.get('/jobs/{job_id}/audio')
def download(job_id: str, request: Request):
    local_request(request)
    with mutex:
        job=find(job_id)
        if job['status']!='complete': raise HTTPException(409,'Audio is not ready')
        run=job['run'];path=run/'speech.wav'
        if path.is_symlink() or run.is_symlink() or path.resolve().parent != run.resolve() or not path.is_file(): raise HTTPException(404,'Export unavailable')
        return FileResponse(path,media_type='audio/wav',filename=f'echoforge-hq-{job_id}.wav',headers={'Cache-Control':'no-store'})


@router.get('/preflight')
def preflight(request: Request):
    local_request(request)
    from .gpu_preflight import snapshot
    result=snapshot()
    with mutex:
        if active: result['reasons'].append('An HQ job is already running.')
        if requests_running: result['reasons'].append('Wait for current API work to finish.')
        if audio._MODELS: result['reasons'].append('The main server retains speech models. When idle, restart only the main server before HQ.')
    # Probe the same exclusion socket as CLI/UI jobs, without claiming ownership.
    probe=socket.socket()
    try:
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'): probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        probe.bind(('127.0.0.1',8766))
    except OSError: result['reasons'].append('Another HQ process holds the generation lock.')
    finally: probe.close()
    result['can_begin']=not result['reasons']
    return result
