"""Diagnostic transport regressions; no real model or GPU is loaded."""
import json
import logging
import re
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from echoforge import audio, main

AUDIO = {'event': 'audio', 'pcm16': 'AAA=', 'sample_rate': 24000, 'chunk': 1}
DONE = {'event': 'done', 'chunks': 1}


class Reply:
    def __init__(self, events, failure=None):
        self.events, self.failure = events, failure
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def raise_for_status(self):
        pass

    def iter_lines(self):
        yield from map(json.dumps, self.events)
        if self.failure:
            raise self.failure


@pytest.mark.parametrize('bad', [[], None, {'event': 'unknown'}])
def test_malformed_event_after_audio_is_classified_and_closed(bad):
    reply = Reply([AUDIO, bad])
    with patch.object(audio, 'voice_path', return_value=(Path('private.wav'), 'private ref')), \
         patch.object(httpx.Client, 'stream', return_value=reply):
        result = list(audio._external_audio_events('Private text', 'voice', 'en'))
    assert [event['event'] for event in result] == ['audio', 'error']
    assert result[-1]['code'] == 'invalid_stream'
    assert reply.closed


@pytest.mark.parametrize('failure,code', [
    (httpx.ReadTimeout('private server detail'), 'audio_timeout'),
    (httpx.RemoteProtocolError('private server detail'), 'transport_failed'),
])
def test_partial_transport_failure_has_no_false_completion(failure, code):
    reply = Reply([AUDIO], failure)
    with patch.object(audio, 'voice_path', return_value=(Path('private.wav'), 'private ref')), \
         patch.object(httpx.Client, 'stream', return_value=reply):
        result = list(audio._external_audio_events('Private text', 'voice', 'en'))
    assert [event['event'] for event in result] == ['audio', 'error']
    assert result[-1]['code'] == code
    assert '1' in result[-1]['message']
    assert 'private' not in result[-1]['message']
    assert reply.closed


def test_connect_timeout_classification():
    with patch.object(audio, 'voice_path', return_value=(Path('private.wav'), 'private ref')), \
         patch.object(httpx.Client, 'stream', side_effect=httpx.ConnectTimeout('private')):
        result = list(audio._external_audio_events('Private text', 'voice', 'en'))
    assert len(result) == 1 and result[0]['code'] == 'service_unreachable'


def test_correlation_reaches_external_payload_browser_header_and_events(monkeypatch, caplog):
    monkeypatch.setenv('ECHO_QWEN_RUNTIME', 'external')
    monkeypatch.setattr(main.storage, 'get_voice', lambda _: {'id': 'voice'})
    reply = Reply([AUDIO, DONE])
    with caplog.at_level(logging.INFO, logger=main.logger.name), \
         patch.object(audio, 'voice_path', return_value=(Path('private.wav'), 'private ref')), \
         patch.object(httpx.Client, 'stream', return_value=reply) as upstream, \
         TestClient(main.app) as client:
        response = client.post('/api/speak/stream', json={
            'text': 'Private spoken text', 'voice_id': 'voice', 'language': 'en'})
    assert response.status_code == 200
    request_id = response.headers['X-Echo-Request-ID']
    assert re.fullmatch('[0-9a-f]{32}', request_id)
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [event['event'] for event in events] == ['audio', 'done']
    assert all(event['request_id'] == request_id for event in events)
    payload = upstream.call_args.kwargs['json']
    assert payload['request_id'] == request_id
    assert payload['language'] == 'English'
    assert payload['text'] == 'Private spoken text' and payload['ref_text'] == 'private ref'
    records = [record.getMessage() for record in caplog.records if record.name == main.logger.name]
    assert any('accepted' in record and request_id in record for record in records)
    assert any('first_audio' in record and request_id in record for record in records)
    assert any('terminal=done chunks=1' in record and request_id in record for record in records)
    assert not any('Private' in record or 'private' in record for record in records)
    assert reply.closed


def test_proxy_exception_after_http_200_recovers_next_request(monkeypatch):
    monkeypatch.setenv('ECHO_QWEN_RUNTIME', 'external')
    monkeypatch.setattr(main.storage, 'get_voice', lambda _: {'id': 'voice'})
    closed = []
    def failing(*args, **kwargs):
        try:
            yield AUDIO
            raise RuntimeError('Private detail')
        finally:
            closed.append(True)
    monkeypatch.setattr(main, 'fast_audio_events', failing)
    with TestClient(main.app) as client:
        response = client.post('/api/speak/stream', json={'text': 'Hello', 'voice_id': 'voice'})
        events = [json.loads(line) for line in response.text.splitlines()]
        assert response.status_code == 200
        assert [event['event'] for event in events] == ['audio', 'error']
        assert events[-1]['code'] == 'proxy_failed'
        assert 'Private' not in response.text and closed == [True]
        monkeypatch.setattr(main, 'fast_audio_events', lambda *args, **kwargs: iter([AUDIO, DONE]))
        recovered = client.post('/api/speak/stream', json={'text': 'Hello', 'voice_id': 'voice'})
        assert json.loads(recovered.text.splitlines()[-1])['event'] == 'done'
        assert recovered.headers['X-Echo-Request-ID'] != response.headers['X-Echo-Request-ID']
