"""Optional offline HQ export. Run coordinator with the main Python environment."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

PROJECT = Path(__file__).resolve().parent.parent
MODEL = 'Qwen/Qwen3-TTS-12Hz-1.7B-Base'
REVISION = 'fd4b254389122332181a7c3db7f27e918eec64e3'
SETTINGS = dict(language='English', non_streaming_mode=True, max_new_tokens=180,
                repetition_penalty=1.12, temperature=0.7, chunk_size=8,
                top_k=50, do_sample=True, xvec_only=False)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(manifest):
    from echoforge.storage import voice_path
    data = json.loads(manifest.read_text(encoding='utf-8'))
    for name, item in data['files'].items():
        if sha(manifest.parent / name) != item['sha256']:
            raise RuntimeError('Baseline backup checksum mismatch')
        if 'source' in item and sha(item['source']) != item['sha256']:
            raise RuntimeError('Original audio checksum mismatch')
    ref, transcript = voice_path(data['voice_id'])
    if sha(ref) != data['files']['reference.wav']['sha256']:
        raise RuntimeError('Saved profile audio changed')
    if hashlib.sha256(transcript.encode('utf-8')).hexdigest() != data['files']['reference-transcript.txt']['sha256']:
        raise RuntimeError('Saved profile transcript changed')
    return data, ref, transcript


def require_idle(studio=False):
    for port in ((8765,) if studio else (8000, 8765)):
        with socket.socket() as sock:
            sock.settimeout(.3)
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                raise RuntimeError('Stop the fast TTS server on port 8765 before HQ; keep this browser server running' if studio else 'Stop both EchoForge servers before HQ export; restart fast mode afterward')
    import urllib.request
    try:
        with urllib.request.urlopen('http://127.0.0.1:11434/api/ps', timeout=2) as response:
            if json.load(response).get('models'):
                raise RuntimeError('Unload Ollama models before HQ export (ollama stop <model>)')
    except urllib.error.URLError as exc:
        if not isinstance(exc.reason, ConnectionRefusedError) and getattr(exc.reason, 'winerror', None) != 10061:
            raise RuntimeError('Cannot establish Ollama resource state') from exc


def collect(model, request):
    import numpy as np
    start = time.perf_counter()
    chunks, rate, first = [], None, None
    stream = model.generate_voice_clone_streaming(
        text=request['text'], ref_audio=request['ref_audio'],
        ref_text=request['ref_text'], **SETTINGS)
    try:
        for chunk, sr, _ in stream:
            chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)
            if not chunk.size:
                continue
            if not np.isfinite(chunk).all() or (rate is not None and rate != sr):
                raise RuntimeError('Invalid audio; export rejected')
            if not 16000 <= sr <= 48000:
                raise RuntimeError('Invalid sample rate')
            if first is None:
                first = time.perf_counter() - start
            rate = int(sr)
            chunks.append(chunk)
    finally:
        close = getattr(stream, 'close', None)
        if close:
            close()
    elapsed = time.perf_counter() - start
    if not chunks:
        raise RuntimeError('No audio generated; export rejected')
    audio = np.concatenate(chunks)
    duration = len(audio) / rate
    return audio, rate, dict(first_audio_seconds=first, synthesis_seconds=elapsed,
                            audio_seconds=duration, cli_rtf=duration / elapsed,
                            conventional_rtf=elapsed / duration,
                            peak_amplitude=float(np.max(np.abs(audio))),
                            clipping_samples=int(np.count_nonzero(np.abs(audio) >= 1)))


def require_cuda_memory(torch):
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA BF16 is required; no alternate model fallback')
    free, total = torch.cuda.mem_get_info()
    if free < 6.5 * 1024**3:
        raise RuntimeError('HQ needs at least 6.5 GiB free VRAM for this conservative preflight')
    return free, total


def worker(request_path):
    # Offline mode must precede imports: private references never leave this machine.
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    import torch
    import soundfile as sf
    from faster_qwen3_tts import FasterQwen3TTS
    request = json.loads(request_path.read_text(encoding='utf-8'))
    require_idle(studio=os.environ.get('ECHO_HQ_STUDIO_WORKER') == '1')
    free, total = require_cuda_memory(torch)
    from huggingface_hub import hf_hub_download
    # Resolve the pinned snapshot without requiring optional README/git metadata.
    cached = str(Path(hf_hub_download(MODEL, 'config.json', revision=REVISION,
                                      local_files_only=True)).parent)
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    model = FasterQwen3TTS.from_pretrained(cached, device='cuda', dtype=torch.bfloat16,
                                         attn_implementation='sdpa', max_seq_len=2048)
    init = time.perf_counter() - start
    audio, sr, metrics = collect(model, request)
    metrics.update(model=MODEL, revision=REVISION, settings=SETTINGS,
                   initialization_seconds=init, gpu_free_before_bytes=free,
                   gpu_total_bytes=total, gpu_peak_allocated_bytes=torch.cuda.max_memory_allocated(),
                   gpu_peak_reserved_bytes=torch.cuda.max_memory_reserved(),
                   human_listening='PENDING: compare with approved.wav; no similarity claim')
    output = request_path.parent / 'speech.wav'
    # Exclusive creation prevents accidental overwrites, including the approved WAV.
    with output.open('xb') as handle:
        sf.write(handle, audio, sr, format='WAV', subtype='PCM_16')
    metrics['wav_sha256'] = sha(output)
    (request_path.parent / 'metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--text', help='Short English utterance; default is the approved test sentence')
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
        return
    os.chdir(PROJECT)
    if not args.baseline:
        parser.error('--baseline must identify the preserved manifest.json')
    baseline = args.baseline.resolve()
    data, ref, transcript = verify(baseline)
    if args.verify_only:
        print('Approved WAV, original reference, exact transcript and backups: verified')
        return
    text = args.text if args.text is not None else data['test_sentence']
    if not text.strip() or len(text) > len(data['test_sentence']):
        raise ValueError('Use a nonempty short utterance no longer than the approved test sentence')
    require_idle()
    # A bound socket serializes HQ jobs and releases automatically on process exit.
    with socket.socket() as lock:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        lock.bind(('127.0.0.1', 8766))
        from echoforge.config import settings
        run = settings().data_dir / 'quality-exports' / uuid4().hex
        run.mkdir(parents=True, exist_ok=False)
        request = run / 'request.json'
        request.write_text(json.dumps(dict(text=text, ref_audio=str(ref), ref_text=transcript,
                                           voice_id=data['voice_id'])), encoding='utf-8')
        exe = PROJECT.parent / 'fast-tts-env/Scripts/python.exe'
        with (run / 'private-worker.log').open('w', encoding='utf-8') as log:
            result = subprocess.run([str(exe), '-m', 'echoforge.quality_tts', '--worker', str(request)],
                                    cwd=PROJECT, stdout=log, stderr=subprocess.STDOUT)
        verify(baseline)
        if result.returncode:
            raise RuntimeError(f'HQ failed; no fallback. GPU memory may be insufficient. Local diagnostic: {run}')
        print(f'WAV export and metrics: {run}')
        print('Human comparison with approved.wav is required before accepting this output.')


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
