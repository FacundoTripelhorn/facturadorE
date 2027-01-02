# Repository map (agents)

Curated navigation for **facturador**. Read this before broad `grep`/glob searches.
For commands and constraints, see [`AGENTS.md`](../../AGENTS.md). For which checks
to run by task type, see [`verification-matrix.md`](verification-matrix.md).

## High-level layout

```mermaid
flowchart TB
  subgraph docs["Documentation"]
    README["README.md<br/>overview, install, first steps"]
  end

  subgraph setup["Setup guides"]
    SETUP_H["docs/setup-homologacion.md"]
    SETUP_P["docs/setup-produccion.md"]
    DESIGN["docs/design.md<br/>architecture & domain rules"]
  end

  subgraph entry["Entry & config"]
    MAIN["facturador/__main__.py<br/>uvicorn bind"]
    PROF["facturador/runtime/profile.py<br/>EnvironmentProfile, ProfilePaths"]
    CFG["facturador/runtime/config.py<br/>load_config(profile)"]
    SETTINGS["facturador/storage/emisor_settings.py<br/>emisor, PV, backups (SQLite)"]
    CONST["facturador/constants.py"]
    SCHEMA["facturador/storage/schema.sql<br/>baseline v1"]
    MIG["facturador/storage/migrations/<br/>versioned runner"]
    DB["facturador/storage/db.py<br/>FK + migrate on connect"]
  end

  subgraph app["Application package (facturador/)"]
    APP["facturador/app.py<br/>FastAPI wiring"]
    SERVER["facturador/server/<br/>deps, CSRF, localhost, setup guard, page routes"]
    SVC["facturador/invoicing/service.py<br/>InvoiceService, state machine"]
    MAP["facturador/invoicing/mappers.py"]
    SCH["facturador/invoicing/schemas.py"]
    REPO["facturador/storage/repo/<br/>SQLite queries"]
    CERTS["facturador/certificates/<br/>validate, store, sealed CUIT"]
    ARCA["facturador/arca/<br/>WSAA + WSFEX SOAP"]
    WEB["facturador/web/<br/>Jinja + HTMX routes"]
    PDF["facturador/pdf/<br/>fpdf2 + QR"]
    BAK["facturador/backup/ · restore/<br/>seed, S3, machines · rebuild"]
  end

  subgraph ui["UI assets"]
    TPL["facturador/web/templates/"]
    STATIC["facturador/web/static/<br/>htmx.min.js, app.css"]
  end

  subgraph deploy["Docker & launchers"]
    DC["docker-compose.yml"]
    DKR["Dockerfile"]
    EP["docker/entrypoint.sh"]
    LAUNCH_PY["facturador/launcher/<br/>process supervisor"]
    LAUNCH["scripts/launch.cmd<br/>scripts/launch.command"]
    PKG["packaging/windows/<br/>PyInstaller exe + installer + smoke"]
    PKG_MAC["packaging/macos/<br/>PyInstaller .app + .dmg + smoke"]
  end

  subgraph scripts["Local ARCA scripts"]
    SCR["scripts/get_ta.py<br/>scripts/check_wsfex.py<br/>scripts/authorize_homo.py"]
  end

  subgraph tests_pkg["Tests"]
    CONF["tests/conftest.py<br/>fixtures, cert recipe, seed_params"]
    FAKE["tests/support/arca_fake.py<br/>in-process WSFEX simulator"]
    TAPI["tests/test_api.py"]
    TWEB["tests/test_web.py"]
    TWAA["tests/test_wsaa.py"]
    TWSF["tests/test_wsfex.py"]
    TPDF["tests/test_pdf.py"]
    TOTH["tests/test_*.py<br/>config, settings, mappers, backup, authorize"]
  end

  subgraph data["Runtime data (perfiles ocultos, no en el repo)"]
    SQLITE[("SQLite<br/>data/facturador.db")]
    SECRETS["secrets/cert.{crt,key}"]
    BOOT["FACTURADOR_HOME/.env<br/>bootstrap opcional"]
  end

  README --> DESIGN
  README --> SETUP_H
  README --> SETUP_P
  DESIGN --> APP
  MAIN --> APP
  LAUNCH_PY --> PROF
  PROF --> CFG
  CFG --> SECRETS
  CFG --> BOOT
  CFG --> ARCA
  ARCA --> CERTS
  CERTS --> SECRETS
  APP --> SVC
  APP --> WEB
  APP --> SERVER
  WEB --> SERVER
  SVC --> REPO
  SVC --> ARCA
  SVC --> MAP
  SVC --> SETTINGS
  REPO --> DB
  DB --> MIG
  MIG --> SCHEMA
  DB --> SQLITE
  SETTINGS --> SQLITE
  WEB --> TPL
  WEB --> STATIC
  WEB --> SVC
  PDF --> TPL
  SVC --> PDF
  DC --> DKR
  DKR --> EP
  LAUNCH --> DC
  CONF --> FAKE
  CONF --> APP
  FAKE --> ARCA
  TAPI --> APP
  TWEB --> WEB
  TWAA --> ARCA
  TWSF --> ARCA
  TPDF --> PDF
```

