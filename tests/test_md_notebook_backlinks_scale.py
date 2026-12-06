"""``build_backlinks`` resolves each link through lookups built once per vault.

Every note save recomputes the whole vault's backlinks. Resolving a link used to
scan (and lower-case) every note's title and filename, so a vault of N notes
with L links did about L x N work per save.
"""

from __future__ import annotations

import pytest

from backend import notes as notes_mod


def _vault(n: int) -> dict[str, str]:
    """Note i sits in folder d<i % 7> and links to note i+1 and to a missing note."""
    return {
        f"d{i % 7}/note {i}.md": f"[[note {(i + 1) % n}]] and [[missing {i}]]\n" for i in range(n)
    }


@pytest.mark.parametrize("size", [100, 1000])
def test_backlinks_work_is_linear_in_vault_size(size: int, monkeypatch: pytest.MonkeyPatch) -> None:
    contents = _vault(size)
    calls = {"n": 0}
    real = notes_mod.note_basename

    def counting(path: str) -> str:
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(notes_mod, "note_basename", counting)
    result = notes_mod.build_backlinks(contents)

    expected = {
        f"d{(i + 1) % size % 7}/note {(i + 1) % size}.md": [
            {
                "sourcePath": f"d{i % 7}/note {i}.md",
                "line": 1,
                "context": f"[[note {(i + 1) % size}]] and [[missing {i}]]",
            }
        ]
        for i in range(size)
        if (i + 1) % size != i
    }
    assert result == expected
    # One filename lookup per note, plus the one inside each title fallback (no
    # fixture note has a frontmatter title), so nothing scans the vault per link.
    assert calls["n"] <= 2 * len(contents)


def test_backlinks_title_beats_filename_and_first_duplicate_wins() -> None:
    contents = {
        "a/Alpha.md": "---\ntitle: Gamma\n---\nsee [[Beta]] [[gamma]] [[Alpha]]\n",
        "b/Beta.md": "x\n",
        "c/Gamma.md": "x\n",
        "d/Beta.md": "x\n",
    }
    # "gamma" resolves by the frontmatter title (a/Alpha.md, a self link, skipped)
    # before it can reach the filename c/Gamma.md; "Beta" takes the first file.
    assert notes_mod.build_backlinks(contents) == {
        "b/Beta.md": [
            {"sourcePath": "a/Alpha.md", "line": 1, "context": "see [[Beta]] [[gamma]] [[Alpha]]"}
        ]
    }


def test_backlinks_a_later_title_beats_an_earlier_filename() -> None:
    contents = {
        "a/Gamma.md": "---\ntitle: Other\n---\n",
        "b/x.md": "---\ntitle: Gamma\n---\n",
        "c/src.md": "[[Gamma]]\n",
    }
    # Every title is checked before any filename, whatever the note order.
    assert notes_mod.build_backlinks(contents) == {
        "b/x.md": [{"sourcePath": "c/src.md", "line": 1, "context": "[[Gamma]]"}]
    }


def test_backlinks_sees_an_added_note() -> None:
    contents = {"a.md": "[[b]]\n"}
    assert notes_mod.build_backlinks(contents) == {}
    contents["b.md"] = "x\n"
    assert notes_mod.build_backlinks(contents) == {
        "b.md": [{"sourcePath": "a.md", "line": 1, "context": "[[b]]"}]
    }
