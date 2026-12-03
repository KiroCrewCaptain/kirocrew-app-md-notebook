"""Request plumbing for the Notes backend: the error type, bodies, auth and errors.

``ApiError`` is the handler failure that carries an HTTP status; ``json_body``,
``require_vault`` and ``require_writable`` read and check what a request names;
``proxy_auth_middleware`` verifies the gateway's HMAC signature on every request but the
liveness probe; and ``error_middleware`` turns a failure into the JSON error body,
scrubbed by ``_safe_error`` before it reaches the browser. Reached through ``server``,
its facade.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

from aiohttp import web

from backend._host import sdk
from backend import git_ops
from backend.server_store import logger, read_vaults
from backend._host import proxy_auth as _proxy_auth

raw_request_target = _proxy_auth.raw_request_target
verify_proxy_request = _proxy_auth.verify_proxy_request
verify_proxy_principal_claim = _proxy_auth.verify_proxy_principal_claim

#: The paths that answer without the owner's claim: the gateway's own liveness poll and
#: its proxied twin, which the page uses to spot a stale backend. Neither reads or
#: writes a note, a vault, the settings or the token.
OWNER_EXEMPT_PATHS = frozenset({"/health", "/api/health"})

#: Every accepted principal ``requestId``, held for the life of this process so a copied
#: claim is refused the second time (App Kit api-reference, "Signed principal claim").
#: Read at call time, so a test can hand each case a fresh one.
_principal_replays = _proxy_auth.ProxyPrincipalReplayCache()

#: The backend SDK's audit writer. Built per row: with no name it writes as the app the
#: gateway named in ``KIROCREW_APP_NAME``, so a row reads ``app:md-notebook``.
audit_log = sdk.audit_log
scrub_outbound = sdk.scrub_outbound
redact_local_paths = sdk.redact_local_paths

#: What an error body says in place of a text the gateway could not scrub.
WITHHELD_ERROR = "this error could not be shown: Kiro Crew could not scrub its text"


class ApiError(Exception):
    """A handler failure carrying an HTTP status."""

    def __init__(
        self, message: str, status: int = 500, code: str = "request_failed", **extra: Any
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.extra = extra


#: Named for ``server``, the module callers import the class from, so a traceback or a
#: pickle names ``server.ApiError``, as the imported module did when it defined the class.
ApiError.__module__ = "backend.server"


# ---------------------------------------------------------------------------
# Request plumbing
# ---------------------------------------------------------------------------


async def json_body(request: web.Request) -> dict[str, Any]:
    """Parse the JSON body.

    Uses ``request.read()``, which returns aiohttp's cached copy — the auth
    middleware has already consumed the stream to verify the signature, so
    reading the raw stream again would yield nothing. The size ceiling is
    enforced by the Application's ``client_max_size``.
    """
    raw = await request.read()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ApiError(f"invalid JSON body: {exc.msg}", 400, code="invalid_json_body") from exc
    return data if isinstance(data, dict) else {}


async def require_vault(request: web.Request) -> dict[str, Any]:
    """The requested vault, or the first one when no id is given."""
    vaults = await read_vaults()
    wanted = request.query.get("vault") or (vaults[0]["id"] if vaults else None)
    for v in vaults:
        if v["id"] == wanted:
            return v
    raise ApiError("no vault connected", 404, code="no_vault_connected")


def require_writable(vault: dict[str, Any]) -> None:
    if vault.get("readOnly"):
        raise ApiError("vault is read-only", 403, code="vault_read_only")


@web.middleware
async def proxy_auth_middleware(request: web.Request, handler: Callable) -> web.StreamResponse:
    """Verify the gateway's HMAC on every request except the liveness probe.

    Fails closed: the bare ``/health`` path is the gateway's own in-process
    poll and is the only exemption. Everything else must carry a fresh
    signature, so a stray local process cannot drive this backend.
    """
    if request.path == "/health":
        return await handler(request)
    # Verify over the RAW request-target — the exact bytes the gateway signed;
    # the decoded path + query_string diverge on percent-encodable characters.
    target = raw_request_target(request)
    body = await request.read() if request.can_read_body else b""
    if not verify_proxy_request(
        request.headers.get("X-KiroCrew-Proxy", ""),
        method=request.method,
        target=target,
        body=body,
    ):
        # Audit the denial before answering, following the file-explorer
        # builtin's proxy_auth_failed convention — an unsigned local process
        # probing this backend is exactly what the SEL trail exists to record.
        # SEL writes are blocking file I/O, so emit off-loop; log only the
        # path (no query string), which can carry note names.
        def _audit_denied() -> None:
            try:
                writer = audit_log()
            except Exception:  # noqa: BLE001 - the denial stands whether or not it is logged
                logger.warning("md-notebook: could not audit a proxy-auth denial", exc_info=True)
                return
            writer.record("proxy_auth_failed", "denied", resources=request.path)

        await asyncio.to_thread(_audit_denied)
        return web.json_response(
            {"error": "invalid or missing proxy signature", "code": "invalid_proxy_signature"},
            status=401,
        )
    return await handler(request)


@web.middleware
async def owner_principal_middleware(
    request: web.Request, handler: Callable
) -> web.StreamResponse:
    """Serve the API only to the dashboard owner, as the gateway's signed claim names it.

    The manifest sets ``backend.signedPrincipal``, so the gateway adds a signed
    ``X-KiroCrew-Principal`` claim bound to this method, target and body. Notes keeps
    one person's notebook and pushes with their token, and its only caller is the
    owner's own page, so every route but the liveness probes needs a claim that
    verifies and names ``owner-session``, reads included. Fails closed: a missing,
    malformed, stale, replayed or mis-bound claim, and every other kind, is a 403.
    Runs after ``proxy_auth_middleware``, so only a gateway-signed request gets here.
    """
    if request.path in OWNER_EXEMPT_PATHS:
        return await handler(request)
    # ``body_exists``, not ``can_read_body``: the signature check above has already
    # drained the stream, and ``read()`` returns aiohttp's cached copy of it.
    body = await request.read() if request.body_exists else b""
    claim = verify_proxy_principal_claim(
        request.headers.get("X-KiroCrew-Principal", ""),
        method=request.method,
        target=raw_request_target(request),
        body=body,
        replay_cache=_principal_replays,
    )
    if claim is not None and claim.kind == _proxy_auth.PRINCIPAL_OWNER_SESSION:
        return await handler(request)

    def _audit_denied() -> None:
        try:
            writer = audit_log()
        except Exception:  # noqa: BLE001 - the denial stands whether or not it is logged
            logger.warning("md-notebook: could not audit an owner-check denial", exc_info=True)
            return
        writer.record("owner_principal_required", "denied", resources=request.path)

    await asyncio.to_thread(_audit_denied)
    return web.json_response(
        {"error": "only the owner of this Kiro Crew can use Notes", "code": "owner_required"},
        status=403,
    )


def _error_status(exc: BaseException) -> int:
    if isinstance(exc, ApiError):
        return exc.status
    if isinstance(exc, git_ops.AttachError):
        return 400
    return 500


def _error_code(exc: BaseException) -> str:
    """A stable machine-readable id, so the UI can localize its own copy."""
    if isinstance(exc, ApiError):
        return exc.code
    if isinstance(exc, git_ops.AttachError):
        return exc.code
    if isinstance(exc, git_ops.GitError):
        return "git_failed"
    return "io_failed"


#: `error` is advisory English prose; `code` is the contract the dashboard keys
#: its localized message off. aiohttp's exception classes carry the status, so
#: each one is a literal rather than a computed `status=` argument.
_HTTP_ERRORS: dict[int, type[web.HTTPException]] = {
    400: web.HTTPBadRequest,
    401: web.HTTPUnauthorized,
    403: web.HTTPForbidden,
    404: web.HTTPNotFound,
    409: web.HTTPConflict,
    413: web.HTTPRequestEntityTooLarge,
    500: web.HTTPInternalServerError,
    501: web.HTTPNotImplemented,
}


def _safe_error(exc: BaseException) -> str:
    """Exception text with credentials, exfiltration URLs and host paths stripped.

    The backend's handlers drive git and filesystem work over caller-supplied vault URLs,
    ids and note paths, so a raw message routinely carries absolute paths and git
    stderr. Both branches of ``error_middleware`` send their text to the browser.

    The path pass is the load-bearing one: the dominant shape here is an OS error
    like ``[Errno 2] No such file or directory: '/home/<user>/.kiro/crew/...'``,
    which the credential and URL passes do not match at all.

    Both passes are the backend SDK's: ``scrub_outbound`` (credentials and
    exfiltration URLs, through the gateway's active policy) and
    ``redact_local_paths``. A text either pass could not finish is never sent:
    :data:`WITHHELD_ERROR` goes in its place.
    """
    try:
        text = scrub_outbound(str(exc)).text
        text, _ = redact_local_paths(text)
    except Exception:  # noqa: BLE001 - an unscrubbed text never reaches the browser
        logger.warning("md-notebook: could not scrub an error body; withholding it", exc_info=True)
        return WITHHELD_ERROR
    return text


@web.middleware
async def error_middleware(request: web.Request, handler: Callable) -> web.StreamResponse:
    """Turn handler exceptions into the JSON error shape the UI expects."""
    try:
        return await handler(request)
    except web.HTTPException:
        raise
    except (ApiError, git_ops.AttachError, git_ops.GitError, OSError) as exc:
        payload: dict[str, Any] = {"error": _safe_error(exc), "code": _error_code(exc)}
        if isinstance(exc, ApiError):
            payload.update(exc.extra)
        cls = _HTTP_ERRORS.get(_error_status(exc), web.HTTPInternalServerError)
        raise cls(text=json.dumps(payload), content_type="application/json") from exc
    except Exception as exc:  # noqa: BLE001 — never leak a traceback to the UI
        logger.exception("md-notebook: unhandled error on %s", request.path)
        return web.json_response({"error": _safe_error(exc), "code": "internal_error"}, status=500)
