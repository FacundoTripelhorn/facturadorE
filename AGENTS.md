# facturador

Issues Argentine export invoices ("Factura E") through ARCA's WSAA and WSFEX
SOAP web services. A local app for one user: Python 3.12, one FastAPI process
(JSON API plus a Jinja/HTMX UI), SQLite, PDFs with fpdf2. It ships as a
Windows installer, with Docker as the alternative runtime.

## More commands

Here `just build` builds the Docker image, and `just test` needs `age` and
`age-keygen` on the PATH.

| Do this | Command |
|---|---|
| Run the app: launcher with the environment chooser (binds `127.0.0.1:8399`) | `just dev` |
| Backend only, for one environment | `ARCA_ENV=homo uv run python -m facturador` |
| Tool versions, sync, then check and test | `just doctor` |
| Contract tests against real homologación (local only, needs a real certificate) | `uv run python scripts/get_ta.py`, `uv run python scripts/check_wsfex.py` |
| Encrypted seed of a profile, written to `backups/seed.age` and not uploaded (needs `age`; `--root <dir>` for a Docker profile) | `uv run python -m facturador.backup --env homo` |
| Restore a development profile that already has its certificate, emisor and punto de venta | `uv run python -m facturador.launcher --restore --env prod --identity <app-data>/age/key.txt --seed ./seed.age` |

## Architecture

- **Modules:** `app.py` assembles FastAPI from `web` (UI) and `api` (JSON),
  which do not import each other; both use `server` (service dependency,
  CSRF, localhost policy, setup guard, upload limit, page routes) and call
  `invoicing` → `arca` (WSAA/WSFEX clients), `storage` (SQLite: `db`,
  `schema.sql`, `migrations/`, `repo/`, `emisor_settings`), `pdf`.
  `invoicing` holds the invoice domain: `service` (`InvoiceService`:
  numbering, idempotency, the state machine), `schemas` (request and
  response models), `mappers` (row ↔ WSFEX `Invoice`), `resumen` (the
  year's totals) and `payment_order` (the bank's payment order).
  `runtime` holds what one process is: `profile` (per-environment data
  paths), `config`, `setup`, `production_ack`, `diagnostics`, `switch` (the
  environment change request between the UI and the launcher) and `bundle`
  (the PyInstaller exe and its version). `certificates` validates the ARCA
  pair and reads its metadata (`certificate`), stores it (`store`) and seals
  the profile's CUIT (`fiscal_identity`). `backup` builds the encrypted
  seed (`seed_backup`, `archive`, `age_process`), uploads it to S3
  (`s3_seed`, `seed_backup_sync`, `s3`, `aws_credentials`) and keeps the
  machines that can open it (`age_identity`, `machines`, `access`).
  `restore` imports a seed and rebuilds the register from ARCA
  (`from_seed`, `seed_import`, `reconstruct`) and applies a backup on a new
  PC (`new_pc`). `python -m facturador.backup` and
  `python -m facturador.restore` are their command lines. `launcher`
  supervises the backend process. Detail: `docs/design.md`.
- **Import direction:** nothing below `app`, `api`, `web`, `server` and
  `launcher` imports them. Ruff's `banned-api` (`TID251`) enforces it, with
  `per-file-ignores` only for those layers, the entry point, tests,
  packaging and scripts. A lower module that needs something from above
  returns data instead (diagnostics names a `Destino`; `web` builds the
  link). The modules of `runtime`, `storage`, `certificates`, `backup`,
  `restore` and `invoicing` import each other without cycles, deferred
  imports included; `tests/test_import_cycles.py` enforces it.
  `runtime/diagnostics` is the one `runtime` module that reads `arca` and
  `backup`: it reports on every part of the profile, and no module in
  `arca` or `backup` imports it. `restore/new_pc` is the one `restore`
  module that reads `invoicing` (its request models and the authorize
  lock), and `invoicing` does not import it.
