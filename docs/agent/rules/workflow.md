# Workflow

<!-- agent-standards v0.12 — synced from agent-standards. Edit it there, not here. -->

Read before creating a branch, committing, opening a PR, writing in an issue
or making a release.

## Issues, branches and commits

- Work comes from an issue in the tracker set in `project.yml`, written with
  the issue template: Goal, Invariants, In scope, Out of scope, Done when,
  Verification.
- Each project numbers its own issues. The issue ID is `<key>-<number>`:
  - `tracker: linear`: the Linear issue ID as Linear shows it (`KEY-12`);
    the Linear team key is the project key.
  - `tracker: github`: the project key plus the GitHub issue number of that
    repository (`KEY-12` is that repository's GitHub issue number 12).
    The examples in these rules use the made-up key `KEY`.
- **Branch name:** exactly the issue ID, nothing else: `KEY-12`. If a
  platform requires its own prefix, keep the prefix and put only the ID
  after it: `claude/KEY-12`, `codex/KEY-12`, `cursor/KEY-12`.
- **PR title:** `<ID> <issue title>`, for example
  `KEY-12 Export invoices as CSV`. It becomes the commit on the default branch.
- **Commits:** one line, `<ID> <issue title>`, no body. PRs are merged with
  squash, so the default branch gets exactly one one-line commit per issue.
  That holds for an epic too: see [Epics](#epics).
- **Closing the issue:** the PR body says `Closes #<number>` for GitHub
  issues, or `Closes KEY-12` for Linear issues (Linear also links the PR by the ID in
  the branch name).
- The default branch is whatever the repository uses (`main` or `master`).
  Scripts and workflows read it from the repository; never hard-code it.

## Pull requests

- One issue per PR, small enough to review in one sitting. Open it as a
  draft.
- Fill in the PR template. Report the checks you ran with their real results.
  Write "not run" and the reason for anything you did not run; never claim a
  pass you did not see.
- A project with `status: paused` in `project.yml` gets no new work unless
  the owner asks for it explicitly.

## Epics

An epic delivers several issues together, so an agent can work through all
of them and the owner merges once.

- **What an epic is:** a parent issue whose sub-issues list the work in
  order: GitHub sub-issues with `tracker: github`, Linear sub-issues with
  `tracker: linear`. Write it with the epic issue template: Goal, Sub-issues
  in order, Owner gates, Done when.
- **Epic branch:** the epic's ID (`KEY-30`, or `claude/KEY-30` where a
  platform needs a prefix), cut from the default branch. Nobody force-pushes
  or rewrites it. Keep it current by merging the default branch into it,
  never by rebasing.
- **Issue branches and PRs:** each sub-issue still gets its own branch, cut
  from the epic branch, and its own PR targeting the epic branch, titled
  `<ID> <issue title>`. Every other rule applies to it as to any PR: tests,
  secrets, one issue per PR, the checks reported with their real results.
- **Merging an issue PR:** squash-merged into the epic branch, so the epic
  branch has one one-line commit per issue. An agent may merge it only when
  all of these hold:
  - every check run ended with success, skipped or neutral;
  - no review thread is unresolved and not outdated;
  - the PR's base is the epic branch;
  - its issue is a sub-issue of that epic.
- **The epic PR:** from the epic branch to the default branch, titled
  `<EPIC-ID> <epic title>`. Its body lists every sub-issue with
  `Closes #<number>` or `Closes KEY-n`: GitHub does not close an issue when
  its PR merges into a branch other than the default one. It lists the
  owner-only checks (Windows, the Unity editor, real accounts) once, for the
  whole epic.
- **Merging the epic PR:** only the owner does it, with a rebase merge, so
  each issue's commit lands on the default branch unchanged. The repository
  must allow rebase merging; that setting is the owner's.

## Language

- Issues, PR titles and bodies, and commit messages are written in `language`
  from `project.yml`. Docs and UI copy use `docs_language` if it is set, and
  `language` otherwise.
- Code identifiers, code comments and agent instructions are in English,
  except domain terms that have no good English equivalent (for example
  `factura`, `emisor`, `CUIT`), which keep their original name.

## Versions and releases

- Versions follow SemVer (`MAJOR.MINOR.PATCH`). While the major version is
  0, a breaking change bumps the minor version.
- Each project's version is written only in the file named by `version_file`
  in `project.yml`; code reads it from that file or package metadata.
  Shared-copy headers (`AGENTS.md` block, `docs/agent/rules/`) identify the
  agent-standards release line (`MAJOR.MINOR`) separately. `standards-sync`
  renders it from its package metadata; it is never edited by hand. A patch
  release of agent-standards changes only the check, never the rules.
- The shared copies change only through `standards-sync`, never by hand.
  Updating a repository to a new agent-standards release is one PR: move the
  action's pin to the new commit, then run
  `uvx --from git+https://github.com/FacundoTripelhorn/agent-standards@<sha> standards-sync` with that commit.
  In a repository set up for automatic upgrades (`ci.md`, "Upgrades"),
  Dependabot's PR moves the pins and the `standards-upgrade` workflow adds
  that sync to the same PR; review it like any other.
- `standards-sync` records the copies it manages, with the sha256 of their
  text, in `.github/agent-standards.sha256`. When agent-standards removes or
  renames a shared file, the next sync deletes the old copy if its text
  still matches that record. A copy edited in the repository is kept and
  reported: delete it, or remove its line from the record to keep it as the
  project's own file. A file the record does not name is never deleted.
- A release is a PR whose issue asks for it: it changes only the version,
  and after it merges the owner tags that commit `v<version>`. CI checks that
  the tag matches `version_file`.
- There is no changelog file. Release notes are the one-line commits between
  two tags (`git log --oneline v0.2.0..v0.3.0`), which are the issue titles.
