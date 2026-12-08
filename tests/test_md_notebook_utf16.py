"""Notes (md-notebook) backend: a note saved as UTF-16 with a BOM reads like its UTF-8 twin.

Windows PowerShell 5.1 writes UTF-16 LE with a BOM for ``>`` and ``Out-File``. Shared
fixtures live in ``md_notebook_helpers.py``.
"""

from __future__ import annotations

import codecs
import hashlib
from pathlib import Path

import pytest
from md_notebook_helpers import _seed_template  # noqa: F401 - fixture
from md_notebook_helpers import fixtures_fixture  # noqa: F401 - fixture
from md_notebook_helpers import _clone, signed_client

from backend.server_paths import _decode_note_bytes

TEXT = "---\ntitle: Plan\ntags: [alpha, beta]\n---\n\nUnique-utf16-word links to [[One]]\n"

ENCODED = {
    "utf-16-le-bom": codecs.BOM_UTF16_LE + TEXT.encode("utf-16-le"),
    "utf-16-be-bom": codecs.BOM_UTF16_BE + TEXT.encode("utf-16-be"),
    "powershell-redirect": codecs.BOM_UTF16_LE + TEXT.replace("\n", "\r\n").encode("utf-16-le"),
}
UTF16 = pytest.mark.parametrize("raw", list(ENCODED.values()), ids=list(ENCODED))


@pytest.mark.asyncio
@UTF16
async def test_read_opens_a_utf16_note_with_its_text_and_frontmatter(fixtures, raw: bytes) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        (Path(vault["localPath"]) / "Plan.md").write_bytes(raw)
        status, read = await client.get("/api/note?path=Plan.md")
        assert status == 200, read
        assert read["content"] == TEXT
        assert read["meta"]["frontmatter"] == {"title": "Plan", "tags": ["alpha", "beta"]}
        assert read["contentHash"] == hashlib.sha256(raw).hexdigest()


@pytest.mark.asyncio
@UTF16
async def test_saving_an_opened_utf16_note_writes_its_text_as_utf8(fixtures, raw: bytes) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        target = Path(vault["localPath"]) / "Plan.md"
        target.write_bytes(raw)
        _, read = await client.get("/api/note?path=Plan.md")
        status, body = await client.put(
            "/api/note",
            {
                "path": "Plan.md",
                "content": read["content"],
                "baseMtime": read["mtime"],
                "baseHash": read["contentHash"],
            },
        )
        assert status == 200, body
        assert target.read_bytes() == TEXT.encode("utf-8")


@pytest.mark.asyncio
async def test_duplicating_a_utf16_note_copies_its_text_as_utf8(fixtures) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        (Path(vault["localPath"]) / "Plan.md").write_bytes(ENCODED["utf-16-le-bom"])
        status, body = await client.post("/api/note/duplicate", {"path": "Plan.md"})
        assert status == 200, body
        copy = Path(vault["localPath"]) / body["path"]
        assert copy.read_bytes() == TEXT.encode("utf-8")


@pytest.mark.asyncio
async def test_search_and_backlinks_see_inside_a_utf16_note(fixtures) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        (Path(vault["localPath"]) / "Plan.md").write_bytes(ENCODED["utf-16-le-bom"])
        _mod._caches.pop(vault["id"], None)
        status, found = await client.get("/api/search?q=Unique-utf16-word")
        assert status == 200, found
        assert [r["path"] for r in found["results"]] == ["Plan.md"]
        _, one = await client.get("/api/note?path=One.md")
        assert "Plan.md" in [b["sourcePath"] for b in one["backlinks"]]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (codecs.BOM_UTF16_LE, ""),
        (codecs.BOM_UTF16_BE, ""),
        (codecs.BOM_UTF16_LE + b"A", "\ufffd"),
        (codecs.BOM_UTF16_LE + b"\x00\xd8A\x00", "\ufffdA"),
        (codecs.BOM_UTF16_BE + b"\x00A\x00", "A\ufffd"),
    ],
    ids=["le-bom-only", "be-bom-only", "odd-trailing-byte", "lone-surrogate", "be-odd-tail"],
)
def test_decode_handles_malformed_utf16_without_raising(raw: bytes, expected: str) -> None:
    assert _decode_note_bytes(raw) == expected


def test_decode_leaves_a_utf32_le_bom_on_the_utf8_path() -> None:
    raw = codecs.BOM_UTF32_LE + "A".encode("utf-32-le")
    expected = raw.decode("utf-8-sig", "replace").replace("\r\n", "\n").replace("\r", "\n")
    assert _decode_note_bytes(raw) == expected


@pytest.mark.parametrize("raw", [TEXT.encode("utf-8"), codecs.BOM_UTF8 + TEXT.encode("utf-8")])
def test_decode_keeps_utf8_and_utf8_bom_unchanged(raw: bytes) -> None:
    assert _decode_note_bytes(raw) == TEXT
