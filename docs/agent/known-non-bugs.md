# Known non-bugs (agents)

Intentional behaviors and environment limitations that agents often misdiagnose
as product bugs. **Do not “fix” these unless the task explicitly changes
product design** (see [`docs/design.md`](../design.md)).

This document is **not** a blanket excuse for failures. If behavior contradicts
[`docs/design.md`](../design.md), tests, or the acceptance criteria of the task
at hand, treat it as a real bug.

For commands, constraints, and the expected agent response format, see
[`AGENTS.md`](../../AGENTS.md). For architecture diagrams, see
[`architecture-graphs.md`](architecture-graphs.md). Environment/profile
contract: [`docs/design.md`](../design.md), §2.5, "Contrato de ambientes".

---

## Localhost-only binding (native / uvicorn)

**Symptom:** The app listens on `127.0.0.1` only; it is unreachable from other
hosts on the LAN or from a remote machine.

**Expected.** The product is a single-user local tool (~1 invoice/week). Binding
to localhost is a deliberate security decision: the only inbound surface is the
user’s own browser; outbound HTTPS to ARCA is the only other network use.

Implementation: `facturador/__main__.py` sets `host = "127.0.0.1"` when not
running in Docker. Design rationale: [`docs/design.md`](../design.md) §2.5.

**Do not:**

- Change uvicorn to `0.0.0.0` on the host.
- Add reverse proxies, tunnels, or auth layers to expose the service on a network.
- “Fix” connectivity from another machine by widening the bind address.

**Legitimate follow-ups** (only when explicitly scoped): better error messages
when the user opens the wrong URL, or documentation — not widening the bind.

Opening the app via a non-loopback hostname (or a DNS-rebinding hostname that
resolves to 127.0.0.1) yields **400 Host no permitido**. That is
intentional middleware, not a routing bug.

---

## Docker: internal `0.0.0.0` bind, localhost-only publish

**Symptom:** Inside the container, the process listens on `0.0.0.0:8399`, but the
app is still only reachable at `http://127.0.0.1:PORT` on the host.

**Expected.** Docker port forwarding requires the process inside the container
to listen on all interfaces. The **security boundary** is `docker-compose.yml`,
which publishes **only** `127.0.0.1:${FACTURADOR_PORT:-8399}:8399` — never
`0.0.0.0:PORT` on the host side.

| Layer | Bind / publish | Why |
|-------|----------------|-----|
| Host (uvicorn, no Docker) | `127.0.0.1` | Direct localhost-only |
| Container process | `0.0.0.0` (when `FACTURADOR_IN_DOCKER=1`) | Docker port mapping |
| Host port publish | `127.0.0.1:PORT` only | Network isolation |

`FACTURADOR_IN_DOCKER` is set only in the `Dockerfile`; the host bind address
is not configurable by design (`facturador/__main__.py`). Compose injects
`FACTURADOR_PUBLIC_PORT` from the host-side `FACTURADOR_PORT` so the Host/Origin
Host/Origin allowlist accepts browser requests on a custom published port
while the container keeps listening on 8399.

**Do not:**

- Remove `FACTURADOR_IN_DOCKER` handling and force `127.0.0.1` inside the
  container (breaks Docker healthcheck and port forward).
- Change compose to publish `0.0.0.0:PORT` on the host.
- Drop `FACTURADOR_PUBLIC_PORT` without another way to allowlist the Docker
  host publish port (browser Host would 400 on non-default mappings).

---

## Production WSFEX: weak DH / OpenSSL 3

**Symptom:** In **Producción**, `/health/arca`, `/params/…`, or client forms that
refresh ARCA tables fail with
`[SSL: DH_KEY_TOO_SMALL] dh key too small`. Homologación works.

**Expected (before the weak-DH accommodation):** AFIP’s prod WSFEX host (`servicios1.afip.gov.ar`)
still offers DHE with a 1024-bit DH temp key; OpenSSL 3’s default SECLEVEL
rejects it. WSAA prod and both homo endpoints negotiate ECDH and are fine.

