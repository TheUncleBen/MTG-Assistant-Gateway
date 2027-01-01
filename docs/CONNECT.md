# Connecting Claude or ChatGPT to the gateway

You need an account on the owner's sign-in service (an identity provider
such as Authentik) that's been given access to the gateway. Don't have one? Ask the owner, and see
[ONBOARDING.md](ONBOARDING.md).

The connector URL is:

```
https://mtg.example.com/mcp
```

Swap `mtg.example.com` for the hostname the owner gave you, and keep the
`/mcp` on the end.

**Before you add it, check the address from outside.** Claude and ChatGPT
reach the gateway from their own servers, not from your network, so an
address that works at home can still fail for them ("couldn't reach this
address", or the connector never finishes connecting). On a phone with Wi‑Fi
off (mobile data), open `https://mtg.example.com/healthz`: it should show
`{"status":"ok"}`. Then open `https://mtg.example.com/mcp`: a one-line message saying
`Authentication required` is the right answer (the connector signs in through
OAuth; a blank timeout or a proxy error page is not). If
either fails on mobile data but works on your home Wi‑Fi, the owner has a
checklist in [TROUBLESHOOTING.md](TROUBLESHOOTING.md#the-site-doesnt-load)
(the "couldn't reach this address" row).

The gateway's setup hub, `https://mtg.example.com/install` (readable before signing in; the downloads and the ChatGPT instructions ask for a sign-in), has
every way in on one page, with numbered steps and Copy buttons, and can show
just one section: `?for=claude`, `?for=claude-code`, `?for=chatgpt`,
`?for=codex`, the assistant skill (`https://mtg.example.com/install?for=skill`)
or the Android app (`https://mtg.example.com/install?for=android`). The same
steps as plain text are at `https://mtg.example.com/install.md`, for an AI
agent you hand the link to. The older `/skill` and `/app` addresses lead to
their section of the hub.

You never need a client ID, client secret or API key. The gateway sets up
each AI client automatically, and you prove who you are by signing in to
the owner's sign-in service in your browser.

**About the labels below.** Every claim about Claude or ChatGPT comes from
the vendor's own help pages, read between 2026-10-04 and 2026-10-11, or from
checks with this gateway, and is marked:

- **tested**: tried with this gateway;
- **reported**: an official page of the vendor says so, but it hasn't been
  tried with this gateway (some of those pages could only be read through a
  tool that summarises pages);
- **not tested**: not tried, and no official page we could read says either
  way.

Where a line is our own reasoning from one of those, it says so.

Vendors rename menus and change plans all the time, so if a label doesn't
match, look for the closest thing. Not every client and device has been
tested end to end with this gateway yet.

## Which apps and devices work

| Client | Add the connector | Use it once added |
| --- | --- | --- |
| Claude web (claude.ai) | Yes (reported) | Yes (reported) |
| Claude desktop app | Yes (reported; Anthropic doesn't separate Windows and Mac) | Yes (reported) |
| Claude iOS and Android | Beta, and not documented for custom connectors (not tested). Add it on the web or desktop instead | Yes, once added on the web or desktop (reported) |
| ChatGPT web, Pro plan | Yes, in Developer mode (tested 2026-10-10) | Yes, every tool, deck proposals included (tested 2026-10-10) |
| ChatGPT web, Plus plan | OpenAI's pages disagree (reported) | OpenAI's pages disagree (reported) |
| ChatGPT desktop app | Not tested; OpenAI's pages only mention the web | Not tested |
| ChatGPT Android app | Not tried; add it on chatgpt.com in a computer's browser | Yes, once added on chatgpt.com: proposals and their cards included (tested 2026-10-24 and 2026-10-27) |
| ChatGPT iPhone app | Not tried; add it on chatgpt.com in a computer's browser | Not tested |
| ChatGPT in a phone's web browser | Not tested | Not tested |

In plain terms:

- **Claude works on every device.** Add the connector once on claude.ai or
  in the desktop app and it works on your phone too.
- **ChatGPT: add it on the web, then use it on the web or in the Android
  app.** Custom connectors are added on chatgpt.com in a computer's web
  browser. Once added there, the connector works in ChatGPT's apps too: the
  owner used it in the ChatGPT Android app on 2026-10-24 and 2026-10-27,
  deck proposals and their cards included (tested). The iPhone app hasn't
  been tried. OpenAI's help center still answers "Are MCP apps available on
  mobile?" with "No - web only" (reported). Its help center says Pro
  gets read and fetch tools only, and full support (including tools that
  change things) is for Business, Enterprise and Edu. OpenAI's developer
  guide says Plus and Pro get read and write tools on the web. On
  2026-10-10 ChatGPT on the web with a Pro plan was checked against
  this gateway: it used every tool, creating proposals included (tested).
  Plus is still untested.
- **What that means for deck changes in ChatGPT.** The gateway marks every
  tool as read-only except the ones that apply, approve, reject or tidy
  waiting changes, start Forge games, save a scan, remove a card model or change your watchlist: `apply_proposal`, `confirm_proposal`, `confirm_waiting`, `reject_proposal`,
  `amend_proposal`, `withdraw_proposal`, `combine_proposals`,
  `run_deck_report`, `play_more_games`, `save_scan_session` and
  `remove_card_model`, and, unless the operator has turned watchlists off,
  `watch_card`, `watch_deck` and `unwatch`. Making a proposal only
  records it, so even if ChatGPT limits you to read-only tools you should
  still be able to propose changes and then press Apply on the card
  ChatGPT shows with the proposal, or Apply on the gateway's review page in
  your browser. On Pro no such limit showed in the
  owner's check. Whether a plan with the "read/fetch" limit follows those
  markings, and whether ChatGPT shows the card for a connector added in
  developer mode, hasn't been tested yet.
- **On ChatGPT Plus? Claude is the tested path for deck edits.** Claude's
  free plan allows one custom connector (reported), and it works in Claude's
  Android app once added on the web. Whether Plus can call the gateway's
  tools is unknown until someone tries it.

## Claude

Custom connectors work on Claude's Free, Pro, Max, Team and Enterprise plans
(reported; Free is limited to one custom connector).

### Add the connector (web or desktop app)

1. Open **Customize → Connectors**.
2. Click **+ Add**, then **Add custom connector**.
3. Name: `MTG Assistant Gateway`. Remote MCP server URL: the URL above. Click
   **Continue**.
4. Look over the authentication settings and click **Continue**.
5. When asked how to sign in, pick **Sign in now**.
6. Under **OAuth client**, Claude offers three options (reported). The
   gateway supports the first two. Pick **Use Claude's published identity**:
   - **Use Claude's published identity** (recommended, by us and by
     Anthropic): Claude identifies itself with a web address that points to
     a description of Claude hosted by Anthropic (a Client ID Metadata
     Document). The gateway fetches and checks it, and nothing has to be
     registered up front. You get one extra page before signing in (below)
     that names Claude and shows where your sign-in will be sent.
   - **Register automatically**: also works. Claude registers itself with
     the gateway first (Dynamic Client Registration). You get the same
     extra page, without the "identified by" host. Use this if the
     published identity option fails.
   - **Use your own OAuth client**: don't pick this. There's no client ID to
     enter.

   Some accounts see one screen instead, with the client ID and secret
   under **Advanced settings** (reported). Leave those empty.
7. Click **Add**. A browser window opens.
   - You first see the gateway's **Connect an application** page. It says "An application wants to connect to your
     account", names the application (**Claude**) and the host it's
     "identified by", lists what it'll be able to do (read your decks and
     your binder, and propose changes on your Archidekt account, and
     apply them only when you approve, unless the approval mode on
     Assistants (Account) lets it apply changes without asking), and
     shows "After sign-in you go to" a host. That host should be
     `claude.ai`, Claude's sign-in return address for its hosted apps
     (reported). If it all looks right, press **Approve and sign in**. If
     not, press **Deny**. The sign-in is cancelled, Claude is told it was
     refused, and nothing gets connected.
   - Then the owner's sign-in page opens. Sign in with the account
     the owner gave you. The window closes or tells you to go back to Claude.

   If the page also says **Warning: this application runs on this
   computer**, the sign-in will be handed to an app on your own computer (a
   localhost address). Anyone can claim a well-known name that way, so only
   approve if you started this sign-in yourself a moment ago. Claude's
   documented return address is `claude.ai`, so you shouldn't see this
   warning when connecting Claude (inferred from that address, not tested).

The **Connect an application** page is tested in Chromium (the engine behind
Chrome and Edge) by an automated browser test that presses Approve and sign in, and Deny.
It hasn't been tested in Firefox or Safari, or with the real Claude app yet.
If sign-in gets stuck on that page, remove the connector, add it again with
**Register automatically**, and tell the owner which browser you used.

Claude can't change a connector's sign-in settings after it's added
(reported). To switch options, remove the connector and add it again.

### The connector's icon in Claude

Claude shows a generic tile for this connector (a globe, a letter, or the
favicon of the gateway's parent domain), not the gateway's own icon. Nothing
on the gateway can change that today. The gateway does send its icons the
way the MCP standard describes (`serverInfo.icons`), but developers report
that claude.ai doesn't read them for custom connectors yet
([anthropics/claude-ai-mcp issue #152](https://github.com/anthropics/claude-ai-mcp/issues/152),
open with no reply from Anthropic; this is a report, not Anthropic's
documentation). The same reports say Claude takes the favicon that Google
has for the last two parts of the connector's host name, the parent domain
(`example.com` for `mtg.example.com`), and shows a letter or placeholder
when there is none. A self-hoster who wants the MTG icon there would have
to make it the favicon of that parent domain's own website. That changes
the favicon of that whole site too, and the same reports say it is
unreliable, so we don't recommend it; it is the owner's call.

On a **Team or Enterprise** plan, only an organization owner can add custom
connectors (Organization settings → Connectors). Once they've added it, you
connect and sign in from Customize → Connectors.

For the gateway owner: Claude's sign-in returns to
`https://claude.ai/api/mcp/auth_callback` (reported). Clients send their
return address when they register automatically or in their published
description, so there's no list of addresses to keep on the gateway. The
gateway only accepts `https` return addresses, or `http` on `localhost` for
apps running on your own computer, and refuses anything else. To limit which
published descriptions are accepted, see
[OPERATIONS.md](OPERATIONS.md#which-ai-clients-may-connect).

### Use it in a chat (web, desktop, iOS, Android)

1. In a new chat, click the **+** button at the lower left of the message
   box (or type `/`), hover over **Connectors**, and switch **MTG Assistant Gateway**
   on.
2. Ask: "Use the MTG Assistant Gateway to call whoami." You should see your own name.

A connector added on the web or desktop shows up in the Claude iOS and
Android apps the next time you sign in there (reported). Anthropic calls
adding connectors from the phone apps a beta, and its custom-connector page
doesn't list mobile, so add it on the web or desktop.

### Approving a change in the chat

When the assistant proposes a deck change, Claude shows the proposal as a
card right in the conversation: the exact change with a small picture of
each card, and **Apply** and **Reject** buttons (Claude on the web,
desktop, iOS and Android; Claude Code shows the text and the review link
instead). The first time, Claude asks whether to display the app; allow it
for this connector. Nothing reaches Archidekt until you press Apply on
the card or Apply on the review page, unless you chose a looser approval
mode on Assistants (Account; see below). The card's Apply button sends a
one-time code the assistant never receives, and the gateway refuses that
tool without it, so a tricked assistant can't approve its own proposal.
That rests on Claude keeping the card's tool and code away from the model,
as the MCP Apps standard says (reported, not yet tested in a live
session); the review page in your browser never relies on it and is linked
from every card.

In an app that shows cards, on a gateway that lets you approve in the chat,
ask the assistant what is waiting and it can show the **waiting changes**
card (`show_waiting_changes`). It lists every change waiting for your press,
oldest first, with **Apply** and **Reject** on each of that assistant's own
changes. When two or more can go together, **Apply** with their number applies them in
order after one confirmation (`confirm_waiting`, with the card's own one-time
code). Each one is checked against the deck just before it is sent. That button
leaves out the changes that must be approved on their own, such as a deck
deletion, a change that keeps a description's or comment's formatting, or one
another app changed, and says which. Another app's changes are listed with
their review link.

### The other cards in the chat

The same mechanism shows a card where you have something to pick: the
**printings** of a card as pictures in a grid (tap the one you mean to see it
at the card's full width with its rules text, filter by set or finish, press
**Bigger pictures** for one whole card across, or Expand where your chat
offers a full screen), and the **cards read from your photos or list**
with a tick per row and suggestions for names it was unsure about (press
**Use these cards** when the list is right). A tap on these cards is passed to
the assistant as plain text, which it reads with your next message (the card
posts nothing in your name); it carries on from there, with a proposal if
anything is to change. Neither changes anything by itself. The pictures come
from Scryfall; the printings come from the gateway through a link that is
yours alone and expires after ten minutes. Both cards are tested in a browser
test against the cards themselves, not yet in a live Claude session; Claude
Code shows the text instead and asks about unsure names with a form.

Since 0.7.33 no other answer shows a card: a deck, its statistics, a
comparison of two decks, a list of decks, a scan and your account's setup
come as the assistant's own words. A chat with many cards grew slow in
ChatGPT when it was tried with this gateway, so only the cards you act on
stay.

**Your approval mode.** On the gateway's Assistants page (Account ›
Assistants) you choose, for each connected assistant, how much it may do
without asking. Claude on the web, desktop and phone is one assistant,
ChatGPT another, and Claude Code its own; a new one starts with your
**Default for new assistants**. The modes are *Manual*, shown as "Ask me every
time" (every change waits for your press; the starting mode by default), *Semi-auto*, shown
as "Apply low-risk changes without asking" (it applies a small deck or binder edit itself: up to the row limit, 5 card rows by default,
each a card added or removed, or a new quantity, category, finish,
printing, color tag or custom mana value, no more than 4 copies a row,
never a change to which cards are the commanders or to the categories of a row in the commander zone, and never fewer copies of
a card that has a row in the commander zone and another row, both in the deck or both in the maybeboard or sideboard; it also makes a private copy of a deck; a new deck,
a restore, the deck's details and bigger edits still ask you) or *Full
auto*, shown as "Apply changes without asking" (it applies the rest too, except a restore, a commander or companion change, a new deck, an edit of more
than 20 rows or a change to your lists of more than 20 entries (by default), making a deck public or unlisted, a category change that touches the commander or which cards count in the deck, and any edit of a description that has formatting, such as bold text, links or pictures, which still wait for your press; so does a held change, a change waiting for
another change first, one another app had a hand in, one that replaces another app's change, or one
that another app's waiting change would replace).
Those numbers are the defaults: Assistants (Account) shows this gateway's
numbers, and which modes it allows.
Actions on your Archidekt account (likes, votes, bookmarks, follows, comments, new folders, collaborator changes, deck help requests, reports to Archidekt's moderators, contest entries, deleting for good the row of a card you removed, and profile and email settings), deleting from your Archidekt lists, Premier in your default categories, taking custom cards out of a deck, deleting a deck and clearing your binder are never applied by an assistant: each one waits for your own press, in every mode, on the card in the chat or on its review page (deleting a deck, clearing your binder, deleting the row of a card you removed, and an edit of a comment that has formatting: on the review page only). An edit of a description that has formatting is also approved on its review page only. It is your own setting:
it covers only your account, your decks and the apps you connected, and
only you can change it, in your browser. In Semi-auto and Full auto the
assistant applies what the mode allows with `apply_proposal` and tells you;
the card then shows the change without buttons. If Archidekt doesn't answer and nothing reached it,
the change waits again and its card, review page and the Proposals page
offer **Try again**. If part of an edit reached Archidekt before it
stopped, they offer **Propose the rest**, which makes a new proposal of
what is still missing. A change to one of your
decks still keeps a snapshot you can restore from the History page; a
binder change keeps none. Restoring a snapshot does not put back a
deck's folder, tags, cover or custom cards. The cost: an assistant can be tricked by text
it reads into making changes you did not ask for. If you let your assistant
apply changes without asking, such a change can land on Archidekt without
your press.

Claude lets you set each tool to always allow, needs approval, or blocked
(reported). Keep `apply_proposal` on **needs approval**: in Semi-auto and
Full auto that's the tool that actually changes your deck or binder; the
proposal tools only record a change on the gateway and never reach Archidekt.
Claude's Research mode can
call connector tools without asking (reported). Everything except
`apply_proposal`, `confirm_proposal` and `confirm_waiting` (the card's own
buttons), `reject_proposal`, `amend_proposal`, `withdraw_proposal`,
`combine_proposals`, `run_deck_report`, `play_more_games`,
`save_scan_session`, `remove_card_model`, `watch_card`, `watch_deck` and
`unwatch` only reads or records proposals.

## ChatGPT

Read [Which apps and devices work](#which-apps-and-devices-work) first.
Add the connector on **chatgpt.com in a computer's web browser**; once it is
added, it works in the ChatGPT Android app too (tested 2026-10-24 and
2026-10-27; the iPhone app hasn't been tried). On a Pro plan, ChatGPT used
every tool in a check with this gateway on 2026-10-10 (tested); Plus has
not been tried yet.

### Add the connector (ChatGPT on the web)

The menu path comes from OpenAI's developer guide (reported); the field
names are **not tested**. The gateway's own page,
`https://mtg.example.com/install?for=chatgpt`, has the same steps with Copy
buttons for the name, description and URL, and the icon to download.

1. On a computer, open chatgpt.com and sign in.
2. Download the connector icon:
   `https://mtg.example.com/static/gateway-icon-connector.png`. It's a PNG
   under 10 KB; ChatGPT's form refuses a larger one (seen in the form,
   2026-10-11). It needs no sign-in, so it downloads on a phone too.
3. Open **Settings → Security and login** (reported, OpenAI developer docs
   seen 2026-10-05) and turn on **Developer mode**. Not there? Look under
   Apps, then Advanced settings. If it's missing everywhere, your plan may
   not offer it (see the table above).
4. Open **Plugins** in the sidebar and press **+** (reported, OpenAI
   developer docs seen 2026-10-05; older pages call this Apps, then Create).
5. Name: the gateway's name as the owner set it (`MTG Assistant Gateway`
   unless they changed it; the install page shows the right one, cut at a
   word to 80 characters, the most ChatGPT takes).
6. Description: `Magic: The Gathering deck research, deck tests and safe
   Archidekt deck edits, from a self-hosted gateway.` This is the
   description the gateway also gives apps itself.
7. MCP server URL: the connector URL above, exactly as shown.
8. Icon: the file from step 2. Set it now: ChatGPT reportedly lets you set
   the icon only while creating the connector (a user report on GitHub,
   not OpenAI's documentation).
9. Authentication: **OAuth**. Leave any client ID and secret fields empty.
   OpenAI says ChatGPT uses a published client identity (a "client ID
   metadata document") when the server supports one, and otherwise
   registers itself (reported). The gateway supports both, so either works.
10. Accept the risk notice and create it.
11. Click **Connect**. The gateway first shows a **Connect an application**
    page: check that "After sign-in you go to" says `chatgpt.com`, then
    approve. If sign-in fails saying the client isn't allowed, tell the
    owner: their gateway might be limited to Claude's published identity
    (`MTG_CIMD_ALLOWED_HOSTS`).
12. Sign in with your sign-in account when the browser opens.

### The ChatGPT plugin file (Business/Enterprise admins only)

**Download the ChatGPT plugin (ZIP)** from the ChatGPT section of the
gateway's setup hub, or directly at
`https://mtg.example.com/plugin/mtg-gateway-chatgpt.zip` (the file name
and the connector name inside it follow the owner's gateway name, as the
Claude plugin's do; the connector name is cut at a word to 80 characters). It holds the
connector (this gateway's address) and the MTG skill in one file, in the
Agent Plugins format that OpenAI's plugins use. It needs no sign-in to
download: it holds nothing secret.

Who can install it:

- **Workspace owners and admins on ChatGPT Business and Enterprise** upload
  it under Plugins in the admin console (reported from OpenAI's help pages,
  not yet tested with this gateway).
- **Plus and Pro accounts have no plugin upload** (checked by the owner on
  a Pro account, 2026-10-11): they use the connector, added as above; it
  works the same.

### Use it in a chat

Start a new chat on the web, open the tools menu next to the message box,
and pick the MTG Assistant Gateway app (in developer mode it may be under a developer
mode or apps entry). Then ask it to call `whoami`.

OpenAI says ChatGPT asks for confirmation before write actions by default,
and may block some risky ones (reported). OpenAI also says ChatGPT renders
MCP Apps (reported), and the cards did show in ChatGPT when it was tried
with this gateway, so a proposal should appear as a card with Apply and Reject
buttons like in Claude. If
no card appears and ChatGPT refuses or hides `apply_proposal`, ask for the
proposal's review link and press Apply there. The other cards (the waiting
changes, printings and recognised cards) follow the same standard and
should appear the same way; without them, the assistant's
text has everything, and it asks which set you mean instead of showing the
pictures.

### If ChatGPT blocks write tools

OpenAI says some plans only get reading tools (reported). Every gateway
tool is marked read-only except the ones named in
[Which apps and devices work](#which-apps-and-devices-work), so all of this
keeps working: research (Scryfall, EDHREC, rules), draw odds, reading
and importing decks, card lookups for scanning, and making deck and
collection proposals. For the write tools:

- `apply_proposal`: press **Apply** on the proposal card if ChatGPT shows
  one, or open the proposal's review link (or **Proposals** on the
  gateway) and press **Apply** there. Same preview, same checks. If you
  chose an auto approval mode on Assistants (Account), the assistant applies
  what the mode allows itself.
- `reject_proposal`: press **Reject this proposal** on the review page.
- `run_deck_report`: press **Run test** on the deck's page under
  **Decks** on the gateway.
- `save_scan_session`: scan on the gateway's `/scan` page in your browser
  instead.

The assistant should tell you this once and not keep retrying a tool the app
has blocked.

### ChatGPT desktop and phone apps

- **Android app: works once the connector is added on the web.** Add it on
  chatgpt.com in a computer's web browser first; then it shows up in the
  ChatGPT Android app too. The owner used it there on 2026-10-24 and
  2026-10-27: tools, deck proposals and the proposal cards all worked
  (tested). OpenAI's help center still answers "Are MCP apps available on
  mobile?" with "No - web only" (reported, seen 2026-10-05), so this may
  change without notice.
- **iPhone app: not tested.** OpenAI's newer Plugins pages say plugins from
  its directory work on web, iOS and Android. Tell the owner if you try it.
- **ChatGPT in your phone's browser** (chatgpt.com, not the app):
  not tested. It's the web version, so it might work. Tell the
  owner if you try it.
- **Desktop (Windows and Mac): not tested.** OpenAI's pages only mention the
  web. If you try it, ask the assistant to call `whoami` and tell the owner
  what happened, including any error text.

## Linking Archidekt

Research tools work as soon as the connector is signed in. To let the
assistant read and edit your own decks, link Archidekt once in a browser at
`https://mtg.example.com/account`. See
[ONBOARDING.md](ONBOARDING.md#3-link-your-archidekt-account).

## If sign-in fails

| Message | What to do |
| --- | --- |
| The sign-in page (for example Authentik) says you don't have access to the application | The owner hasn't added your account to the gateway's group yet. Ask them. |
| "Your account is not in the group that may use this service" | Same thing, reported by the gateway. Ask the owner. |
| "This sign-in link has expired or was already used" | Go back to the AI app and press Connect again. Sign-in links last ten minutes, including time spent on the confirmation page. |
| Claude shows an error right after you picked **Use Claude's published identity**, before any gateway page appears | The gateway couldn't fetch or accept Claude's published description, or the owner has limited which ones it accepts. Try again later (a failed fetch isn't retried right away), or remove the connector and add it with **Register automatically**. Tell the owner either way. |
| "This sign-in was started in a different browser" | The AI app opened sign-in in one browser and you finished it in another. Try again and keep the whole sign-in in one browser window. On a phone this can happen when a link opens in a different browser app. |
| The connector worked before but now wants you to sign in again | Normal. By default the gateway asks you to sign in again 30 days after you connected the app (the owner can change that on the Settings page, **Assistant refresh**), and also if the owner revoked your access. Reconnect it in the app's connector settings. |

Your sign-in password only ever goes into the owner's sign-in page,
never into the AI app or the gateway.
