"""Regression tests for v0.5 NDJSON streaming without loading AI models."""
import asyncio
import json
import pytest
from fastapi.testclient import TestClient
from echoforge.main import app
from echoforge import brain

@pytest.fixture(autouse=True)
def demo(monkeypatch, tmp_path):
    monkeypatch.setenv('ECHO_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('ECHO_LLM_BACKEND', 'demo')
    monkeypatch.setenv('ECHO_TTS_BACKEND', 'none')

def test_stream_demo_increments_version():
    with TestClient(app) as client:
        resp=client.post('/api/chat/stream', json={'mode':'personal','language':'en','message':'hello'})
        assert resp.status_code == 200
        lines=[json.loads(line) for line in resp.text.splitlines()]
        assert lines[0]['event']=='delta'
        assert lines[1]['event']=='done'
        assert lines[1]['is_demo'] is True
        assert lines[1]['reply']==lines[0]['text']
        assert resp.headers['cache-control']=='no-store'
        assert client.get('/api/health').json()['version']=='0.8.3'

def test_stream_invalid_language_rejected():
    with TestClient(app) as client:
        assert client.post('/api/chat/stream',json={'language':'xx-no','message':'hello'}).status_code==422

def test_stream_error_is_sanitized(monkeypatch):
    async def bad_stream(*a, **kw):
        raise RuntimeError('secret internal detail')
        yield 'delta', {'text':'never'}
    monkeypatch.setattr('echoforge.main.stream_answer', bad_stream)
    with TestClient(app) as client:
        resp=client.post('/api/chat/stream',json={'language':'en','message':'hello'})
        out=[json.loads(s) for s in resp.text.splitlines()]
        assert out[-1]['event']=='error'
        assert 'secret internal detail' not in resp.text

def test_ollama_ndjson_tokens_and_durations(monkeypatch):
    monkeypatch.setenv('ECHO_LLM_BACKEND','ollama')
    monkeypatch.setenv('ECHO_OLLAMA_KEEP_ALIVE','0')
    seen={}
    class FakeResponse:
        status_code=200
        def raise_for_status(self): pass
        async def aiter_lines(self):
            for message in [
                {'message': {'content':'Hello'}, 'done':False},
                {'message': {'content':' world'}, 'done':False},
                {'message': {'content':''}, 'done':True},
            ]:
                yield json.dumps(message)
    class FakeStream:
        async def __aenter__(self):return FakeResponse()
        async def __aexit__(self,*args):pass
    class FakeClient:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def stream(self,method,url,json=None):
            seen['method']=method;seen['payload']=json
            return FakeStream()
    monkeypatch.setattr(brain.httpx,'AsyncClient',FakeClient)
    async def read():
        return [e async for e in brain.stream_answer('personal','en','hello',[], '')]
    events=asyncio.run(read())
    assert [x[0] for x in events]==['delta','delta','done']
    assert events[-1][1]['reply']=='Hello world'
    assert events[-1][1]['first_token_ms'] is not None
    assert seen['payload']['stream'] is True
    assert seen['payload']['keep_alive']==0

def test_business_mode_disclosure_in_stream(monkeypatch):
    monkeypatch.setenv('ECHO_LLM_BACKEND','ollama')
    class FakeResponse:
        def raise_for_status(self):pass
        async def aiter_lines(self):
            yield json.dumps({'message': {'content':'How may I help?'}, 'done':True})
    class CM:
        async def __aenter__(self):return FakeResponse()
        async def __aexit__(self,*args):pass
    class Client:
        def __init__(self,*args,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def stream(self,*args,**kwargs):return CM()
    monkeypatch.setattr(brain.httpx,'AsyncClient',Client)
    async def read(): return [e async for e in brain.stream_answer('business','en','hi',[], 'Open 9 to 5')]
    events=asyncio.run(read())
    assert 'AI assistant' in events[-1][1]['reply']
    assert 'How may I help?' in events[-1][1]['reply']
