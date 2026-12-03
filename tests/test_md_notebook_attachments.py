"""Notes (md-notebook) backend: what `/api/attachments` tells the UI for Obsidian embeds.

The vault's configured Obsidian attachment folder (`.obsidian/app.json`) and the
vault's image files, which the UI uses to resolve `![[file.png]]` by folder and by
a unique file name. Both come from untrusted vault content. Shared fixtures live
in ``md_notebook_helpers.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from md_notebook_helpers import _seed_template  # noqa: F401 - fixture
from md_notebook_helpers import fixtures_fixture  # noqa: F401 - fixture
from md_notebook_helpers import _clone, signed_client

from conftest import requires_symlinks
from backend import server_paths
from backend.server_paths import normalize_attachment_folder


def _write(root: Path, rel: str, data: bytes = b"\x89PNG\r\n\x1a\n") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.mark.asyncio
async def test_lists_images_and_the_configured_attachment_folder(fixtures) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        root = Path(vault["localPath"])
        _write(root, "assets/Pasted image 1.png")
        _write(root, "notes/b.JPG")
        _write(root, "notes/readme.txt", b"text")
        _write(root, ".trash/old.png")
        _write(root, ".obsidian/app.json", json.dumps({"attachmentFolderPath": "assets"}).encode())

        status, body = await client.get("/api/attachments")
        assert status == 200, body
        assert body == {
            "attachmentFolder": "assets",
            "images": ["assets/Pasted image 1.png", "notes/b.JPG"],
            "truncated": False,
        }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "app_json",
    [None, b"{not json", b"[1, 2]", json.dumps({"attachmentFolderPath": 7}).encode(), b"\xff\xfe"],
)
async def test_missing_or_malformed_config_only_drops_the_folder(fixtures, app_json) -> None:
    _mod, remote, _seed = fixtures
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        root = Path(vault["localPath"])
        _write(root, "a.png")
        if app_json is not None:
            _write(root, ".obsidian/app.json", app_json)

        status, body = await client.get("/api/attachments")
        assert status == 200, body
        assert body["attachmentFolder"] is None
        assert body["images"] == ["a.png"]
        # The vault still opens.
        assert (await client.get("/api/notes"))[0] == 200


@pytest.mark.asyncio
async def test_an_oversized_config_is_ignored(fixtures, monkeypatch) -> None:
    _mod, remote, _seed = fixtures
    monkeypatch.setattr(server_paths, "MAX_OBSIDIAN_CONFIG_BYTES", 16)
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        _write(Path(vault["localPath"]), ".obsidian/app.json", json.dumps({"attachmentFolderPath": "assets"}).encode())
        status, body = await client.get("/api/attachments")
        assert status == 200, body
        assert body["attachmentFolder"] is None


@requires_symlinks
@pytest.mark.asyncio
async def test_a_config_linked_out_of_the_vault_is_not_read(fixtures, tmp_path) -> None:
    _mod, remote, _seed = fixtures
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "app.json").write_text(json.dumps({"attachmentFolderPath": "assets"}))
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        (Path(vault["localPath"]) / ".obsidian").symlink_to(outside, target_is_directory=True)
        status, body = await client.get("/api/attachments")
        assert status == 200, body
        assert body["attachmentFolder"] is None


@pytest.mark.asyncio
async def test_the_image_list_is_capped_and_says_so(fixtures, monkeypatch) -> None:
    _mod, remote, _seed = fixtures
    monkeypatch.setattr(server_paths, "MAX_VAULT_IMAGES", 2)
    async with signed_client(_mod) as client:
        vault = await _clone(client, remote)
        for name in ("a.png", "b.png", "c.png"):
            _write(Path(vault["localPath"]), name)
        status, body = await client.get("/api/attachments")
        assert status == 200, body
        assert body["images"] == ["a.png", "b.png"]
        assert body["truncated"] is True


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/", ""),
        ("", ""),
        ("assets", "assets"),
        ("/assets/img/", "assets/img"),
        ("assets\\img", "assets/img"),
        ("./", "./"),
        (".", "./"),
        ("./attachments", "./attachments"),
        ("../outside", None),
        ("assets/../../x", None),
        ("C:\\Users\\x", None),
        ("//server/share", None),
        ("a\0b", None),
        (None, None),
        (["assets"], None),
    ],
)
def test_normalize_attachment_folder(value, expected) -> None:
    assert normalize_attachment_folder(value) == expected