**Data flow (happy path):** UI or JSON API → `InvoiceService` → `storage/repo/` (SQLite) ↔ `arca/wsfex` (SOAP) → PDF on authorize.

**Environments:** one launcher, two hidden profiles (Homologación / Producción), one immutable environment per backend process (`docs/design.md`, §2.5, "Contrato de ambientes").

## Start here by task type

### API / routes

| What | Where |
|------|-------|
| App assembly, error mapping, router registration | `facturador/app.py` |
| HTTP plumbing shared by `api/` and `web/` (no imports of either) | `facturador/server/` |
| Localhost Host/Origin policy | `facturador/server/localhost_policy.py` |
| CSRF for browser forms | `facturador/server/csrf.py`, `facturador/web/templates/_csrf_field.html`, `csrf_error.html` |
| Production first-use confirmation | `facturador/runtime/production_ack.py`, `facturador/launcher/production_ack.py`, launcher `__main__.py` |

| Per-profile setup state + guard | `facturador/runtime/setup.py` (incl. `make_setup_state_provider`), `facturador/server/setup_guard.py`, `facturador/api/setup.py` |
| Shared `InvoiceService` dependency | `facturador/server/deps.py` |
| REST: invoices (create, authorize, list, PDF, ARCA peek) | `facturador/api/invoices.py` |
| REST: clients CRUD | `facturador/api/clients.py` |
| REST: ARCA param tables & cotización | `facturador/api/params.py` |
| REST: health + ARCA connectivity | `facturador/api/health.py` |
| REST: setup status (`GET /setup`) | `facturador/api/setup.py` |
| Request/response Pydantic models | `facturador/invoicing/schemas.py` |
| Domain logic, state machine, authorize lock | `facturador/invoicing/service.py` |
| Row ↔ WSFEX `Invoice` mapping | `facturador/invoicing/mappers.py` |
| Contract tests | `tests/test_api.py`, `tests/test_authorize.py` |
| Host/Origin policy | `tests/server/test_localhost_policy.py` |
| CSRF forms | `tests/server/test_csrf.py`, `tests/test_web.py` |
| Setup state / onboarding guard | `tests/runtime/test_setup.py` |

OpenAPI is served by FastAPI at `/docs` when the app is running.

### ARCA behavior

| What | Where |
|------|-------|
| WSAA: TRA, CMS sign, TA cache (`wsfex` / `wscdc`) | `facturador/arca/wsaa.py` |
| WSFEX: SOAP build/parse, `FEXAuthorize`, params | `facturador/arca/wsfex.py` |
| WSCDC: `ComprobanteConstatar` (botón Constatar) | `facturador/arca/wscdc.py`, UI `/constatacion` |
| Environment URLs (`homo` / `prod`) | `facturador/constants.py` (`WSAA_URLS`, `WSFEX_URLS`, `WSCDC_URLS`) |
| Profile roots & runtime paths | `facturador/runtime/profile.py` (`EnvironmentProfile`, `ProfilePaths`) |
| Boot: inject one environment, validate certs | `facturador/runtime/config.py` (`resolve_boot_profile`, `load_config`) |
| Domain rules & checklist | `docs/design.md` §1–2 |
| Distilled ARCA KB skill (portable) | [`skills/arca-kb/`](../../skills/arca-kb/) — endpoints, TA, methods, observed errors, gotchas, redacted captures |
| Gap vs error (WSFEX 1521) | [`docs/wsfex-gap-vs-error.md`](../wsfex-gap-vs-error.md) |
| In-process fake (no network) | `tests/support/arca_fake.py` |
| WSAA unit tests | `tests/test_wsaa.py` |
| WSFEX unit tests | `tests/test_wsfex.py` |
| Manual homologación checks (local only) | `scripts/get_ta.py`, `scripts/check_wsfex.py`, `scripts/authorize_homo.py` |

