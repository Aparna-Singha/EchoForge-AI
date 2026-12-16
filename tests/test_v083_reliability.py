import json
from pathlib import Path
from unittest.mock import patch
import httpx
import pytest
from echoforge import audio

@pytest.mark.parametrize('error,code',[(httpx.ConnectError('x'),'service_unreachable'),(httpx.ReadTimeout('x'),'audio_timeout'),(httpx.RemoteProtocolError('x'),'transport_failed')])
def test_classifies_proxy_errors(error,code):
    with patch.object(audio,'voice_path',return_value=(Path('private.wav'),'private')),patch.object(httpx.Client,'stream',side_effect=error):
        events=list(audio._external_audio_events('Hi','voice','en'))
    assert events[-1]['code']==code
    assert 'start-fast-tts.ps1' not in events[-1]['message']

@pytest.mark.parametrize('events,code',[
    ([{'event':'audio','pcm16':'AAA=','sample_rate':24000,'chunk':1}],'incomplete_stream'),
    ([{'event':'done','chunks':0}],'invalid_stream'),
    ([{'event':'audio','pcm16':'AA==','sample_rate':24000}],'invalid_stream'),
    ([{'event':'audio','pcm16':'AAA=','sample_rate':24000},{'event':'done','chunks':2}],'invalid_stream')])
def test_proxy_terminal_and_pcm_contract(events,code):
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def raise_for_status(self):pass
        def iter_lines(self):return iter(map(json.dumps,events))
    with patch.object(audio,'voice_path',return_value=(Path('private.wav'),'private')),patch.object(httpx.Client,'stream',return_value=Reply()):
        result=list(audio._external_audio_events('Hi','voice','en'))
    assert result[-1]['code']==code


def test_language_prompts_preserve_explicit_switches():
    from echoforge.brain import make_system_prompt
    from echoforge.languages import SUPPORTED_LANGUAGES
    for lang in ['en','zh','hi','bn']:
        assert 'Respond in '+SUPPORTED_LANGUAGES[lang] in make_system_prompt('personal',lang)
        assert 'unless the user switches language' in make_system_prompt('personal',lang)
