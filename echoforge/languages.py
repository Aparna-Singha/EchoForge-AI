"""Worldwide language *targets*, separated from documented speech capability.

A language in SUPPORTED_LANGUAGES means the text UI accepts it; it does NOT
certify the locally installed LLM, ASR or TTS engine for that language.
"""
from __future__ import annotations

from typing import Literal

# India's 22 Eighth Schedule languages. The display codes are stable ISO 639
# identifiers (some use 639-3 because no 639-1 code exists).
SCHEDULED_INDIAN_LANGUAGES = {
    'as': 'Assamese', 'bn': 'Bengali', 'brx': 'Bodo', 'doi': 'Dogri',
    'gu': 'Gujarati', 'hi': 'Hindi', 'kn': 'Kannada', 'ks': 'Kashmiri',
    'kok': 'Konkani', 'mai': 'Maithili', 'ml': 'Malayalam', 'mni': 'Manipuri',
    'mr': 'Marathi', 'ne': 'Nepali', 'or': 'Odia', 'pa': 'Punjabi',
    'sa': 'Sanskrit', 'sat': 'Santali', 'sd': 'Sindhi', 'ta': 'Tamil',
    'te': 'Telugu', 'ur': 'Urdu',
}
# Three additional Indian language targets documented by Volt-TTS.
ADDITIONAL_REGIONAL_LANGUAGES = {
    'bho': 'Bhojpuri', 'hne': 'Chhattisgarhi', 'mag': 'Magahi',
}

# The Qwen3-TTS 0.6B Base model already installed by EchoForge documents
# voice cloning in exactly these ten languages. Language= uses full names.
QWEN_LANGUAGE_NAMES = {
    'en': 'English', 'zh': 'Chinese', 'ja': 'Japanese', 'ko': 'Korean',
    'de': 'German', 'fr': 'French', 'ru': 'Russian', 'pt': 'Portuguese',
    'es': 'Spanish', 'it': 'Italian',
}

# Curated global text-conversation targets. **Not verified** for speech,
# recognition, or reliable output from the installed 3B LLM. Do not silently
# route these to Qwen or Volt's voice-cloning methods.
WORLD_TEXT_LANGUAGES = {
    'af': 'Afrikaans', 'am': 'Amharic', 'ar': 'Arabic',
    'az': 'Azerbaijani', 'be': 'Belarusian', 'bg': 'Bulgarian',
    'bs': 'Bosnian', 'ca': 'Catalan', 'ceb': 'Cebuano',
    'co': 'Corsican', 'cs': 'Czech', 'cy': 'Welsh', 'da': 'Danish',
    'el': 'Greek', 'eo': 'Esperanto', 'et': 'Estonian',
    'eu': 'Basque', 'fa': 'Persian', 'fi': 'Finnish',
    'fj': 'Fijian', 'ga': 'Irish', 'gd': 'Scottish Gaelic',
    'gl': 'Galician', 'ha': 'Hausa', 'haw': 'Hawaiian',
    'he': 'Hebrew', 'hr': 'Croatian', 'ht': 'Haitian Creole',
    'hu': 'Hungarian', 'hy': 'Armenian', 'id': 'Indonesian',
    'ig': 'Igbo', 'is': 'Icelandic', 'jv': 'Javanese',
    'ka': 'Georgian', 'kk': 'Kazakh', 'km': 'Khmer',
    'ku': 'Kurdish', 'ky': 'Kyrgyz', 'la': 'Latin',
    'lb': 'Luxembourgish', 'lo': 'Lao', 'lt': 'Lithuanian',
    'lv': 'Latvian', 'mg': 'Malagasy', 'mi': 'Māori',
    'mk': 'Macedonian', 'mn': 'Mongolian', 'ms': 'Malay',
    'mt': 'Maltese', 'my': 'Burmese', 'nl': 'Dutch',
    'no': 'Norwegian', 'ny': 'Chichewa', 'pl': 'Polish',
    'ps': 'Pashto', 'ro': 'Romanian', 'rw': 'Kinyarwanda',
    'si': 'Sinhala', 'sk': 'Slovak', 'sl': 'Slovenian',
    'sm': 'Samoan', 'sn': 'Shona', 'so': 'Somali',
    'sq': 'Albanian', 'sr': 'Serbian', 'st': 'Sesotho',
    'su': 'Sundanese', 'sv': 'Swedish', 'sw': 'Swahili',
    'tg': 'Tajik', 'th': 'Thai', 'tk': 'Turkmen',
    'tl': 'Filipino (Tagalog)', 'tr': 'Turkish', 'tt': 'Tatar',
    'ug': 'Uyghur', 'uk': 'Ukrainian', 'uz': 'Uzbek',
    'vi': 'Vietnamese', 'xh': 'Xhosa', 'yi': 'Yiddish',
    'yo': 'Yoruba', 'zu': 'Zulu',
}