`InvoiceService.authorize()` serializes concurrent calls (`_AUTHORIZE_LOCK` in `invoicing/service.py`) because ARCA numbering is strictly sequential.

### UI / HTMX

| What | Where |
|------|-------|
| All HTML routes (thin handlers), one module per area | `facturador/web/routes/` (`emitir`, `facturas`, `constatacion`, `comprobantes`, `clientes`, `setup`, `diagnostico`, `configuracion`, `emisores`, `backups`, `avisos_arca`, `ambiente`, `orden_pago`) |
| Shared HTML plumbing: Jinja templates, filters, CSRF rejection page, cross-area helpers | `facturador/web/routes/_comun.py` |
| Page routes (`Pagina`), shared with the setup guard | `facturador/server/pages.py` |
| UI constants (badges, notice keys, tabs) | `facturador/web/view_constants.py` |
| Page templates | `facturador/web/templates/` |
| HTMX (vendored, no CDN) | `facturador/web/static/htmx.min.js` |
| Styles (single stylesheet: tokens, base, components, page tweaks; no `<style>` in templates) | `facturador/web/static/app.css` |
| Invoice flow partials | `_datos_factura.html`, `revisar.html`, `detalle.html` |
| Clients page | `clients.html` |
| Settings page: four tabs chosen by `?tab=` (`TabConfiguracion`: emisores, backup, maquinas, s3; unknown or missing falls back to emisores; each action redirects back to its tab with `url_configuracion`) | `configuracion.html` (shell and tab bar), `_configuracion_emisores.html`, `_configuracion_backup.html`, `_configuracion_maquinas.html`, `_configuracion_s3.html`, `tests/test_web_configuracion_tabs.py` |
| Invoice list (`?page=`, `?limit=` 10/25/50 with 10 default, keeps the `estado` tab) | `facturador/web/routes/comprobantes.py`, `comprobantes.html`, `_listado.html`, `tests/test_web_comprobantes.py` |
| Orden de pago del banco (menú Orden de pago → elegir cliente → tildar sus autorizadas → une Facturas E + invoices de la recaudadora con pypdf; nada subido se guarda) | `facturador/invoicing/payment_order.py` (nombres, normalización, unión), `InvoiceService.*orden_pago*` en `facturador/invoicing/service.py`, `facturador/web/routes/orden_pago.py` (pantalla `/orden-de-pago/nueva` y resultado), `facturador/server/upload_limit.py` (tope 413 + sin spool a disco), `orden_pago_nueva.html` (cliente + facturas), `orden_pago.html` (resultado), `_descarga_pdf.html` (también para `<form>`), `tests/invoicing/test_payment_order.py`, `tests/test_web_orden_pago.py` |
| Billing summary (Comprobantes → Resumen: authorized totals per month, client and currency, server-side SVG chart) | `facturador/invoicing/resumen.py`, `facturador/web/grafico.py`, `resumen.html`, `_vistas_comprobantes.html`, `tests/invoicing/test_resumen.py` |
| Base layout | `base.html`, `home.html` |
| Frontend tests | `tests/test_web.py` |
| Style guard (no `<style>`, no colors outside tokens) | `tests/test_estilos.py` |

UI routes use the prefix `/ui/…` for mutating POSTs (Post/Redirect/Get). Domain errors render in partials, not via the JSON exception handlers in `app.py`.

### PDF

