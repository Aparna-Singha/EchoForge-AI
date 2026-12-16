"""Configuration. The default configuration never sends data to a cloud AI API."""
from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Settings:
    data_dir: Path
    llm_backend: str
    ollama_url: str
    ollama_model: str
    stt_model: str
    stt_device: str
    tts_backend: str
    qwen_tts_model: str
    volt_tts_model: str
    stt_backend: str
    indicconformer_model: str


def settings() -> Settings:
    return Settings(
        data_dir=Path(os.environ.get('ECHO_DATA_DIR', './local_data')).expanduser().resolve(),
        llm_backend=os.environ.get('ECHO_LLM_BACKEND', 'demo').lower(),
        ollama_url=os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/'),
        ollama_model=os.environ.get('OLLAMA_MODEL', 'qwen2.5:3b'),
        stt_model=os.environ.get('ECHO_STT_MODEL', 'small'),
        stt_device=os.environ.get('ECHO_STT_DEVICE', 'cpu'),
        tts_backend=os.environ.get('ECHO_TTS_BACKEND', 'none').lower(),
        qwen_tts_model=os.environ.get('ECHO_QWEN_TTS_MODEL', 'Qwen/Qwen3-TTS-12Hz-0.6B-Base'),
        volt_tts_model=os.environ.get('ECHO_VOLT_TTS_MODEL', 'openarcane/Volt-TTS'),
        stt_backend=os.environ.get('ECHO_STT_BACKEND', 'whisper').lower(),
        indicconformer_model=os.environ.get('ECHO_INDICCONFORMER_MODEL', 'ai4bharat/indic-conformer-600m-multilingual'),
    )
