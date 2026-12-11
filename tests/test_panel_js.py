"""Panel JS smoke tests via node (syntax check + pure-logic assertions)."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PANEL_JS = ROOT / "custom_components" / "xiaomi_scale_4pro" / "panel.js"
SMOKE = Path(__file__).with_name("panel_smoke.mjs")

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not available")
def test_panel_js_syntax_and_smoke():
    checked = subprocess.run(
        [NODE, "--check", str(PANEL_JS)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert checked.returncode == 0, checked.stderr

    smoked = subprocess.run(
        [NODE, str(SMOKE)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert smoked.returncode == 0, smoked.stderr + smoked.stdout
    assert "all assertions passed" in smoked.stdout