**Product accommodation:** only the **prod** `WsfexClient` httpx
client uses an `SSLContext` from `ssl.create_default_context()` with
SECLEVEL=1 (Python’s default cipher policy preserved; not OpenSSL’s broader
`DEFAULT` set). Certificate verification stays on. Homologación and WSAA
keep httpx/OpenSSL defaults. Do **not** “fix” this with `verify=False` or a
machine-wide `openssl.cnf` SECLEVEL change.

---

## Missing real ARCA homologación credentials

**Symptom:** ARCA-backed endpoints return 5xx (`WsaaError`, SOAP faults, health
check failures) once the profile is ``ready``. `GET /` may return 500 when a
default client exists and WSAA cannot obtain a TA. If setup is incomplete,
browser hits to `/` redirect to `/setup`; JSON invoice/ARCA routes return
**503** with `setup_state` — that is the onboarding guard, not a
credential bug.

**Expected** in environments without a registered homologación certificate
(CI, fresh clones, agent VMs, offline dev).

What works **without** real ARCA credentials:

- Client management (`/clientes`, `POST /clients`) once `arca_params` is seeded
  (see `tests/conftest.py::seed_params`).
- Full test suite (`tests/support/arca_fake.py` simulates WSFEX in-process).

What **requires** a real cert registered in WSASS and authorized for `wsfex`:

- Home cotización, invoice draft with live params, authorize, `/health` ARCA
  checks, and scripts `scripts/get_ta.py`, `scripts/check_wsfex.py`.

CI intentionally does **not** upload certificates; contract tests against real
homologación are local-only (`.github/workflows/ci.yml`).

**Do not:**

- “Fix” 5xx on ARCA-backed routes by swallowing `WsaaError` on the home handler
  unless the task explicitly asks for better UX around missing credentials.
- Add certs to the repo or CI.

**Fix:** Follow [`docs/setup-homologacion.md`](../setup-homologacion.md) — place
`secrets/cert.crt` and `secrets/cert.key` on the Homologación profile, register
in WSASS, authorize service `wsfex`.

---

## Incomplete profile setup blocks until ready

**Symptom:** `POST /invoices`, `/params/…`, or `GET /health/arca` return
**503** with `setup_state` (and `setup_url: /setup`) such as
`certificate_required` or `emisor_required`. Browser visits to `/`,
`/facturas/…`, or `/ui/facturas` **redirect (303) to `/setup`**.

**Expected.** Each profile stores setup progress in `data/onboarding.json`.
Until the state is `ready` (valid cert pair + active complete emisor with at
least one point of sale), the guard blocks invoice and ARCA operations.
It also blocks them while a restore still has the register pending, even
if setup is already `ready`: a later full rebuild would delete drafts
created in between. HTML then redirects to `/setup`, where the retry lives.
HTML entry points send the user to the onboarding UI; APIs keep
JSON 503 for clients. `GET /health` and `GET /setup` stay available;
`/configuracion` remains open so emisor/PV can be completed.

**Do not** treat this as a broken health check or a missing exception handler.
Open `/setup` (or follow the redirect from `/`) and finish the pending step.

---

## PDF returns 409 "no entra en una página A4"

**Symptom:** `GET /invoices/{id}/pdf` returns **409** saying the invoice does
not fit on one A4 page. Authorize succeeded and the CAE is valid.

**Expected.** The PDF is drawn with fpdf2 (pure Python, no browser)
and v1 is deliberately **single-page**: when items, descriptions or
observaciones are too long, `PdfLayoutError` is raised instead of clipping or
splitting the comprobante. Volume is ~1 short invoice/week, so multi-page was
scoped out.

**Do not** treat this as a broken CAE/snapshot, and do not reintroduce
Playwright/Chromium or WeasyPrint to "fix" it: the engine moved from
WeasyPrint to Chromium to fpdf2 on purpose. Multi-page
support, if ever needed, is a new scoped change to the v1 renderer.

---

## Self-signed certificate limitations

**Symptom:** WSAA rejects the login CMS with `cms.cert.untrusted` (or similar)
when using a test-generated cert.

**Expected.** ARCA WSAA only accepts certificates issued through WSASS
(homologación) or the production certificate workflow. A self-signed pair is
useful for **local unit tests** (subject must include `CUIT <11 digits>`; recipe
in `tests/conftest.py`) but will **never** obtain a real TA from WSAA.

**Do not:**

