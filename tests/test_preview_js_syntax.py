"""Guard: the Preview.html inline JS must parse. Python tests never execute the SPA
JS, so a syntax error there ships silently and blanks the whole app (it did — an
over-escaped datalist string, 2026-07-22, took prod down). This extracts the app
<script> and runs `node --check`. Skips (does not fail) when node isn't installed,
so it protects CI/dev machines that have node without blocking those that don't.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

PREVIEW = Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_preview_inline_js_parses():
    html = PREVIEW.read_text()
    # every inline (non-src) <script> block must parse
    blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S)
    assert blocks, "no inline <script> found in Preview.html"
    for i, js in enumerate(blocks):
        if not js.strip():
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(js)
            path = f.name
        r = subprocess.run(["node", "--check", path], capture_output=True, text=True)
        assert r.returncode == 0, f"Preview.html <script> block {i} has a JS syntax error:\n{r.stderr}"