| What | Where |
|------|-------|
| PDF renderer v1 (fpdf2 layout) + cache helper | `facturador/pdf/render.py` |
| Versioned renderer registry | `facturador/pdf/registry.py` |
| QR payload (RG 4892) | `facturador/pdf/qr.py` |
| Embedded font (Liberation Sans, SIL OFL) | `facturador/pdf/fonts/` |
| PDF download route (API) | `facturador/api/invoices.py` (`GET …/pdf`) |
| Layout spec & field mapping | `docs/design.md` §0.1 |
| PDF tests | `tests/test_pdf.py` |

Generated PDFs are an optional local cache under the active profile's
`data/pdfs/` (`ProfilePaths.pdf_dir`). Missing cache regenerates from the
invoice snapshot via the renderer selected by `pdf_render_version`; normal
backups exclude `data/pdfs/`.

### Emisor entity / multi-emisor

Use this section for work on **alta de emisores** (each emisor with its own
puntos de venta). Emisores are **local to the active profile** (design.md §2.5): the DB belongs to one environment, so there is no per-emisor
environment selector in the API/UI. Do not grep the whole tree — the
split between `emisores` and global backup `settings` is easy to miss.

| What | Where |
|------|-------|
| `Emisor` dataclass, load/save orchestration | `facturador/storage/emisor_settings.py` |
| SQLite `emisores` table (CRUD; `ambiente` seal only) | `facturador/storage/repo/emisores.py` |
| Active emisor (`active_emisor_id` in settings) | `facturador/storage/emisor_settings.py`, `facturador/storage/repo/settings.py` |
| Global backup bucket/prefix (`settings` table) | `facturador/storage/repo/settings.py` |
| Schema (`emisores`, `settings`) | `facturador/storage/schema.sql` (baseline v1) |
| Schema migrations + FK pragma | `facturador/storage/migrations/`, `facturador/storage/db.py` |
| Migration / integrity tests | `tests/storage/test_migrations.py` |
| Config UI | `facturador/web/routes/configuracion.py` (page), `emisores.py`, `backups.py` (actions), `configuracion.html` and its `_configuracion_*.html` tab partials |
| Runtime emisor resolution | `facturador/invoicing/service.py` / `load_settings(conn)` |
| Tests | `tests/storage/test_emisor_settings.py` |

**Current behavior (not a bug):**

- The schema allows **several emisores per profile**; runtime uses the explicit
  **active** emisor (`active_emisor_id`). Without a selection there is no
  operative emisor.
- `/configuracion` manages emisores in the **current profile only**; environment
  is read-only context (badge / profile), not a form field.
- Invoicing uses the **first** value in `puntos_venta` (`Emisor.punto_venta`).
- S3 backup config is **global to the profile** (not per emisor).

**Still open:** richer UI to register multiple emisores and choose
which one operates; PV selection when more than one is enabled. See
[`known-non-bugs.md`](known-non-bugs.md) § Multi-emisor schema vs selection UI.

### Config / Docker / launchers / secrets

