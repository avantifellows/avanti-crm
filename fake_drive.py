"""Deterministic local fake for the Google Drive client (AVANTI_FAKE_DRIVE=1), so the
donor-KB / photos / report code runs offline with no SA creds. Returns an EMPTY tree
by default; a fixture tree can be supplied via AVANTI_FAKE_DRIVE_FIXTURE pointing at a
JSON file: {file_id: {name, mimeType, parents:[...], modifiedTime, text|bytes_b64}}.
Mimics only the surface the app uses: files().list / get / get_media / export, and
no-op create/update for the write client."""
import base64
import json
import os
import re


def fake_drive_enabled() -> bool:
    return os.environ.get("AVANTI_FAKE_DRIVE", "").strip().lower() in ("1", "true", "yes")


def _fixture() -> dict:
    p = os.environ.get("AVANTI_FAKE_DRIVE_FIXTURE")
    if p and os.path.exists(p):
        try:
            with open(p) as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            pass
    return {}


class _Exec:
    def __init__(self, v):
        self._v = v

    def execute(self, **kw):
        return self._v


class _Files:
    def __init__(self, tree):
        self._t = tree

    def list(self, q="", **kw):
        parent = None
        m = re.search(r"'([^']+)' in parents", q or "")
        if m:
            parent = m.group(1)
        out = []
        for fid, meta in self._t.items():
            if parent is None or parent in (meta.get("parents") or []):
                out.append({"id": fid, "name": meta.get("name", ""),
                            "mimeType": meta.get("mimeType", ""),
                            "modifiedTime": meta.get("modifiedTime", "")})
        return _Exec({"files": out})

    def get(self, fileId="", **kw):
        m = self._t.get(fileId, {})
        return _Exec({"id": fileId, "name": m.get("name", ""), "mimeType": m.get("mimeType", ""),
                      "modifiedTime": m.get("modifiedTime", ""), "parents": m.get("parents", [])})

    def get_media(self, fileId="", **kw):
        m = self._t.get(fileId, {})
        b = m.get("bytes_b64")
        return _Exec(base64.b64decode(b) if b else (m.get("text", "") or "").encode())

    def export(self, fileId="", **kw):
        m = self._t.get(fileId, {})
        return _Exec((m.get("text", "") or "").encode())

    def create(self, **kw):
        return _Exec({"id": "fake-created"})

    def update(self, **kw):
        return _Exec({"id": kw.get("fileId", "fake")})


class FakeDriveService:
    def __init__(self):
        self._t = _fixture()

    def files(self):
        return _Files(self._t)
