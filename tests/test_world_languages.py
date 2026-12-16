"""Pure API/route tests: no language quality, voice likeness, or timing assertions."""
import io
import wave
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient
import pytest

from echoforge import audio
from echoforge.languages import (
    SUPPORTED_LANGUAGES, SCHEDULED_INDIAN_LANGUAGES, ADDITIONAL_REGIONAL_LANGUAGES,
    WORLD_TEXT_LANGUAGES, QWEN_LANGUAGE_NAMES, VOLT_LANGUAGE_NAMES,
    tts_engine_for, language_catalog, speech_capabilities,
)
from echoforge.main import app


def test_worldwide_catalog_consistent():
    assert len(SCHEDULED_INDIAN_LANGUAGES) == 22
    assert len(ADDITIONAL_REGIONAL_LANGUAGES) == 3
    assert len(QWEN_LANGUAGE_NAMES) == 10
    assert len(VOLT_LANGUAGE_NAMES) == 25
    assert len(WORLD_TEXT_LANGUAGES) == 84
    assert len(SUPPORTED_LANGUAGES) == 119
    catalog = language_catalog()
    assert len(catalog) == len(SUPPORTED_LANGUAGES)
    assert set(x['code'] for x in catalog) == set(SUPPORTED_LANGUAGES)
    assert all('group' in x and 'speech_model' in x for x in catalog)


def test_documented_voice_routes_and_world_text_only():
    for code in QWEN_LANGUAGE_NAMES:
        assert tts_engine_for(code,'auto') == 'qwen'
    for code in VOLT_LANGUAGE_NAMES:
        assert tts_engine_for(code,'auto') == 'volt'
    for code in WORLD_TEXT_LANGUAGES:
        with pytest.raises(ValueError,match='Text chat is still available'):
            tts_engine_for(code,'auto')
    for code in ('fr','ja','zh'):
        assert tts_engine_for(code,'qwen') == 'qwen'
    with pytest.raises(ValueError):
        tts_engine_for('fr','volt')
    with pytest.raises(ValueError):
        tts_engine_for('bn','qwen')
    assert speech_capabilities('auto')['ar']['status']=='text_only'
    assert speech_capabilities('auto')['bn']['engine']=='volt'
    assert speech_capabilities('auto')['es']['engine']=='qwen'


def test_global_chat_and_speech_rejection_without_model_loading(monkeypatch, tmp_path):
    monkeypatch.setenv('ECHO_LLM_BACKEND','demo')
    monkeypatch.setenv('ECHO_TTS_BACKEND','auto')
    monkeypatch.setenv('ECHO_DATA_DIR',str(tmp_path))
    with TestClient(app) as client:
        cap = client.get('/api/capabilities')
        assert cap.status_code==200
        data=cap.json()
        assert len(data['language_catalog']) == 119
        assert data['speech_by_language']['ar']['selectable'] is False
        assert data['speech_by_language']['fr']['selectable'] is True
        assert data['speech_by_language']['hi']['selectable'] is True
        assert client.post('/api/chat',json={'language':'ar','message':'Hello'}).status_code == 200
        assert client.post('/api/chat',json={'language':'fr','message':'Bonjour'}).status_code == 200
        assert client.post('/api/chat',json={'language':'invalid','message':'Hello'}).status_code == 422
        blocked = client.post('/api/speak',json={'language':'ar','voice_id':'missing','text':'Hello'})
        assert blocked.status_code == 422
        assert 'not configured' in blocked.json()['detail']


class DummyQwen:
    def __init__(self):
        self.calls=[]
        self.conditionings=[]
    def create_voice_clone_prompt(self, **kwargs):
        self.conditionings.append(kwargs)
        return ['cached-voice']
    def generate_voice_clone(self, **kwargs):
        self.calls.append(kwargs)
        return [np.zeros(2000, dtype=np.float32)],24000


def test_existing_qwen_model_used_for_french_and_japanese(tmp_path,monkeypatch):
    model=DummyQwen()
    monkeypatch.setenv('ECHO_QWEN_CLONE_MODE','icl')
    monkeypatch.setattr(audio,'settings',lambda:SimpleNamespace(tts_backend='auto'))
    monkeypatch.setattr(audio,'voice_path',lambda _: (tmp_path/'ref.wav','Exact reference words'))
    monkeypatch.setattr(audio,'_qwen',lambda:model)
    audio._VOICE_PROMPTS.clear()
    try:
        first=audio.synthesize_sync('Bonjour tout le monde', 'voice1','fr')
        second=audio.synthesize_sync('こんにちは', 'voice1','ja')
        assert first[:4]==b'RIFF' and second[:4]==b'RIFF'
        assert [x['language'] for x in model.calls] == ['French','Japanese']
        assert len(model.conditionings)==1
    finally:
        audio._VOICE_PROMPTS.clear()
