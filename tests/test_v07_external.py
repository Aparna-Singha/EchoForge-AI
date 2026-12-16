"""Offline mocked contract tests for the isolated Qwen service and main app."""
import base64
import json
from pathlib import Path
import numpy as np
from fastapi.testclient import TestClient
from echoforge import audio,main
from echoforge import fast_tts_server as external


def test_external_runtime_and_api(monkeypatch,tmp_path):
    monkeypatch.setenv('ECHO_QWEN_RUNTIME','external')
    monkeypatch.setenv('ECHO_TTS_BACKEND','auto')
    monkeypatch.setattr(main.storage,'get_voice',lambda _: {'id':'v123'})
    monkeypatch.setattr(audio,'voice_path',lambda _: (tmp_path/'profile.wav','A sample in my voice.'))
    class FakeReply:
        def raise_for_status(self): pass
        def iter_lines(self):
            yield json.dumps({'event':'audio','sample_rate':24000,'pcm16':'AAABAA==','chunk':1})
            yield json.dumps({'event':'done','chunks':1})
    class Stream:
        def __enter__(self): return FakeReply()
        def __exit__(self,*args): return False
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def stream(self,method,url,json=None):
            assert url=='http://127.0.0.1:8765/speak/stream'
            assert json['ref_text']=='A sample in my voice.'
            assert json['language']=='English'
            return Stream()
    import httpx
    monkeypatch.setattr(httpx,'Client',Client)
    with TestClient(main.app) as client:
        r=client.post('/api/speak/stream',json={'text':'Hi','voice_id':'v123','language':'en'})
        assert r.status_code==200,r.text
        assert [json.loads(x)['event'] for x in r.text.splitlines()]==['audio','done']


def test_isolated_audio_quality_settings_and_output(monkeypatch,tmp_path):
    voice_dir=tmp_path/'voices';voice_dir.mkdir()
    wav=voice_dir/'ref.wav';wav.write_bytes(b'0'*6000)
    monkeypatch.setattr(external,'_ALLOWED',voice_dir)
    class Model:
        def generate_voice_clone_streaming(self,**kwargs):
            assert kwargs['non_streaming_mode'] is True
            assert kwargs['max_new_tokens']==180
            assert kwargs['temperature']==0.7
            assert kwargs['repetition_penalty']==1.12
            assert kwargs['chunk_size']==6
            yield np.array([.2,-.3],dtype=np.float32),24000,{}
    monkeypatch.setattr(external,'_get_model',lambda:Model())
    with TestClient(external.app) as client:
        r=client.post('/speak/stream',json={
            'text':'Hello there','language':'English','ref_audio':str(wav),
            'ref_text':'My sample spoken words.'})
        assert r.status_code==200,r.text
        events=[json.loads(x) for x in r.text.splitlines()]
        assert [e['event'] for e in events]==['audio','done']
        a=np.frombuffer(base64.b64decode(events[0]['pcm16']),dtype='<i2')
        assert len(a)==2 and a[0]>0 and a[1]<0


def test_isolated_rejects_unenrolled_wav(monkeypatch,tmp_path):
    voice_dir=tmp_path/'voices';voice_dir.mkdir()
    other=tmp_path/'outside.wav';other.write_bytes(b'0'*6000)
    monkeypatch.setattr(external,'_ALLOWED',voice_dir)
    with TestClient(external.app) as client:
        r=client.post('/speak/stream',json={'text':'Hello there',
          'language':'English','ref_audio':str(other),'ref_text':'My sample.'})
        assert r.status_code==422


def test_remote_token_limit():
    assert external.MAX_NEW_TOKENS==180
    assert external.MAX_TEXT==120
