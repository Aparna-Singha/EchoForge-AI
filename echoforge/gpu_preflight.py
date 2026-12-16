"""Read-only resource observations. Never loads CUDA or controls a service."""
import os
import csv
import io
import json
import socket
import subprocess
from datetime import datetime, timezone
import httpx


def port_state(port):
    if os.name == 'nt':
        try:
            # Windows can silently time out a refused loopback connection. Query
            # listener inventory instead; never infer 'stopped' from a timeout.
            result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',
                f"$ErrorActionPreference='Stop'; $items=@(Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq {int(port)}); Write-Output $items.Count"],
                capture_output=True,text=True,timeout=5,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            count=int(result.stdout.strip())
            return 'running' if count else 'stopped'
        except Exception:
            return 'unknown'
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.5):
            return 'running'
    except ConnectionRefusedError:
        return 'stopped'
    except OSError:
        return 'unknown'


def ollama_state():
    # This is the same loopback instance checked by the frozen HQ worker.
    try:
        with httpx.Client(timeout=2, trust_env=False) as client:
            response=client.get('http://127.0.0.1:11434/api/ps')
            response.raise_for_status()
            models=response.json()['models']
            if not isinstance(models,list): raise ValueError()
            names=[m['name'] for m in models]
            if not all(isinstance(n,str) for n in names): raise ValueError()
            return {'state':'running','models':names}
    except Exception:
        state=port_state(11434)
        return {'state':'stopped' if state=='stopped' else 'unknown','models':[]}


def gpu_memory():
    try:
        result=subprocess.run(['nvidia-smi','--query-gpu=index,name,memory.free,memory.total','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3,check=True,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        rows=list(csv.reader(io.StringIO(result.stdout)))
        # Multiple GPUs / CUDA remapping cannot be matched safely by this probe.
        import os
        if len(rows)!=1 or os.environ.get('CUDA_VISIBLE_DEVICES') not in (None,'','0'): raise ValueError()
        index,name,free,total=[s.strip() for s in rows[0]]
        free,total=int(free),int(total)
        if index!='0' or not 0<=free<=total or total<=0: raise ValueError()
        return {'state':'measured','name':name,'free_mib':free,'total_mib':total,'source':'nvidia-smi (device memory; before worker CUDA initialization)'}
    except Exception:
        return {'state':'unknown','free_mib':None,'total_mib':None,'source':'NVIDIA memory measurement unavailable or ambiguous'}


def snapshot():
    fast=port_state(8765);ollama=ollama_state();gpu=gpu_memory()
    reasons=[]
    if fast!='stopped': reasons.append('Stop fast TTS in its own terminal with Ctrl+C after ending voice conversations.' if fast=='running' else 'Cannot determine whether port 8765 is idle.')
    if ollama['state']=='unknown': reasons.append('Cannot verify Ollama state. Check ollama ps before retrying.')
    elif ollama['models']: reasons.append('Ollama models are loaded. Only unload workloads you recognize and know are idle; otherwise wait for their owner.')
    if gpu['state']=='unknown': reasons.append('GPU free memory is unknown; resolve the NVIDIA query before using Studio HQ.')
    elif gpu['free_mib']<6656: reasons.append('Less than 6.5 GiB device memory is free. Wait for other GPU work to finish; nothing will be stopped automatically.')
    return {'checked_at':datetime.now(timezone.utc).isoformat(),'fast_tts':fast,'ollama':ollama,'gpu':gpu,'reasons':reasons,
            'switching':'manual','note':'Readiness is a snapshot, not a memory reservation. The worker rechecks CUDA memory after initialization.'}
