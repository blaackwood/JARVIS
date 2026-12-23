from pathlib import Path


def test_live_session_uses_marker_aware_sample_clocked_player():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(
        encoding="utf-8"
    )
    assert "tg.create_task(self._play_audio())" in source
    assert "tg.create_task(self._play_audio_legacy())" not in source