| What | Where |
|------|-------|
| Profile roots & all runtime paths | `facturador/runtime/profile.py` |
| Boot config from one profile | `facturador/runtime/config.py` |
| Optional bootstrap `.env` | `<FACTURADOR_HOME>/.env` (port / explicit `ARCA_ENV` for non-launcher entrypoints) |
| Cert/key pair (manual, gitignored) | Profile `secrets/cert.{crt,key}` via `ProfilePaths` |
| Validate the pair, read its metadata | `facturador/certificates/certificate.py` (`validate_certificate_pair`, `load_certificate_metadata`) |
| Write the pair atomically, read it under the same lock | `facturador/certificates/store.py` (`store_certificate_pair`, `read_live_certificate_pair`) |
| Sealed CUIT of the profile | `facturador/certificates/fiscal_identity.py` |
| Certificate tests | `tests/certificates/test_certificate.py`, `tests/certificates/test_fiscal_identity.py` |
| Whether the process is the exe, its resources and build version | `facturador/runtime/bundle.py` (read by `launcher/frozen.py` and `app_version.py`) |
| Domain config (emisor, PV, S3 backup) | Profile SQLite `settings` + `emisores` — see § Emisor entity above |
| Constants & ARCA codes | `facturador/constants.py` |
| Docker image & localhost bind | `Dockerfile`, `docker-compose.yml` |
| Container entrypoint (profile normalize + secrets copy) | `docker/entrypoint.sh` |
| Process supervisor + chooser | `facturador/launcher/` |
| Environment change request (written by the UI, read by the launcher) | `facturador/runtime/switch.py` |
| Launcher windows (one Tk window from the chooser until the app opens; theme from `app.css` tokens, Tk + Pillow) | `facturador/launcher/theme.py`, `widgets.py` (the shared window and its views), `chooser.py`, `production_ack.py`, `progress.py` (start/stop in a worker thread, cancel without orphans), `failure_window.py`, `fallback_window.py` (notice shown before falling back to the system browser when the native window cannot open), `last_environment.py`; brand SVG renderer shared with the exe icon: `facturador/marca.py` |
| Double-click Docker helpers | `scripts/launch.cmd`, `scripts/launch.command` |
| Windows exe (primary Windows path) | `packaging/windows/` (spec, `build.ps1`, Inno Setup installer `FacturadorE.iss`, CI smoke adapter `smoke_ci.py`, CI installer check `installer_ci.py`), `facturador/launcher/frozen.py` (exe entry: backend mode, log, bundled age and its per-OS names), `.github/workflows/windows.yml` (build, smoke, installer check, Release of the installer on `v*`) |
| macOS app (primary macOS path, Apple Silicon) | `packaging/macos/` (spec, `build.sh` with pinned age, CI smoke adapter `smoke_ci.py` with the `.dmg` check), `facturador/launcher/window.py` (Cmd+Q closes the window instead of quitting), `facturador/launcher/widgets.py` (Cmd+Q in the Tk views), `.github/workflows/macos.yml` (build, smoke, `.dmg` artifact, Release on `v*`) |
| Packaging shared by Windows and macOS | `packaging/entry.py` (PyInstaller entry), `packaging/make_icon.py` + `icono_16.txt` (`.ico` and `.icns` from the brand SVG), `packaging/smoke_common.py` (headless smoke checks), `packaging/release.sh` (create the Release or add to it), `facturador/launcher/plataforma.py` (`Platform`), `tests/test_packaging.py`, `tests/test_make_icon.py` |
| Encrypted seed backup | `facturador/backup/seed_backup.py`, `facturador/backup/archive.py`, `facturador/backup/age_process.py` (`age` / `age-keygen` with no console window on Windows) |
| S3 seed adapter (`seed.age` + `recipients.txt`) | `facturador/backup/s3_seed.py`, `tests/backup/test_s3_seed.py` |
| Profile diagnostics page | `facturador/runtime/diagnostics.py`, `facturador/app_version.py` (installed tag, also the footer), `facturador/update_check.py` (published version, only when Diagnóstico asks), `facturador/web/templates/diagnostico.html`, `tests/runtime/test_diagnostics.py`, `tests/test_update_check.py` |
| Seed backup trigger / retry state | `facturador/backup/seed_backup_sync.py`, `facturador/api/backup.py`, `tests/backup/test_seed_backup_sync.py` |
| Configuración → Backups: this machine's age identity (`<app-data>/age/key.txt`, private part never read), recovery key (generated in memory, private half shown once and never stored; public half in `recipients.txt` as `# Recuperación`), machines with access (`recipients.txt` add/remove keeping comments), "Hacer backup ahora" | `facturador/backup/age_identity.py`, `facturador/backup/age_process.py` (no console window on Windows), `facturador/backup/machines.py`, `facturador/backup/access.py`, `facturador/invoicing/service.py`, `facturador/web/routes/backups.py`, `facturador/web/routes/configuracion.py`, `configuracion.html` and `_configuracion_backup.html` / `_configuracion_maquinas.html` / `_configuracion_s3.html`, `tests/backup/test_machines.py`, `tests/backup/test_age_process.py`, `tests/test_web_configuracion_tabs.py` |
| Rebuild from ARCA / catch-up | `facturador/restore/reconstruct.py`, `facturador/restore/seed_import.py`, `facturador/restore/from_seed.py`, `facturador/restore/new_pc.py` (config sin certificado; el registro, al cargar el certificado), `facturador/launcher/restore_flow.py`, `facturador/launcher/restore_wizard.py`, `facturador/api/registry.py` |
| Gap vs error (WSFEX 1521) | [`docs/wsfex-gap-vs-error.md`](../wsfex-gap-vs-error.md) |
| Restore CLI (seed + rebuild) | `facturador/restore/__main__.py` → `facturador/restore/from_seed.py` (`python -m facturador.restore`) |
| Homologación setup walkthrough | `docs/setup-homologacion.md` |
| Production setup walkthrough | `docs/setup-produccion.md` |
| Installed Windows app: S3 backup, restore, add and retire a PC | `docs/backups-y-pcs.md` |
| Config / profile tests | `tests/runtime/test_config.py`, `tests/runtime/test_profile.py`, `tests/storage/test_emisor_settings.py` |
| Launcher + isolation tests | `tests/test_launcher.py`, `tests/runtime/test_profile_isolation.py` |

