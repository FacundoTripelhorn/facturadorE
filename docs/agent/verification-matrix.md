# Verification matrix (agents)

Task-oriented guidance for **which checks to run** after a change. Read
[`repo-map.md`](repo-map.md) first to locate code; use this file to avoid
running the full suite when a narrower scope is enough.

For project constraints and the expected agent response format, see
[`AGENTS.md`](../../AGENTS.md).

---

## Default verification order

Run from the repo root. **Always use this order** when you need full
confidence (or before opening a PR):

| Step | Command | When required |
|------|---------|---------------|
| 1 | `just check` (ruff check, ruff format check, mypy; fix with `just fix`) | Any Python change |
| 2 | `just test` (pytest; needs `age` and `age-keygen` on the PATH) | Any behavior change |
| 3 | `just build` (Docker image) | `Dockerfile`, `docker-compose.yml` or `docker/entrypoint.sh` change |

`just doctor` is a full environment check: Python and `uv` versions,
`uv sync --locked`, then `just check` and `just test`.

CI runs the same recipes in `.github/workflows/ci.yml` (`check`, `test` and
`build` jobs), plus the shared `standards` job and the Windows and macOS
workflows.

Offline work without real ARCA credentials: tests use a test profile root
(`EnvironmentProfile.for_testing` and the fixtures in `tests/conftest.py`) and
the in-process ARCA fake. On Cursor Cloud the environment may already run
`uv sync` on boot.

**Docs-only changes** (markdown under `docs/`, `README.md`, `AGENTS.md`) do not
need lint, types, or tests unless you edited embedded commands or code samples.

---

## Narrow checks by task type

After the default trio passes (or when iterating quickly), prefer the **smallest
test file set** that covers your edit. Re-run the full default order before
finishing.