- **Module names:** different things get different file names inside
  `facturador/`. The same name is allowed only for the same feature in
  another layer (`api/`, `storage/repo/`, `web/routes/`, as in
  `api/clients.py` and `storage/repo/clients.py`). HTML handlers live in `web/routes/`, one module per
  area; shared test doubles such as the ARCA fake live in `tests/support/`.
  `tests/test_module_names.py` enforces the names, and its list of known
  repeats only shrinks.
- **External systems:** ARCA WSAA and WSFEX (only through `facturador/arca/`),
  S3 for the encrypted seed backup (`backup/s3_seed.py`), the `age` binary (backups),
  GitHub Releases (only when Diagnóstico asks, `facturador/update_check.py`).
- **Invariants.** Do not regress these without a design change in
  `docs/design.md`:
  - Localhost only: bind `127.0.0.1`; Docker publishes only `127.0.0.1:PORT`.
    No proxies, tunnels or auth layers that expose the service.
  - Certificates and keys never enter the repo, CI or logs; key files stay mode
    400/600. TA token/sign and CMS payloads are redacted in logs.
  - One backend process = one immutable environment and one profile, with its
    own SQLite, certificates, caches, logs and backups. No hot switching.
  - ARCA is authoritative for numbering: always reconcile with
    `FEXGetLast_CMP`, never a local counter alone.
  - Single process, no workers or queues (~1 invoice a week).

## Versioning and release

- The version lives in `pyproject.toml`.
- A release is the tag `v<version>` on `master`. The Windows workflow then
  publishes `FacturadorE-Setup-<tag>.exe` in a GitHub Release.

## Project rules

- End every task with four sections: **Summary**, **Changed files**,
  **Verification** (commands and results; say what was not run and why) and
  **Remaining risks**. Keep them proportional to the task.
- `tests/test_no_issue_refs.py` enforces the shared issue-references rule for
  this repository's tracker: `FAC-<n>`, Linear links, and its GitHub issues and
  PRs.
- Ruff checks the function limits of `docs/agent/rules/thresholds.md`
  (`C901` complexity, `PLR0912` branches, `PLR0915` statements). The
  functions that were already over them are exempted by file in
  `per-file-ignores` in `pyproject.toml`, each with only the rules it
  breaks. That list only shrinks: do not add a file to it and do not use
  `# noqa`. When you split a function, drop its entry; when you move a
  listed file, move its entry. `tests/test_complexity_rules.py` fails on an
  entry that is stale.

## Other documents

| File | Its one job |
|---|---|
| `docs/setup-homologacion.md` | Operator setup for homologación. |
| `docs/setup-produccion.md` | Operator setup for production. |
| `docs/instalacion.md` | Installed Windows and macOS app: install, data, update, uninstall, the browser fallback. |
| `docs/backups-y-pcs.md` | Installed Windows app: first PC, restore, add a PC and retire a PC, with S3 backup. |
| `docs/smoke-test.md` | The manual Windows and macOS checks CI cannot do. |
| `docs/wsfex-gap-vs-error.md` | How the rebuild tells a missing voucher from an error. |
| `docs/agent/architecture-graphs.md` | Mermaid diagrams for orientation; `docs/design.md` is authoritative. |
| `skills/README.md`, `skills/arca-kb/` | Portable ARCA protocol knowledge, with sources. |
| `SECURITY.md` | How to report a vulnerability. |
| `.cursor/rules/` | Pointers for Cursor to this file and `docs/agent/`. |

<!-- agent-standards:base v0.12 — synced from agent-standards. Edit it there, not here. -->

## Shared rules

These rules apply to all of the owner's repositories. The project sections
above this block come first: if one of them disagrees with a shared rule,
follow the project section and point out the conflict in your PR.

`project.yml` gives the project key (`FAC`, `GHOST`…), the language for
PRs, issues and docs, the issue tracker, the package manager and where the
version lives.

### Commands

