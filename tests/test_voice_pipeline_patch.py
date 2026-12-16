"""Regression tests using a fake Qwen3-TTS model; no GPU or download needed."""
import io
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from echoforge import audio
from echoforge.main import app
from fastapi.testclient import TestClient


class FakeQwen:
    def __init__(self):
        self.conditioning_calls = []
        self.generated = []

    def create_voice_clone_prompt(self, **kwargs):
        self.conditioning_calls.append(kwargs)
        return ['encoded-reference']

    def generate_voice_clone(self, **kwargs):
        self.generated.append(kwargs)
        return [np.zeros(2400, dtype=np.float32)], 24000


@pytest.fixture
def fake_qwen(tmp_path, monkeypatch):
    model = FakeQwen()
    audio._VOICE_PROMPTS.clear()
    monkeypatch.setattr(audio, '_qwen', lambda: model)
    monkeypatch.setattr(audio, 'voice_path', lambda voice_id: (tmp_path / 'reference.wav', 'Exact reference words.'))
    monkeypatch.setattr(audio, 'settings', lambda: SimpleNamespace(tts_backend='qwen'))
    monkeypatch.setenv('ECHO_QWEN_CLONE_MODE', 'icl')
    yield model
    audio._VOICE_PROMPTS.clear()


def test_reference_conditioning_is_reused(fake_qwen):
    first = audio.synthesize_sync('First short statement.', 'voice-1', 'en')
    second = audio.synthesize_sync('A different statement.', 'voice-1', 'en')
    assert first[:4] == b'RIFF' and second[:4] == b'RIFF'
    assert len(fake_qwen.conditioning_calls) == 1
    assert len(fake_qwen.generated) == 2
    assert all(x['voice_clone_prompt'] == ['encoded-reference'] for x in fake_qwen.generated)
    assert fake_qwen.generated[0]['max_new_tokens'] == 1024


def test_optional_speaker_only_comparison_and_clear(fake_qwen, monkeypatch):
    audio.synthesize_sync('Hello', 'voice-1', 'en')
    monkeypatch.setenv('ECHO_QWEN_CLONE_MODE', 'xvector')
    audio.synthesize_sync('Hello', 'voice-1', 'en')
    assert len(fake_qwen.conditioning_calls) == 2
    assert fake_qwen.conditioning_calls[-1]['x_vector_only_mode'] is True
    assert fake_qwen.conditioning_calls[-1]['ref_text'] is None
    audio.forget_voice_prompt('voice-1')
    assert not audio._VOICE_PROMPTS


def test_speech_request_is_bounded_but_not_silently_sliced(monkeypatch):
    monkeypatch.setenv('ECHO_TTS_BACKEND','qwen')
    monkeypatch.setattr('echoforge.main.storage.get_voice',lambda voice_id: {'id':voice_id})
    async def synthesize(text, voice_id, lang):
        return b'RIFF---fake---WAVE'
    monkeypatch.setattr('echoforge.main.synthesize',synthesize)
    with TestClient(app) as client:
        r=client.post('/api/speak',json={'text':'Hello','voice_id':'valid-voice','language':'en'})
        assert r.status_code==200, r.text
        assert float(r.headers['x-echo-tts-seconds']) >= 0
        oversized=client.post('/api/speak',json={'text':'x'*501,'voice_id':'valid-voice','language':'en'})
        assert oversized.status_code==422
