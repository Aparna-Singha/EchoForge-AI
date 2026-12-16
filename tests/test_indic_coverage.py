"""No-GPU regression tests of the 22-language integration.

These verify routing and API structure; they do NOT validate multilingual
pronunciation, voice similarity, or inference latency.
"""
from __future__ import annotations

import io
import sys
import types
import wave
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient
import pytest

from echoforge import audio
from echoforge.languages import (
    SCHEDULED_INDIAN_LANGUAGES, ADDITIONAL_REGIONAL_LANGUAGES, SUPPORTED_LANGUAGES,
    VOLT_LANGUAGE_NAMES, INDICF5_LANGUAGES, tts_engine_for,
)
from echoforge.main import app


def test_all_scheduled_language_targets_and_provider_routing():
    assert len(SCHEDULED_INDIAN_LANGUAGES) == 22
    assert len(ADDITIONAL_REGIONAL_LANGUAGES) == 3
    assert len(SUPPORTED_LANGUAGES) == 119
    assert len(VOLT_LANGUAGE_NAMES) == 25
    for code in SCHEDULED_INDIAN_LANGUAGES:
        assert tts_engine_for(code, 'auto') == 'volt'
        assert tts_engine_for(code, 'volt') == 'volt'
    assert tts_engine_for('en','auto') == 'qwen'
    assert len(INDICF5_LANGUAGES) == 11
    for code in ('ks','sat','doi'):
        with pytest.raises(ValueError):
            tts_engine_for(code, 'indic')
    with pytest.raises(ValueError):
        tts_engine_for('fr','volt')


def test_public_catalog_does_not_claim_ready(monkeypatch):
    monkeypatch.setenv('ECHO_TTS_BACKEND','volt')
    monkeypatch.setenv('ECHO_STT_BACKEND','whisper')
    with TestClient(app) as client:
        result = client.get('/api/capabilities')
        assert result.status_code == 200
        body = result.json()
        assert len(body['languages']) == 119
        assert body['capabilities']['model_ready'] is False
        assert body['capabilities']['language_targets'] == 22
        assert 'preview' in body['indian_language_support']
        assert client.post('/api/chat',json={'mode':'personal','language':'fr','message':'bonjour'}).status_code == 200
        assert client.post('/api/chat',json={'mode':'personal','language':'ks','message':'hey'}).status_code != 422


class FakeVolt:
    def __init__(self):
        self.calls = []
        self.conditioning = []
    def create_voice_clone_prompt(self, **kwargs):
        self.conditioning.append(kwargs)
        return ['volt-voice-embedding']
    def generate_voice_clone(self, **kwargs):
        self.calls.append(kwargs)
        return [np.zeros(3200,dtype=np.float32)], 24000


def test_volt_voice_prompt_reused_and_language_routed(tmp_path,monkeypatch):
    mock = FakeVolt()
    fake_normalizer = types.ModuleType('openarcane')
    fake_normalizer.normalize = lambda text, lang: text
    monkeypatch.setitem(sys.modules,'openarcane',fake_normalizer)
    monkeypatch.setattr(audio,'_volt',lambda:mock)
    monkeypatch.setattr(audio,'voice_path',lambda x: (tmp_path/'voice.wav','Exact words'))
    monkeypatch.setattr(audio,'settings',lambda:SimpleNamespace(tts_backend='volt'))
    monkeypatch.setenv('ECHO_QWEN_CLONE_MODE','icl')
    audio._VOICE_PROMPTS.clear()
    try:
        first=audio.synthesize_sync('নমস্কার, কেমন আছেন?', 'voice1','bn')
        second=audio.synthesize_sync('নমস্কার আবার!', 'voice1','bn')
        third=audio.synthesize_sync('नमस्ते', 'voice1','hi')
        assert all(a[:4] == b'RIFF' for a in (first, second, third))
        assert len(mock.conditioning) == 1
        assert [c['language'] for c in mock.calls] == ['bengali','bengali','hindi']
    finally:
        audio._VOICE_PROMPTS.clear()


def test_english_legacy_remains_available():
    assert tts_engine_for('en','qwen') == 'qwen'
    with pytest.raises(ValueError):
        tts_engine_for('bn','qwen')
