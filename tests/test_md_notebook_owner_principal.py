"""Every Notes API route serves only the dashboard owner, read from the gateway's claim.

The manifest sets ``backend.signedPrincipal``, so the gateway adds a signed
``X-KiroCrew-Principal`` claim to each proxied request (App Kit api-reference,
"Signed principal claim"). The backend accepts a request only when that claim verifies
for this exact request and names ``owner-session``. Any other kind, and a missing,
stale, replayed, tampered or mis-bound claim, is refused with 403 before a handler runs.
The liveness probes (``/health`` and ``/api/health``) are the only exemptions.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any

import pytest
import yarl
from aiohttp.test_utils import TestClient, TestServer

from kiro_crew.apps.proxy_auth import (
    PRINCIPAL_AGENT_TOOL,
    PRINCIPAL_APP_TOKEN,
    PRINCIPAL_NONE,
)
from md_notebook_helpers import SECRET, _clone, _git, principal_header, signed_client
from md_notebook_helpers import _seed_template  # noqa: F401 - fixture
from md_notebook_helpers import fixtures_fixture  # noqa: F401 - fixture

ROOT = Path(__file__).resolve().parent.parent

#: The probes that answer without a claim: the gateway's own poll and its proxied twin,
#: which the page uses to spot a stale backend. Neither reads or writes a note.
EXEMPT = {("GET", "/health"), ("GET", "/api/health")}

#: Every route that writes a file, git history, a remote, the vault list, the token or
#: the settings, or opens something on the desktop. Named here as well as found from the
#: router, so dropping one from the gate fails by name.
MUTATING = [
    ("POST", "/api/vaults"),
    ("POST", "/api/vaults/attach"),
    ("DELETE", "/api/vaults"),
    ("PUT", "/api/vaults/knowledge"),
    ("PUT", "/api/settings"),
    ("PUT", "/api/pat"),
    ("PUT", "/api/note"),
    ("DELETE", "/api/note"),
    ("POST", "/api/note/new"),
    ("POST", "/api/note/duplicate"),
    ("POST", "/api/note/move"),
    ("POST", "/api/sync"),
    ("POST", "/api/commit"),
    ("POST", "/api/trash/open"),
    ("POST", "/api/pick-folder"),
]

NON_OWNER_KINDS = [PRINCIPAL_NONE, PRINCIPAL_APP_TOKEN, PRINCIPAL_AGENT_TOOL]


def _routes(server_mod) -> list[tuple[str, str]]:
    """Every (method, path) the backend serves, HEAD aside."""
    app = server_mod.create_app()
    found = set()
    for route in app.router.routes():
        if route.method in ("HEAD", "*"):
            continue
        found.add((route.method, route.resource.canonical))
    return sorted(found)


def _gated_routes(server_mod) -> list[tuple[str, str]]:
    return [r for r in _routes(server_mod) if r not in EXEMPT]


def _proxy_signature(method: str, target: str, body: bytes) -> str:
    ts = str(int(time.time()))
    digest = hashlib.sha256(body).hexdigest()
    sig = hmac.new(
        SECRET.encode(), f"{ts}:{method}:{target}:{digest}".encode(), hashlib.sha256
    ).hexdigest()
    return f"{ts}:{sig}"


async def _raw(
    client: TestClient, method: str, target: str, principal: str | None, body: bytes = b"{}"
) -> tuple[int, Any]:
    """Send one request with a valid proxy signature and exactly *principal*."""
    if method == "GET":
        body = b""
    headers = {"X-KiroCrew-Proxy": _proxy_signature(method, target, body)}
    if body:
        headers["Content-Type"] = "application/json"
    if principal is not None:
        headers["X-KiroCrew-Principal"] = principal
    resp = await client.request(
        method, yarl.URL(target, encoded=True), data=body or None, headers=headers
    )
    try:
        return resp.status, await resp.json()
    except Exception:  # noqa: BLE001 - a non-JSON body is itself the failure
        return resp.status, await resp.text()


def _assert_owner_required(status: int, body: Any, route: tuple[str, str]) -> None:
    assert status == 403, (route, status, body)
    assert isinstance(body, dict) and body.get("code") == "owner_required", (route, body)


def test_the_manifest_asks_the_gateway_for_the_signed_principal() -> None:
    manifest = json.loads((ROOT / "app.json").read_text(encoding="utf-8"))
    assert manifest["backend"]["signedPrincipal"] is True


def test_every_mutating_route_is_served_and_gated(fixtures) -> None:
    """The named list matches the router, so a renamed or new write route cannot slip by."""
    server_mod, _remote, _seed = fixtures
    gated = set(_gated_routes(server_mod))
    for route in MUTATING:
        assert route in gated, route


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", NON_OWNER_KINDS)
async def test_a_non_owner_claim_is_refused_on_every_route(fixtures, kind: str) -> None:
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as owner:
        await _clone(owner, remote)
    async with signed_client(server_mod, principal=kind) as other:
        for method, path in _gated_routes(server_mod):
            payload = None if method in ("GET", "DELETE") else {}
            status, body = await other.request(method, path, payload)
            _assert_owner_required(status, body, (method, path))


@pytest.mark.asyncio
async def test_a_request_with_no_claim_is_refused_on_every_route(fixtures) -> None:
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as owner:
        await _clone(owner, remote)
    async with signed_client(server_mod, principal=None) as other:
        for method, path in _gated_routes(server_mod):
            payload = None if method in ("GET", "DELETE") else {}
            status, body = await other.request(method, path, payload)
            _assert_owner_required(status, body, (method, path))


@pytest.mark.asyncio
async def test_a_refused_write_and_sync_change_nothing(fixtures) -> None:
    """The refusal comes before the handler: no file, commit or push follows it."""
    server_mod, remote, _seed = fixtures
    async with signed_client(server_mod) as owner:
        vault = await _clone(owner, remote)
    root = Path(vault["localPath"])
    before_note = (root / "One.md").read_text(encoding="utf-8")
    before_remote = _git("rev-parse", "main", cwd=remote)

    async with signed_client(server_mod, principal=PRINCIPAL_NONE) as other:
        status, body = await other.put("/api/note", {"path": "One.md", "content": "# One\n\nx\n"})
        _assert_owner_required(status, body, ("PUT", "/api/note"))
        status, body = await other.post("/api/note/new", {"path": "Extra.md"})
        _assert_owner_required(status, body, ("POST", "/api/note/new"))
        status, body = await other.post("/api/sync")
        _assert_owner_required(status, body, ("POST", "/api/sync"))

    assert (root / "One.md").read_text(encoding="utf-8") == before_note
    assert not (root / "Extra.md").exists()
    assert _git("rev-parse", "main", cwd=remote) == before_remote


@pytest.mark.asyncio
async def test_the_owner_writes_and_syncs(fixtures) -> None:
    server_mod, remote, _seed = fixtures
    before_remote = _git("rev-parse", "main", cwd=remote)
    async with signed_client(server_mod) as owner:
        await _clone(owner, remote)
        status, body = await owner.put("/api/note", {"path": "One.md", "content": "# One\n\nmine\n"})
        assert status == 200, body
        status, body = await owner.post("/api/sync")
        assert status == 200, body
        assert body["result"]["pushed"] is True
        status, body = await owner.get("/api/notes")
        assert status == 200, body
    assert _git("rev-parse", "main", cwd=remote) != before_remote
    assert "mine" in _git("show", "main:One.md", cwd=remote)


@pytest.mark.asyncio
async def test_the_health_probes_need_no_claim(fixtures) -> None:
    server_mod, _remote, _seed = fixtures
    app = server_mod.create_app()
    async with TestClient(TestServer(app)) as raw:
        assert (await raw.get("/health")).status == 200
        status, _body = await _raw(raw, "GET", "/api/health", None)
        assert status == 200


def _tamper_signature(value: str) -> str:
    encoded, _, sig = value.rpartition(".")
    return f"{encoded}.{'0' if sig[0] != '0' else '1'}{sig[1:]}"


def _tamper_claim(value: str, **changes: Any) -> str:
    """Re-encode the claim with *changes* and keep the original signature."""
    encoded, _, sig = value.rpartition(".")
    claim = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    claim.update(changes)
    text = json.dumps(claim, sort_keys=True, separators=(",", ":")).encode()
    return f"{base64.urlsafe_b64encode(text).rstrip(b'=').decode()}.{sig}"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "tampered_signature",
        "kind_swapped_to_owner",
        "stale",
        "other_target",
        "other_body",
        "other_method",
        "garbage",
        "empty",
    ],
)
async def test_an_invalid_claim_is_refused(fixtures, case: str) -> None:
    """A claim that does not verify for this exact request counts as no owner."""
    server_mod, _remote, _seed = fixtures
    method, target, body = "PUT", "/api/note", b"{}"
    good = principal_header(method, target, body)
    value = {
        "tampered_signature": lambda: _tamper_signature(good),
        "kind_swapped_to_owner": lambda: _tamper_claim(
            principal_header(method, target, body, kind=PRINCIPAL_NONE),
            kind="owner-session",
            ownerId="test-owner",
        ),
        "stale": lambda: principal_header(method, target, body, now=time.time() - 300),
        "other_target": lambda: principal_header(method, "/api/notes", body),
        "other_body": lambda: principal_header(method, target, b'{"path":"x"}'),
        "other_method": lambda: principal_header("POST", target, body),
        "garbage": lambda: "not-a-claim",
        "empty": lambda: "",
    }[case]()
    app = server_mod.create_app()
    async with TestClient(TestServer(app)) as raw:
        status, resp = await _raw(raw, method, target, value, body)
        _assert_owner_required(status, resp, (method, target))


@pytest.mark.asyncio
async def test_a_replayed_owner_claim_is_refused(fixtures) -> None:
    """Each claim is consumed once, so a copied owner request cannot be sent again."""
    server_mod, _remote, _seed = fixtures
    target = "/api/notes"
    value = principal_header("GET", target, b"")
    app = server_mod.create_app()
    async with TestClient(TestServer(app)) as raw:
        first, _ = await _raw(raw, "GET", target, value)
        assert first != 403
        status, resp = await _raw(raw, "GET", target, value)
        _assert_owner_required(status, resp, ("GET", target))


@pytest.mark.asyncio
async def test_a_refusal_is_audited(fixtures, monkeypatch: pytest.MonkeyPatch) -> None:
    server_mod, _remote, _seed = fixtures
    from backend import server_http

    audited: list[dict[str, Any]] = []

    class _Writer:
        def record(self, operation: str, outcome: str, **kw: Any) -> None:
            audited.append({"operation": operation, "outcome": outcome, **kw})

    monkeypatch.setattr(server_http, "audit_log", lambda: _Writer())
    async with signed_client(server_mod, principal=PRINCIPAL_NONE) as other:
        status, body = await other.post("/api/sync")
        _assert_owner_required(status, body, ("POST", "/api/sync"))
    assert audited == [
        {"operation": "owner_principal_required", "outcome": "denied", "resources": "/api/sync"}
    ]