- Patch WSAA validation or disable certificate checks in production code.
- Assume a self-signed cert is sufficient to validate authorize/cotización flows
  against real homologación endpoints.

**Fix:** Use a WSASS-issued homologación certificate, or restrict testing to
`tests/support/arca_fake.py` / offline flows.

---

## SQLite as intentional source of truth (per profile)

**Symptom:** Domain configuration (emisor, punto de venta, S3 backup bucket,
clients, invoices) lives in the **active profile’s** SQLite DB, not in `.env`
or environment variables. Agents may look for “missing env vars” for emisor/PV
or expect a shared `~/facturador/data/facturador.db` for both environments.

**Expected.** Each Homologación / Producción profile owns its DB (~1 invoice/week,
single user, single process per environment). Bootstrap `.env` under
`FACTURADOR_HOME` is optional for non-launcher entrypoints (`ARCA_ENV`,
`FACTURADOR_PORT`); CUIT comes from the certificate. Emisor and backup settings
are edited via `/configuracion` and travel inside encrypted backups of that
profile.

Invoice numbering is **not** a local-only counter: always reconcile with ARCA
`FEXGetLast_CMP` before authorizing.

**Do not:**

- Move emisor/PV/backup config into `.env` without an explicit design change.
- Add Postgres, Redis, queues, or sync services to “fix” perceived scale limits.
- Rely on a local sequence alone for `Cbte_nro`.
- Assume one shared DB holds both homologación and producción data.

Multi-machine use is via **restore from S3**, not live replication
([`docs/design.md`](../design.md) §2.5).

---

## No hot environment switching

**Symptom:** Editing `ARCA_ENV`, swapping certs, or expecting the UI to change
WSAA/WSFEX clients inside a running backend does not switch environments
in-process. “Cambiar ambiente” stops the current backend and starts another.

**Expected.** Environment contract invariant (`docs/design.md` §2.5): one backend process = one immutable
environment + one profile. The launcher orchestrates restart-based switching.
There is one FacturadorE app — not two installations — with two isolated
profiles.

**Do not:**

- Implement in-process hot switching of ARCA clients, certificates, or DB.
- Document or recommend editing `.env` mid-flight as the way to change
  environment without restart.
- Treat restart-on-change as a bug.

---

## WSFEX vs WSFEv1 (do not mix export with domestic)

**Symptom:** Agent searches for WSFEv1 / `FECAESolicitar` / domestic Factura A/B/C
patterns, or tries to authorize Factura E through the wrong ARCA service.

**Expected.** **Factura E (exportación)** uses **WSFEX / WSFEXv1**, not WSFEv1
(the domestic “común” web service). This repo implements only the export path.

| | WSFEv1 | WSFEX / WSFEXv1 |
|---|--------|-----------------|
| Use case | Domestic A/B/C, monotributo, etc. | Export invoices (Factura E, NC/ND E) |
| Auth service name in TRA | `wsfe` (etc.) | `wsfex` |
| Key SOAP ops | `FECAESolicitar`, … | `FEXAuthorize`, `FEXGetLast_CMP`, … |
| In this repo | **Not implemented** | `facturador/arca/wsfex.py` |

Cbte types for export (verify with `FEXGetPARAM_Cbte_Tipo`): `19` Factura E,
`20` Nota de Débito E, `21` Nota de Crédito E. WSFEX requires extra fields
(items, moneda + cotización, país destino, Incoterms, etc.) that WSFEv1 does not.

**Do not:**

- Add WSFEv1 clients or map Factura E to domestic WSFE calls.
- Copy domestic pyafipws/ARCA examples without switching to WSFEX method names
  and parameter tables.

Authoritative domain section: [`docs/design.md`](../design.md) §1.1.

---

## Emisor snapshot lives in the baseline — no upgrade migration

**Symptom / review ask:** “Should the issuer snapshot add a v2 migration / `ALTER TABLE`
for the new `emisor_*` snapshot columns?”

**Expected: no.** Those columns were added to the **baseline** (`schema.sql`,
migración v1) on purpose. There are no deployed profile DBs that need an
upgrade path for this change. Reviewers should **not** request a v2 migration
solely for the issuer snapshot fields.

New drafts persist `emisor_id` plus immutable issuer fields; PDF rendering
reads that snapshot, never the live `emisores` row.

