"""The new paths are tested with fake models; no GPU or remote downloads."""
import base64
import json
from types import SimpleNamespace
import numpy as np
import pytest
from fastapi.testclient import TestClient

from echoforge import audio, main, brain


def test_separate_recognition_and_synthesis_locks():
    assert audio.STT_LOCK is not audio.TTS_LOCK


def test_whisper_cpu_fallback_on_cuda_error(monkeypatch):
    class BadGPU:
        def transcribe(self, *args, **kwargs):
            raise RuntimeError('CUDA runtime failed')
    class GoodCPU:
        def transcribe(self, *args, **kwargs):
            return iter([SimpleNamespace(text='I can hear you clearly.')]), SimpleNamespace(language='en')
    calls=[]
    def fake_whisper(force_cpu=False):
        calls.append(force_cpu)
        return GoodCPU() if force_cpu else BadGPU()
    monkeypatch.setattr(audio, '_whisper', fake_whisper)
    monkeypatch.setattr(audio, 'settings', lambda: SimpleNamespace(stt_backend='whisper', stt_device='cuda'))
    result = audio.transcribe_sync(b'not-a-real-wav; fake models do not read it', '.wav', 'auto')
    assert result['backend'] == 'whisper-cpu-fallback'
    assert result['text'] == 'I can hear you clearly.'
    assert result['transcription_seconds'] >= 0
    assert calls == [False, True]


def test_accelerated_stream_requires_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv('ECHO_DATA_DIR',str(tmp_path))
    monkeypatch.setenv('ECHO_QWEN_RUNTIME', 'standard')
    with TestClient(main.app) as client:
        r=client.post('/api/speak/stream',json={'text':'Hi','voice_id':'voice-id','language':'en'})
        assert r.status_code == 422


def test_accelerated_stream_pcm16_and_done(monkeypatch, tmp_path):
    monkeypatch.setenv('ECHO_DATA_DIR',str(tmp_path))
    monkeypatch.setenv('ECHO_TTS_BACKEND','auto')
    monkeypatch.setenv('ECHO_QWEN_RUNTIME','faster')
    monkeypatch.setenv('ECHO_FAST_CHUNK_SIZE','4')
    monkeypatch.setattr(main.storage, 'get_voice', lambda voice_id: {'id':voice_id})
    monkeypatch.setattr(main.importlib.util, 'find_spec', lambda module: object())
    monkeypatch.setattr(audio,'voice_path',lambda voice_id: (tmp_path/'sample.wav','Exact words.'))
    class FakeFast:
        def generate_voice_clone_streaming(self,**kwargs):
            assert kwargs['chunk_size']==4
            assert kwargs['ref_text']=='Exact words.'
            yield np.array([0.1,-0.1,0.0],dtype=np.float32),24000,{'ms':0}
            yield np.array([0.4],dtype=np.float32),24000,{'ms':1}
    monkeypatch.setattr(audio,'_fast_qwen',lambda:FakeFast())
    with TestClient(main.app) as client:
        resp=client.post('/api/speak/stream',json={'text':'Hi','voice_id':'voice-id','language':'en'})
        assert resp.status_code==200,resp.text
        lines=[json.loads(v) for v in resp.text.splitlines()]
        assert [x['event'] for x in lines]==['audio','audio','done']
        assert lines[0]['sample_rate']==24000
        values=np.frombuffer(base64.b64decode(lines[0]['pcm16']), dtype='<i2')
        assert values.size==3
        assert values[0]>0 and values[1]<0
        assert lines[-1]['chunks']==2


def test_realtime_requests_get_shorter_token_budget(monkeypatch):
    monkeypatch.setenv('ECHO_LLM_BACKEND','ollama')
    seen={}
    class Response:
        def raise_for_status(self): pass
        async def aiter_lines(self):
            yield json.dumps({'message':{'content':'Hello.'},'done':True})
    class Stream:
        async def __aenter__(self): return Response()
        async def __aexit__(self,*args): return False
    class Client:
        def __init__(self,*args,**kwargs): pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return False
        def stream(self,method,url,json=None):
            seen['payload']=json
            return Stream()
    monkeypatch.setattr(brain.httpx,'AsyncClient',Client)
    import asyncio
    result=asyncio.run(_collect(brain.stream_answer('personal','en','hello',[],'',realtime=True)))
    assert result[-1][0]=='done'
    assert seen['payload']['options']['num_predict']>=192
    assert '1-2 short sentences' in seen['payload']['messages'][0]['content']


async def _collect(iterator):
    return [event async for event in iterator]
