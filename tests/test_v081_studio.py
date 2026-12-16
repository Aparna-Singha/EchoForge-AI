import json
from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from echoforge import main, quality_api as q

@pytest.fixture
def client(monkeypatch,tmp_path):
    q.jobs.clear();q.active=None
    monkeypatch.setenv('ECHO_DATA_DIR',str(tmp_path))
    monkeypatch.setattr(q.hq,'verify',lambda _:None)
    monkeypatch.setattr(q.hq,'require_idle',lambda **kw:None)
    monkeypatch.setattr(q.audio,'_MODELS',{})
    ref=tmp_path/'ref.wav';ref.write_bytes(b'original')
    monkeypatch.setattr(q.storage,'get_voice',lambda id: {'id':id} if id=='voice1' else None)
    monkeypatch.setattr(q.storage,'voice_path',lambda _: (ref,' Exact transcript\n'))
    with TestClient(main.app) as c:yield c
    q.active=None

@pytest.mark.parametrize('body,code', [({'voice_id':'absent','text':'Hi'},404),({'voice_id':'voice1','text':' '},422),({'voice_id':'voice1','text':'Hi','language':'hi'},422),({'voice_id':'voice1','text':'Hi','ref_audio':'C:/secret'},422)])
def test_validation(client,body,code):assert client.post('/api/hq/jobs',json=body).status_code==code

def test_job_and_download(client,monkeypatch):
    captured=[]
    def run(id,folder,lock):
        captured.append(json.loads((folder/'request.json').read_text()))
        (folder/'speech.wav').write_bytes(b'RIFF-test')
        q.jobs[id].update(status='complete',metrics={});lock.close();q.active=None
    monkeypatch.setattr(q,'execute',run)
    r=client.post('/api/hq/jobs',json={'voice_id':'voice1','text':'  Hello!  ','language':'en'})
    assert r.status_code==202
    import time
    for _ in range(100):
        status=client.get('/api/hq/jobs/'+r.json()['id']).json()
        if status['status']=='complete':break
        time.sleep(.01)
    assert captured[0]['text']=='  Hello!  ' and captured[0]['ref_text']==' Exact transcript\n'
    assert client.get(status['download_url']).content==b'RIFF-test'
    assert 'run' not in status
    assert client.get(status['download_url'],headers={'Origin':'https://evil.test'}).status_code==403

def test_concurrent_and_guard(client):
    q.active='busy'
    assert client.post('/api/hq/jobs',json={'voice_id':'voice1','text':'Hi'}).status_code==409
    assert client.post('/api/chat',json={}).status_code==409
    assert client.get('/api/health').status_code==200
    q.active=None
    assert client.post('/api/chat',json={}).status_code==422

@pytest.mark.parametrize('suffix',['../request.json','0'*32+'/audio','invalid/audio'])
def test_download_paths(client,suffix):assert client.get('/api/hq/jobs/'+suffix).status_code==404

def test_cross_origin(client):
    assert client.post('/api/hq/jobs',json={'voice_id':'voice1','text':'Hi'},headers={'Origin':'https://evil.test'}).status_code==403

def test_worker_failure_releases_lock(client,tmp_path,monkeypatch):
    class Lock:
        closed=False
        def close(self):self.closed=True
    lock=Lock();q.active='job';q.jobs['job']={'status':'running'}
    monkeypatch.setattr(q.subprocess,'run',lambda *a,**k: (_ for _ in ()).throw(RuntimeError('CUDA OOM private transcript')))
    q.execute('job',tmp_path,lock)
    assert lock.closed and q.active is None and q.jobs['job']['status']=='failed'
    assert 'private transcript' not in q.jobs['job']['error']

def test_full_approved_sentence_limit():
    data=json.loads(q.BASELINE.read_text(encoding='utf-8'))
    assert len(data['test_sentence'])==q.MAX_TEXT
    assert q.Generate(voice_id='voice1',text=data['test_sentence']).text==data['test_sentence']

def test_unfinished_export_not_downloadable(client,tmp_path):
    id='a'*32;q.jobs[id]={'id':id,'status':'failed','run':tmp_path}
    (tmp_path/'speech.wav').write_bytes(b'partial')
    assert client.get('/api/hq/jobs/'+id+'/audio').status_code==409

def test_host_rebinding(client):
    assert client.post('/api/hq/jobs',json={'voice_id':'voice1','text':'Hi'},headers={'Host':'evil.test:8000'}).status_code==403
