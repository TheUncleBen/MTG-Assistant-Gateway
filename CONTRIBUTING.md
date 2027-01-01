# Contributing

Thanks for wanting to help. Bug reports, fixes, docs improvements and
deployment recipes for setups I don't run are all welcome.

## Before you start

- **Bugs and small fixes:** open a pull request, or an issue first if you're
  not sure it's a bug.
- **Bigger changes** (new tools, new pages, changes to sign-in or how deck
  edits are applied): open an issue describing what you want to do before
  writing a lot of code, so we can agree on the shape.
- **Security problems:** don't open an issue. See [SECURITY.md](SECURITY.md).

## Setting up

You need Python 3.11 or 3.12 (the card scanner's picture model, ai-edge-litert, has no wheels for newer versions yet; CI runs the suite on 3.12 and also checks that the code compiles and imports on 3.11) and, for the browser tests,
Chromium through Playwright.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -c constraints.txt -e ".[dev]"
python scripts/fetch_ocr_assets.py       # the /scan page's OCR files (not committed)
python -m playwright install --with-deps chromium  # for the browser tests
```

Run the gateway locally against your own identity provider with the
variables in [docs/DEPLOY.md](docs/DEPLOY.md#environment-reference), or just
run the tests: they use simulated stand-in services in place of the identity
provider, Archidekt and Scryfall, and need no real accounts.

## Checks

Run these before you push. CI runs the same ones.

```bash
ruff check src tests scripts docker/forge
ruff format --check src tests scripts docker/forge
pytest -q -n auto
git fetch --tags && python3 scripts/release_version.py check   # VERSION above every release
```

Some tests skip instead of failing when something is missing, so check the
skip count: the OCR test needs `scripts/fetch_ocr_assets.py` to have run, the
browser tests need a Chromium (Playwright's own, or one found under
`/opt/pw-browsers/` or `/usr/bin/chromium*`), and one scan test needs Node.js.
Install with `-c constraints.txt` as above: it pins packages some tests and
scripts import directly.

The tests need no network. A request to any host but this machine is refused
and fails the test that made it, and the browser tests' Chromium resolves no
other host; fakes and recorded fixtures stand in (`tests/fake_scryfall.py`,
`tests/fake_archidekt.py`, a picture served with `page.route`).

Opt-in extras: `SCAN_LIVE=1` runs one scan test against the real Scryfall API;
`MTG_CARD_SHOTS=<dir>` saves card screenshots; `SWEEP_OUT=<file>` writes the
page-overflow sweep's findings to a file.

`tests/e2e/` deploys the real stack on a single-node Swarm with a real
Authentik and drives it with a browser. It needs Docker and takes a while;
see [tests/e2e/README.md](tests/e2e/README.md). CI runs it on pull requests
that touch the server, sign-in code, stack or Docker files (not on drafts).
Run it with `tests/e2e/run.sh up`, `tests/e2e/run.sh test`, `tests/e2e/run.sh down`;
plain `pytest tests/e2e` collects nothing.

What CI runs on a pull request, on a merge to `main` and by hand is described
under [What each workflow does](#what-each-workflow-does). Pull requests always run lint
and unit tests. The unit tests run in eight parts, balanced by the times in
`tests/test_times.json`, slowest tests first; every part reports, also when
another fails, and prints how many tests of which list it ran. The page check
runs beside them in eight parts of its own, and the click test after the unit tests
on a pull request with the `full-sweep` label. Non-draft ones also build and smoke-test the image (unless only
docs or `android/` changed), run the end-to-end suite when relevant, and build
the Android app when `android/` changed. The Android push test
(`android-push-test.yml`) runs the app's notifications on an emulator for
pull requests that change `android/`, `src/mtg_gateway/notify.py` or the
workflow itself, drafts included. The Forge and Mystic Forge image workflows
(`forge-image.yml`, `mystic-forge-image.yml`) build and smoke-test their image
on pull requests, drafts included, that change their `docker/` folder, their
smoke-test scripts or the workflow itself. The live research smoke test
(`live-research-smoke.yml`) runs only by hand, against real public services,
and needs a public Archidekt deck id (its `deck_id` input or the
`LIVE_SMOKE_DECK_ID` repository variable); a fork must change the image names
in it.

### What each workflow does

Every token is read-only unless a job needs more, and no job with more rights runs for a pull
request. A new push to a pull request stops the run it replaces; runs on `main` are never
cancelled, because each commit there is its own version.

| File in `.github/workflows/` | What it does |
| --- | --- |
| `ci.yml` | Tests, page check, the version check, the Android check and the image smoke test. On `main` it then releases: claims the tag, builds the Android app and the image, moves `latest`, creates the branch and the GitHub release ([docs/VERSIONS.md](docs/VERSIONS.md#for-contributors-making-a-release)) |
| `e2e.yml` | The end-to-end suite ([tests/e2e/README.md](tests/e2e/README.md)). Not run on `main`; a manual run re-checks it |
| `forge-image.yml` | Builds the Forge image and plays smoke games on arm64 (the Raspberry Pi's kind) and amd64. On `main` it publishes the tag its Dockerfile names, the first time only |
| `mystic-forge-image.yml` | Runs the upstream tests with the local patches and a smoke test. On `main` it publishes its tag the first time only; re-running a failed first run finishes it. A manual run from `main` rebuilds and overwrites the tag; from another branch it publishes nothing |
| `forge-update.yml` | Weekly: opens one issue when Forge has a newer release than the one pinned, with its checksum |
| `full-sweep.yml` | Presses every control on every page, in 16 parts. Starts only with the pull request label `full-sweep` (remove and add it to run again) or by hand; stores no files |
| `android-push-test.yml` | The app's notifications on an emulator, against a small stand-in gateway. No secrets. A 24 hour battery test needs a real phone and is not run |
| `live-research-smoke.yml` | By hand only: every research tool against the real public services, read-only, no Archidekt account linked. Its memory figures come from an x86 machine, so they only hint at a Raspberry Pi's |
| `release-rehearsal.yml` | Runs what the release jobs run, without publishing; see below |

The `claim`, `android`, `image` and `release` jobs, and the `claim` and `image` jobs of the two
other image workflows, run on `main` only, so a pull request can't show whether they still work.
`release-rehearsal.yml` runs the same versions of their add-ons on a branch: it starts when a
branch push changes that file, and by hand. It builds all three images for arm64 and amd64
without pushing them, signs in to the registry, and hands a file from one job to the next as the
release does. When an add-on in a release job moves to a newer version, move it in the rehearsal
too (a test compares them) and wait for a green run before merging. What it can't rehearse,
because doing it is the release: creating the tag, the branch and the GitHub release, pushing an
image (and so whether the registry accepts the write), moving `latest`, and signing the app with the release key (`android-check` builds and
signs it with a throwaway one).

### Pinned images and how to move them

The three Dockerfiles (`Dockerfile`, `docker/forge/Dockerfile`, `docker/mystic-forge/Dockerfile`)
name every image, and in their first line (`# syntax=`) the build frontend, by tag and digest, so
a rebuild uses exactly what was tested. The tag is there for people to read. They come from
Google's mirror of Docker Hub (same images, same digests) because Docker Hub limits anonymous
pulls.

1. To move one, print the newest digest and put it after the `@`, in every Dockerfile that names it:

   ```bash
   docker buildx imagetools inspect mirror.gcr.io/library/python:3.12-slim-bookworm
   docker buildx imagetools inspect mirror.gcr.io/docker/dockerfile:1.29
   ```

2. **Forge** (`docker/forge/Dockerfile`): `FORGE_VERSION`, `FORGE_ASSET` and `FORGE_SHA256` name
   the unmodified release archive, which the build checks. Raise `FORGE_LOCAL` when the image
   changes without a new Forge release: the image tag is `<FORGE_VERSION>-<FORGE_LOCAL>`. Its Java
   has to be 19 or later (the class archive needs it). For a local build, run these first and pass
   the release archive's address as `--build-arg FORGE_URL=...`:

   ```bash
   python3 docker/forge/scryfall_names.py docker/forge/scryfall-names.json
   python3 docker/forge/precons.py docker/forge/precons.json
   ```

3. **Mystic Forge** (`docker/mystic-forge/Dockerfile`): the `MF_` lines are the only place the
   upstream commit is pinned, and the build refuses any other commit. The patches in
   `docker/mystic-forge/patches/` are applied in order; each says why it exists. Drop one when
   upstream carries the fix; one that no longer applies fails the build. Raise `MF_LOCAL` with
   every change.

All three build from the repository's root, for example
`docker build -f docker/mystic-forge/Dockerfile .`. They need the network: they download the text
recognition files, the Forge archive or the upstream code.

### Checking that a change reached everywhere, and nowhere else

A change asked for in a sentence ("rename Torch to Flash") usually touches more
than one place: a page, its script, the Android app, the Claude and ChatGPT
cards, the assistant tools, the docs. These tools check that it reached all of
them and changed nothing it should not have. None of them needs the network.

1. **Write the impact map first.** `python -m tests.impact_map find WORD ...`
   lists every file on every surface that holds the words. Write the map
   (format below): the files to change, the
   files checked and left alone with the reason, each surface considered, and
   the pages expected to look different. Keep it outside the repository. The
   headings are fixed, the words are yours:

   ```markdown
   # Impact map: rename Torch to Flash
   ## Change
   - [x] src/mtg_gateway/scan/static/scan.js: the button's word
   ## Checked, no change
   - [x] android/app/src/main/res/values/strings.xml: the app has no such button
   ## Surfaces
   - [x] Web pages: /scan
   - [x] Android app: none, the app shows the website's page
   - [x] Claude and ChatGPT cards: none
   - [x] Assistant tools: none
   - [x] Plugin and skill: none
   - [x] Docs: SCANNING.md
   ## Pages expected to look different
   - /scan
   ```
2. **Make the change**, as small as it can be.
3. **Run the change check:**
   `python -m tests.change_check OUT_DIR --map MAP.md`. It fails when a file
   on the map was not changed, a file not on the map was (scope creep), words
   the change took out of one place are still in another, a test of anything
   the change could reach fails, a control on an affected page does nothing,
   or a page outside the map looks different from before (it draws every page
   on a phone, an open Fold and a laptop from the base commit and from the
   change, and compares them). Read `OUT_DIR/CHECK.md`, then look at the
   pictures in `OUT_DIR/shots/report.md`: only the pages that changed are
   there.

`python -m tests.impact_map deps` shows what a change could reach, found from
the code (calls, CSS classes, scripts and routes), not from its words. Every
reported problem is a rule in `tests/issue_rules.py` with the checks that hold
it; a new kind of problem gets a rule and a check that fails before the fix.
`tests/shared_parts_baseline.json` counts each page's own versions of the
shared parts (titles, buttons, chips, panels, boxes, menus): it may only go
down (`python -m tests.shared_parts --lower` after moving a page onto the
shared part). The click sweep runs on a change's pages with
`MTG_CHECK_PAGES=/a,/b` and on every page with `MTG_FULL_SWEEP=1` before a
release.

### Running less, and running what GitHub runs

`python -m tests.affected COMMIT` lists the test files that the changes since
`COMMIT` can reach, `--why` names the changed file behind each one, and `--run`
runs them. It goes by a record of what each test file ran, read and listed
(`tests/test_reach.xz`) and takes a test in whenever it cannot tell. It is for
the time between two full runs; a full run still comes before a merge.

Starting the CI workflow by hand on a branch records that again. Afterwards
save the logs of its eight test jobs and eight page check jobs, and run
`python -m tests.affected --learn LOG...` for the record and
`python -m tests.parts LOG...` for the times.

`python3 -m tests.github_machine` sets up GitHub's versions of Python packages,
Node.js, Chromium and fonts in a folder of their own (`MTG_GITHUB_MACHINE`, or
`~/.cache/mtg-github-machine`), stops if a version or the width of a text
differs from GitHub's, and runs the page check. `run TEST...` runs other tests
after it. It needs Python 3.12, npm and `dpkg-deb`, and reaches PyPI, npm,
`cdn.playwright.dev` and `archive.ubuntu.com`. When GitHub's machine changes,
`python3 -m tests.github_machine save LOG` takes the new values from the log of
a page check job.

`npm ci --ignore-scripts --prefix tests/js` and then `python -m tests.js_check`
check all JavaScript with ESLint, also the scripts inside HTML, Python and
Kotlin files. `tests/js/eslint.config.mjs` holds the rules and the findings
that were looked at before.

Never point tests at real Archidekt accounts or decks you don't own.
`tests/live/` has opt-in live checks; read the safety rules that
`python -m tests.live.archidekt_rw --help` prints first. What was read from Archidekt's own
site but never tried against it is listed in [docs/KNOWN-GAPS.md](docs/KNOWN-GAPS.md).

## What goes in the repository

The repository holds code, tests, Docker and stack files, CI and public
docs. Please keep it that way:

- **No secrets, ever.** Not in code, tests, fixtures, screenshots, commit
  messages or pull request text. Secrets belong in Docker secrets.
- **No personal details.** Use `example.com` hosts, `swarm-node-1` style
  node names and placeholder usernames. Recorded API responses get their
  owner fields replaced (see
  [tests/fixtures/live/README.md](tests/fixtures/live/README.md)).
  `tests/test_repo_privacy.py` checks every tracked file: URLs name only
  public services or reserved example hosts. The maintainers also run it
  before every push with `MTG_PRIVATE_VALUES_FILE` naming a file kept outside
  the repository (and outside GitHub) that lists the owner's deck ids and
  names; without that file the test runs its generic checks only.
- **Nothing site-specific in code.** Anything that differs between
  deployments is an environment variable or a Docker secret, with a sensible
  default, and is documented in the environment reference.

## Style

- Python: `ruff` decides formatting (line length 110). Match the
  surrounding code's naming.
- No comments in code, and no docstrings that nothing reads at run time: a test refuses them
  (`tests/test_no_code_comments.py`). A reason belongs in a test, in these docs or in the pull
  request. Lines a tool reads, the version after a pinned add-on and the notes in the settings
  files under `deploy/` stay.
- Docs: plain English, short sentences, steps in the order people do them.
  Say what you tested and how; don't describe untested behaviour as working.
- Commits and pull requests: a title that says what changes for a user or
  operator, and a description with what it was like before, what it's like
  after, and how you checked it. The pull request template has the outline.
- Every pull request is a release once merged, so set the version to the UTC day
  it will be released with `python3 scripts/release_version.py set 2026.12.24`
  (`2026.12.24.1` for a second release that day), which changes `VERSION`, the
  other version strings and the newest `CHANGELOG.md` heading together, and say
  in that [CHANGELOG.md](CHANGELOG.md) section what a user or operator would
  notice. CI checks both. See [docs/VERSIONS.md](docs/VERSIONS.md).

## Mystic Forge

The research tools come from upstream
[Mystic Forge](https://github.com/Kautiontape/mystic-forge), built from a
pinned commit with small patches in `docker/mystic-forge/patches/`. Fixes
that belong upstream should go upstream first; patches here are for
things the gateway needs before upstream has them.

## Licence of contributions

By contributing you agree that your contribution is licensed under the
same licence as the project ([LICENSE](LICENSE)).

Everyone taking part is expected to follow the
[code of conduct](CODE_OF_CONDUCT.md).
