"""Every place the Notes backend reaches into Kiro Crew, in one module.

The gateway spawns ``backend/server.py`` under its own interpreter (this app has
no ``requirements.txt``, so no app venv is made), so the host's public App Kit
modules are importable here. The backend uses them instead of copies, so the
credential fence, the redaction, the proxy signature check, the audit log, the
sandboxed git and the git config-hook neutralizer stay the ones every other Kiro
Crew surface enforces.

Two host modules are reached, both public:

- ``kiro_crew.apps.backend_sdk``, the backend SDK (App Kit ``api-reference.md``,
  "Backend SDK"). Every name below was published by App Kit level
  :data:`HOST_SDK_LEVEL` at the latest, and the package's own ``SDK_LEVEL`` is
  checked as well as each name.
- ``kiro_crew.apps.proxy_auth``, the gateway's signature on a proxied request and its
  signed principal claim (App Kit ``api-reference.md``, "Proxy Authentication" and
  "Signed principal claim").

Every host name is imported HERE and nowhere else in ``backend/``
(``tests/test_host_bridge.py`` pins that). A name the host does not provide is
recorded in :data:`HOST_GAPS`; :func:`missing` names them, and ``server.main``
refuses to start while any is missing, so a host without one of them never runs
this backend with a weaker fence than the built-in had. Code structure with no
policy (the loop-bound lock, the facade mirror, the tmp-pack reaper) is this
repository's own: ``backend/_loop_lock.py``, ``backend/_facade_mirror.py`` and
``backend/_tmp_packs.py``.
"""

from __future__ import annotations

import importlib
from types import ModuleType
from typing import Any

#: The backend SDK package.
BACKEND_SDK = "kiro_crew.apps.backend_sdk"

#: The proxy signature check.
PROXY_AUTH = "kiro_crew.apps.proxy_auth"

#: The App Kit seam level that publishes every backend SDK name this backend uses:
#: level 21 added ``replace_with_retry``, ``rename_with_retry``, ``restrict_to_owner``,
#: ``redact_local_paths``, ``WINDOWS_DEVICE_STEMS`` and
#: ``worktree_probe_failure_is_empty_scope``.
HOST_SDK_LEVEL = 21

#: The host modules and the names this backend uses from each.
HOST_NAMES: dict[str, tuple[str, ...]] = {
    BACKEND_SDK: (
        "FileTooLargeError",
        "GitHookScanError",
        "IS_WINDOWS",
        "SandboxUnavailableError",
        "WINDOWS_DEVICE_STEMS",
        "atomic_write",
        "audit_log",
        "contains_sensitive_path",
        "git_hook_disable_args_async",
        "is_link_or_junction",
        "is_sensitive_path",
        "read_bytes_nofollow",
        "redact_local_paths",
        "rename_with_retry",
        "replace_with_retry",
        "restrict_to_owner",
        "rmtree_force",
        "run_sandboxed_async",
        "scrub_outbound",
        "trusted_git_bin",
        "worktree_probe_failure_is_empty_scope",
    ),
    PROXY_AUTH: (
        "PRINCIPAL_OWNER_SESSION",
        "ProxyPrincipalReplayCache",
        "raw_request_target",
        "verify_proxy_principal_claim",
        "verify_proxy_request",
    ),
}

#: ``"module.name"`` for every host name that could not be imported, and the backend
#: SDK's level when it is below :data:`HOST_SDK_LEVEL`.
HOST_GAPS: list[str] = []


def _load(module: str) -> ModuleType | None:
    try:
        mod = importlib.import_module(module)
    except Exception:  # noqa: BLE001 - any import failure means "not provided"
        HOST_GAPS.extend(f"{module}.{name}" for name in HOST_NAMES[module])
        return None
    if module == BACKEND_SDK:
        level = getattr(mod, "SDK_LEVEL", None)
        if not isinstance(level, int) or isinstance(level, bool) or level < HOST_SDK_LEVEL:
            # A name an older host spells the same way may not be the control this
            # backend was written against, so the whole package counts as absent.
            HOST_GAPS.append(f"{module} at App Kit level {HOST_SDK_LEVEL} (it has {level!r})")
            return None
    for name in HOST_NAMES[module]:
        try:
            present = hasattr(mod, name)
        except Exception:  # noqa: BLE001 - a name whose binding fails is not provided
            present = False
        if not present:
            HOST_GAPS.append(f"{module}.{name}")
    return mod


class _Missing:
    """Stands in for a host module that is absent: every attribute use raises."""

    def __init__(self, module: str) -> None:
        self._module = module

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"the Kiro Crew host does not provide {self._module}.{name}")


def _module(name: str) -> Any:
    return _load(name) or _Missing(name)


sdk = _module("kiro_crew.apps.backend_sdk")
proxy_auth = _module("kiro_crew.apps.proxy_auth")


def missing() -> list[str]:
    """The host names this process could not import, sorted."""
    return sorted(HOST_GAPS)
