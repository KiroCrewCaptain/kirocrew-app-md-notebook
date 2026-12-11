# Porting notes: built-in → external app

This repository was ported from Kiro Crew's built-in Notes app as it stands at
the head of [kirodotdev/KiroCrew#36365](https://github.com/kirodotdev/KiroCrew/pull/36365)
(`9c5ecb203b`, which carries #36327 and #36346 under it), and is kept in step
with that pull request's later head `f38999c0e3` and with Kiro Crew main up to
`f88806df43`, whose changes to the copied files are a test comment, the sort
menu's `aria-expanded` (kirodotdev/KiroCrew#37851) and a note read that drops a
UTF-8 BOM (kirodotdev/KiroCrew#37847), each carried here with its test. Every
later change to the copied files is carried too: the Windows git lookup that
skips the drive-less POSIX folders (kirodotdev/KiroCrew#40914), the reap of the
`tmp_pack_*` files a killed sync fetch leaves (kirodotdev/KiroCrew#44275), and
the busy controls that keep keyboard focus (kirodotdev/KiroCrew#44898). The
copied files are the
backend at
`src/kiro_crew/apps/builtins/md_notebook/`, its dashboard page at
`website/src/apps/md-notebook/`, its store art at
`website/public/app-assets/md-notebook/`, and its tests: the two under the
app's own `tests/`, the eight `test/test_md_notebook*.py` suites about the
app's backend (with their helpers `md_notebook_helpers.py`,
`git_maintenance_helpers.py` and `windows_sim.py`), and the sixteen frontend
suites under `website/src/test/` and `website/src/apps/md-notebook/` that test
the page.

That head is the one where Notes keeps its state in `apps/md-notebook/data/state/`,
masked by its own `credentialMasks` entry, rather than in a directory core
handed it by name. That is what makes an external copy possible: everything the
built-in needs from the sandbox is now declared in its manifest.

"Gap" below means something the built-in gets from Kiro Crew that an external
app has no public way to get today. Each gap is a Kiro Crew change, not a change
here.

## What carried over unchanged

- `app.json` `name` (`md-notebook`), `version` (the built-in's `1.0.0`, raised
  to `1.0.1` for the first release Kiro Crew pins, to `1.0.2` for the two
  fixes above, to `1.0.3` for the backend's move onto the public backend
  SDK, to `1.0.4` for the bundle's `process.env.NODE_ENV` define, to `1.0.5`
  for the owner check on the gateway's signed principal claim and to `1.0.6`
  for the `minKiroCrewVersion` its App Kit level needs, and only ever raised), `permissions`
  (`/apps/md-notebook/api`, `/api/knowledge`), `credentialMasks` (`state/`),
  `platform`, `defaultEnabled` (`false`), every display field, `useCases` and
  `configuration`. `tests/test_manifest_contract.py` compares them with the
  built-in's manifest (`tests/fixtures/builtin-app.json`), because adoption
  refuses a manifest that would widen a grant or force the app off.
- Where the data lives: the token, the vault registry and the sync settings in
  `<data home>/apps/md-notebook/data/state/`, clones in
  `<data home>/workspace/md-notebook/vaults/`. An adopted install finds all of
  it where it already is.
- The backend's process model: an aiohttp server the gateway spawns and
  reverse-proxies at `/apps/md-notebook/api/*`, bound to `127.0.0.1`, with
  `port: "auto"`, `healthCheck: "/health"` and the gateway's HMAC check on every
  other route. Every route, its validation and response shape, the git
  operations and their hardening (config-hook neutralizing, the remote and
  git-dir pins, the planted-link refusals), the save guard, the note index,
  search and the auto-sync loop are the built-in's modules line for line:
  `diff` against them shows only the host bridge, the import paths, the
  script launch at the top of `server.py`, a few comments that named the
  built-in's paths, and the backend rows of the table below.
- The page's markup, styles (`ui/src/styles.ts`), keyboard shortcuts and
  behaviour, including every saved preference key in `LS`
  (`ui/src/constants.ts`, pinned against `tests/fixtures/builtin-constants.ts`),
  so an existing user's panel, sort, view and last open note come back.

## What changed, and why

| Built-in | Here | Why |
|---|---|---|
| `"backend": {"entryPoint": "kiro_crew.apps.builtins.md_notebook.server"}` | `"entryPoint": "backend/server.py"` | A module-style entry resolves only inside the Kiro Crew package. A file entry inside the app's own tree is the external form. `server.py` puts the app root on `sys.path` when run as a script, so its siblings import as `backend.*`. |
| `from kiro_crew... import ...` in five modules | One host bridge (`backend/_host.py`) over two PUBLIC host modules | See [Host bridge](#host-bridge-public-kiro-crew-modules). |
| The state directory from `kiro_crew.md_notebook_state.default_app_state_dir()` | `server_store._app_state_dir()`: `<KIROCREW_HOME>/apps/md-notebook/data/state` | The same path, computed here from the `KIROCREW_HOME` the gateway sets on every backend. `md_notebook_state` is core's own module (the moves of older layouts into that directory), not something a backend should import. |
| `sel().log_api_access(caller="md-notebook", operation="md_notebook.settings.autoSync", ...)` | The backend SDK's `audit_log()`: `record_or_raise("settings.autoSync", ...)` for an enable, `record(...)` for a disable and for a proxy-signature refusal | The row is written as the app the gateway named: caller `app:md-notebook`, operation `md-notebook.settings.autoSync`, source `app`. |
| The facade module's canonical name `kiro_crew.apps.builtins.md_notebook.server`, its logger and `ApiError.__module__` | `backend.server` | The dotted name this tree imports under. |
| `iconUrl` / `heroImage*` as absolute `/app-assets/...` SVGs | `iconPath` / `heroImage*` / `screenshots` as repo-relative PNGs under `assets/` | A registry app's art is repo-relative, and the catalog's publish step refuses SVG for a non-builtin source. The PNGs were rendered from the built-in SVGs (the icon at 512×512 on an opaque tile with its `--ico-a` / `--ico-b` tokens resolved to fixed green tones; heroes at 1200×675; detail banners at 1200×288). The SVGs are kept beside them. The store screenshot is the README's light hero. |
| `ui.pages` `[{"route": "/md-notebook", "icon": "NotebookPen"}]`, page compiled into the dashboard | `ui.entry: "dist/index.mjs"` (a committed ESM bundle built from `ui/src/`), `ui.pages` `[{"route": "/apps/md-notebook", "label": "Notes"}]`, no `icon` | An installed app ships its page as a bundle AppHost loads. The legacy `/md-notebook` route and glyph of an ADOPTED record come from Kiro Crew's adoption pin, never from this manifest. |
| App Store copy keys in the dashboard catalogs (`apps.mdNotebook.manifest.*`) | `l10n` block in `app.json`, one entry per shipped non-English locale | The listing copy travels with the app. It is the `apps.mdNotebook.manifest` subtree of `ui/i18n/<locale>.json`, kept equal by a test. |
| `features: []` | absent | Empty; the field means nothing for an installed app. |
| No `minKiroCrewVersion` | `"minKiroCrewVersion": "0.15.0"` (since 1.0.6; `0.13.0` before) | The first stable Kiro Crew release with App Kit level 21, which `backend/_host.py` needs (`HOST_SDK_LEVEL`); 0.14.x ships level 20, and there the backend refuses to start. `0.13.0` was the first whose `credentialMasks` accepts a directory entry (`state/`, #36346). |

## Host bridge: public Kiro Crew modules

The backend runs under the gateway's own interpreter (this app has no
`requirements.txt`, so no app venv is made), so it uses the host's own security
controls instead of copies that would drift from the policy every other Kiro Crew
surface enforces. It reaches two host modules, both public, and nothing else:
the backend SDK (`kiro_crew.apps.backend_sdk`, App Kit `api-reference.md`,
"Backend SDK"), at App Kit level 21, and the proxy signature check
(`kiro_crew.apps.proxy_auth`, "Proxy Authentication" and "Signed principal
claim"). Every name is imported in
`backend/_host.py` and nowhere else; a name the host lacks, or a backend SDK below
level 21, is recorded, and `server.py` refuses to start (naming them) rather than
run with a weaker fence. `tests/test_host_bridge.py` pins that, and that the
gateway's launch serves `/health`.

| Host module | Names | Use |
|---|---|---|
| `kiro_crew.apps.proxy_auth` | `verify_proxy_request`, `raw_request_target` | The gateway's signature on every proxied request |
| | `verify_proxy_principal_claim`, `ProxyPrincipalReplayCache`, `PRINCIPAL_OWNER_SESSION` | The gateway's signed principal claim (`backend.signedPrincipal`): every route but the health probes serves only an `owner-session` claim that verifies for that exact request, and answers 403 `owner_required` otherwise |
| `kiro_crew.apps.backend_sdk` | `scrub_outbound`, `redact_local_paths` | Error text redaction (credentials and exfiltration URLs, then host paths); a text either pass cannot finish is withheld |
| | `is_sensitive_path`, `contains_sensitive_path` | The credential fence on attach and clone paths, both directions |
| | `read_bytes_nofollow`, `FileTooLargeError` | Every note read: the sensitive-path gate, no link at the final name, the opened descriptor checked, and no hardlinked or non-regular file |
| | `run_sandboxed_async`, `SandboxUnavailableError`, `git_hook_disable_args_async`, `GitHookScanError`, `trusted_git_bin` | Every git call: the vault's config-defined hooks turned off by name (listed by a sandboxed git), then git itself started through the gateway's sandbox chokepoint. `trusted_git_bin` is asked first for git's location, before this app's own fixed install roots |
| | `worktree_probe_failure_is_empty_scope` | Reads a failed worktree probe the way the host does |
| | `atomic_write`, `restrict_to_owner` | State publishes (owner-only, refused when that cannot be applied, and refused through a planted link); the token re-locked when it is read |
| | `replace_with_retry`, `rename_with_retry` | Note saves and moves, with the Windows sharing-violation retry |
| | `IS_WINDOWS`, `is_link_or_junction`, `rmtree_force` | The host's cross-platform link and delete helpers |
| | `WINDOWS_DEVICE_STEMS` | Reserved Windows names a new note may not take |
| | `audit_log` | The security event log, written as the app the gateway named (critical for the auto-sync switch) |

Three helpers the built-in imported from the host are code structure with no
policy, so this repository carries its own copy of each instead
(`backend/_loop_lock.py`, `backend/_facade_mirror.py`, `backend/_tmp_packs.py`,
each from the Kiro Crew commit its header names): the per-loop locks the save
path serializes on, the patch-reaching facade `server.py` is over its four owner
modules, and the reaper of the `tmp_pack_*` files a killed vault fetch leaves.
The data home is the `KIROCREW_HOME` the gateway sets on every backend.

Three behaviours are stricter than the built-in's. A note that is a hardlink, or
not a regular file, reads as refused (access denied), where the built-in's read
admitted a hardlink. A state file whose owner-only lockdown cannot be applied is
not written, where the built-in warned and wrote it. And git gets the environment
the gateway's chokepoint scrubs for every sandboxed child, which drops
`SSH_AUTH_SOCK`: a backend the gateway runs inside its sandbox never had the
variable, but one it runs unconfined (Windows, or an operator who opted into an
unconfined run) did, so an `ssh://` vault that authenticates only through an
ssh-agent socket no longer syncs there; a key file still works. An
`MD_NOTEBOOK_GIT_BIN` override must be an absolute path to a file called `git`
(`git.exe`), because the hook check runs git by name from that folder. On Windows
the trusted git's folder is put at the front of the backend's own PATH, since
Windows looks a child up on the parent's PATH, and git now runs in the backend's
console process group instead of one of its own (`CREATE_NEW_PROCESS_GROUP`), which
the backend SDK's spawn does not set. The gateway starts the backend in a group of
its own, which turns Ctrl+C off for the backend and everything it starts, git
included, so a Ctrl+C in a console the gateway shares still does not reach git;
Ctrl+Break reaches every process on that console, as it did before.

## Page: dashboard modules the bundle cannot import

| Built-in import | Here |
|---|---|
| `components/Clickable`, `components/ErrorNotice` | The same components from `@kirocrew/app-sdk/ui` |
| `hooks/useImeGuard`, `i18n/format.compareText`, `i18n/format.fmtNumber` | The SDK's |
| `i18n/t.i18nT`, `react-i18next` `Trans` | `ui/src/host/i18n.ts` over the bundled catalogs in `ui/i18n/` and the SDK's `activeLocale`; `ui/src/host/Trans.tsx` |
| `i18n/format.fmtDateFields` | `ui/src/host/format.ts`, over the SDK's `activeLocale` |
| `hooks/useIsMobile`, `components/icons/panels`, `components/destinationVars`, `utils/urlTransform`, `api/helpers.sanitize` | Copied into `ui/src/host/` (react-markdown's `defaultUrlTransform` restated, see NOTICE) |
| `components/BrandIcon.GithubIcon` | `ui/src/host/BrandIcon.tsx` with the same mark, inlined |
| `components/ReadingWidthToggle` | `ui/src/host/ReadingWidthToggle.tsx`, its tooltip a native `title` (the host's `HoverTip` is not an App Kit surface) |
| `utils/highlightClient` and its worker | `ui/src/host/highlightClient.ts` with the worker inlined into the bundle (a `blob:` worker; the dashboard's `worker-src` allows it) and the dashboard's core language set |
| `import('mermaid')` (a dashboard chunk) | `ui/src/host/mermaidRuntime.ts` loads the dashboard's `/vendor/mermaid.min.js` on the first diagram |
| `api/edgeAuthChallenge`, `api/apiError` | `ui/src/host/edgeAuthChallenge.ts` (the two names the page uses) |
| `framer-motion` | Bundled |

The page keeps the built-in's own `fetch` calls (to its backend through the
gateway proxy, to `/api/knowledge` for the Knowledge toggle, and to the
dashboard's `/api/file-raw` for note images) rather than the SDK's scoped
client: the stale-backend and sign-in-proxy messages read the raw status,
headers and body, which the scoped client does not expose. Every path it calls
is pinned by `tests/test_manifest_contract.py`.

## Remaining gaps

1. **The state moves are core's.** Older installs kept the token, registry and
   settings in `<data home>/md-notebook-staging/` (and before that in
   `workspace/md-notebook/`). Core's `md_notebook_state` moves them into
   `apps/md-notebook/data/state/` in two steps. Spawn prep runs only the first
   (the bare `workspace/md-notebook/` names into `md-notebook-staging/`). The
   second, into this app's `data/state/`, runs only in the gateway and waits
   while a sandbox of an older build is alive. On a core build without
   kirodotdev/KiroCrew#37464 that second step ran only from the SHIPPED
   backend's start, so an adopted backend got neither the move nor the wait.
   On a host where it had not sealed (Notes disabled at the upgrade, or an
   older sandbox alive), the adopted backend would open an empty `data/state/`,
   and nothing would retry. #37464 closes this in core, with no app id in the
   adoption code: APPLY holds the swap until the move has sealed and runs it
   whether or not the app is enabled; a record adopted under pin trust gets the
   move at every boot; and the backend spawn waits for it for that record too.
   Nothing changes in this repository, but md-notebook must not be pinned on a
   core build without #37464.
2. **Core still names Notes, by design.** `md_notebook_state` and the masks of
   the old locations (`sandbox_leaves.py`, `sandbox_precreate.py`,
   `sandbox_staging.py`, `security/paths_lists.py`) stay in Kiro Crew: they
   move and fence state that core itself once owned. Everything else that names
   the app there (its wheel copy, the shipped backend's `-I` launch in
   `apps/backend.py`, `components/appstore/appManifest.ts`'s catalog keys) goes
   with the wheel copy, in Kiro Crew, not here.
3. **U1. Images in notes still use the dashboard's `/api/file-raw`.** It is not
   in `permissions.api` and not an App Kit surface; the built-in relied on it
   too. A renamed route breaks note images (the alt text shows).
4. **U2. Code highlighting knows only the dashboard's core languages.** A
   language an edition contributes to the dashboard is shown as plain text.
5. **U3. Mermaid comes from the dashboard's `/vendor/mermaid.min.js`.** A host
   that stops serving it shows the diagram's source, as a failed render does.
6. **U4. The sign-in-proxy refusal is retried.** The dashboard throws its own
   shared error class there, which its query client recognises and stops
   retrying; a bundle cannot construct that class, so React Query may retry the
   refusal a few times before showing it.
7. **U5. `{{productName}}` is always "Kiro Crew".** An edition's renamed product
   is not exposed to a bundle.

## Tests

- `tests/`: the eight backend suites and the app's two own suites, run against
  the pinned Kiro Crew (`tests/requirements.txt`). Apart from the import path,
  they patch the bridge's names where the built-in's patched a private module
  (the note read, the sensitive-path checks, the audit writer, the platform
  flag through `md_notebook_helpers.set_windows`), and the git boundary tests
  drive the backend SDK's sandboxed spawn. `tests/conftest.py` is the subset of
  Kiro Crew's test floor they need (data home, app name and security log pinned
  per run, the floor's own `MonkeyPatch`, `requires_symlinks`, and every
  sandboxed spawn on the gateway's permitted no-backend path, since a real host
  runs the backend inside the gateway's sandbox instead of building one per git
  call). Not ported:
  `test/test_server_md_notebook_facade.py`, which holds the facade to Kiro
  Crew's repository-wide facade-mirror scan; `test_md_notebook_state.py`,
  `test_md_notebook_real_sandbox.py` and `test_sandbox_md_notebook_carveout.py`,
  which test core's state moves and sandbox (their few backend-side cases moved
  here with the built-in copy's deletion, below).
- `ui/tests/`: the sixteen frontend suites, with imports pointed at `ui/src/`.
  Four changed: the Mermaid suite stubs `host/mermaidRuntime` instead of the
  `mermaid` package (and its fragment reference rides on an `<a>`, because
  DOMPurify drops `<use>` itself); the API suite's sign-in-proxy case asserts
  this app's error class (gap U4); the Settings suite switches language
  through the SDK stub; and the Settings focus suite's shortcut fixture has
  the full `Shortcut` shape.
- `tests/test_manifest_contract.py`, `tests/test_host_bridge.py` and
  `ui/tests/catalogs.test.ts` are new: what adoption needs from this tree, the
  bridge, and the bundled catalogs.
- Ported with the built-in copy's deletion from Kiro Crew's own suite, where they
  exercised the copy: `tests/test_server_host.py` (the file manager, reveal and
  folder chooser), `tests/test_md_notebook_git_hooks.py` (config-defined git
  hooks never run), `tests/test_md_notebook_held_files.py` (Windows delete and
  move over a held file), `tests/test_md_notebook_git_tree_removal.py` (a refused
  clone leaves no read-only checkout) and `tests/test_md_notebook_state_writers.py`
  (the state writers stage inside the masked directory).