| Task type | Likely paths | Narrow verification |
|-----------|--------------|---------------------|
| REST API / invoice service | `facturador/api/`, `facturador/invoicing/service.py`, `facturador/invoicing/schemas.py` | `uv run pytest tests/test_api.py tests/test_authorize.py` |
| Localhost Host/Origin policy | `facturador/server/localhost_policy.py`, `facturador/app.py` | `uv run pytest tests/server/test_localhost_policy.py` |
| CSRF browser forms | `facturador/server/csrf.py`, `facturador/web/` | `uv run pytest tests/server/test_csrf.py tests/test_web.py` |
| ARCA clients (WSAA / WSFEX) | `facturador/arca/` | `uv run pytest tests/test_wsaa.py tests/test_wsfex.py` |
| HTMX / HTML UI | `facturador/web/` | `uv run pytest tests/test_web.py tests/test_estilos.py tests/test_update_check.py` |
| Styles | `facturador/web/static/app.css` | `uv run pytest tests/test_estilos.py`; compare before/after screenshots of the affected pages |
| PDF layout / QR | `facturador/pdf/` | `uv run pytest tests/test_pdf.py` (fpdf2, pure Python; nothing to install beyond `uv sync`) |
| Row ↔ SOAP mapping | `facturador/invoicing/mappers.py`, `facturador/constants.py` | `uv run pytest tests/invoicing/test_mappers.py tests/test_constants.py` |
| Bootstrap config / profiles | `facturador/runtime/config.py`, `facturador/runtime/profile.py` | `uv run pytest tests/runtime/test_config.py tests/runtime/test_profile.py` |
| Certificate pair / sealed CUIT | `facturador/certificates/` | `uv run pytest tests/certificates/ tests/runtime/test_setup.py tests/test_wsaa.py` |
| Setup state / onboarding guard | `facturador/runtime/setup.py`, `facturador/server/setup_guard.py`, `facturador/api/setup.py`, `facturador/app.py` | `uv run pytest tests/runtime/test_setup.py tests/runtime/test_config.py` |
| SQLite settings / emisor | `facturador/storage/emisor_settings.py`, `facturador/storage/repo/settings.py`, `facturador/storage/repo/emisores.py` | `uv run pytest tests/storage/test_emisor_settings.py` |
| Seed backup / restore + rebuild | `facturador/backup/seed_backup.py`, `facturador/backup/archive.py`, `facturador/backup/age_process.py`, `facturador/restore/from_seed.py`, `facturador/restore/new_pc.py`, `facturador/restore/reconstruct.py`, `facturador/restore/seed_import.py`, `facturador/launcher/restore_wizard.py` | `uv run pytest tests/backup/test_seed_backup.py tests/backup/test_archive.py tests/backup/test_age_process.py tests/restore/test_reconstruct.py tests/restore/test_new_pc.py` |
| S3 seed storage adapter | `facturador/backup/s3_seed.py`, `facturador/backup/aws_credentials.py` | `uv run pytest tests/backup/test_s3_seed.py tests/backup/test_s3_moto.py tests/backup/test_aws_credentials.py` |
| Seed backup trigger / retry | `facturador/backup/seed_backup_sync.py`, `facturador/api/backup.py`, `facturador/invoicing/service.py` | `uv run pytest tests/backup/test_seed_backup_sync.py` |
| Schema / migrations | `facturador/storage/schema.sql`, `facturador/storage/migrations/`, `facturador/storage/db.py` | `uv run pytest tests/storage/test_migrations.py` then full `uv run pytest` (many modules touch the DB) |
| Docker / launchers / profiles | `Dockerfile`, `docker-compose.yml`, `docker/`, `facturador/launcher/`, `facturador/runtime/profile.py`, `scripts/launch.*` | `uv run pytest tests/test_launcher.py tests/test_launcher_tema.py tests/test_launcher_progreso.py tests/test_launcher_ventanas.py tests/runtime/test_profile.py tests/runtime/test_profile_isolation.py` (the window tests skip without Tk or a display; run them under Xvfb with a Python that has Tk); `docker build -t facturador:ci .` if image/entrypoint changed |
| Windows exe packaging | `packaging/windows/`, `packaging/*` (shared: entry, icon, smoke, release), `facturador/launcher/frozen.py`, `facturador/runtime/bundle.py`, `.github/workflows/windows.yml` | `uv run pytest tests/test_launcher_frozen.py tests/test_launcher.py tests/test_packaging.py tests/test_make_icon.py`; the real build, the headless smoke and the installer check (install, upgrade, uninstall) only run on the Windows CI job; manual checklist in `docs/smoke-test.md` (common part and Windows section) |
| macOS app packaging | `packaging/macos/`, `packaging/*` (shared: entry, icon, smoke, release), `facturador/launcher/frozen.py`, `facturador/runtime/bundle.py`, `facturador/launcher/window.py` (Cmd+Q), `facturador/launcher/widgets.py`, `.github/workflows/macos.yml` | `uv run pytest tests/test_launcher_frozen.py tests/test_launcher_macos.py tests/test_packaging.py tests/test_make_icon.py`, plus `tests/test_launcher_ventanas.py` under Xvfb with a Python that has Tk; the real `.app` and `.dmg` build, the headless smoke and the `.dmg` check only run on the macOS CI job (Apple Silicon); Gatekeeper, the window, Cmd+Q and the PDF downloads in WebKit only on the owner's Mac with `docs/smoke-test.md` (common part and macOS section) |
| Import direction between layers | `pyproject.toml` (`banned-api`), any new import across `facturador/` packages | `uv run ruff check .`, `uv run pytest tests/test_import_boundaries.py tests/test_import_cycles.py` |
| Function limits (complexity, branches, statements) | `pyproject.toml` (`mccabe`, `pylint`, `per-file-ignores`), moving or splitting a file in that list | `uv run ruff check .`, `uv run pytest tests/test_complexity_rules.py` |
| Agent / design docs only | `docs/agent/`, `AGENTS.md`, `docs/design.md`, `docs/adr/` | None required; spot-check links and Mermaid diagrams |

**Lint/types scope:** `ruff` and `mypy` run on the whole tree; there is no
per-module narrow mode. After a focused edit, still run both once.

**Manual UI check** (optional, localhost only):
`uv run python -m facturador.launcher --env homo` opens a dedicated pywebview
window to `http://127.0.0.1:8399` (`--no-browser` skips it). Requires
certs on the Homologación profile; ARCA calls need a real homologación
certificate (see below). On Windows, WebView2 must be installed or the
launcher falls back to the system browser.

---

## ARCA in tests: always use fakes

Normal tests and CI **must not** call ARCA over the network. Integration with
WSAA/WSFEX is exercised in-process:

| Piece | Location | Role |
|-------|----------|------|
| WSFEX simulator | `tests/support/arca_fake.py` (`FakeArca`, `FakeWsaa`) | Stateful fake: numbering, authorize, param tables, failure modes |
| Shared fixtures | `tests/conftest.py` | Self-signed test cert, `TestClient`, `httpx.MockTransport(arca.handler)` |
| Injected clients | `WsfexClient(..., wsaa=FakeWsaa(), http=MockTransport(...))` | Keeps `facturador/arca/` code paths real without outbound HTTPS |

When adding or changing ARCA-related behavior:

- Extend `FakeArca` / fixtures — do **not** add live SOAP calls to `tests/`.
- Do **not** require real certificates in CI or in `uv run pytest`.
- Do **not** upload fiscal certs to GitHub Actions (see `docs/design.md` and
  `.github/workflows/ci.yml` comments).

