from pathlib import Path


def test_packaged_actions_have_their_dynamic_imports():
    script = (Path(__file__).resolve().parents[1] / "installer_build.ps1").read_text(
        encoding="utf-8"
    )
    assert "--collect-submodules config" in script
    assert "--hidden-import venv" in script