Every repository runs its checks with [just](https://just.systems), under
the same names:

| Command      | What it runs                   |
| ------------ | ------------------------------ |
| `just check` | Lint, format check, type check |
| `just fix`   | Formatter and lint autofixes   |
| `just test`  | The tests                      |
| `just build` | The build                      |

`just --list` shows the project's other recipes. When a recipe cannot run
here (for example, there is no Unity editor), it stops with a message that
says so. Report that check as "not run", never as passed.

### Before you start

- Work on one issue only. If you find something else that needs fixing,
  mention it in the PR instead of fixing it.
- Read `docs/agent/repo-map.md` to find where things live,
  `docs/agent/verification-matrix.md` to see what to run, and
  `docs/agent/known-non-bugs.md` to see what is intended.
- Before some kinds of work, also read the rule file for it:

  | Before you…                                   | Read                               |
  | --------------------------------------------- | ---------------------------------- |
  | write or change code                          | `docs/agent/rules/code.md`         |
  | handle input, files, secrets or saved data    | `docs/agent/rules/security.md`     |
  | create a branch, commit, open a PR or release | `docs/agent/rules/workflow.md`     |
  | add, remove or upgrade a dependency           | `docs/agent/rules/dependencies.md` |
  | change a workflow or a `justfile`             | `docs/agent/rules/ci.md`           |
  | add, move or edit a document                  | `docs/agent/rules/docs.md`         |

### Code

- Files and functions stay under the limits in
  `docs/agent/rules/thresholds.md`. If a file is already over its limit,
  move code out of it before you add anything.
- Use a named constant or enum for every value the code compares, branches
  on, stores or sends, even if it appears only once: `Status.PAID`, not
  `"paid"`. Each value gets one name: copying it into a second constant
  under another name breaks this rule. Reviewers check this; CI does not.
- Type all new code. Do not add `Any`, `@ts-nocheck`, `@ts-ignore` or
  `#pragma warning disable`, unless it is deliberate: then add
  `allow-suppression: <why>` in a comment on that line.
- Handle every error or let it propagate. Never catch an error and do
  nothing with it.
- Never reference this project's issues or PRs in code, comments, tests or
  docs: no IDs, tracker links or "PR #<n>". The commit history already links
  each change to its issue.
- Each piece of logic lives in one place. If two languages share a data
  format, generate one side from the other, or add a test that checks
  they still match.
- Respect the module boundaries in this file's Architecture section.
- Every change comes with tests. A bug fix includes a test that fails
  without the fix.

### Input and user data

- Treat all outside input as untrusted. That includes requests, files, env
  vars, CLI arguments, API and LLM responses, and rows that users wrote.
  Validate it with a schema where it enters.
- Escape or encode input for where it is used: SQL parameters, argument
  lists for subprocesses, template escaping. Never put input in a message
  you show back or in a redirect target.
- If saved user data cannot be read, keep the file and report the error.
  Never delete or overwrite it.

### Branches, commits and PRs

- Branch name is the issue ID: `KEY-12` (`KEY` is the project key). Use
  `claude/KEY-12` only when the platform requires a prefix.
- PR title is the ID plus the issue title: `KEY-12 Export invoices as CSV`.
  It becomes the single squash commit.
- In the PR, list every check you ran with its real result. Write "not run"
  and the reason for any check you skipped.
- When code changes a fact that a doc states, update that doc in the same
  PR.
- An issue that belongs to an epic branches from the epic's branch and its
  PR targets it (`docs/agent/rules/workflow.md`, "Epics"). You may
  squash-merge that PR into the epic branch, and into nothing else, only
  when every check run ended with success, skipped or neutral, no review
  thread is unresolved and not outdated, the PR's base is the epic branch,
  and its issue is a sub-issue of that epic.

### Ask the owner first

- Adding, removing or upgrading a dependency.
- Changing CI, the `justfile`, linter or formatter settings, or repository
  settings.
- Creating a new document outside the list in `docs/agent/rules/docs.md`.

### Never

- Commit secrets, tokens or real personal data, including in test fixtures.
  Never write them to logs either.
- Push to the default branch, rewrite history on a branch you did not
  create or on an epic branch, or merge a PR into the default branch.
- Change the version unless the issue is a release. Never create tags: the
  owner tags releases.
- Skip, disable or delete a test to make CI pass.
- Edit this block or `docs/agent/rules/` in this repository. Change them in
  agent-standards.

<!-- /agent-standards:base -->