Local **contract scripts** under `scripts/` (`get_ta.py`, `check_wsfex.py`,
`authorize_homo.py`) are operator tools, not part of the pytest suite.

---

## When real ARCA credentials are required

| Scenario | Real cert needed? | Notes |
|----------|-------------------|-------|
| `uv run pytest` / CI | **No** | Autosigned test pair + `FakeArca` |
| Client CRUD, params UI (offline) | **No** | Seed `arca_params` via `seed_params` in `tests/conftest.py` |
| `scripts/get_ta.py`, `scripts/check_wsfex.py` | **Yes** | WSASS-registered homologación cert authorized for `wsfex` |
| `scripts/authorize_homo.py` | **Yes** | End-to-end homologación invoice |
| Running the app: cotización, draft, authorize, health | **Yes** | Self-signed cert is rejected (`cms.cert.untrusted`) |
| Production invoicing | **Yes** | Production cert in the Producción profile `secrets/cert.{crt,key}` |

Real credentials live only under the active profile’s `secrets/` (mode 400/600),
never in the repo or CI. Missing or untrusted certs causing 5xx on ARCA-backed
endpoints is an **environment limitation**, not a test failure — see
`AGENTS.md` § Known environment limitations.

---

## Reporting verification results

Every agent task ends with a **Verification** section (`AGENTS.md`). Use the
status labels below so reviewers can scan results quickly. Report **every**
check that matters for the task — not only failures.

### Status labels

| Status | Meaning | When to use |
|--------|---------|-------------|
| **Passed** | Command ran; exit code 0 | `ruff`, `mypy`, `pytest`, `docker build`, manual check succeeded |
| **Failed** | Command ran; errors found | Include the command and a one-line summary of the failure |
| **Not run** | Deliberately omitted; no blocker | Docs-only change, out of scope, or full suite deferred with reason |
| **Skipped** | Would run but could not | No profile certs, no homologación cert |
| **Blocked** | External constraint prevents the check | Wrong repo access, CI secret unavailable, network policy |

For **Skipped** or **Blocked**, always add **why** and **residual risk** (what
might still be broken). For **Not run**, say whether the full default trio is
still pending before merge.

### What to include

1. **Which command** — exact invocation (e.g. `uv run pytest tests/test_web.py`,
   `just doctor`, `just build`).
2. **Status** — from the table above.
3. **Outcome** — pass count, error snippet, or skip reason.
4. **Residual risk** — only when Not run, Skipped, or Blocked (e.g. "schema
   change not covered by narrow tests; full `pytest` pending").

Do not claim "all tests pass" if you only ran a subset unless you name the
subset and note that the full suite was not executed.

### Examples

**Full default trio (behavior change):**

> **Verification**
> - `uv run ruff check .` — Passed
> - `uv run mypy` — Passed
> - `uv run pytest` — Passed (136 tests)
> - `docker build` — Not run (no Dockerfile changes)

**Narrow iteration (HTMX template):**

> **Verification**
> - `uv run ruff check .` — Passed
> - `uv run mypy` — Passed
> - `uv run pytest tests/test_web.py` — Passed (12 tests)
> - `uv run pytest` (full) — Not run; will run before merge
> - Manual browser check — Skipped (no Homologación profile certs)

**Docs-only:**

> **Verification**
> - `uv run ruff check .` — Not run (markdown only; no code or command samples changed)
> - `uv run pytest` — Not run (docs-only per verification matrix)

**ARCA contract script (operator, not pytest):**

> **Verification**
> - `uv run ruff check .` — Passed
> - `uv run mypy` — Passed
> - `uv run pytest` — Passed (136 tests)
> - `uv run python scripts/check_wsfex.py` — Passed (local homologación cert)
> - CI — N/A (contract scripts are local-only by design)

**Environment limitation (not a product bug):**

> **Verification**
> - `uv run pytest` — Passed (136 tests; uses `FakeArca`, no network)
> - Manual authorize in homologación — Blocked (self-signed cert rejected by WSAA;
>   see [`known-non-bugs.md`](known-non-bugs.md))

### PR description snippet

When opening a PR, a short verification block helps reviewers:

```markdown
## Verification

- [x] `uv run ruff check .`
- [x] `uv run ruff format --check .`
- [x] `uv run mypy`
- [x] `uv run pytest` (136 passed)
- [ ] `docker build` — not applicable
- [ ] Manual homologación — skipped (no WSASS cert in agent environment)
```

---

## Related reading

- [`AGENTS.md`](../../AGENTS.md) — standard commands, security rules, response format
- [`repo-map.md`](repo-map.md) — where code lives by task type
- [`known-non-bugs.md`](known-non-bugs.md) — environment limits often mistaken for bugs
- [`docs/design.md`](../design.md) — domain rules and CI/homologación policy
