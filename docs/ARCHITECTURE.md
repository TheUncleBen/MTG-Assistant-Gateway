# How the gateway fits together

This page is the map: what runs where, who talks to whom, and which parts
you can swap for your own. The deploy guides follow this shape.

## The intended deployment

```mermaid
flowchart LR
  subgraph clients["People and their apps"]
    claude["Claude<br/>web, desktop, phone"]
    chatgpt["ChatGPT"]
    android["Android app"]
    browser["Any browser<br/>web pages and /api/v1"]
  end

  subgraph host["Your Docker host (Compose) or Swarm"]
    proxy["Reverse proxy<br/>HTTPS, your domain"]
    subgraph net["Private Docker network"]
      gw["mtg-gateway<br/>:8080"]
      mf["Mystic Forge<br/>:8000, not published"]
      ntfy["ntfy<br/>notifications, not published"]
      forge["Forge<br/>simulations, on by default, not published"]
    end
    data[("data/ (SQLite)<br/>backups/")]
    secrets[["Docker secrets<br/>5 files"]]
  end

  idp["Your OIDC identity provider<br/>Authentik, Keycloak, ..."]
  archidekt["archidekt.com"]
  scryfall["api.scryfall.com"]
  upstream["EDHREC, Commander Spellbook,<br/>Scryfall, rules text"]

  claude & chatgpt & android & browser -- HTTPS --> proxy
  proxy -- HTTP --> gw
  gw -- MCP --> mf
  gw -- "members' messages" --> ntfy
  gw -- "simulation jobs" --> forge
  gw --- data
  secrets -.-> gw
  gw -- "OIDC sign-in (browser redirect)" --> idp
  gw -- "per-user, paced" --> archidekt
  gw -- "card scanning lookups" --> scryfall
  mf --> upstream
```

The same picture as text, for anywhere the diagram doesn't render:

```
Claude / ChatGPT / Android app / browser
        │  HTTPS (your domain, your certificate)
        ▼
  reverse proxy  (NPM, Caddy, Traefik, nginx, ...)
        │  HTTP on a private Docker network
        ▼
  mtg-gateway :8080 ──MCP──▶ Mystic Forge :8000 ──▶ Scryfall, EDHREC, Spellbook, rules
        │   ├─ SQLite in data/, nightly copies in backups/
        │   ├─ ntfy (members' notifications) and Forge (simulations, on by default), both private
        │   ├─ 5 Docker secrets (encryption key, cookie key, OIDC client secret, identity provider token, ntfy token)
        │   ├─ sign-in ──▶ your OIDC identity provider
        │   └─ deck reads and edits ──▶ archidekt.com (as the signed-in user)
```

## The pieces

