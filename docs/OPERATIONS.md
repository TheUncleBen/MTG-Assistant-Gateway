# Running the gateway

Day-to-day stuff for whoever runs the gateway. Commands run on a Swarm
manager unless it says otherwise. Service names assume the stack is called
`mtg`:

| Service | Swarm name | Compose name |
| --- | --- | --- |
| Gateway | `mtg_mtg-assistant-gateway` | `gateway` |
| Mystic Forge (internal research service) | `mtg_mtg-assistant-mysticforge` | `mysticforge` |
| ntfy (push notifications for the Android app) | `mtg_mtg-assistant-ntfy` | `ntfy` |
| Forge (tests, only when turned on) | `mtg_mtg-assistant-forge` | `forge` |

**Running with Docker Compose?** The same things, from the folder with
`docker-compose.yml`:

| Swarm command below | Compose equivalent |
| --- | --- |
| `docker service logs -f mtg_mtg-assistant-gateway` | `docker compose logs -f gateway` |
| `docker service update --force mtg_mtg-assistant-gateway` | `docker compose restart gateway` |
| Update to a new release | change `MTG_TAG` in `.env`, then `docker compose pull && docker compose up -d` |
| `docker exec --user 1000:1000 $(docker ps -q -f name=mtg_mtg-assistant-gateway) <command>` | `docker compose exec --user 1000:1000 gateway <command>` |
| Swarm secrets | files in `secrets/`; edit the file, then `docker compose up -d --force-recreate gateway` |
| Stack variables in Portainer | `.env`, then `docker compose up -d` |

Commands that open the database run on the node where the gateway container
is running (the one in `MTG_NODE`). They use `--user 1000:1000`; swap in
your `PUID:PGID` if it's different, so any files they create stay owned by
the gateway's user.

## Contents

