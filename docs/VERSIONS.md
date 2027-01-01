# Versions: following latest or staying on one

Every update to `main` is a new version of the gateway. Each one gets:

| What | Name | Use it to |
|---|---|---|
| Container image | `ghcr.io/theuncleben/mtg-assistant-gateway:2026.12.24` | run exactly that version |
| Git tag | `v2026.12.24` | see or check out the code of that version |
| Branch | `release/2026.12.24` | the same code as the tag, kept as a read-only branch |
| GitHub release | **Releases → v2026.12.24** | read what changed, download the Android app when it was built |

`main` always holds the newest version, and the moving image tag `latest` follows it. The
versions before the first dated one were `0.x.y`, and `0.7` was a second moving tag: it stays on
0.7.47 and no longer moves.

## Following latest

Set `MTG_TAG=latest` (the default in `deploy/stack.env.example` and the Compose
`.env.example`). To update, redeploy with the image pulled again:

- Portainer: **Stacks** → your stack → **Update the stack** (if your
  stack uses the Repository build method, the button is called **Pull and
  redeploy**), then in the box that asks “Are you sure?” make sure **Re-pull image and redeploy** is on and click
  **Update**.
- Compose: `docker compose pull && docker compose up -d`.

Each update takes the newest stack file and example variables file, as
[UPGRADING.md](UPGRADING.md) describes; the [CHANGELOG](../CHANGELOG.md) says what each version
changes.

## Staying on one version

Set `MTG_TAG` to a version, for example `MTG_TAG=2026.12.24`, and redeploy. You stay
on it until you change the variable. To go back to an older version, set its
number and use that version's stack file and example file (on its branch, below). If a newer
version upgraded the database, 0.7.37 and newer put back the copy saved before that upgrade by
themselves; 0.7.36 and older need it put back by hand
([UPGRADING.md](UPGRADING.md#going-back-to-an-older-version)).

The code of any version stays on GitHub as the tag `v2026.12.24` and the branch
`release/2026.12.24`, for example to build it yourself:
`git clone --branch release/2026.12.24 https://github.com/TheUncleBen/MTG-Assistant-Gateway`.

## What the numbers mean

A version is the day it was released, in UTC, as `YEAR.MONTH.DAY` with two digits for the
month and the day: `2026.12.24`, `2027.01.05`. A second release on the same day adds `.1`
(`2026.12.24.1`), a third `.2`, up to `.99`. A later day is always a higher version, so the
newest version is always the newest release. The [CHANGELOG](../CHANGELOG.md) says what each one
changes and whether an update needs anything from you.

The gateway is still in testing. The steps on the way to the first version declared ready have
names, 0.7.48 to 1.0, but those are names of stages, not version numbers: a release in any stage
carries its date.

The versions before the first dated one were `0.x.y` (the last is 0.7.47). A gateway or Android
app from 0.7.47 or older reads dated versions only partly; the
first dated section of the [CHANGELOG](../CHANGELOG.md) says what that means for the first update.

Mystic Forge, the research service, has its own image tag
(`<upstream version>-mag<n>`, for example `1.3.2-mag4`) that changes only when
its build changes. The stack file names the right one. The first `main` commit
that carries a new Mystic Forge tag publishes it and marks it with the git tag
`mystic-forge-1.3.2-mag4`, so later commits never rebuild or overwrite it. The
same build also moves the image's `latest` tag and adds a tag carrying the
short commit SHA; deploy the versioned tag the stack file names.

Forge, the rules engine for Forge games, works the same way, except that its build adds
no commit SHA tag: its image tag is
`<Forge version>-mag<n>` (for example `2.0.15-mag3`), the **Forge image**
workflow publishes it the first time `main` carries it, and the git tag is
`forge-2.0.15-mag3`. Until that run has finished, the new tag can't be
pulled.

## For contributors: making a release

There is no separate release step. Every pull request:

1. sets the version to the UTC day it will be released, with one command:
   `python3 scripts/release_version.py set 2026.12.24` (or `2026.12.24.1` when a version of
   that day is already out). It changes `VERSION` (one line), `pyproject.toml`,
   `src/mtg_gateway/__init__.py`, `.claude-plugin/marketplace.json`, the plugin manifests and
   the newest `CHANGELOG.md` heading together (a unit test checks they agree; the Android app
   reads `VERSION` on its own). If the release moves to another day, run it again with that day;
2. has a `## [2026.12.24] - 2026-12-24` section in `CHANGELOG.md`, dated the version's day,
   starting with `### Upgrade notes`: "None" when the update steps are enough, otherwise
   what changes and a link to that version's section in
   [UPGRADING.md](UPGRADING.md), which the same pull request adds. The deployment
   guides describe only the current version; steps for getting there from an
   older one go in UPGRADING.md.

CI refuses a pull request whose `VERSION` isn't a dated version above every released version,
dated from today to 7 days ahead (UTC), or has no CHANGELOG section with its day. A merge on
any other day than the version's stops on `main` before the gateway's version is tagged or any
of its images is published. The research and Forge images are separate: a new tag of
theirs (such as `1.4.1-mag1`) is still set and published by its own workflow on that merge. Move
the version to that day with `set` in a new pull request. When the pull request is merged, CI on `main` tests it,
creates the tag `v2026.12.24` (which claims the number), publishes the image as
`2026.12.24`, moves `latest` to it, then creates the branch
`release/2026.12.24` and the GitHub release. Never push to `release/*` branches or
move `v*` tags; the repository's rulesets block it.

- Two pull requests that both picked `2026.12.24` can both pass their checks. The
  first one merged gets the number; the second one's release stops with
  "v2026.12.24 belongs to another commit" and publishes nothing. Raise `VERSION` in a
  new pull request; that one releases the code of both.
- A release that stopped partway (a network error, a runner lost) is finished
  with **Re-run failed jobs** on its run in the Actions tab.
- A run started again on a later UTC day, before its tag exists, fails on purpose, with **Re-run
  all jobs** and with **Re-run failed jobs**: the version must be the day it is released, and the
  day is checked again right before the tag is created. A first run stops there too when its
  tests end after midnight UTC. Move the version to that day in a new pull request. Once the tag exists, a re-run finishes the release on any day.

## For forks: locking the version branches and tags

The release job creates `release/*` branches and `v*` tags but can't lock them;
that needs two rulesets, set up once by the repository's owner
(**Settings → Rules → Rulesets → New ruleset**):

1. **New branch ruleset**: name `Locked versions`, enforcement **Active**,
   target branches **Add target → Include by pattern** `release/**`, rules
   **Restrict updates**, **Restrict deletions** and **Block force pushes**
   (leave **Restrict creations** off so the release job can create them).
   **Create**.
2. **New tag ruleset**: name `Locked version tags`, enforcement **Active**,
   target tags **Include by pattern** `v*` and again **Include by pattern**
   `mystic-forge-*`, and once more **Include by pattern** `forge-*`, the same three rules. **Create**.