**Do not:** add a no-op or defensive `ALTER TABLE` migration “just in case”,
or “fix” historical PDFs by reloading the current emisor.

---

## Multi-emisor: schema ready, selection UI pending

**Symptom:** The `emisores` table can hold multiple rows in the same profile
DB, but without an explicit `active_emisor_id` there is no operative emisor.
`/configuracion` does not offer a full alta/lista UX yet. Environment is not a
user-editable field on the emisor form (it is a profile seal).

**Expected.** Emisores are **local to the profile**. Runtime
uses `active_emisor_id` (`facturador/storage/emisor_settings.py`). Invoicing uses
`Emisor.punto_venta` (first entry in `puntos_venta`). Richer multi-emisor
UI / PV selection) is still open.

**Do not:**

- Reintroduce per-emisor environment selection in the API/UI.
- Delete “duplicate” emisor rows as a bug fix unless the task explicitly covers
  data migration.
- Move emisor fields back into the flat `settings` key/value table.
- Assume `/configuracion` already implements full alta de emisores — that is still pending.

**Fix (when scoped):** implement alta/lista/selección de emisor y PV.
Until then, see [`repo-map.md`](repo-map.md) § Emisor entity / multi-emisor.

---

## macOS app: Cmd+Q closes the window, launcher stays light

**Symptom:** In the macOS app, Cmd+Q (or Quit in the Dock) closes the
window first and the process exits a moment later, after the backend stops;
quitting during logout cancels the logout once. The launcher windows
(chooser, Producción confirmation, progress, error) stay in the light theme
when the Mac is in dark mode, while the app window follows the system.
Opening the app again from the Finder or the Dock brings the open window to
the front instead of starting a second launcher.

**Expected.** If Cocoa terminated the process on Cmd+Q, the supervised
backend (its own process group) would keep running; the window closes
instead and the launcher stops the backend (`docs/design.md`, macOS app).
The launcher's dark theme reads only the Windows registry; dark mode on
macOS is not supported. One app instance per Mac is how macOS
opens apps; `open -n` starts a second launcher, which reuses the session.

**Do not:**

- Let the macOS app quit from `applicationShouldTerminate` without closing
  the window: it leaves an orphan backend.
- Treat the light launcher on macOS as a theme-detection bug.

---

## The app does not look for updates on its own

**Symptom:** Diagnóstico has "Buscar actualizaciones", but nothing calls
GitHub at startup, on a timer, or from the bell. Configuración has no switch
to turn the check off. The footer shows the installed version on every
screen and does not query GitHub.

**Expected.** The check runs only when that button is pressed. The installed
version is `version.txt` in the exe (the release tag) and `dev` from source.
`dev` and `dev-<sha>` are not compared, but the button still shows the latest
published Release (version, date and the link). "Ver la versión nueva" opens
the GitHub Release in the system browser; the app does not download or run
the installer, and it does not show release notes.

**Do not** add a background check, a startup request, or a setting to disable
a check the app never starts by itself.

---

## Quick triage

| Observation | Likely cause | Action |
|-------------|--------------|--------|
| Cannot reach app from another PC | Localhost-only bind | Expected; do not widen bind |
| `0.0.0.0` in `docker ps` / container logs | Docker internal listen | Expected; check host publish is `127.0.0.1` |
| `DH_KEY_TOO_SMALL` on prod WSFEX / params | AFIP 1024-bit DH + OpenSSL 3 | Expected host behavior; only prod WSFEX is accommodated (verify on) |
| 5xx on authorize / cotización | No real homologación cert | Setup credentials or use tests |
| `cms.cert.untrusted` | Self-signed test cert | WSASS cert or `arca_fake` tests |
| Emisor not in `.env` | Config in profile SQLite | Use `/configuracion` or DB seed |
| Looking for WSFEv1 code | Wrong service for Factura E | Use WSFEX (`FEX*` methods) |
| Extra `emisores` rows / no active | Multi-emisor UI incomplete | Expected; set `active_emisor_id` |
| Env did not change in-process | Restart-based switch | Expected; use launcher / Cambiar ambiente |
| Shared `~/facturador/data` for both envs | Old shared-home model | Use per-profile roots via `ProfilePaths` |
