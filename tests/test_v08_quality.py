import json
import socket
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np
import pytest

from echoforge import quality_tts as hq


def test_settings_and_complete_chunks():
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            assert kwargs == dict(text='Hello.', ref_audio='original.wav', ref_text='exact transcript', **hq.SETTINGS)
            yield np.array([.2, -.3]), 24000, {}
            yield np.array([.4]), 24000, {}
    audio, sr, metrics = hq.collect(Model(), dict(text='Hello.', ref_audio='original.wav', ref_text='exact transcript'))
    assert len(audio) == 3 and sr == 24000
    assert metrics['audio_seconds'] == 3 / 24000
    assert metrics['cli_rtf'] * metrics['conventional_rtf'] == pytest.approx(1)
    assert hq.SETTINGS['chunk_size'] == 8
    assert hq.SETTINGS['max_new_tokens'] == 180


@pytest.mark.parametrize('chunks', [[], [(np.array([np.nan]), 24000, {})],
    [(np.ones(1), 24000, {}), (np.ones(1), 16000, {})]])
def test_rejects_invalid_audio(chunks):
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            yield from chunks
    with pytest.raises(RuntimeError):
        hq.collect(Model(), dict(text='Hi', ref_audio='ref', ref_text='exact'))


def test_refuses_active_server():
    with patch.object(socket.socket, 'connect_ex', return_value=0):
        with pytest.raises(RuntimeError, match='Stop both'):
            hq.require_idle()


def test_verification_detects_transcript_change(tmp_path):
    ref = tmp_path / 'reference.wav'
    ref.write_bytes(b'original')
    transcript = tmp_path / 'reference-transcript.txt'
    transcript.write_bytes(' exact\n'.encode())
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps(dict(voice_id='profile', files={
        'reference.wav': dict(source=str(ref), sha256=hq.sha(ref)),
        'reference-transcript.txt': dict(sha256=hq.sha(transcript))})))
    with patch('echoforge.storage.voice_path', return_value=(ref, 'exact')):
        with pytest.raises(RuntimeError, match='transcript changed'):
            hq.verify(manifest)
    with patch('echoforge.storage.voice_path', return_value=(ref, ' exact\n')):
        assert hq.verify(manifest)[2] == ' exact\n'
        ref.write_bytes(b'changed')
        with pytest.raises(RuntimeError, match='checksum mismatch'):
            hq.verify(manifest)


def test_generation_failure_closes_stream():
    closed = []
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            try:
                yield np.ones(1), 24000, {}
                raise RuntimeError('CUDA out of memory')
            finally:
                closed.append(True)
    with pytest.raises(RuntimeError, match='out of memory'):
        hq.collect(Model(), dict(text='Hi', ref_audio='ref', ref_text='exact'))
    assert closed == [True]


@pytest.mark.parametrize('available,bf16,free', [(False, True, 8), (True, False, 8), (True, True, 6)])
def test_gpu_pressure_and_unsupported_device_fail_closed(available, bf16, free):
    torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: available,
        is_bf16_supported=lambda: bf16, mem_get_info=lambda: (free * 1024**3, 8 * 1024**3)))
    with pytest.raises(RuntimeError):
        hq.require_cuda_memory(torch)
