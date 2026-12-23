from core import gemini


def test_production_live_model_is_first_choice():
    assert gemini.LIVE_MODELS[0] == "models/gemini-live-1"


def test_native_audio_remains_the_live_fallback():
    assert gemini.LIVE_MODELS[1] == "models/gemini-2.5-flash-native-audio-preview-12-2025"
    assert gemini._LIVE_FALLBACK == "models/gemini-live-1"
