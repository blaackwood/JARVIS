from pathlib import Path


def test_packaged_actions_have_their_dynamic_imports():
    script = (Path(__file__).resolve().parents[1] / "installer_build.ps1").read_text(
        encoding="utf-8"
    )
    assert "--collect-submodules config" in script
    assert "--hidden-import venv" in script

def test_windows_build_has_a_broad_cache_restore_fallback():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "windows-installer.yml"
    ).read_text(encoding="utf-8")
    restore_block = workflow.split("restore-keys:", 1)[1].split(
        "      - name: Cache Playwright Chromium Headless Shell", 1
    )[0]
    expected = "jarvis-windows-build-${{ steps.setup-python.outputs.python-version }}-"
    assert any(line.strip() == expected for line in restore_block.splitlines())