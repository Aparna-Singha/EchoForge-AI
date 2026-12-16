"""Offline diagnostics tests; fake models never import or run GPU inference."""
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import threading

import numpy as np
import pytest
from fastapi.testclient import TestClient

from echoforge import fast_tts_server as service


@pytest.fixture
def request_body(monkeypatch, tmp_path):
    voices = tmp_path/'voices'
    voices.mkdir()
    reference = voices/'private-reference.wav'
    reference.write_bytes(b'0'*6000)
    monkeypatch.setattr(service, '_ALLOWED', voices)
    monkeypatch.setattr(service, '_MODEL', None)
    monkeypatch.setattr(service, '_MODEL_LOADING', threading.Event())
    monkeypatch.setattr(service, '_INFERENCE_LOCK', threading.Lock())
    return dict(text='Private requested words.', language='English',
                ref_audio=str(reference), ref_text='Private reference transcript.',
                request_id='a'*32)


def test_info_diagnostics_visible_with_documented_uvicorn_configuration():
    code = (
        "import uvicorn; from echoforge import fast_tts_server as s; "
        "uvicorn.Config(s.app,log_level='info').configure_logging(); "
        "assert s._LOG.isEnabledFor(20); s._LOG.info('diagnostic-visibility-probe')"
    )
    result = subprocess.run([sys.executable, '-c', code], capture_output=True,
                            text=True, timeout=20, cwd=Path(__file__).resolve().parents[1])
    assert result.returncode == 0, result.stderr
    assert 'diagnostic-visibility-probe' in result.stderr


def test_cold_phase_correlation_and_health_without_warming(monkeypatch, request_body, caplog):
    caplog.set_level(logging.INFO, logger=service._LOG.name)
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            yield np.array([.2, -.3], dtype=np.float32), 24000, {}
    model = Model()
    def load():
        assert service.health()['model_state'] == 'loading'
        monkeypatch.setattr(service, '_MODEL', model)
        return model
    monkeypatch.setattr(service, '_get_model', load)
    with TestClient(service.app) as client:
        health = client.get('/health').json()
        assert health['status_scope'] == 'liveness'
        assert health['diagnostic_revision'] == '0.8.3a'
        assert health['model_state'] == 'unloaded'
        response = client.post('/speak/stream', json=request_body)
        assert client.get('/health').json()['model_state'] == 'ready'
    assert response.status_code == 200
    assert response.headers['X-Echo-Request-ID'] == request_body['request_id']
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [event['event'] for event in events] == ['audio', 'done']
    assert {event['request_id'] for event in events} == {request_body['request_id']}
    records = [record.getMessage() for record in caplog.records if record.name == service._LOG.name]
    phases = [re.search(r'phase=(\w+)', message).group(1) for message in records]
    assert phases == ['accepted', 'queue_wait', 'queue_acquired', 'init_begin',
                      'init_complete', 'synthesis_begin', 'first_audio', 'terminal']
    assert all('request='+request_body['request_id'] in message for message in records)
    assert 'outcome=done chunks=1' in records[-1]
    for private in [request_body['text'], request_body['ref_text'], request_body['ref_audio']]:
        assert private not in '\n'.join(records)


def test_failure_after_http_200_is_correlated_private_and_next_request_recovers(monkeypatch, request_body, caplog):
    caplog.set_level(logging.INFO, logger=service._LOG.name)
    closed = []
    class Model:
        calls = 0
        def generate_voice_clone_streaming(self, **kwargs):
            self.calls += 1
            call = self.calls
            try:
                yield np.ones(2), 24000, {}
                if call == 1:
                    raise RuntimeError('private reference content and filesystem path')
            finally:
                closed.append(call)
    model = Model()
    monkeypatch.setattr(service, '_MODEL', model)
    monkeypatch.setattr(service, '_get_model', lambda: model)
    with TestClient(service.app) as client:
        failed = client.post('/speak/stream', json=request_body)
        recovery_body = {key: value for key, value in request_body.items() if key != 'request_id'}
        recovered = client.post('/speak/stream', json=recovery_body)
    assert failed.status_code == recovered.status_code == 200
    failure = [json.loads(line) for line in failed.text.splitlines()]
    assert [event['event'] for event in failure] == ['audio', 'error']
    assert failure[-1]['code'] == 'generation_failed'
    assert {event['request_id'] for event in failure} == {request_body['request_id']}
    recovered_events = [json.loads(line) for line in recovered.text.splitlines()]
    assert [event['event'] for event in recovered_events] == ['audio', 'done']
    new_id = recovered.headers['X-Echo-Request-ID']
    assert re.fullmatch('[0-9a-f]{32}', new_id)
    assert {event['request_id'] for event in recovered_events} == {new_id}
    assert closed == [1, 2]
    assert not service._INFERENCE_LOCK.locked()
    assert 'private reference content' not in failed.text + caplog.text
    assert all(record.exc_info is None for record in caplog.records if record.name == service._LOG.name)
    assert 'outcome=failed chunks=1' in caplog.text


