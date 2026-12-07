"""A git run that changes no note keeps the search index and backlinks.

The periodic autosave (``POST /api/commit``, every 5 minutes while the page is
open), each auto-sync cycle and the manual Sync (``POST /api/sync``) used to
rebuild the whole cache afterwards, which re-reads every note in the vault even
when the run changed none of them.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

import pytest
from md_notebook_helpers import _seed_template  # noqa: F401 - fixture
from md_notebook_helpers import fixtures_fixture  # noqa: F401 - fixture
from md_notebook_helpers import _clone, signed_client

from backend import git_ops


def _count_note_reads(server_mod: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"n": 0}
    real = server_mod._read_note_bytes_sync

    def counting(path: Path) -> Optional[bytes]:
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(server_mod, "_read_note_bytes_sync", counting)
    return calls


def _write_notes(root: Path, n: int) -> None:
    for i in range(n):
        folder = root / f"d{i % 7}"
        folder.mkdir(exist_ok=True)
        (folder / f"note {i}.md").write_text(f"# Note {i}\n\n[[note {(i + 1) % n}]]\n", "utf-8")


async def _no_auth() -> Optional[str]:
    return None


def _clean_result() -> dict[str, Any]:
    return {"pushed": True, "pulled": True, "committed": [], "conflicts": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [100, 1000])
async def test_auto_sync_that_changes_no_note_reads_no_note(
    fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, size: int
) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import syncer as syncer_mod

    root = tmp_path / "vault"
    root.mkdir()
    _write_notes(root, size)
    vault = {"id": "v1", "localPath": str(root)}
    await server_mod.write_vaults([vault])

    async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
        return _clean_result()

    monkeypatch.setattr(git_ops, "sync", _sync)
    monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
    await server_mod.scan_changes(vault)
    await server_mod.get_cache(vault)
    reads = _count_note_reads(server_mod, monkeypatch)

    await syncer_mod._sync_vault(vault)

    assert reads["n"] == 0
    hits = (await server_mod.get_cache(vault))["index"].search("note")
    assert len(hits) == size


@pytest.mark.asyncio
@pytest.mark.parametrize("has_snapshot", [True, False])
async def test_auto_sync_that_changes_a_note_serves_the_new_text(
    fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, has_snapshot: bool
) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import syncer as syncer_mod

    root = tmp_path / "vault"
    root.mkdir()
    _write_notes(root, 10)
    vault = {"id": "v1", "localPath": str(root)}
    await server_mod.write_vaults([vault])

    async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
        (root / "d3" / "note 3.md").write_text("# Note 3\n\nzebracrossing\n", "utf-8")
        (root / "pulled.md").write_text("[[note 3]]\n", "utf-8")
        return _clean_result()

    monkeypatch.setattr(git_ops, "sync", _sync)
    monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
    if has_snapshot:
        await server_mod.scan_changes(vault)
    await server_mod.get_cache(vault)

    await syncer_mod._sync_vault(vault)

    cache = await server_mod.get_cache(vault)
    assert [h["path"] for h in cache["index"].search("zebracrossing")] == ["d3/note 3.md"]
    # _write_notes files note i under d{i % 7} and links it to note i + 1, so
    # note 2 is the seeded note that links to note 3.
    assert [b["sourcePath"] for b in cache["backlinks"]["d3/note 3.md"]] == [
        f"d{2 % 7}/note 2.md",
        "pulled.md",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("by_replace", [False, True])
async def test_auto_sync_that_rewrites_a_note_under_its_old_mtime_serves_the_new_text(
    fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, by_replace: bool
) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import syncer as syncer_mod

    root = tmp_path / "vault"
    root.mkdir()
    _write_notes(root, 10)
    vault = {"id": "v1", "localPath": str(root)}
    await server_mod.write_vaults([vault])
    note = root / "d3" / "note 3.md"

    async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
        old_text = note.read_text("utf-8")
        old = os.stat(note)
        if by_replace:
            # Same size, so only the new inode tells the two files apart.
            new_text = "zebracrossing".ljust(len(old_text) - 1) + "\n"
            staged = note.with_name("note 3.staged")
            staged.write_text(new_text, "utf-8")
            os.utime(staged, ns=(old.st_atime_ns, old.st_mtime_ns))
            os.replace(staged, note)
        else:
            note.write_text("zebracrossing\n" + old_text, "utf-8")
            os.utime(note, ns=(old.st_atime_ns, old.st_mtime_ns))
        assert os.stat(note).st_mtime_ns == old.st_mtime_ns
        return _clean_result()

    monkeypatch.setattr(git_ops, "sync", _sync)
    monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
    await server_mod.scan_changes(vault)
    await server_mod.get_cache(vault)

    await syncer_mod._sync_vault(vault)

    cache = await server_mod.get_cache(vault)
    assert [h["path"] for h in cache["index"].search("zebracrossing")] == ["d3/note 3.md"]


@pytest.mark.asyncio
@pytest.mark.parametrize("poll_during_run", [False, True])
async def test_auto_sync_before_the_first_poll_drops_the_cache(
    fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, poll_during_run: bool
) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import syncer as syncer_mod

    root = tmp_path / "vault"
    root.mkdir()
    _write_notes(root, 10)
    vault = {"id": "v1", "localPath": str(root)}
    await server_mod.write_vaults([vault])

    async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
        if poll_during_run:
            await server_mod.scan_changes(vault)
        return _clean_result()

    monkeypatch.setattr(git_ops, "sync", _sync)
    monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
    await server_mod.get_cache(vault)
    (root / "d3" / "note 3.md").write_text("# Note 3\n\nzebracrossing\n", "utf-8")

    await syncer_mod._sync_vault(vault)

    cache = await server_mod.get_cache(vault)
    assert [h["path"] for h in cache["index"].search("zebracrossing")] == ["d3/note 3.md"]


@pytest.mark.asyncio
async def test_auto_sync_runs_git_before_a_content_root_refusal(
    fixtures, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import syncer as syncer_mod

    root = tmp_path / "vault"
    root.mkdir()
    vault = {"id": "v1", "localPath": str(root), "subfolder": "../outside"}
    runs: list[str] = []

    async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
        runs.append(local_path)
        return _clean_result()

    monkeypatch.setattr(git_ops, "sync", _sync)
    monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)

    with pytest.raises(server_mod.ApiError) as raised:
        await syncer_mod._sync_vault(vault)

    assert runs == [str(root)]
    assert raised.value.code == "path_escapes_vault"


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [20, 200])
async def test_autosave_commit_reads_no_note(
    fixtures, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as client:
        vault = await _clone(client, remote)
        root = Path(vault["localPath"])
        assert (await client.get("/api/notes"))[0] == 200
        _write_notes(root, size)
        status, body = await client.get("/api/changes?since=0")
        assert status == 200, body
        assert len(body["changed"]) == size
        assert (await client.get("/api/notes"))[0] == 200
        status, body = await client.post("/api/commit")
        assert status == 200, body
        assert len(body["result"]["committed"]) == size
        reads = _count_note_reads(server_mod, monkeypatch)

        status, body = await client.post("/api/commit")

        assert status == 200, body
        assert body["result"]["committed"] == []
        assert reads["n"] == 0
        status, body = await client.get("/api/search?q=note")
        assert status == 200, body
        assert len(body["results"]) == size


@pytest.mark.asyncio
@pytest.mark.parametrize("size", [20, 200])
async def test_manual_sync_that_changes_no_note_reads_no_note(
    fixtures, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as client:
        vault = await _clone(client, remote)
        root = Path(vault["localPath"])
        assert (await client.get("/api/notes"))[0] == 200
        _write_notes(root, size)
        status, body = await client.get("/api/changes?since=0")
        assert status == 200, body
        assert len(body["changed"]) == size
        status, body = await client.get("/api/search?q=note")
        assert status == 200, body
        assert len(body["results"]) == size

        async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
            return _clean_result()

        monkeypatch.setattr(git_ops, "sync", _sync)
        monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
        reads = _count_note_reads(server_mod, monkeypatch)

        status, body = await client.post("/api/sync")

        assert status == 200, body
        assert body["result"] == _clean_result()
        assert body["lastSync"] is not None
        assert reads["n"] == 0
        status, body = await client.get("/api/search?q=note")
        assert status == 200, body
        assert len(body["results"]) == size
        assert reads["n"] == 0


@pytest.mark.asyncio
async def test_manual_sync_that_changes_a_note_serves_the_new_text(
    fixtures, monkeypatch: pytest.MonkeyPatch
) -> None:
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as client:
        vault = await _clone(client, remote)
        root = Path(vault["localPath"])
        assert (await client.get("/api/notes"))[0] == 200
        _write_notes(root, 10)
        assert (await client.get("/api/changes?since=0"))[0] == 200
        assert len((await client.get("/api/search?q=note"))[1]["results"]) == 10

        async def _sync(local_path: str, **kwargs: Any) -> dict[str, Any]:
            (root / "d3" / "note 3.md").write_text("# Note 3\n\nzebracrossing\n", "utf-8")
            (root / "pulled.md").write_text("[[note 3]]\n", "utf-8")
            return _clean_result()

        monkeypatch.setattr(git_ops, "sync", _sync)
        monkeypatch.setattr(server_mod, "resolve_auth", _no_auth)
        reads = _count_note_reads(server_mod, monkeypatch)

        status, body = await client.post("/api/sync")

        assert status == 200, body
        # Read the cache without the change poll a search runs first, so only the
        # sync itself can have dropped the old index.
        cache = await server_mod.get_cache(vault)
        assert reads["n"] > 0
        assert [h["path"] for h in cache["index"].search("zebracrossing")] == ["d3/note 3.md"]
        # _write_notes links note 2 to note 3, as in the auto-sync case above.
        assert sorted(b["sourcePath"] for b in cache["backlinks"]["d3/note 3.md"]) == [
            f"d{2 % 7}/note 2.md",
            "pulled.md",
        ]
