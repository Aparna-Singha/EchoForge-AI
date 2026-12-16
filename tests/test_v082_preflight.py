import subprocess
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from echoforge import gpu_preflight as g, quality_api as q, main

@pytest.fixture
def idle(monkeypatch):
    monkeypatch.setattr(g,'port_state',lambda _: 'stopped')
    monkeypatch.setattr(g,'ollama_state',lambda: {'state':'running','models':[]})
    monkeypatch.setattr(g,'gpu_memory',lambda: {'state':'measured','free_mib':7910,'total_mib':8151})
    monkeypatch.setattr(q,'active',None);monkeypatch.setattr(q,'requests_running',0)
    monkeypatch.setattr(q.audio,'_MODELS',{})

def test_ready(idle):
    with TestClient(main.app) as c:
        r=c.get('/api/hq/preflight');assert r.status_code==200 and r.json()['can_begin']

@pytest.mark.parametrize('state',['running','unknown'])
def test_fast_blocks(idle,monkeypatch,state):
    monkeypatch.setattr(g,'port_state',lambda _:state)
    assert g.snapshot()['reasons']

def test_unrelated_models_not_stopped(idle,monkeypatch):
    monkeypatch.setattr(g,'ollama_state',lambda:{'state':'running','models':['unrelated:latest']})
    p=g.snapshot();assert p['ollama']['models']==['unrelated:latest'] and p['reasons']

@pytest.mark.parametrize('memory',[{'state':'unknown','free_mib':None},{'state':'measured','free_mib':1024}])
def test_memory_blocks(idle,monkeypatch,memory):
    monkeypatch.setattr(g,'gpu_memory',lambda:memory)
    assert g.snapshot()['reasons']

@pytest.mark.parametrize('output',['0, RTX, 7910, 8151','0, RTX, N/A, 8151','0, RTX, 9000, 8151','0, RTX, 7910, 8151\n1, RTX, 7910, 8151'])
def test_memory_parser(monkeypatch,output):
    monkeypatch.delenv('CUDA_VISIBLE_DEVICES',raising=False)
    monkeypatch.setattr(g.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout=output))
    assert (g.gpu_memory()['state']=='measured') == (output=='0, RTX, 7910, 8151')

def test_query_timeout_unknown(monkeypatch):
    def fail(*a,**k):raise subprocess.TimeoutExpired('nvidia-smi',3)
    monkeypatch.setattr(g.subprocess,'run',fail)
    assert g.gpu_memory()['free_mib'] is None

def test_busy_state(idle,monkeypatch):
    monkeypatch.setattr(q,'active','busy')
    with TestClient(main.app) as c:
        assert not c.get('/api/hq/preflight').json()['can_begin']
        assert c.get('/api/health').status_code==200

def test_frozen_files():
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    for name in ['echoforge/quality_tts.py','web/voice-session.js','.env']:
        assert (root/name).read_bytes()==(root/'local_data/checkpoints/v082-before'/name).read_bytes()

def test_fast_service_inference_preserved_with_additive_diagnostics():
    """Compare executable inference/audio AST with the approved service snapshot."""
    import ast
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    current=ast.parse((root/'echoforge/fast_tts_server.py').read_text(encoding='utf-8'))
    approved=ast.parse((root/'local_data/checkpoints/v082-before/echoforge/fast_tts_server.py').read_text(encoding='utf-8'))
    def function(tree,name):
        return next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name)
    for name in ['_get_model','_reference_path']:
        assert ast.dump(function(current,name))==ast.dump(function(approved,name))
    def constants(tree):
        names={'MODEL_ID','MAX_NEW_TOKENS','MAX_TEXT','MAX_AUDIO_SECONDS'}
        return [ast.dump(node) for node in tree.body if isinstance(node,ast.Assign)
                and any(isinstance(target,ast.Name) and target.id in names for target in node.targets)]
    assert constants(current)==constants(approved)
    def inference_block(tree):
        block=next(node for node in function(tree,'pcm_events').body if isinstance(node,ast.With))
        # Diagnostics precede this block; every generation argument, PCM operation,
        # yield, cap, branch and generator-close statement must remain identical.
        start=next(i for i,node in enumerate(block.body) if isinstance(node,ast.Assign)
                   and any(isinstance(target,ast.Name) and target.id=='total_samples' for target in node.targets))
        return [ast.dump(item) for item in block.items], [ast.dump(node) for node in block.body[start:]]
    assert inference_block(current)==inference_block(approved)

@pytest.mark.parametrize('count,expected',[('0','stopped'),('1','running'),('not-a-count','unknown')])
def test_windows_listener_inventory(monkeypatch,count,expected):
    if g.os.name!='nt':pytest.skip('Windows listener inventory')
    monkeypatch.setattr(g.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout=count))
    assert g.port_state(8765)==expected

def test_windows_inventory_failure_unknown(monkeypatch):
    if g.os.name!='nt':pytest.skip('Windows listener inventory')
    def fail(*a,**k):raise subprocess.TimeoutExpired('powershell',5)
    monkeypatch.setattr(g.subprocess,'run',fail)
    assert g.port_state(8765)=='unknown'