def test_initialization_failure_resets_loading_state(monkeypatch, request_body, caplog):
    caplog.set_level(logging.INFO, logger=service._LOG.name)
    def fail():
        assert service.health()['model_state'] == 'loading'
        raise RuntimeError('private checkpoint path')
    monkeypatch.setattr(service, '_get_model', fail)
    with TestClient(service.app) as client:
        response = client.post('/speak/stream', json=request_body)
        health = client.get('/health').json()
    assert response.status_code == 200
    assert json.loads(response.text)['code'] == 'generation_failed'
    assert health['model_state'] == 'unloaded'
    assert not service._INFERENCE_LOCK.locked()
    assert 'phase=model_failed failure_type=RuntimeError' in caplog.text
    assert 'private checkpoint path' not in response.text + caplog.text


@pytest.mark.parametrize('request_id', ['bad', 'a'*33, 'a'*31, 'Z'*32, 'a'*32+'\n'])
def test_request_id_rejects_unbounded_or_log_injectable_values(request_body, request_id):
    with TestClient(service.app) as client:
        response = client.post('/speak/stream', json=dict(request_body, request_id=request_id))
    assert response.status_code == 422


def test_two_fake_jobs_remain_serialized(monkeypatch, request_body, caplog):
    caplog.set_level(logging.INFO, logger=service._LOG.name)
    first_started = threading.Event()
    second_queued = threading.Event()
    release_first = threading.Event()
    state_lock = threading.Lock()
    active = 0
    maximum = 0
    calls = 0
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            nonlocal active, maximum, calls
            with state_lock:
                calls += 1
                call = calls
                active += 1
                maximum = max(maximum, active)
            try:
                if call == 1:
                    first_started.set()
                    assert release_first.wait(5)
                yield np.ones(2), 24000, {}
            finally:
                with state_lock:
                    active -= 1
    class QueueObserver(logging.Handler):
        def emit(self, record):
            message = record.getMessage()
            if 'request='+('b'*32) in message and 'phase=queue_wait' in message:
                second_queued.set()
    model = Model()
    monkeypatch.setattr(service, '_MODEL', model)
    monkeypatch.setattr(service, '_get_model', lambda: model)
    observer = QueueObserver()
    service._LOG.addHandler(observer)
    first_body = service.SpeakRequest(**request_body)
    second_body = service.SpeakRequest(**dict(request_body, request_id='b'*32))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(lambda: list(service.pcm_events(first_body, Path(first_body.ref_audio))))
            try:
                assert first_started.wait(3)
                second = pool.submit(lambda: list(service.pcm_events(second_body, Path(second_body.ref_audio))))
                assert second_queued.wait(3)
                assert calls == 1
            finally:
                release_first.set()
            assert first.result(timeout=3)[-1]['event'] == 'done'
            assert second.result(timeout=3)[-1]['event'] == 'done'
    finally:
        service._LOG.removeHandler(observer)
    assert calls == 2 and maximum == 1 and active == 0
    assert not service._INFERENCE_LOCK.locked()


def test_cancelled_message_generator_closes_model_stream_and_releases_lock(monkeypatch, request_body, caplog):
    caplog.set_level(logging.INFO, logger=service._LOG.name)
    closed = []
    class Model:
        def generate_voice_clone_streaming(self, **kwargs):
            try:
                yield np.ones(2), 24000, {}
                yield np.ones(2), 24000, {}
            finally:
                closed.append(True)
    model = Model()
    monkeypatch.setattr(service, '_MODEL', model)
    monkeypatch.setattr(service, '_get_model', lambda: model)
    # Exercise the synchronous response iterator directly; no real browser/GPU
    # cancellation is claimed by this offline lifecycle test.
    monkeypatch.setattr(service, 'StreamingResponse', lambda content, **kwargs: content)
    iterator = service.speak_stream(service.SpeakRequest(**request_body))
    assert json.loads(next(iterator))['event'] == 'audio'
    assert service._INFERENCE_LOCK.locked()
    iterator.close()
    assert closed == [True]
    assert not service._INFERENCE_LOCK.locked()
    assert 'outcome=cancelled_or_disconnected chunks=1' in caplog.text