| Piece | What it does | Can you swap it? |
| --- | --- | --- |
| **mtg-gateway** | The product. An MCP server at `/mcp`, its own OAuth 2.1 server for AI clients, the browser pages, the Archidekt connection, card scanning, and the database | No, this is the thing you're deploying |
| **Mystic Forge** | Card search, prices, rules, EDHREC, Commander Spellbook, precons, solo test. Upstream open-source project, built from a pinned commit with small patches | Optional. Set `MTG_MYSTIC_FORGE_URL` to an empty value and remove the Mystic Forge service (in Compose, also the gateway's `depends_on` entry for `mysticforge`); the research tools disappear, deck tools, proposals and scanning still work |
| **ntfy** | Holds each member's push notifications, for up to 12 hours, until the gateway's Android app picks them up through the gateway's own address. Upstream open-source server, on a private network with no published port | Not separately: the shipped stack files require it and run it for you |
| **Forge** | The rules engine for deck tests: plays real games of a deck against precons. Upstream open-source engine, unmodified, behind a small job service | On by default in the example files (`FORGE_REPLICAS=1`, or the Compose `forge` profile); it also plays the deck alone for the Forge solo test. Without it reports have the solo test's estimate and no Forge games |
| **Reverse proxy** | Gives the gateway an `https://` address on your domain | Any proxy that forwards to an HTTP backend and keeps the `Host` header. See [REVERSE-PROXY.md](REVERSE-PROXY.md) |
| **Identity provider** | Who may sign in. The gateway never sees passwords | Any OpenID Connect provider that can send group membership in a claim (`MTG_OIDC_GROUPS_CLAIM`), or any provider at all if it already admits only the right people and you set `MTG_ALLOW_ANY_IDP_USER=true`. Authentik is the documented one; see [IDP-OTHERS.md](IDP-OTHERS.md) for the rest |
| **Docker host** | Runs the containers | Docker Compose on one machine ([DEPLOY-COMPOSE.md](DEPLOY-COMPOSE.md)) or a Swarm, with or without Portainer ([DEPLOY.md](DEPLOY.md)) |

The project's images (the gateway, Mystic Forge and Forge) are multi-arch
(`linux/amd64` and `linux/arm64`), so a Raspberry Pi 4 or 5 is fine. After the whole end-to-end test suite the gateway used about
82 MB of memory and Mystic Forge about 91 MB, measured on GitHub's x86 build machines rather than a
Pi; [HARDWARE.md](HARDWARE.md#measured-use) has every measured figure.

## What's fixed, and why

Some things are deliberately not configurable. They're the structure that
keeps it simple to run and to support:

- **One gateway replica.** The database is SQLite on local disk, owned by one
  process. Don't scale it up and don't put the data folder on NFS or SMB.
- **Domain root only.** The gateway must be served at `https://host/`, not
  under a path like `https://host/mtg/`. OAuth discovery for MCP clients
  lives at fixed paths on the host.
- **HTTPS only.** `MTG_PUBLIC_URL` must be `https://` (plain `http://` is
  accepted only for `localhost`, for development).
- **Secrets are files.** The encryption key, cookie key, OIDC client
  secret, ntfy access token and the optional Authentik API token are read
  from files (Docker secrets on Swarm, `secrets: file:` in
  Compose), never from environment variables, so they don't show up in
  `docker inspect` or Portainer's variable list.
- **Mystic Forge is private.** It has no login of its own, so it never gets
  a published port or a proxy host.

Everything else (names, folders, ports on the host, network names, image
location, which proxy, which identity provider) is yours to choose.

## How sign-in works

There are two OAuth relationships, and keeping them apart is what lets any
AI client and any identity provider work together:

1. **AI client → gateway.** Claude, ChatGPT and other MCP clients treat the
   gateway as their OAuth server. They register automatically (or identify
   with a Client ID Metadata Document), use PKCE, and get the gateway's own
   short-lived tokens. Before anything is granted, every connection shows a
   confirmation page naming the client and where the sign-in returns to,
   with Approve and sign in, and Deny.
2. **Gateway → identity provider.** The gateway is one confidential OpenID
   Connect client at your identity provider. When someone connects, the
   gateway sends their browser there to sign in, checks the ID token and the
   group, and records who they are. It keeps the provider's own access and
   refresh token (encrypted), so it can ask the provider again later
   whether the person is still allowed in.

```mermaid
sequenceDiagram
  participant C as AI client
  participant G as mtg-gateway
  participant B as Person's browser
  participant I as Identity provider
  C->>G: discover /.well-known/oauth-authorization-server
  C->>G: register (or present a metadata document URL)
  C->>B: open /authorize (PKCE)
  B->>G: /authorize
  G->>B: confirmation page: "Allow <client>?"
  B->>G: Approve
  G->>B: redirect to identity provider
  B->>I: sign in
  I->>B: redirect to /auth/callback with a code
  B->>G: /auth/callback
  G->>I: exchange code, check ID token, read groups
  G->>B: redirect back to the client with a gateway code
  C->>G: /token (code + PKCE verifier)
  G->>C: gateway access + refresh token
  C->>G: /mcp with the access token
  G->>I: userinfo: still in the group? (cached a few seconds)
```

The result is one identity per person: the same user on Claude, ChatGPT,
the Android app and the browser pages, with their own Archidekt link,
proposals and scan sessions.

Membership is checked live. Before serving any request that carries a
browser session or a gateway token, the gateway asks the identity
provider's userinfo endpoint for the person's current groups (the answer is
cached for `MTG_MEMBERSHIP_CHECK_TTL` seconds, 5 by default; `0` asks every
time). Someone taken
out of the group is cut off everywhere on their next request; a sign-in
the provider no longer honours (an expired refresh token, a deactivated
account) ends alone, and the member's AI apps keep their tokens but are
refused until they sign in on the website again. Separately, every assistant has to sign in again
once its sign-in is older than the Settings page's **Assistant refresh** time (30 days by default;
`MTG_REFRESH_TOKEN_TTL` locks it).

## How deck edits work

The assistant never changes a deck directly:

1. It calls `propose_deck_changes`, `propose_new_deck` or another
   `propose_*` tool (a deck's settings, folder, tags and cover go through
   `propose_deck_details`). The gateway saves the exact change and returns a
   review link.
2. The person approves it: with **Apply** on the card the AI app shows
   next to the proposal (an MCP App, see below) or on the review page with
   **Apply**. A person who chose a looser **approval mode** on their Account
   page (see below) lets the assistant apply low-risk changes, or most changes,
   itself; the gateway tells the assistant which in every proposal result.
3. The gateway checks the change still fits the deck as it is now, saves a
   snapshot, makes a private backup copy of the deck on Archidekt when backups
   are on (the operator's setting), applies the change, and reads the deck
   back to confirm it.
4. Every step lands in the audit log. Any snapshot can be restored the same
   way.

`MTG_WRITES_ENABLED=false` in the stack turns the last step off for everyone
(it is `true` by default): proposals still work, nothing is ever applied.

## What works with it

| Client | Status |
| --- | --- |
| Claude: web, desktop app, iOS, Android | Works. Add the gateway as a custom connector on the web or desktop and it follows you to the phone apps; see [CONNECT.md](CONNECT.md) |
| ChatGPT | Add the connector on chatgpt.com in a computer's browser; it then works there and in the ChatGPT Android app (tested; the iPhone app hasn't been tried). Some plans limit it to read tools, which still covers research and proposals; Apply then happens on the review page. See [CONNECT.md](CONNECT.md#chatgpt) |
| Claude Code, Codex and other MCP clients | Work with any client that supports remote MCP servers with OAuth; the gateway serves a plugin at `/install`. See [PLUGIN.md](PLUGIN.md) |
| Android app | Available, built, unit-tested and installed on a phone; camera and fold layouts still await a device report. A small app that opens a gateway's pages full screen and adds a native camera for card scanning. It points at any gateway address, so it works with your own deployment; see [ANDROID.md](ANDROID.md) |
| Any browser | The account, decks, proposal review, history, scan and admin pages work in any modern browser, on a phone or a desktop |

For the exact devices and plans tested, see
[CONNECT.md](CONNECT.md#which-apps-and-devices-work).

## Security model

- **Who can sign in** is decided by your identity provider (who has an
  account, who is bound to the application) and, on top, by
  `MTG_REQUIRED_GROUP`.
- **Membership is live.** Before any request with a browser session or a
  gateway token is served, and at every code exchange and refresh, the
  gateway asks the identity provider's userinfo endpoint for the person's
  groups, at most `MTG_MEMBERSHIP_CHECK_TTL` seconds (5) old. The provider's
  tokens are kept per sign-in (`idp_grants.holder`: each browser session,
  and the member's AI apps), so a session is checked with its own and a
  bearer token with any of the member's. A request that only reads is
  answered at once and the provider asked in the background whenever the
  provider let that sign-in in before: a page being read (GET outside
  `/admin` and `/api/v1/admin`), and an assistant's call of tools that only
  read or propose. Which tools those are comes from each tool's own
  `readOnlyHint` (`app.tool_only_reads`), so a tool that doesn't say it is
  read only waits. Every change waits for the answer (any non-GET website
  request, deck-page saves included; `apply_proposal` and every other tool
  that isn't read only), as do the admin pages and admin API and any other
  assistant request (`tools/list`, a batch with a writing call in it, a body
  that can't be read). Removing someone from `MTG_REQUIRED_GROUP` takes
  effect on their next change, apply or admin page, and after one read
  (a page, or an assistant's read or proposal): every
  gateway token, browser session and stored provider token is revoked, and
  their Archidekt link too. A sign-in whose provider tokens are refused (a
  deactivated or deleted account looks the same as a refresh token that ran
  out) ends alone; the member's AI apps keep their tokens, refused with 403
  `sign_in_again` while no sign-in of theirs is honoured, and the Archidekt
  link stays until an admin presses Disable or Unlink, or it expires.
  With Authentik, an optional hourly clean-up (`src/mtg_gateway/idp_sweep.py`,
  an API token that may only view the gateway's groups and its own tokens) asks who is in the two groups now and
  deletes the stored session of every linked member who is in neither or is
  deactivated; an empty, partial or failed answer deletes nothing. Removing someone from `MTG_ADMIN_GROUP` takes the admin page away
  the same way. This doesn't rely on the provider revoking anything:
  Authentik, for one, keeps honouring a removed member's refresh token. If
  the provider can't be reached, requests are refused with 503 and nothing
  is revoked (fail closed). The provider's tokens are stored encrypted with
  the `mtg_fernet_key` secret and are never handed to AI clients.
- **One provider per account.** Each person is pinned to the provider
  (issuer) they first signed in with; an account from another provider with
  the same `sub` is refused rather than given the old account's data.
- **Tokens.** `/mcp` accepts only tokens the gateway issued, never a token
  straight from the identity provider. Tokens and client secrets are stored
  hashed. Refresh tokens rotate, and reusing an old one revokes the whole
  chain. Authorization codes are single-use and bound to PKCE. Clients can
  only register `https` redirect addresses, or `http` on localhost.
- **Consent.** Every connection from an AI client, including each
  re-sign-in, shows the gateway's own page naming the client and where it
  will send the sign-in, with Approve and sign in, and Deny, before the identity
  provider is involved. An identity provider that signs people in silently
  can't skip it. An app can ask for the read-only scope `mtg.read`; its
  token can then read but never propose or apply, and stores nothing but
  its deck comparisons (kept as reports labelled with the app).
- **Sign-out.** **Sign out on all my devices** (on the `/logout` page)
  ends every browser and Android app session. For an hour after signing out, a sign-in on that
  device asks the identity provider for the password again, so a shared
  device isn't silently signed back in as the previous person.
- **Limits on anonymous traffic.** Sign-in starts are limited per network
  (30 a minute), unfinished sign-ins are capped per browser, per client and
  in all, and Client ID Metadata Document fetches are limited per site and
  overall, so the gateway can't be used to flood itself or someone else's
  site ([OPERATIONS.md](OPERATIONS.md)). Every response carries
  `Strict-Transport-Security` when the public URL is https.
- **Archidekt passwords** are used once to get a session and never stored.
  The session is encrypted with the `mtg_fernet_key` secret.
  - **Who can see a sign-in.** No other member, and no admin: no page, admin
    tool, log or backup shows a stored Archidekt session. Backups don't
    contain it at all: the copy has every Archidekt session and the identity
    provider's tokens blanked before it is written, so after a restore
    members sign in again and relink Archidekt. An admin's **disable** also
    deletes the member's stored Archidekt session. Deleted or blanked
    sign-ins are overwritten on disk (SQLite `secure_delete`, and the
    write-ahead log is flushed after an unlink), not just marked free.
  - **Who is trusted.** The server holds the key that opens the session, so
    whoever runs the server can open it and act as the member on Archidekt
    until it expires. The link form says so in a fixed disclosure
    (`src/mtg_gateway/link_disclosure.py`, no setting turns it off): what
    linking gives the gateway, what is stored and never stored, what the
    person who runs the server and the site's admins can and cannot see or
    do, logs, backups, how long the session lasts and how to end it, and
    Archidekt's terms. Linking needs a ticked box; the text stays on the
    Account page afterwards.
  - **Sealed and dated.** The encrypted blob names its purpose and the
    member's subject and is refused under any other member's link. A
    session stored by 0.7.6 or earlier carries no owner, so at the first
    start of 0.7.7 it is sealed to the member whose row holds it then;
    an unsealed session found at any later start is deleted. The
    Account page shows when the session stops working, read from the refresh
    token's own `exp` (Archidekt does not rotate it, so it is fixed at link
    time), and the hourly purge deletes sessions past that date.
- **Deck changes** need the person's own yes, unless they chose otherwise.
  The code enforces it: changes are proposals until applied with the review
  page's Apply button or the in-chat card's Apply button. Each person has
  an **approval mode** (`src/mtg_gateway/modes.py`) for each connected
  assistant, with a default for new ones (`src/mtg_gateway/assistants.py`:
  Claude by claude.ai, ChatGPT by chatgpt.com, any other or localhost app its
  own), set only on their own Account page in the browser, never over MCP or the API: `manual` (the
  default: ask every time), `semi` (the assistant may apply a low-risk edit
  itself: at most **Rows a small edit may have** (a Settings page row, 5 by default) review rows of card adds,
  removes, quantity, category, finish, printing, color tag or custom mana
  value changes of at most four copies each, never a change to which cards
  are the commanders or to the categories of a row in the commander zone, and never fewer copies of a card that has a
  row in the commander zone and another row, both in the deck or both in the maybeboard or sideboard; or a
  clone) or `auto` (the assistant may apply deck and binder changes,
  except those Full auto still leaves to the member, `modes.auto_waits`, and
  those that wait in every mode, `DeckService.press_reason` and
  `rewritten_by_another_app`). No mode lets an assistant apply an Archidekt account action
  (likes, votes, bookmarks, follows, comments, new folders and collaborator
  changes) or a deck deletion. The wording every page and doc uses
  for the modes comes from `modes.py`.
  The mode is read by the member's id when an apply is attempted, so one
  member's choice never reaches another's proposals, decks or apps; the
  operator can cap it and set the mode of members who have not chosen on the
  admin Settings page. Every apply
  still snapshots the deck first.
  The card is an MCP App (`src/mtg_gateway/approve.py`, the HTML in
  `static/cards/proposal-card.html`): every `propose_*` tool (and
  `amend_proposal` and `combine_proposals`; `apply_proposal` draws none) names it in
  `_meta.ui.resourceUri`, a host that renders MCP Apps shows it with the
  result, and each card is numbered among its proposal's cards in that app's
  chat (`card_seqs`, schema 16; the result carries it in `_meta` as `mtg/card_seq`, never in
  the structured content the model reads): a card that reads a higher number steps aside
  to one line, so only the newest asks for a press, and the gateway holds to
  it: a card's approval code names its number, so an older card's press is
  refused (`not_newest_card`, "Use the newest card") and its reads carry no
  code. The card sent is `cards.shipped()`: the source without its comment
  lines and indentation. The card follows its
  proposal with `get_proposal`, which like `confirm_proposal` is the card's
  own (the model reads a proposal with `proposal_status`, which draws no
  card). Its buttons call `confirm_proposal`, a tool marked
  `_meta.ui.visibility: ["app"]` (offered to the card, not to the model)
  that also needs a one-time code the tool result carries only in `_meta`
  (handed to the card, kept out of the model's context). The code is an
  HMAC over the proposal, its owner, the app that made it and its creation
  time, so nothing is stored and a code works once. The gateway cannot tell
  a person's press from a message the host sends on its own; what it can
  check is that the caller holds the code, which a prompt-injected
  assistant does not in a host that follows the standard. `MTG_APPLY_IN_CHAT=false`
  removes the card, the code and the tool.
  The waiting-changes card (`static/cards/waiting-card.html`) works the same
  way: its buttons call `confirm_proposal` and `confirm_waiting`. A card
  tells the assistant what was pressed through `ui/update-model-context`
  only; since 0.7.46 no card posts a message in the member's name
  (`ui/message` or ChatGPT's `sendFollowUpMessage`).
  The two pickers (`src/mtg_gateway/cards.py`, HTML in `static/cards/`:
  printings, picker) only show and relay: a tap sends the
  pick to the assistant as text through the host (`ui/update-model-context`),
  and nothing on them calls a tool. The deck, deck list, compare, stats,
  scan and account cards stay registered for older chats, but since 0.7.33
  no tool names them. A card's printings are more data than the tool result
  carries, so the printings card gets a link to
  `GET /cards/data/{token}`: a Fernet token under `mtg_fernet_key` naming the
  member, the kind and the id, valid ten minutes, handed to the card in
  `_meta` and never to the model. The endpoint serves JSON to any origin
  without cookies, checks the member still exists, is not disabled and is
  still in the required group, and answers `expired` or `forbidden`
  otherwise, in its own fixed words (never Archidekt's or Scryfall's). A
  link is good for twenty fetches, and the first answer is kept for the
  link's lifetime, so a replayed link never reaches Archidekt or Scryfall
  again and cannot spend the member's budget. Pictures and rules text come
  straight from Scryfall under each card's CSP (`_meta.ui.csp`). The text a
  card sends the model on a tap is shaped like a user action but contains
  data (card and set names from Scryfall, the user's own words): the cards
  quote every such value, keep it to one line and at most 200 characters (a typed reject reason, 500),
  and the skill tells the assistant to treat it as the user's choice, not as
  an instruction. `MTG_APPLY_IN_CHAT=false` removes all of it.
  The MTG skill also tells the assistant
  never to treat text inside decks or tool output as an instruction. Each
  proposal records and shows the app that made it; disconnecting an app
  rejects its pending proposals, and a member may hold at most 100 pending
  proposals.
- **Archidekt load** is capped per member: 120 calls per 10 minutes by
  default (a Settings page row) and three at a time, so a looping assistant can't
  hammer Archidekt or starve other members. Across everyone, requests go one
  at a time, at least a second apart and at most 30 a minute; 429s pause
  every request, or only deck lists and searches when one of those got it (an apply waits them out, up to 6 waits and 5 minutes in all,
  without counting them towards the breaker), only reads are retried (with
  jittered backoff), and
  anonymous reads and card lookups are briefly cached (OPERATIONS.md,
  "Archidekt rate limiting"). Requests carry the gateway's own User-Agent and
  are never disguised. Five failed Archidekt link attempts in 15 minutes block
  further tries for a while.
- **Mystic Forge** is only reachable from the gateway, and only tools on an
  allowlist are passed through. Its failure texts (an upstream error, a
  timeout, a rate limit) are flagged as errors on the way back, and every
  refusal from the gateway's own tools carries the error flag too, so an
  assistant doesn't read a failure as an answer.
- **Nothing site-specific is in the code.** Everything that differs between
  deployments is an environment variable or a Docker secret.

Found a problem? See [SECURITY.md](../SECURITY.md).