assert not (set(SCHEDULED_INDIAN_LANGUAGES) & set(ADDITIONAL_REGIONAL_LANGUAGES))
assert not (set(QWEN_LANGUAGE_NAMES) & (set(SCHEDULED_INDIAN_LANGUAGES) | set(ADDITIONAL_REGIONAL_LANGUAGES)))
assert not (set(WORLD_TEXT_LANGUAGES) & (set(QWEN_LANGUAGE_NAMES) | set(SCHEDULED_INDIAN_LANGUAGES) | set(ADDITIONAL_REGIONAL_LANGUAGES)))

# Backwards-compatible mapping used by the chat API and prompts.
SUPPORTED_LANGUAGES = {
    **QWEN_LANGUAGE_NAMES, **SCHEDULED_INDIAN_LANGUAGES,
    **ADDITIONAL_REGIONAL_LANGUAGES, **WORLD_TEXT_LANGUAGES,
}

INDICF5_LANGUAGES = frozenset({
    'as', 'bn', 'gu', 'hi', 'kn', 'ml', 'mr', 'or', 'pa', 'ta', 'te',
})
# Do not add non-Indic global languages here; Volt does not document them.
VOLT_LANGUAGE_NAMES = {
    code: name.lower()
    for code, name in {**SCHEDULED_INDIAN_LANGUAGES, **ADDITIONAL_REGIONAL_LANGUAGES}.items()
}


def tts_engine_for(language: str, selected_backend: str) -> Literal['qwen', 'volt', 'indic']:
    """Choose only a model that documents this language, or raise explicitly."""
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f'Unknown language: {language}')
    if selected_backend == 'none':
        raise ValueError('Voice generation is disabled in EchoForge configuration.')
    if selected_backend == 'auto':
        if language in QWEN_LANGUAGE_NAMES:
            return 'qwen'
        if language in VOLT_LANGUAGE_NAMES:
            return 'volt'
    elif selected_backend == 'qwen':
        if language in QWEN_LANGUAGE_NAMES:
            return 'qwen'
    elif selected_backend == 'volt':
        if language in VOLT_LANGUAGE_NAMES:
            return 'volt'
    elif selected_backend == 'indic':
        if language in INDICF5_LANGUAGES:
            return 'indic'
    else:
        raise ValueError(f'Unknown TTS backend: {selected_backend}')
    raise ValueError(
        f'Voice cloning is not configured for {SUPPORTED_LANGUAGES[language]} '
        f'with backend {selected_backend}. Text chat is still available.'
    )


def language_catalog() -> list[dict]:
    """Client language picker data. Categories are descriptive, not quality ratings."""
    groups = [
        ('India · 22 scheduled languages', SCHEDULED_INDIAN_LANGUAGES),
        ('India · 3 additional languages', ADDITIONAL_REGIONAL_LANGUAGES),
        ('Worldwide · Qwen3-TTS documented', QWEN_LANGUAGE_NAMES),
        ('Worldwide · text only / experimental', WORLD_TEXT_LANGUAGES),
    ]
    return [
        {'code': code, 'name': name, 'group': group,
         'speech_model': 'volt' if code in VOLT_LANGUAGE_NAMES
         else ('qwen' if code in QWEN_LANGUAGE_NAMES else None)}
        for group, mapping in groups
        for code, name in sorted(mapping.items(), key=lambda item: item[1].casefold())
    ]


def speech_capabilities(backend: str) -> dict[str, dict]:
    """Documentation + routing only; not proof the model loaded or sounded good."""
    response = {}
    for code in SUPPORTED_LANGUAGES:
        try:
            engine = tts_engine_for(code, backend)
        except ValueError:
            response[code] = {'selectable': False, 'engine': None, 'status': 'text_only'}
        else:
            response[code] = {
                'selectable': True, 'engine': engine,
                'status': 'model_documented_not_quality_tested',
            }
    return response


def capability_summary(tts_backend: str, stt_backend: str) -> dict:
    return {
        'language_targets': len(SCHEDULED_INDIAN_LANGUAGES),
        'additional_regional_language_targets': len(ADDITIONAL_REGIONAL_LANGUAGES),
        'worldwide_language_targets': len(SUPPORTED_LANGUAGES),
        'world_text_only_targets': len(WORLD_TEXT_LANGUAGES),
        'tts_backend': tts_backend, 'stt_backend': stt_backend,
        'tts_preview_model': 'openarcane/Volt-TTS',
        'tts_documented_indic_cloning_languages': len(VOLT_LANGUAGE_NAMES),
        'tts_documented_qwen_cloning_languages': len(QWEN_LANGUAGE_NAMES),
        'indicf5_documented_languages': len(INDICF5_LANGUAGES),
        'asr_documented_indic_languages': len(SCHEDULED_INDIAN_LANGUAGES),
        'model_ready': False,
        'language_validation': 'Text selection does not guarantee local LLM accuracy, ASR, TTS, or voice similarity.',
        'notes': [
            'Qwen3-TTS Base documents 10 world languages. Other world entries are text-only.',
            'Volt-TTS preview documents 25 Indian languages; quality varies by speaker.',
            'Qwen2.5:3b documents 29+ languages for text, NOT this entire worldwide picker.',
            'Real calls are not enabled; business telephony remains simulation-only.',
        ],
    }
