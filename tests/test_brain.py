import pytest
import httpx
from echoforge.brain import answer
from echoforge.config import settings

@pytest.mark.asyncio
async def test_local_ollama_backend_can_be_mocked(monkeypatch):
    monkeypatch.setenv('ECHO_LLM_BACKEND','ollama')
    monkeypatch.setenv('OLLAMA_MODEL','test-model')
    class FakeClient:
        def __init__(self,*args,**kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): return False
        async def post(self,url,json):
            assert url.endswith('/api/chat')
            assert json['messages'][0]['role']=='system'
            assert json['messages'][-1]['content']=='test'
            return httpx.Response(200,json={'message':{'content':'I am EchoForge.'}},request=httpx.Request('POST',url))
    monkeypatch.setattr(httpx,'AsyncClient',FakeClient)
    text,is_demo=await answer('personal','en','test',[])
    assert text=='I am EchoForge.'
    assert not is_demo