- [Logs and health](#logs-and-health)
- [Restart or update](#restart-or-update)
- [Adding and removing people](#adding-and-removing-people)
- [Which AI clients may connect](#which-ai-clients-may-connect)
- [The assistant skill page](#the-assistant-skill-page)
- [Backups](#backups)
- [Rotating secrets](#rotating-secrets)
- [Revoking access](#revoking-access)
- [Archidekt links and relinking](#archidekt-links-and-relinking)
- [Archidekt writes and the kill switch](#archidekt-writes-and-the-kill-switch)
- [The admin page](#the-admin-page)
- [Watchlists, prices and push notifications](#watchlists-prices-and-push-notifications)
- [Looking at proposals, snapshots, links and the audit log](#looking-at-proposals-snapshots-links-and-the-audit-log)

## Logs and health

```bash
docker service ps mtg_mtg-assistant-gateway mtg_mtg-assistant-mysticforge
docker service logs -f mtg_mtg-assistant-gateway
docker service logs -f mtg_mtg-assistant-mysticforge
curl -s https://mtg.example.com/healthz
```

`/healthz` returns `{"status":"ok"}` when the gateway is up and its database
answers, and HTTP 503 with `"detail":"database unavailable"` otherwise (the
reason is in the gateway's log, never in the reply). It names no version or
service, since anyone can ask it and those would tell a stranger which
project the gateway runs. When Mystic Forge is down, or the Forge
engine is on (`FORGE_REPLICAS` above 0) and does not answer, `status` is
`"degraded"` but the reply is still
HTTP 200: the gateway's own pages and Archidekt tools keep working without
it, so the container is not restarted for it; only research and tests
fail. The admin page's **System** card shows the version, database size and
schema, when the newest backup (and the newest backup copy) was written, and
the research service's and the Forge engine's state as the health check last found them.

The gateway logs one line per notable event to standard output (**Log detail** on the
Settings page, default `INFO`), and one line per request with its method, route, status and
timing, for example `GET /decks/{deck_id} 200 41ms archidekt=30ms idp=0ms`.
That line names the route, never the request: no deck number, Archidekt
username, signed-link token, member ID or query string reaches the log, and
a request no page answers is logged as its first path segment only. An unexpected error is logged with its full traceback, counted
under "server_error" on the admin page, and shown to the person only as a plain
"Something went wrong" page or JSON message. Outbound request URLs are logged
only at `DEBUG`. Docker keeps at most three 10 MB log files per container
(the `logging:` block in the stack and compose files), so logs can't fill a
small disk; raise `max-size` there if you want more history. Nothing is sent
to any outside error-tracking or analytics service.

If research tools answer "The research service can't be reached right now.",
the gateway is fine but can't reach Mystic Forge. Check that service and its
logs.

## Restart or update

The gateway tells you when there is something to update to: twice a day it asks GitHub for the
project's newest release, and when that is newer, every page shows admins a notice and the admin
overview (**Admin**, **Updates**) shows these steps with the version filled in. It never pulls an
image or restarts itself. **Check for new versions** on the Settings page (or
`MTG_UPDATE_CHECK=false` in the stack) turns the check off.

An update is a fresh install on top of your data: the newest stack file, the newest example
variables file with your values, deploy. [UPGRADING.md](UPGRADING.md) has the steps. There is no
backup to take first: before a new version upgrades the database, the gateway saves a copy of it
([Backups](#backups)).

In Portainer: **Stacks** → `mtg`. With a pinned version (for example
`0.6.6`), change `MTG_TAG` first ([VERSIONS.md](VERSIONS.md)); with
`MTG_TAG=latest` the update pulls the newest version. Then click **Update the
stack** (if your stack uses the Repository build method, the button is called
**Pull and redeploy**), and in the box that asks “Are you sure?” make sure **Re-pull image and redeploy** is on,
then click **Update**. Or from the command line:

```bash
docker service update --force mtg_mtg-assistant-gateway       # restart
docker service update --image ghcr.io/theuncleben/mtg-assistant-gateway:<tag> mtg_mtg-assistant-gateway
```

Updates are `stop-first`, so expect a few seconds of downtime. On a stop the
gateway finishes requests already running for up to 100 seconds, then lets a
deck apply running in the background go on for up to 90 seconds more; the
stack gives it 200 (`stop_grace_period`) before Docker kills it. An apply that a crash or a kill still cuts off is marked failed when the
gateway starts again, with a pointer to the snapshot taken before it. A failed
update is not rolled back automatically: you go back by deploying the older version, which from
0.7.37 on puts back the copy saved before the upgrade by itself (below).
Signed-in
assistants keep working because tokens live in the database on disk. Linked
Archidekt accounts and proposals survive restarts too. (One exception: the
first start of 0.6.1 or newer after an older version signs everyone out once,
because sessions from before have no identity-provider tokens on file for
the live membership check. See the CHANGELOG.)

A release can upgrade the database on start. Before it does, the gateway saves a copy of the
database, and an older version from 0.7.37 on, started on the upgraded file, puts that copy back
by itself. 0.7.36 and older refuse to start on a database a newer version upgraded (`database
schema version ... is newer than this gateway supports`); going back to them is by hand
([UPGRADING.md](UPGRADING.md#going-back-to-an-older-version)). Only the very first release,
0.1.0, had no such check.

## Adding and removing people

People are managed in Authentik, not in the gateway. To add someone, put
their Authentik account in the group bound to the MTG Assistant Gateway application
and send them [ONBOARDING.md](ONBOARDING.md). Step by step in
[IDP-AUTHENTIK.md](IDP-AUTHENTIK.md#8-add-people-accounts-invitations-groups).
To remove someone, see [Revoking access](#revoking-access).

## Which AI clients may connect

Who can sign in is decided in Authentik. Separately, the gateway accepts two
kinds of AI client:

- **Clients that register themselves** (Dynamic Client Registration, for
  example Claude's "Register automatically"). Always on.
- **Clients that identify themselves with a published description** (a
  Client ID Metadata Document, for example Claude's "Use Claude's published
  identity"). The client's id is an `https` web address. The gateway fetches
  the JSON document there, checks it, and caches it for somewhere between
  five minutes and a day, depending on the document's `Cache-Control`
  header.

Every sign-in from an AI client, of either kind, first shows the gateway's
**Connect an application** page. It names the client and the host the sign-in
returns to, and Authentik opens only after **Approve and sign in**. Authentik can't tell
AI clients apart (they all reach it through the gateway's one OIDC client), so
without this page anyone could register a client of their own and send a
signed-in member a link that hands them that member's access.

Fetching an address a client hands you is risky, so it's locked down:
`https` on port 443 only, a hostname rather than an IP address, every DNS
answer has to be a public address, and the connection goes to the address
that was checked (the certificate is still checked against the hostname).
Redirects aren't followed, one five-second deadline covers the whole fetch
(including waiting for a slot), documents over 64 KB are refused, at most
eight fetches run at once (one per site), and an address that failed isn't tried again for a
minute. Only public clients are accepted (`token_endpoint_auth_method`
`none`).

So that nobody can use the gateway to send requests to someone else's site,
a client address with a query string (`?...`) is refused, a failed fetch
blocks every other new address on that host for a minute, and requests that
actually go out are limited to 10 a minute per site and 60 a minute in all.
A "site" is the registrable domain (`example.com`, `example.co.uk`), so
subdomains share one budget. Only a request that is about to be sent counts:
an address refused without one (not on the allowlist, an IP address, a name
that doesn't resolve or resolves to a private address) uses up nothing.

A client that a member has completed a sign-in through (remembered for 180
days after its last sign-in) is never held back by those limits: its
document is fetched in a lane of its own (its own fetch slots and DNS
threads) that first-time addresses can't use or fill, and while its server
can't be reached (or answers 5xx, 408 or 429) the last good copy is used
for up to a week past its expiry (never once
the server itself has withdrawn or changed the document to one that isn't
accepted). So once Claude or ChatGPT has connected here, nobody can lock
it out by pointing junk addresses at the gateway. A host on
`MTG_CIMD_ALLOWED_HOSTS` isn't blocked after a failure, but its new
addresses still count against the budgets. A name whose DNS doesn't answer
within 2 seconds counts as failed. A client connecting for the very first
time can still be delayed by someone who keeps the fetcher busy with junk
addresses (on an open gateway, on several domains of their own; with an
allowlist, on the allowed hosts); it connects once that stops.

What one document may store is capped like a self-registered client (at
most 20 redirect URIs of up to 2000 characters, 8 KB in all), and the cache
keeps at most 1000 documents, at most 50 per site; when it is full, the site
with the most cached documents loses its oldest one first. Clients a member
has signed in through are never removed by these caps.

Two optional stack variables control this:

| Variable | Default | What it does |
| --- | --- | --- |
| `MTG_CIMD_ENABLED` | `true` | `false` turns published descriptions off; only self-registering clients can connect. |
| `MTG_CIMD_ALLOWED_HOSTS` | empty: any public `https` host | Comma-separated hostnames whose documents are accepted. Subdomains count too, so `example.com` also allows `docs.example.com`. A client whose document lives anywhere else can't connect with its published identity (it can still register itself). |

**Our advice: leave `MTG_CIMD_ALLOWED_HOSTS` empty.** The tradeoff is that
anyone who can reach `/authorize` can make the gateway fetch a document from
any public host, under the limits above. Narrowing the list closes that, but
you have to include every client you use. Claude and ChatGPT each have their
own host (OpenAI says ChatGPT also uses a published identity, reported), so
listing only one locks the other out, and neither hostname has been
confirmed for this guide. If you do want to narrow it, sign in once from
each client first, then read its host off the confirmation page ("identified
by ...") or the audit log, where each document is recorded as
`cimd_accepted` or `cimd_rejected` with its address:

```sql
SELECT datetime(at, 'unixepoch') AS when_utc, event, client_id, detail_json FROM audit_log
WHERE event IN ('cimd_accepted', 'cimd_rejected') ORDER BY at DESC LIMIT 20;
```

(How to run SQL like this is in
[Looking at proposals, snapshots, links and the audit log](#looking-at-proposals-snapshots-links-and-the-audit-log).)

Change either variable in Portainer (**Stacks** → `mtg` → environment
variables) and update the stack.

## The assistant skill page

Signed-in people download the Claude skill and copy the ChatGPT instructions
at `https://mtg.example.com/skill`. The files are part of the assistant
plugin, `plugin/mtg-gateway/` in the repository
(`skills/mtg-gateway/SKILL.md` and `chatgpt-instructions.md`). The image
copies that to `/usr/share/mtg-gateway/plugin`, so a new image brings new
skill text and a new plugin archive at `/plugin/mtg-gateway.zip` (or `/plugin/<short form of the gateway name>.zip` when the Settings
page's **Gateway name** is your own).

To serve your own edited copy without rebuilding, mount a folder with the
same layout (`mtg-gateway/` inside it) at `/usr/share/mtg-gateway/plugin` in
the gateway (a `volumes:` entry in the stack or Compose file). The `/skill`
page, `/install` and the plugin marketplace all read from there.

## Backups

**What's backed up:** the gateway's SQLite database. It holds users
(identity provider subject, name, email, groups, disabled flag), registered
OAuth clients, hashed tokens, which Archidekt account each member linked,
proposals, deck snapshots, deck reports, scan sessions, usage counters and
the audit log. Mystic Forge keeps nothing worth backing up.

The copy is cleaned in memory before it is written, so a backup briefly
needs about as much free memory as the database file is large.

**What isn't, in the nightly and by-hand backups:** anyone's sign-in (the copy saved before a
database upgrade is different, see below). Every member's stored Archidekt session
and the identity provider's tokens kept for the live membership check are
blanked in the copy before it is written (the live database keeps them), so
a backup file never holds a way into someone's Archidekt account. After a
restore, everyone signs in again and relinks Archidekt on `/account`. The
Fernet key isn't in the backup either: it's a Docker secret and stays out on
purpose. Keep your copy of the key with your other credentials.

Separately, with backup copies on (**Keep a backup copy on Archidekt** on the
Settings page, on by default), every
applied edit also leaves a private backup copy of the deck in the user's own
Archidekt account, except the deck page's own saves, Card search's Add to deck,
and a pasted list or scan added on the deck page with its backup box unticked (see
[Archidekt writes](#archidekt-writes-and-the-kill-switch)). Those live on Archidekt,
not in your backups.

- **Nightly:** at the Settings page's **Nightly backup hour (UTC)** (3 by
  default) the gateway writes `mtg-gateway-<timestamp>.sqlite` into
  `MTG_BACKUP_DIR` and deletes copies older than **Days of nightly backups
  kept** (14 by default). Each copy is a standalone file (no
  `-wal` beside it) that passed SQLite's `quick_check` before it was kept; a
  copy that fails is not kept, the failure is logged and the admin page says
  so. The copy is read through its own connection, so the gateway keeps
  answering while it runs.
- **A second copy:** set `MTG_BACKUP_COPY_DIR` to another folder on the host
  (a second disk, or shared or network storage; only the live database needs
  local disk) and every backup, nightly or run by hand,
  is also copied there, owner-only, and pruned after the same
  number of days. It needs `MTG_BACKUP_DIR` as well. A failed copy
  is logged and shown on the admin page; the backup in `MTG_BACKUP_DIR`
  still counts. The stack and compose files mount the folder at
  `/backup-copy`; it must already exist on the node that runs the gateway
  (on Swarm, the `MTG_NODE` node). With the variable left out they mount
  `/dev/null` there instead, which the gateway reads as "no copies". At
  start the gateway makes the folder itself (not what is in it) owned by its
  `PUID`/`PGID`. On a network share the owner-only permissions hold only if
  the share keeps them, so give the share itself restricted access. The
  gateway's data folder stays on that node's local disk: on Swarm it is not
  shared between nodes, so the copy folder is the one that can be on
  storage every node sees.
- **Before a database upgrade:** when a new version has to upgrade the database, it first saves a
  full copy in `<MTG_BACKUP_DIR>/before-upgrade/` (inside the data folder when `MTG_BACKUP_DIR`
  isn't set), checks it, and only then upgrades; without a good copy it doesn't upgrade or
  start. The newest 3 are kept, and any older than **Days of nightly backups kept** are deleted. Unlike the nightly
  backups, this copy keeps members' Archidekt sessions and the identity provider's tokens (still
  encrypted with the Fernet key, which isn't in it), so going back needs nobody to relink; it is
  never copied to `MTG_BACKUP_COPY_DIR`. An unlink, a disable or a **Delete my data** is made in
  every copy too, at once.
  Going back is in [UPGRADING.md](UPGRADING.md#going-back-to-an-older-version).
- **Back up right now:**

  ```bash
  docker exec --user 1000:1000 $(docker ps -q -f name=mtg_mtg-assistant-gateway) mtg-gateway backup
  ```

- **Restore:** stop the stack, replace `<MTG_DATA_DIR>/mtg-gateway.sqlite`
  with a backup copy (delete any `-wal` and `-shm` files next to it), start
  the stack.

  A restore also undoes every revocation made after the backup was taken:
  tokens you revoked and browser sessions people logged out of come back,
  and accounts you disabled on the admin page are enabled again (disable them again after the restore). The data of members who deleted it
  since then comes back as well, so delete those members again: on the admin
  page, the member's menu, **Delete data…**. Archidekt links don't come back: the
  backup holds none, so everyone relinks. Phones don't stay connected either:
  backups from 0.7.39 on hold no phone keys, so each member who uses
  push notifications opens Account › Account details in the Android app and presses
  **Save push notifications** again. Before you start the stack again,
  end every session in the restored file so everyone signs in once more
  (which re-checks their Authentik groups). On the gateway's node, as the
  `PUID` user (`1000` here):

  ```bash
  sudo -u '#1000' python3 -c "import sqlite3; c=sqlite3.connect('<MTG_DATA_DIR>/mtg-gateway.sqlite'); \
  print(c.execute('UPDATE tokens SET revoked=1').rowcount, 'tokens'); \
  print(c.execute('DELETE FROM browser_sessions').rowcount, 'browser sessions'); \
  c.execute('DELETE FROM auth_codes'); c.execute('DELETE FROM login_sessions'); c.commit(); c.close()"
  ```

  Everyone then reconnects their assistant, signs in to `/account` again and
  relinks Archidekt there.

  A backup from before 0.7.30 has no marks on the members' notification
  topics, so at the next start every member who had a topic gets a new one
  and their phones have to connect again, as after **Disconnect my phones**.

## Rotating secrets

Swarm secrets can't be edited. To rotate one, create a new secret under a
new name, point the stack's `secrets:` entry at it (map it to the old name
inside the container, as in
[IDP-AUTHENTIK.md](IDP-AUTHENTIK.md#7-gateway-settings-and-the-docker-secret),
or change the matching `*_FILE` variable), redeploy, then remove the old
secret.

| Secret | What happens when you rotate it |
| --- | --- |
| `mtg_session_secret` | Safe any time. Sign-ins in progress fail once, and anyone with `/account` or a review page open has to reload it. |
| `mtg_oidc_client_secret` | Rotate it together with the client secret on the Authentik provider. |
| `mtg_ntfy_token` | Safe any time. The gateway and ntfy both use it and read it when they start, so point both services at the new secret in the same redeploy (Compose: `docker compose up -d --force-recreate gateway ntfy`). Restarting ntfy drops the messages phones haven't picked up yet. |
| `mtg_fernet_key` | Every stored Archidekt session becomes unreadable, so everyone has to relink at `/account`. The identity-provider tokens kept for the live membership check become unreadable too, so everyone is signed out once on their next request and signs in again (their AI apps reconnect once). Proposals aren't affected. |

## Revoking access

1. Take the person out of the `MTG_REQUIRED_GROUP` group in Authentik, or
   deactivate or delete their Authentik user. That's enough.
2. The gateway notices on their next request. Before serving any request
   that carries a browser session or a gateway token, it asks Authentik's
   userinfo endpoint for the person's current groups (the answer is cached
   for `MTG_MEMBERSHIP_CHECK_TTL` seconds, 5 by default). So that reads
   don't wait for Authentik, a page being read (a GET outside `/admin` and
   `/api/v1/admin`) and an assistant's call of a tool marked read only
   (reading, proposing, amending, withdrawing, combining) are answered at
   once and Authentik asked in the background whenever Authentik let that
   sign-in in before, so the first read after a pause never waits (after a
   gateway restart, only while Authentik's last yes is under a day old).
   Changes (every non-GET website request, deck-page saves included),
   applies (`apply_proposal` and every other tool not marked read only),
   admin pages and the admin API wait for the answer, as does any other
   assistant request and every request once a background check found
   Authentik unreachable. So a removed member is refused on their next
   change, apply or admin page, and can read (pages, or through an
   assistant) for the moment the background check takes; `MTG_MEMBERSHIP_CHECK_TTL=0` makes every request wait for
   Authentik's answer instead. Someone taken out of the group loses every
   gateway token, every browser session (web pages and Android app), the
   Authentik tokens the gateway kept, and their stored Archidekt session,
   all at once on that next request (see the note on **Disable** below);
   the audit log gets a `membership_revoked` row with the reason
   `not_in_group`.

   The gateway keeps Authentik's tokens per sign-in: each browser and the
   Android app has its own, and the member's AI apps share the ones from
   their latest AI-app sign-in. When Authentik refuses one sign-in's tokens
   (a refresh token that ran out, a session ended at Authentik, or a
   deactivated or deleted user, which Authentik answers the same way), only
   that sign-in ends: that browser is signed out and its next page says the
   sign-in service asked for a new sign-in. The member's other devices,
   their AI apps' tokens and their Archidekt link are kept. An AI app is
   refused (403, `sign_in_again`) only while none of the member's sign-ins
   is honoured, and works again with the same tokens once they sign in on
   the website; a deactivated user can't, so their kept tokens give nothing
   and end at their own times. The audit log gets a `membership_unverifiable`
   row with the reason (`idp_refused_refresh`, `idp_refused_userinfo` and so
   on) and which sign-in (`website` or `assistant`). To cut a deactivated
   user's AI apps off at once, press **Revoke tokens and sessions** or
   **Disable** too. While a member is active, the gateway also renews each of
   their other sign-ins' Authentik tokens in the background once a day, so a
   device left for a few days still finds its sign-in honoured.

   Taking someone out of `MTG_ADMIN_GROUP` works the same way: the admin
   page is gone on their next request.

   **Also press Disable on `/admin/users` when you remove someone.** Taking
   them out of the group cuts their access to the gateway at once, but their
   stored Archidekt session is only deleted when they next try to use the
   gateway. If they never come back, it stays on the server until an admin
   presses **Disable** or **Unlink Archidekt**, or until the session expires
   (about 40 days after they linked; the hourly expiry purge then deletes it).
   **Disable** deletes it at once and keeps them out even if they are put
   back in the group by mistake. The same holds for someone deactivated or
   deleted in Authentik.

   **Optional: the hourly removed-member clean-up.** With an Authentik API
   token that may view only the gateway's one or two groups and its own tokens (setup in
   [IDP-AUTHENTIK.md](IDP-AUTHENTIK.md#12-optional-removed-member-clean-up);
   the token can read those groups' members' usernames, names, emails and
   attributes, and the service account can make itself new tokens, so to
   cut it off, delete the service account),
   the gateway asks Authentik once an hour who is in `MTG_REQUIRED_GROUP`
   and `MTG_ADMIN_GROUP` and deletes the stored Archidekt session of every
   linked member who is in neither or is deactivated (audit row
   `archidekt_link_swept`). An answer it can't trust (an error, an empty
   or partial answer, nobody it knows among the members, more than three
   and more than a quarter of the links at once) deletes nothing and
   is logged as `removed-member clean-up skipped, nothing deleted: …`.
   Members' Account pages say whether it is on. It doesn't replace
   **Disable**, which also keeps the person out.

   If Authentik can't be reached, the gateway refuses requests with a 503
   ("The sign-in service can't be reached right now, so your access can't be
   confirmed") and
   revokes nothing; everything works again once Authentik answers. If
   Authentik answers but has no refresh token on file for someone (the
   `offline_access` scope mapping is missing, see
   [IDP-AUTHENTIK.md](IDP-AUTHENTIK.md#4-create-the-oauth2openid-provider)),
   that person's sign-ins end once Authentik's access token runs out, and
   they sign in again (audit row `membership_unverifiable`).

   You can also revoke someone's tokens and sessions yourself, without
   touching Authentik: the admin page's **Revoke tokens and sessions** or
   **Disable** ([The admin page](#the-admin-page)), or by hand:

   ```bash
   docker exec -it --user 1000:1000 $(docker ps -q -f name=mtg_mtg-assistant-gateway) \
     python -c "import sqlite3; c=sqlite3.connect('/data/mtg-gateway.sqlite'); \
     sub=c.execute('SELECT sub FROM users WHERE email=?', ('person@example.com',)).fetchone()[0]; \
     print(c.execute('UPDATE tokens SET revoked=1 WHERE sub=?', (sub,)).rowcount, 'tokens'); \
     print(c.execute('DELETE FROM browser_sessions WHERE sub=?', (sub,)).rowcount, 'browser sessions'); \
     c.commit()"
   ```

3. If you cut someone off on the gateway only (not in Authentik), unlink
   their Archidekt account too if you want (next section). A removal in
   Authentik already did that.

Registered AI clients (one per connector someone added) that never finished
a sign-in, or whose tokens have all expired and been cleared out, get
deleted by the hourly cleanup after seven days. Nothing to do by hand; the
client registers again next time someone connects.

The same cleanup bounds what anyone on the internet can fill the database
with: audit log entries older than a year are deleted, the anonymous ones
(client registrations and client-metadata fetches) are also capped at the
newest 5000 and keep only a short summary, unfinished sign-ins are capped
at 5000 (expired ones are also dropped whenever a new sign-in starts), and
unused registered clients at the newest 2000.

Unfinished sign-ins are the part a flood could use against people signing in
at the same time, so they are capped more carefully: at most 10 per browser,
500 per AI client (the web pages count as one client), and 5000 in all, and
when a cap is reached the network (IP address, or /64 for IPv6) holding the
most unfinished sign-ins loses its oldest one. Someone hammering `/login` or
`/authorize` therefore only pushes out their own sign-ins. Each network may
also start at most 30 sign-ins a minute; the 31st gets a "too many sign-in
attempts" page. This depends on the gateway seeing each visitor's address:
it takes it from `X-Forwarded-For` only when the request comes from an
address in `MTG_TRUSTED_PROXIES`. The rate limit applies only to public
addresses. A request from a private, loopback, link-local, CGNAT
(`100.64.0.0/10`, which Tailscale uses) or IPv6 ULA address, or from an
address in `MTG_TRUSTED_PROXIES`, isn't rate-limited: such an address is
usually your reverse proxy, and if the gateway doesn't trust it, every
visitor arrives from it and shares one limit, so anyone could block every
sign-in. The per-browser and per-client caps still apply to them, and all
those visitors count as one network. When 50 different browsers have started
sign-ins from one address, the gateway logs a warning (once per address)
naming it and suggesting you add it to `MTG_TRUSTED_PROXIES`. A reverse
proxy on a public address must be in `MTG_TRUSTED_PROXIES`, or every visitor
shares its 30-a-minute limit and anyone can use it up. The cleanup runs
at start and then every hour, with or without backups. It also keeps the
newest snapshots of each member's deck (**Restore points kept per deck** on
the Settings page, 25 by default, 5 to 100; plus any a pending restore
needs), usage counters for 400 days and remembered deck covers for
180 days. Closed proposals (expired, rejected, failed, withdrawn, replaced)
go 30 days after they were made, applied ones a year after they were
applied. A member keeps at most their newest 100 closed (or expired) proposals: each new
proposal deletes any older ones beyond that. Snapshots and reports stay with the member, not with the Archidekt
account: after unlinking and linking another Archidekt account, the member
still sees the snapshots and reports taken before (they are the member's own
backups); they age out with the limits above or go with **Delete my data**.
"Delete my data" removes a member's rows from the live database and from the
copies saved before database upgrades; the nightly backups in `MTG_BACKUP_DIR`
keep a copy until they age out after **Days of nightly backups kept** (never the member's
Archidekt session, which backups leave out, nor from 0.7.39 on the member's phone key). A flood of sign-up attempts can therefore cost a connector that was
registered but not used yet; that client just registers again. To slow
floods down at the proxy, see the optional rate limit in
[DEPLOY.md](DEPLOY.md#7-reverse-proxy).

## Archidekt links and relinking

Users link and unlink themselves on `/account`. A link stops working when
Archidekt stops accepting the stored session (the gateway marks it revoked
and tells the user to relink), when you rotate `mtg_fernet_key`, or when
someone unlinks. The fix is always the same: the user signs in at `/account`
and links again. The gateway never sees or stores the Archidekt password
beyond that one login.

To unlink someone yourself (deletes the stored session, same as their
button):

```bash
docker exec -it --user 1000:1000 $(docker ps -q -f name=mtg_mtg-assistant-gateway) \
  python -c "import sqlite3; c=sqlite3.connect('/data/mtg-gateway.sqlite'); \
  print(c.execute(\"UPDATE archidekt_links SET status='revoked', secret_enc='' WHERE sub=(SELECT sub FROM users WHERE email=?)\", ('person@example.com',)).rowcount); c.commit()"
```

That deletes only the gateway's copy. Whether the session also stops working
on Archidekt's side, and whether changing the Archidekt password ends it, is
not known; nobody has tested either.

### What members are told before they link

The link form shows a fixed disclosure that no setting turns off (the text is
in `src/mtg_gateway/link_disclosure.py` and in
[USING.md](USING.md#what-linking-archidekt-gives-the-gateway)). It tells
members plainly that whoever has access to the server and the
`mtg_fernet_key` secret can open their stored Archidekt session and act as
them on Archidekt until it expires, that you can read everything else the
gateway keeps about them, and that you control the code. Members tick a box
to say they have read it. Keep it true: if you change what the gateway stores,
logs or backs up, change the disclosure too.

### When a link stops working

Account details shows each member the date their link stops working, read
from the expiry Archidekt wrote into their own stored refresh token (about 40
days after linking, measured on 2026-10-05; the refresh token is not renewed
along the way). Every hour the gateway deletes stored sessions past that date
and writes an `archidekt_link_expired` audit row with the reason
`session expired`; the member links again. Each stored session is also sealed
to its member inside the encryption, so a session copied to another member's
row opens nothing. A session stored by 0.7.6 or earlier carries no owner, so
the first start of 0.7.7 seals it to whichever member's row holds it then. Only that first start does: an unsealed session found at a later start (copied in from an old disk image, or written by an older version after a rollback) is deleted, with an `archidekt_link_unsealed` audit row, and that member links again.

<a id="deck-writes-and-the-kill-switch"></a>

## Archidekt writes and the kill switch

The gateway only writes to someone's Archidekt account in two steps:

1. `propose_deck_changes` (edit a deck), `propose_new_deck` (create one) or
   `propose_restore_snapshot` (undo an edit) saves a proposal with the exact
   diff.
2. The user approves it: with Apply on the card their AI app shows next
   to the proposal (Claude, ChatGPT; **Apply buttons in the chat** on the
   Settings page) or with the Apply
   button on `/proposals/<id>`. A user who chose a looser approval mode on
   Assistants (Account) lets the assistant apply low-risk changes (semi) or
   nearly everything (auto) itself with `apply_proposal`; see below. On
   `/proposals` the member can also check several waiting changes and apply
   them together (one deck at a time, oldest first, one snapshot per deck),
   and in the chat the `show_waiting_changes` card offers Apply with their number
   for the app's own; the result page offers Undo.

Applying an edit or restore:

- re-reads the deck and checks the change still fits it; one that would now
  do something else is not sent and is marked Needs a look;
- saves a snapshot in the gateway's database;
- copies the deck into the user's backup folder on Archidekt (**Backup folder
  on Archidekt** on the Settings page, "MTG Gateway Backups" by default) as a
  private deck (**Keep a backup copy on Archidekt**, on by default). If that copy
  fails, nothing changes and the proposal stays pending;
- sends the change one card at a time, then reads the deck back to check
  it;
- refuses to apply the same proposal twice.

Applying a new deck creates it (private unless the user asked otherwise),
adds the cards and checks it the same way. A waiting proposal expires after
**Days a change waits for approval** on the Settings page (7 by default). The gateway deletes a deck only on its
owner's own press: on a deletion proposal's review page, or with Delete deck
on the deck's page. A proposal left in `applying` by a restart
mid-apply is marked `failed` at startup, with the snapshot and deck IDs in
its result; one somehow still `applying` six hours after it started is marked
the same way by the regular clean-up.

Writes have been run live against a throwaway Archidekt account (create,
add, remove, quantity changes, categories, commander, and the backup folder
and copy). Still, make your own first edit on a deck you don't care about,
and check the result on Archidekt.

**The kill switch is `MTG_WRITES_ENABLED`.** It decides whether any proposal
can be applied. It is on by default (`true`, also when the line is empty or
missing); it is not on the Settings page.

- **To turn writes off:** set it to `false` in the stack's environment
  variables (Portainer, or `.env` with Compose) and update the stack. Any
  value other than `true`, `1` or `yes` (in any case) turns writes off. It
  kicks in when the service restarts. It also covers every change
  made by hand on the deck settings page and the Folders page: deleting a
  deck and creating a folder (since 0.7.25), the cover image, tags,
  moving a deck to a folder and renaming a folder (since 0.7.26), and likes,
  bookmarks, follows, comments, collaborators and binder edits (since
  0.7.27). Nothing is sent to Archidekt for any of them.

With writes off, people can still sign in, link Archidekt, use research
tools, and make and review proposals. Applying answers "Archidekt writes are
switched off on this gateway, so nothing was sent to Archidekt." and nothing
reaches Archidekt. A proposal made while writes were off can be applied once
you turn them back on, as long as it hasn't expired and it still fits the
deck.

### Approving on the card in the chat

With **Apply buttons in the chat** on (the default), an AI app that renders MCP Apps
(Claude on the web, desktop and phones; ChatGPT) shows every proposal as a
card with the change, each card's picture, and Apply and Reject buttons.
The buttons call the `confirm_proposal` tool, which the app offers to the
card and not to the model, and which needs a one-time code the gateway
puts only in the tool result's `_meta` (handed to the card, kept out of the
model's context). A call without the right code is refused and logged as
`approval_refused`, with nothing sent; the code is tied to the proposal, the
member and the app that proposed, and is spent by the apply. Apply also
sends the status the card showed: a change held since (for example, the
change it would replace was applied in the meantime) is refused with nothing
sent, and the card shows the hold, even when the app does not let the card
read the change again first. The waiting changes card's Apply, and Apply
with a number on either card, send what they showed too. Apply refuses a change held
since, as above. Apply with a number leaves it out, lists it as not sent with why it is
held, and goes on with the rest. The review page refuses such a change too,
and the Proposals page's Apply confirm leaves it out in the same way. The gateway
cannot see who pressed; it relies on the app keeping the tool and the code
away from the model, as the MCP Apps standard says. Set it to `false` and
the card, the code and the tool disappear: members use the review page.
An app that cannot show the card (Claude Code, older clients) sees the text
and the review link as before; Claude Code can also open the review page
for the member when the assistant calls `apply_proposal`.

### The other cards in the chat

The same switch covers the two pickers, which show and relay rather than
apply: the printings of a card (`card_printings`) and the cards read from
photos or a list (`resolve_cards`). A tap on them reaches the assistant as
plain text, or opens a page; they call no tool. Since 0.7.33 no other tool
shows a card; the deck, account, comparison, statistics, deck-list and scan
cards stay registered so that older chats can still draw them. A card tells
the assistant what was pressed through the model context only; since 0.7.46
no card posts a chat message in the member's name. A card's printings are too big for a tool result,
so the printings card gets a signed link to `GET /cards/data/<token>`: the
token names the member, what it is for and which card, and expires after
ten minutes (`mtg_fernet_key` signs it). The endpoint serves the member's
own data only, to a member who still exists, is enabled and still in the
required group,
without cookies; an expired, forged or used-up token (twenty fetches)
answers 404 `expired`, a removed member 403 `forbidden`, a card that is
gone 404 `not_found`, Scryfall asking the gateway to wait 429
`rate_limited`, an unreachable Scryfall 503 `unavailable`, the member's
other card lookups still running 503 `busy`, and each hit is a `card` metric. The first answer is kept for the link's lifetime, so a
replayed link costs no Scryfall call. The token is the URL's
last path segment, so a reverse proxy that logs request paths keeps it for
as long as it keeps its access log; that is acceptable: the link expires
ten minutes after the tool call, answers twenty fetches at most, and
returns only that member's own data, so a logged token cannot be used
against anyone. The gateway's own request log names the route,
`/cards/data/{token}`, never the token itself (0.7.9). Don't add a custom
`location` for `/cards/data/` to Nginx Proxy Manager's Advanced tab to
keep it out of the log: NPM's generated `proxy.conf` already carries the
`proxy_pass` for the host, and the extra block took a gateway offline
(0.7.4's optional step, withdrawn in 0.7.9). The AI app loads
each card's pictures from Scryfall directly, never through the gateway.
Turning **Apply buttons in the chat** off removes every card and this endpoint.

### Approval modes: when the assistant may apply by itself

Each member picks an **approval mode** on Assistants (Account). It is
theirs alone: it governs only their proposals, their decks and the apps they
connected, and it can only be set there, in their browser session (never
over MCP or the API, so a tricked assistant cannot loosen it). Every change
of mode is in the audit log as `approval_mode_set`.

**One mode for each assistant.** Under Account › Account details ›
**Assistants**, each connected assistant has its own mode. The member's own
choice there, **Default for new assistants**, is the mode every assistant
starts with and follows until the member gives it one of its own. Assistants
are told apart by where they send the member back after sign-in, never by the
name they give themselves: every app on claude.ai's hosts is one assistant,
"Claude" (the web, desktop and phone apps, and Claude connecting again), every
one on chatgpt.com's is "ChatGPT", and any other app, and one on localhost
such as Claude Code, is its own. A proposal follows the mode of the assistant
that made it (only that app may apply it). Loosening an assistant's mode asks
the member to confirm in a box that names it; tightening takes effect at
once, for its waiting changes too; disconnecting it forgets its mode. The two
settings below cap every assistant alike. A change of an assistant's mode is
in the audit log as `assistant_mode_set`.

| Mode | What the assistant may apply with `apply_proposal` |
|---|---|
| `manual` (default) | Nothing. Every proposal waits for the member's press on the card or the review page; `apply_proposal` answers `browser_required`. |
| `semi` | Low-risk proposals only (small deck or binder edits and clones; see below). High-risk ones wait for the member's press as in manual. |
| `auto` | Every proposal except those that wait for the member's press on the card or the review page: a restore, a new deck, a commander or companion change, a big edit (more rows than **Rows before an edit counts as big** on the Settings page, default 20), a change to your lists of more entries than that, making a deck public or unlisted, a category change that touches the commander or which cards count in the deck, and any edit of a description that has formatting, such as bold text, links or pictures. In every mode an assistant never applies a proposal that is held (one it depends on was rejected, withdrawn, failed or expired, or the one it would replace was already applied), one waiting for a proposal it depends on, one another app changed after it was made, one that replaces another app's proposal, or one that another app's waiting proposal would replace. |

The risk of a proposal comes from its stored review rows, so it is judged
on what the review page would show, not on what the assistant says:

| Tier | Proposals |
|---|---|
| Low | A small edit to an existing deck or to your binder: at most 5 card rows, each a card added or removed, or a new quantity, category, finish, printing, color tag or custom mana value, no more than 4 copies a row, never a change to which cards are the commanders or to the categories of a row in the commander zone, and never fewer copies of a card that has a row in the commander zone and another row, both in the deck or both in the maybeboard or sideboard; a private copy of a deck (a clone), which changes nothing that exists; and a change to your Archidekt lists (category templates, default categories, color tags, pins or custom cards) of at most 5 entries, with no deletes. (The row limit is **Rows a small edit may have** on the Settings page, default 5.) |
| High | Everything else: more rows than that, adding more than 10 cards from a card package, a commander change, a new deck, restoring a snapshot, the deck's details (name, format, bracket, description, visibility, folder, tags and cover), and its categories (a new category, a new name, Premier, Not in deck or Not in price, or deleting one). A commander change is a change to which cards are the deck's commanders or to the categories of a row in its commander zone (Archidekt's commander categories, whatever they are named): a card moved into or out of the zone, the commander removed, a new card added to it, or any other change to the categories of a row that has a commander category before or after. A commander is a card whose row in the commander zone is in the deck: a row whose primary category is Maybeboard or Sideboard (or another category the deck does not count) is not in the deck, so that card is no commander. It waits for the member's press in every mode. So does a lowered count on a card that has a row in the commander zone and another row, both in the deck or both in the maybeboard or sideboard. Another copy, printing or finish of a commander already there is not a commander change. |
| Consent, destructive | Actions on your Archidekt account (likes, votes, bookmarks, follows, comments, new folders, collaborator changes, deck help requests, reports to Archidekt's moderators, contest entries, deleting for good the row of a card you removed, and profile and email settings), deleting from your Archidekt lists, Premier in your default categories, taking custom cards out of a deck, deleting a deck and clearing your binder are never applied by an assistant: each one waits for your own press, in every mode, on the card in the chat or on its review page (deleting a deck, clearing your binder, deleting the row of a card you removed, and an edit of a comment that has formatting: on the review page only). An edit of a description that has formatting is also approved on its review page only. |

The row limit also holds over 24 hours, for each deck, the binder and the
Archidekt lists on their own: it counts the rows assistants applied without the
member's press, the rows of a change they are applying right now, and the rows a
change had written before it stopped halfway. Where the gateway can't know
whether a row was written (Archidekt's answer got lost, or the gateway restarted
in the middle), the row counts. A change that wrote nothing counts nothing, and
neither does anything the member pressed.

Every proposal result carries `approval_mode`, `risk`, `risk_reason` and
`assistant_may_apply`, and `next_step` tells the assistant whether to call
`apply_proposal` or hand the decision to the member. A propose call never
applies anything itself. One app keeps one
waiting change per deck: a later propose from the same app adds to it.
An apply that failed before anything reached Archidekt (Archidekt didn't
answer, or was busy) waits again with **Try again**; one that stopped
partway (an edit or a restore) offers **Propose the rest**, which the gateway builds from the
snapshot and the deck as it is now. The service re-checks
the mode and the risk inside the apply itself, over MCP and over the REST
API alike, so there is no path around it. An assistant apply the mode does
not allow is logged as `apply_needs_user`. Every apply that changes the
cards or details of one of the member's decks, in every mode, snapshots the
deck first, so an auto-applied deck change can be restored from the History
page. Restoring a snapshot does not put back a deck's folder, tags, cover or custom cards.
Deleting a deck keeps a snapshot too. With backup copies on
(**Keep a backup copy on Archidekt**), an assistant's change, or one applied from its
card or review page, also gets a backup copy on Archidekt. The member's own
saves on the deck page make one only from Paste a list or Add from a scan with
its "Also keep a backup copy on Archidekt" box ticked (unticked unless the
Settings page's **Backup box ticked by default** is on); the deck page's other
edits and Card search's Add to deck, which have no such box, never make one. A binder change, a clone, a new deck
and the other actions on the member's Archidekt account (likes, votes,
bookmarks, follows, comments, new folders and collaborator changes) keep no
snapshot.

Two settings are the operator's, on the Settings page:

- **Approval mode for new members** (default `manual`) is the mode of a
  member who has not chosen a default, and so of their assistants that follow it. Leave it `manual` on a shared gateway.
- **Highest approval mode allowed** (default `auto`, no cap) is the highest
  mode members may choose; a stored choice above it is read as the cap, and the
  Assistants page shows the capped choices disabled.

The trade-off, which the Assistants page states next to the choices: an
assistant can be tricked by text it reads (a web page, a deck description, a
pasted list) into proposing a change the member did not ask for, and in
Semi-auto or Full auto such a change can land on Archidekt without their press. In
manual mode a person's own press always sits between anything the assistant
read and a write to Archidekt.

Tell people to keep `apply_proposal` on "ask every time" (or "needs
approval") in their AI app rather than "always allow": in Semi-auto and Full
auto that's the tool that actually changes their deck or binder.

Each proposal records the app that made it (or "browser"), and the review
page and the proposal list show it. An app may apply or reject only its own
proposals (`other_client` otherwise). When a member disconnects an app on
Assistants (Account), that app's pending proposals are rejected and can no
longer be applied. A member may hold at most 100 pending proposals in all.

An app connected with the read-only scope `mtg.read` can read decks,
proposals, snapshots, reports and the binder but can't propose (deck or binder changes), apply, confirm, reject, run reports or save scans
(`insufficient_scope`). The one thing it keeps is a deck comparison with a
paired solo test (`compare_decks` with `simulate`): stored as a report in the
gateway's own database, labelled with the app's name. It changes nothing on
Archidekt; `run_deck_report` stays a write tool.

### Archidekt rate limiting

The gateway is built to be light on Archidekt. For everyone together:

- one Archidekt request at a time, at least 1 second apart, and at most 30
  in any minute (**Time between Archidekt requests** and **Archidekt
  requests per minute** on the Settings page). A request past that waits its turn, so a long apply slows down
  instead of stopping halfway. Requests made for a member's own pages in the
  browser (an apply pressed on the review page included) take their turn
  before waiting requests from assistants and the deck sync, so opening a
  page isn't stuck behind an assistant's work; the gap and the per-minute
  limit stay the same for every request;
- if Archidekt says "slow down" (HTTP 429), every request stops for the time
  it asks (at most 2 minutes), and nothing is retried meanwhile. When it says
  so to a deck list or a deck search, which it limits sooner than the rest,
  only deck lists and searches stop, and these refusals never count towards
  the five failures below; decks still open and save. A member's
  apply is the one exception: it waits Archidekt's pause out (the full time
  Archidekt asks, even past 2 minutes) and sends the refused request again,
  up to 6 waits and 5 minutes of waiting in all for the whole apply. If
  Archidekt asks for a longer wait than is left, the apply stops at once
  with a plain message that says what had changed. When nothing had, the
  proposal stays pending (it can be approved again later) and its unused
  backup copy is deleted again. An apply's 429s don't count towards the
  five failures below, so they never pause the gateway for everyone;
- while Archidekt can't be asked (requests are paused, Archidekt can't be
  reached, or the member's own Archidekt actions or 10-minute allowance
  leave nothing free), My decks and the home page show the member's deck
  list as it was last read (up to a day old, kept in memory only, so not
  after a restart), with a notice saying how old
  it is, instead of the "Archidekt is busy" page. An assistant asking for
  the list still gets the refusal (`rate_limited` or `unavailable`);
- an unused backup copy whose delete Archidekt refuses for a while (a pause
  running, a 429, a server or network error) is deleted later by the
  gateway itself: one copy per minute at most, for everyone together, never
  while requests are paused, first once the pause is over (plus 30 seconds),
  then at least 10, 20 and 40 minutes apart, and given up after 4 failed
  tries (the copy then stays in the backup folder). These deletes are normal
  requests: their 429s count towards the five failures below;
- a read that times out or gets a server error is retried at most 2 times
  (**Retries of a failed Archidekt read**), after a random wait that doubles
  each time (**Wait before a retry**, 1 second, capped at 10). Writes are
  never retried, so a change can't land twice;
- after five failures in a row all requests pause for a minute, and users see
  "Archidekt requests are paused after repeated failures; try later". It
  clears on its own;
- a member's card lookups are reused for that member for
  an hour (**Reuse card lookups for**; an answer fetched with one member's
  sign-in is never served to another), and anonymous public deck reads and
  deck searches for a minute (**Reuse public deck reads for**; the deck
  page's Reload reads such a deck again). Anything the gateway sends to
  Archidekt clears the deck and search copies. Reads of decks made with a
  member's own sign-in are reused only to show the same member's deck page
  again within 20 seconds (another view, Back), never for a proposal or an
  apply, which always see the live deck; anything the gateway sends to
  Archidekt and the browser's Reload drop that copy. The precon list is kept for
  an hour;
- searches fetch one page per call (decks by bracket, high to low, take up to 6
  once and about one for each page, remembered for 5 minutes or until the gateway sends a change), and a collection export stops at 50
  pages.

Because of this pacing a large apply takes minutes: about 80 seconds for a
40-change edit of cards already in the deck, up to about 2½ minutes when all
40 are new to it, and 6 to 7 minutes for a new deck of 100 different cards
(one lookup and one write per card). An assistant app doesn't wait that long for one tool call,
so after 20 seconds the apply answers "applying" with how far it got and
carries on in the background. A member's own Apply on the review page (or on
the Proposals list) waits 3 seconds instead, then shows the progress.
`proposal_status`, the proposal's review page (which updates itself) and the
in-chat card all show its progress until it ends. Restarting the gateway mid-apply gives it 90 seconds to finish, then
stops it and records the proposal as failed ("interrupted") with what had
already been sent; the snapshot taken before it is kept for an undo.

Requests go out under the gateway's own name (its User-Agent links to this
project) from your server's address. The gateway doesn't hide or disguise
where they come from. The admin page's System card shows these limits and
how many requests were sent, answered from the cache, retried and slowed
down since the gateway started.

**Deck sync.** Archidekt has no webhooks, so the gateway asks it
(**Check Archidekt for deck changes every** on the Settings page, or
`MTG_DECK_SYNC_MINUTES` in the stack; 30 minutes by default, `0` turns it
off). Every 30 minutes
it checks the members who have proposals waiting, and a member opening the
app (any signed-in page) starts a check for them at most once in 5 minutes.
A check reads the member's deck list (one request per 50 decks, at most four);
a deck is read only when it has a waiting proposal and its "updated" time on
Archidekt moved, at most five per check. Only the member's own decks are in
that list, so a deck of someone else's with a waiting proposal (a clone of a
public deck, a collaborator's deck) is read in full at most every 30 minutes,
within the same five; one Archidekt says is gone or private is left alone
for 6 hours. A waiting proposal on a deck that changed is worked out again on
the deck as it is now: it is marked **Updated** when it still does what was
reviewed, or **Needs a look** with the reason when it would now do something
else, on its review page, in the Proposals list, on the chat cards and in
`proposal_status` / `list_my_proposals`. The sync never writes to Archidekt and
never applies, rejects or deletes a proposal or snapshot; it only records a
waiting proposal's status and moves the baseline of one that still fits
(Apply still re-reads the deck and decides for itself). Before each request it
waits until no member's Archidekt work is running or queued and gives up
until the next check if that takes more than 10 seconds; a deck being
applied or restored is left alone; each list or deck read spends one of the
member's own Archidekt actions (see the per-member limit below), and a check
stops while less than a quarter of them would be left;
a member arriving while one of its requests is under way waits for that one
request. It never retries a request, sends nothing while the breaker or a
Retry-After pause is on, and Archidekt failing or asking us to slow down ends
the whole round, so a round adds at most one failure to the breaker. A session
Archidekt rejects ends the check without unlinking (the member's own next
request decides); a token refresh it needs is stored and logged as the deck
sync's. The Updated and Needs a look marks are kept with the proposal, so a
restart keeps them. Not yet confirmed live: whether Archidekt moves a deck's "updated" time on
every card change. If it doesn't, a change can go unmarked, and Apply still
checks the change against the deck as it is now before sending anything. [KNOWN-GAPS.md](KNOWN-GAPS.md)
lists everything else that has not been tried on Archidekt itself.

Each member also has their own limits, so one looping assistant can't keep
Archidekt busy for everyone:

- at most three Archidekt actions running or waiting their turn at once. A
  fourth waits for one of them to finish, up to 20 seconds, with the
  member's own pages ahead of their assistants' work. It gets
  `rate_limited` only when that wait runs out or eight others are already
  waiting;
- at most 120 started per 10 minutes (**Archidekt work per member per 10
  minutes** on the Settings page), refilled evenly. Deck reads, proposals, applies, links and
  research tools (solo test, precon) given an Archidekt deck ID or link all
  count. Past it the member gets
  `rate_limited` until enough of the allowance has refilled;
- at most five failed Archidekt link attempts (wrong username or password)
  in 15 minutes, so the Account page can't be used to guess Archidekt
  passwords from the gateway's address. The attempted username isn't
  logged.

## The admin page

`/admin` is a browser page for whoever runs the gateway. It exists only when
`MTG_ADMIN_GROUP` is set to the name of a group in your identity provider
(set it in the stack's environment variables or in `.env`; the stack and
Compose files already pass it through). Members of that group see it after
signing in; since 0.6.6 they don't also need to be in `MTG_REQUIRED_GROUP`,
because the admin group lets its members sign in too. In the site menu it's
the **Admin** link, shown only to them. For everyone else, and whenever the variable is unset, `/admin`
and everything under it answers 404, so ordinary users can't tell the area
exists. Group membership is what the live membership check last recorded
(at most `MTG_MEMBERSHIP_CHECK_TTL` seconds old, see
[Revoking access](#revoking-access)); a disabled account is never an admin.

What it shows:

- **Overview** (`/admin`): how many people have signed in at least once, how
  many are disabled and how many have linked Archidekt; proposals by state,
  applies, tool calls and errors over the last 30 days, with a line per
  counter kind by day; and a **System** card with the version, database
  schema and size, the newest backup (or the last backup's failure), the
  newest copy in `MTG_BACKUP_COPY_DIR` when it is set (or the last copy's
  failure), and the research service (Mystic Forge) as answering, not
  answering, not checked yet or not configured.
- **Users** (`/admin/users`): every account the identity provider has ever
  signed in, newest sign-in first, with name, email, subject, groups, first
  and last seen, Archidekt username, the AI clients connected, live token
  and browser-session counts, and the action buttons below.
- **Activity** (`/admin/activity`): the audit rows of everyone, newest first, in
  pages, filtered by kind and searched; or those of one person from the Users page (`?sub=`).
- **Metrics** (`/admin/metrics`): totals per counter for the last 7, 30 or 90
  days, 30 to begin with (see
  [the metrics table](#the-metrics-table) below).
- **Card models** (`/admin/models`): the card models the solo test keeps,
  most recently changed first, 100 to a page. Each row shows the card, who
  added it and when, and when it was last changed, with a **Remove** button
  (audited as `card_model_removed`). Each member's models are used only in
  their own tests.
- **Card scanner** (`/admin/scanner`): how far the scanner's picture index
  of every printing has got (see [SCANNING.md](SCANNING.md)), and the
  pictures members kept when the scanner couldn't find a card, newest first,
  with who kept each and when and a **Delete** button. Pictures are deleted
  after 30 days, at most 500 are kept, and one member can keep 50 a day.
- **Settings** (`/admin/settings`): the gateway's settings an
  admin may change without a redeploy (see [the Settings page](#the-settings-page) below).

The same data is at `/api/v1/admin/overview`, `/api/v1/admin/users` and
`/api/v1/admin/metrics`, and the actions at `POST /api/v1/admin/users/<sub>`
(see [API.md](API.md)). Both need the admin's browser session cookie; the
API writes also need the `X-CSRF-Token` header.

The five actions, and exactly what each one does:

| Button | What happens |
| --- | --- |
| **Disable** | Sets `disabled_at` on the user, revokes every token they hold, deletes their browser sessions, any sign-in codes in flight and the identity-provider tokens the gateway kept for them, and deletes their stored Archidekt session (a disabled account can't sign in, so its link isn't kept either; they relink after **Enable**). From then on the gateway refuses them everywhere: a sign-in through the identity provider is rejected with "Your account has been disabled on this gateway" (audited as `login_rejected_disabled`), a token refresh fails (`refresh_rejected`, reason `disabled`), an access token that is still in someone's hands is refused on its next use and its chain revoked (`disabled_user_refused`), and a browser session cookie is treated as signed out. You can't disable your own account. |
| **Enable** | Clears `disabled_at`. Nothing is handed back: the person signs in again and reconnects their assistant. |
| **Revoke tokens and sessions** | The same revocation as Disable (tokens, browser sessions, pending codes, identity-provider tokens) without disabling. The person can sign in again straight away. This is the button version of the SQL in [Revoking access](#revoking-access). |
| **Unlink Archidekt** | Marks their Archidekt link revoked and deletes the stored session, the same as their own Unlink button on `/account`. They can relink any time. |
| **Delete data** | Deletes everything the gateway keeps about that person, the same as their own **Delete my data**: proposals, snapshots, reports, scan sessions, the remembered covers of their own decks (never a cover of someone else's deck they cloned or reported on), the Archidekt link, every app grant and browser session, the identity-provider tokens, the copy of their profile picture, usage counters and the user record. It needs the confirmation tick next to the button, and you can't use it on yourself (use your own Account › Account details). Meant for former members, and for an account left over from an earlier identity provider (the gateway refuses a new provider's account whose `sub` matches an old one until the old one is deleted). Their decks on Archidekt are not touched, and the audit log keeps its rows. If they're still in the group, they can sign in again as a new, empty account. |

Every action writes an `admin_disable`, `admin_enable`, `admin_revoke`,
`admin_unlink` or `admin_delete_data` row to the audit log under the admin's
subject, with the target and counts in `detail_json`, and bumps an `admin`
counter in the metrics table. The person's own activity log shows the
action too, as done by an administrator. The admin page never creates a user or changes a group: that
stays in the identity provider. Disabling only refuses the account on this
gateway; the account itself is untouched.

### The Settings page

`/admin/settings` lists, by section, the settings an admin may change while
the gateway runs: approvals, deck sync, backups (including **Backup folder on
Archidekt**, the folder each member's backup copies go in, "MTG Gateway
Backups" by default, up to 100 characters; a new name applies to the next
copy, and copies already in an older folder are still recognised),
test, watchlists and prices, the gateway's name and log detail,
sign-in times, Archidekt and Scryfall pacing, and card scanning (folded away). Each one shows
its allowed range and where its value comes from: the gateway's default, a
change made here (who and when), or your stack. The row's own text says
whether a change applies at once or after a restart.

- **The feature switches can be set in your stack.** `MTG_WATCHLISTS_ENABLED`,
  `MTG_ARCHIDEKT_BACKUPS`, `MTG_APPLY_IN_CHAT`, `MTG_SCAN_ART_ENABLED`,
  `MTG_UPDATE_CHECK` and `MTG_DECK_SYNC_MINUTES` are empty in the example
  files, so the page manages them. A value in your stack (Portainer's
  variables or `.env`), such as `false`, wins: the page shows that row locked,
  greyed out with its value and naming the variable. When your stack sets any
  of them, a box at the top lists them, each with a link to its row. Empty
  the line again to manage it on the page.
- **The Gateway name can be set in your stack too.** `MTG_SERVER_NAME` is
  commented out in the example files, so the page manages the name. A name
  set there locks the **Gateway name** row in the same way.
- **Sign-in times.** The **Sign-in** section has how long a website or
  Android app sign-in lasts unused (7 days), the longest it lasts however
  much it is used (30 days), and how long an assistant's access (1 hour) and
  refresh (30 days) last. A change applies to the next sign-in or token, with
  no restart. The assistant refresh time is also when the member connects the
  assistant again, counted from its sign-in, and a change to it applies to
  sign-ins already made at their next refresh. `MTG_BROWSER_SESSION_TTL`, `MTG_ACCESS_TOKEN_TTL` and
  `MTG_REFRESH_TOKEN_TTL` (empty in the example files) lock their rows; the
  longest time has no stack variable. The unused time can't be longer than
  the longest time. How long a sign-in lasts at your identity provider is
  still set there.
- **Pacing stays within bounds.** The Archidekt and Scryfall pacing can be
  set to ask less often than the gateway's defaults, with one row that can
  also ask more often: **Archidekt requests per minute** goes from 1 to 40 (30 by
  default; 0.7.32 lowered it from 40). Raise it only if Archidekt has said
  it can take more.
- **Some settings stay in the stack only**: the identity provider, secrets,
  the membership check, `MTG_WRITES_ENABLED` and the folders on
  disk ([DEPLOY.md](DEPLOY.md#environment-reference)).
- Every change is in the activity log as "Gateway setting changed", with the
  setting's name and its old and new value, under the admin's account. Three
  ask for a tick first: turning Archidekt backup copies off (edits then have
  no copy on Archidekt), and lowering the backup copies or the restore points
  kept per deck (older ones are then deleted).

### The metrics table

The database has a `metrics` table of per-day counters: one row per UTC
day, user, `kind` and `name`, with a count `n`. Kinds are `tool` (one per
tool call, by tool name, counted in the MCP middleware, so research calls
relayed to Mystic Forge count too), `error` (a tool call that failed or
reported an error, and `server_error` for a request that hit an unexpected
problem), `api` (one per JSON API call, by method and route), `card` (one
per card data link used, by kind) and `admin` (one per admin action). A
counter that can't be written is logged and dropped; nothing else depends
on it. The admin Overview sums the last 30 days, and the Metrics page 7, 30 or 90 days as chosen; the
`days` query parameter of `/api/v1/admin/metrics` goes up to 365. The
30-day totals in SQL:

```sql
SELECT kind, name, SUM(n) AS n FROM metrics
WHERE day >= date('now', '-29 days') GROUP BY kind, name ORDER BY n DESC;
```

### Archidekt session refresh

Archidekt hands out a short-lived access token and a refresh token when a
user links. Before using the stored session the gateway refreshes the access
token if its expiry is unreadable or less than five minutes away, and once
more if Archidekt still answers 401. A successful refresh stores the new
token under the same link (same key, same username) and writes an
`archidekt_session_refreshed` audit row whose `detail_json` says why
(`expiring` or `rejected`). Seeing these rows is normal and means the link
is healthy. The link is only marked revoked, with an `archidekt_link_expired`
row and a "relink at /account" message to the user, when there is no refresh
token, the refresh itself is rejected, or a freshly refreshed token is
rejected too.

## Watchlists, prices and push notifications

Watchlists are on by default. An admin turns them off with **Watchlist and
price features** on the Settings page (or `MTG_WATCHLISTS_ENABLED=false` in the
stack); while they are off the Watchlist page answers 404, its links, the card
viewer's price buttons and the five watch tools are gone, and no daily price
check runs. Stored watches and prices stay in the database (the hourly
clean-up still deletes prices older than **Days of prices kept**), so turning
it back on picks up where it left off. Summaries need ntfy only; without
watchlists they leave prices out.

Members watch cards and decks on the Watchlist page (or through their
assistant). Once a day at **Daily price check hour (UTC)** (default 06:00 UTC) the
gateway asks Scryfall for today's prices of the watched printings, the
printings in the Binders opened in the last 60 days and the printings of the
members' own decks opened in that time, 75
to a request through the same paced Scryfall client the card scan uses,
spaced at **Time between Scryfall lookups**; a "slow down" answer stops the
check and it is tried again at the next quarter hour. Each watched deck is
read from Archidekt once a day through the usual pacer. A card watched by
name alone follows its cheapest printing: every printing of it is read with
Scryfall's search, twenty cards a request at the same pace. Each Binder in
use is read whole once a day as its member (pages of 200 records, at most
10,000), only while that member's Archidekt allowance keeps a quarter back for
their own changes; a Binder not read keeps its last copy. The member's own
**Work it out now** on the Binder does the first read at once. While nobody watches
anything, the check makes no request. Which day it last ran is kept in the
database (`job_runs`), so a restart neither repeats nor skips a day; the
members' daily or weekly summaries go out right after it.

Storage is small: one row per priced printing a day (shared by every member
who watches or owns it) and one per watched deck a day, deleted after
**Days of prices kept** (default 365) by the hourly clean-up; each Binder in
use is kept as one row per record (`binder_records`), and each own deck opened
as its card list (`owned_decks`), both deleted 60 days after they were last
opened. Limits per member: **Cards one member may watch** (no limit unless
an admin sets one) and **Decks one member may watch** (100); the Watchlist page reads a fixed number of
queries whatever the list's size and draws 25 rows at a time. "Delete
my data" removes a member's watches, deck values, Binder copy and notification
choices.

Push notifications go from the stack's own ntfy server to the members' Android
app. Phones reach the server through the gateway's own address, so it needs
no proxy host of its own.
[DEPLOY.md](DEPLOY.md#push-notifications-on-members-phones) explains how it works. The token never
appears in a log line; a message ntfy refuses is logged as
`ntfy publish refused: HTTP <status>`, one that cannot be sent as
`ntfy publish failed: <error type>`. The gateway has no AI model and writes
summaries with fixed sentences; members who want an AI-written one use their
own assistant's scheduled task with the read-only `get_summary` tool
([USING.md](USING.md#push-notifications-and-summaries)).

## Looking at proposals, snapshots, links and the audit log

Everything lives in `<MTG_DATA_DIR>/mtg-gateway.sqlite` (profile pictures are
separate files under `<MTG_DATA_DIR>/avatars`, fetched again when missing; the daily copy of
Scryfall's printings, about 55 MB, is `<MTG_DATA_DIR>/scryfall-printings.sqlite`, made again
from Scryfall when missing, see [SCANNING.md](SCANNING.md#operator-notes)). The container has
Python but no `sqlite3` command, so run queries through Python on the
gateway's node. For example, the latest proposals:

```bash
docker exec -it --user 1000:1000 $(docker ps -q -f name=mtg_mtg-assistant-gateway) \
  python -c "import sqlite3; c=sqlite3.connect('/data/mtg-gateway.sqlite'); \
  [print(r) for r in c.execute('SELECT id, owner_sub, kind, deck_id, deck_name, state, created_at FROM proposals ORDER BY created_at DESC LIMIT 20')]"
```

For the SQL snippets on this page, put the query inside the
`c.execute('...')` the same way.

| Table | What's in it |
| --- | --- |
| `proposals` | Each proposal: owner, kind (`edit`, `create_deck`, `restore`, `details`, `clone`, `collection` or `action`), deck (the new deck's id once a create is applied), change list, diff, state (`pending`, `applying`, `applied`, `failed`, `rejected`, `withdrawn`, `replaced`, `expired`; a waiting one counts as `expired` once its expiry time passes), result and timestamps |
| `snapshots` | The full deck as read from Archidekt just before a proposal was applied, plus `backup_deck_id` and `backup_url` for the private backup copy in the user's Archidekt backup folder, when there is one (only with backup copies on, and not for the saves that make none). That is the copy made at that moment, or the deck's earlier copy when the apply shared it (within 15 minutes of that copy, or with the deck unchanged since). Users see theirs with `list_snapshots` and undo an edit with `propose_restore_snapshot`. `deck_json` is the raw deck |
| `archidekt_links` | One row per user who linked Archidekt: Archidekt username, encrypted session, status and timestamps |
| `reports` | Stored deck reports (`run_deck_report`, the "Run test" button and `POST /api/v1/reports`): owner, deck, a fingerprint of the deck as read, the statistics, and the solo test and validation results as JSON. The newest 200 per user are kept |
| `metrics` | Per-day usage counters, see [The metrics table](#the-metrics-table) |
| `audit_log` | Kept for a year. Sign-ins and rejected sign-ins, token events, proposals created and rejected, every apply attempt (refusals included), link, unlink, refresh and expiry events, reports created, and `admin_*` actions. `client_id` is the OAuth client that made the request (`__browser__` for the review page) and `detail_json` carries its registered `client_name`, so you can tell which assistant did what |

`PRAGMA table_info(proposals);` lists a table's columns. No table holds a
plaintext password or token.

A user's audit history:

```sql
SELECT datetime(at, 'unixepoch') AS when_utc, event, detail_json FROM audit_log
WHERE sub = (SELECT sub FROM users WHERE email = 'person@example.com')
ORDER BY at DESC LIMIT 50;
```

### Undoing an applied change

The user does this themselves: they ask their assistant to restore the deck
from the snapshot taken before the edit (`list_snapshots`, then
`propose_restore_snapshot`). That's a normal proposal, okayed and applied
like any other, and it puts every card back with the same printing, finish,
quantity and categories, commander, sideboard and maybeboard included. It
also puts back the deck's name, description, format, bracket and visibility,
and its categories with their names and switches, so a settings change can be undone too; folder, tags and cover stay as they
are. Their Archidekt backup
folder also holds a full copy from just before each edit.

A wrongly created deck is deleted by its owner on Archidekt. If a create
fails partway, the proposal is `failed` and its `deck_id` column holds the
new deck's id; the half-filled deck stays on Archidekt until the owner
deletes it. To see exactly what a deck held before an edit, read the
snapshot named in the proposal's `snapshot_id`:

```sql
SELECT deck_json FROM snapshots WHERE id = '<snapshot_id>';
```