Never commit secrets. Key files must stay mode 400/600.

**Launcher supervisor:**
`python -m facturador.launcher` (optionally `--env homo|prod`) shows the
Homologación/Producción chooser unless `--env` is passed, resolves the hidden
profile, takes a per-profile lock (`ProfilePaths.launcher_lock`), starts
`python -m facturador` with that single `ARCA_ENV`, waits for `GET /health`,
opens a **native pywebview window** (`facturador/launcher/window.py`) to the
loopback URL when ready (fallback: a notice window, then the system browser;
`--no-browser` skips UI),
and stops the child when the window closes or on Ctrl+C without orphaning it.
A second launch against the same profile reuses a healthy session (reopens the
UI) or fails with a clear message; stale lock files without a live flock do not
block startup. Startup failures from the chooser return to the chooser.
**Cambiar ambiente**: the UI writes a request file under the current
profile; the native window is interrupted so the launcher can show the chooser
while the backend is still running (cancel keeps it); confirming another
environment stops the current backend before starting the target profile (no
in-process hot-switch).

### Tests

| What | Where |
|------|-------|
| Shared fixtures (cert, app, fake ARCA, `seed_params`) | `tests/conftest.py` |
| WSFEX in-process simulator | `tests/support/arca_fake.py` |
| API contract | `tests/test_api.py` |
| Authorize / state machine | `tests/test_authorize.py` |
| Web / HTMX flows | `tests/test_web.py` |
| CSS guard | `tests/test_estilos.py` |
| WSAA | `tests/test_wsaa.py` |
| WSFEX client | `tests/test_wsfex.py` |
| PDF | `tests/test_pdf.py` |
| Profiles / isolation | `tests/runtime/test_profile.py`, `tests/runtime/test_profile_isolation.py` |
| Schema migrations / FK integrity | `tests/storage/test_migrations.py` |
| Launcher | `tests/test_launcher.py` |
| Mappers, constants, backup | `tests/invoicing/test_mappers.py`, `tests/test_constants.py`, `tests/backup/test_archive.py` |
| Module name guard (no repeated file names in `facturador/` except the same feature across `api/`, `storage/repo/`, `web/routes/`; known repeats listed) | `tests/test_module_names.py` |
| Import direction guard (ruff `TID251`: nothing below the HTTP and launcher layers imports `app`, `api`, `web`, `server` or `launcher`) | `pyproject.toml` (`banned-api`, `per-file-ignores`), `tests/test_import_boundaries.py` |
| Import cycle guard (no cycles among the modules of `runtime/`, `storage/`, `certificates/`, `backup/`, `restore/` and `invoicing/`, deferred imports included) | `tests/test_import_cycles.py` |
| Function limits guard (ruff `C901`, `PLR0912`, `PLR0915` at the values of `thresholds.md`; the files already over them listed in `per-file-ignores`, a list that only shrinks) | `pyproject.toml` (`mccabe`, `pylint`, `per-file-ignores`), `tests/test_complexity_rules.py` |

Run from repo root: `uv run pytest`. CI mirrors lint/types/tests in `.github/workflows/ci.yml`.

## Related reading

- [`AGENTS.md`](../../AGENTS.md) — agent contract, commands, security rules
- [`docs/design.md`](../design.md) — authoritative architecture reference
- [`README.md`](../../README.md) — user-facing overview (one app, two environments)
- [`docs/instalacion.md`](../instalacion.md) — installed app on Windows and macOS: data, updates, the browser fallback
