# The Android app

MTG Assistant Gateway is also a small Android app that wraps your gateway. It
opens the gateway's own pages full screen, signs you in the same way the website
does, and adds the one thing a browser page can't give you when scanning cards:
a camera screen with torch brightness, zoom and exposure controls, which on a
foldable lays itself out around the hinge. Everything you see in the app
is served by the gateway, so the app and the website always match, and anyone
who runs their own gateway points the app at theirs.

It is free to use, free to distribute and free to build: today there is no app
store, no developer account and no paid service anywhere in the chain. Each
gateway hands the app out itself. (Google's developer-verification programme
may change that from 2027; see [section 10](#10-googles-developer-verification).)

This page covers using the app, how it is distributed, building and signing it,
and what Google's developer-verification programme means for it. It is honest
about what was and wasn't tested: the app has been built, unit-tested, its
page hand-off exercised in a headless browser, and installed and signed in on
one real phone; the camera scan and the fold layouts have not been tried on a
real device yet.

## Contents

- [1. Getting the app](#1-getting-the-app)
  - [Updates](#updates)
  - [Adding the app to a gateway](#adding-the-app-to-a-gateway)
  - [Push notifications](#push-notifications)
- [2. Using it](#2-using-it)
- [3. Scanning with the phone camera](#3-scanning-with-the-phone-camera)
- [4. Foldables and large screens](#4-foldables-and-large-screens)
- [5. What it needs from the gateway](#5-what-it-needs-from-the-gateway)
- [6. How the app is distributed](#6-how-the-app-is-distributed)
- [7. Building the app](#7-building-the-app)
- [8. Signing: your release key](#8-signing-your-release-key)
- [9. Releasing: the CI build and the gateway image](#9-releasing-the-ci-build-and-the-gateway-image)
- [10. Google's developer verification](#10-googles-developer-verification)
- [11. The package ID](#11-the-package-id)
- [12. App Links: opening gateway links in the app](#12-app-links-opening-gateway-links-in-the-app)
- [13. Privacy and security notes](#13-privacy-and-security-notes)
- [14. Not done yet](#14-not-done-yet)

## 1. Getting the app

Open your gateway in the phone's browser, sign in, go to **Account**, then
**Get the Android app** (the Android section of the setup page,
`/install?for=android`; `/app` leads there). It shows the version, the SHA-256
of the file, the SHA-256 fingerprint of the app's signing certificate, and one
download button. Reading that page on a computer, it also shows a QR code: point the phone's camera
at it to open the page on the phone. Then:

1. Compare the signing certificate SHA-256 on that page with the one published in
   the project's GitHub release for that version (in the release notes and in
   the release's `mtg-assistant-gateway.json`), or with one the gateway's owner gave you some
   other way. If they differ, don't install the app; tell the owner. Both values
   on that page come from the gateway, the same place as the file, so the file's
   SHA-256 only shows the download arrived intact, not who made it. For a
   stronger check, run `apksigner verify --print-certs mtg-assistant-gateway.apk` on a computer
   and compare the `certificate SHA-256 digest` line with the published value.
2. On a Samsung Galaxy phone, turn **Auto Blocker** off first (Settings >
   Security and privacy > Auto Blocker). While it is on, the phone won't
   install apps that don't come from an app store, so neither the app nor its
   updates ([Updates](#updates) below). Other phones have no such switch.
3. Open the downloaded `mtg-assistant-gateway.apk`. Android asks you to allow installs from
   that browser once. Allow it and tap **Install**.
4. Play Protect may warn that the app comes from an unknown developer, because
   the app is signed by whoever runs your gateway, not by an app store; the
   exact wording varies by phone and Android version. It may also offer to
   scan the app first: scanning it or not are both fine. Only continue if you got
   the file from your gateway's setup page and the certificate fingerprint
   matched in step 1. If Play Protect says the app is harmful, or you are
   unsure, don't install it and ask the gateway's owner.
5. On first launch the app asks for your **gateway address**: type the hostname
   the owner gave you, for example `mtg.example.com`. The app checks that the
   address answers as a gateway, saves it, and opens the site. Sign-in then
   opens in your phone's browser ([Sign-in](#2-using-it) below).

**Updates** come to the app by themselves ([Updates](#updates) below): when a
newer version is out, a bar at the top offers it, **Update** saves it to your
Downloads, and opening it there installs it over the one you have, keeping your
settings and sign-in. **Change gateway** on the
Account page (your picture, top right), under This app, brings the address screen back; over
a page that isn't the gateway's (the sign-in page, say) it is in the round
button's menu at the bottom right.

### Updates

The app asks the gateway it is set up for whether it has a newer version of
the app (`/app/latest.json`, the same facts the gateway's Android app page shows,
behind the same sign-in): each time it starts and right after you sign in (at
most once an hour), when you come back to it after 12 hours, and whenever you
tap **Check for app updates**. That button is on the **Account** page's **App**
card, which also shows the installed version, and in the menu of the round
button that shows over pages that aren't the gateway's.
Inside the app the Account page shows this card instead of **Get the Android
app**. When there is a newer version, a bar at the top says **Version x.y.z of
the app is available**:

1. Tap **Update**. The app downloads the gateway's
   `/app/mtg-assistant-gateway.apk` and checks it before saving anything:
   it must have the size and SHA-256 the gateway gave, be this app (the same
   package ID) in the version the gateway names, and be signed with the same
   certificate as the app you have. If any of that fails, nothing is saved
   and the app says why.
2. The app saves the checked file to your **Downloads** as
   `MTG-Gateway-x.y.z.apk` and opens your Downloads. (If the phone has no
   Downloads view, open the file from your Files app.)
3. Tap the file and choose **Update**. Android asks once to allow installs from
   the app you opened it with (Files or Downloads), as for the first install. On a
   Samsung Galaxy phone, Auto Blocker must be off for this. If Play Protect offers
   to scan the update, scanning it or not are both fine. Your gateway address and
   sign-in are kept; open the app again from its icon.

Since 0.7.47 the app does not install updates itself and does not ask for the
permissions to (`REQUEST_INSTALL_PACKAGES`, `UPDATE_PACKAGES_WITHOUT_USER_ACTION`):
an app that can install apps is one of the things Play Protect weighs when it
warns about an app from outside Google Play. Google does not publish exactly what
it weighs, so this alone may not clear the warning. Saving to Downloads needs no
storage permission on Android 10 and later. **Later** hides the bar, and the app
does not offer that version again on its own for three days; **Check for app
updates** on the Account page still offers it.

What it sends: one request to your own gateway, with the sign-in the app
already holds, and the download from the same gateway. Nothing goes to GitHub
or anywhere else. A gateway older than 0.7.24 has no `/app/latest.json`, so the
app finds no update there; install a newer app from its Android app page once.

**Moving from a test build.** Builds before 0.7.12 were signed with a test
key, and the release key is different. Android refuses to install an update
signed with another key, so an app from before 0.7.12 can't update itself to
it: uninstall it once, then install the current app from your gateway's `/app` page (and
type the gateway address again). Every later version updates in place.

A fork or a self-built app gets its updates from the gateway that serves it,
so a self-hoster who builds their own APK offers their own. `UPDATE_REPO=`
(empty) for `android/scripts/build.sh` builds an app that never looks; any other
value (CI sets the repository it runs in) leaves the check on. An app signed
with a different key than the installed app is never offered.

If your gateway's `/app` page says there is no app file, the gateway's image
was built without one: the release build only adds the app when the
maintainers' signing secrets are set ([section 9](#9-releasing-the-ci-build-and-the-gateway-image)).
To check a version, open its
[GitHub release](https://github.com/TheUncleBen/MTG-Assistant-Gateway/releases):
a release that carries the app lists an "Android app signing certificate
SHA-256" line in its notes and has `mtg-assistant-gateway-release.apk` under
**Assets**. A release without them has no app, in the image or on GitHub.
Ask the gateway's owner, who can add the app by hand
([Adding the app to a gateway](#adding-the-app-to-a-gateway)).

### Adding the app to a gateway

For operators whose image has no app, or who build their own:

1. Get the two files: `mtg-assistant-gateway-release.apk` and
   `mtg-assistant-gateway.json`, either from a GitHub release that has them
   or from your own build in `android/out/` ([section 7](#7-building-the-app)).
2. On the node that runs the gateway, put them in a folder of their own as
   real files (not symlinks), with the APK renamed to
   `mtg-assistant-gateway.apk`, readable by the gateway's user:

   ```bash
   sudo mkdir -p /srv/mtg-gateway/app
   sudo cp mtg-assistant-gateway-release.apk /srv/mtg-gateway/app/mtg-assistant-gateway.apk
   sudo cp mtg-assistant-gateway.json /srv/mtg-gateway/app/
   sudo chown -R 1000:1000 /srv/mtg-gateway/app
   ```

3. Mount the folder into the gateway service read-only, over the image's own
   copy. In the stack file (or `docker-compose.yml`), under the gateway's `volumes:`:

   ```yaml
         - type: bind
           source: /srv/mtg-gateway/app
           target: /usr/share/mtg-gateway/app
           read_only: true
   ```

   Redeploy.
4. Open `/app` signed in: it now shows the version, checksums and the
   download button. If you built the app yourself, give your users your
   signing certificate SHA-256 some way other than the gateway (step 1 of
   [Getting the app](#1-getting-the-app)), because no GitHub release
   publishes it.

Requirements: Android 10 or later. A camera is optional; without one the app
still works, it just can't scan.

### Push notifications

From 0.7.30 the app shows the member's push notifications itself. There is no
Google push service and no separate notification app. On the Account page in
the app, the member ticks **Send me push notifications** and presses **Save push notifications**. The page then starts **Get push notifications on this phone**
by itself (the button stays on the card while this phone isn't connected).
That asks Android to allow
push notifications (Android 13 and later ask; older versions allow them by
default) and, once, to let the app run in the background. When the gateway
has no notification server set up, the card says that the app can't get
push notifications. Once this phone is connected, the app runs
a foreground service that holds one connection to the gateway's own address
(`/app/notifications/stream`). Android shows its quiet **Always connected**
notification while the service runs, as it does for every foreground
service. The app is built to start the service again after the phone
restarts, after an app update and whenever the app is opened (tested on an
emulator; a real-phone check is still to come). It stops when the gateway says the
phone's key is no longer valid or push notifications are off, and when the app is
set up for another gateway. A connection that fails is tried again after 5
seconds, then after longer waits up to 5 minutes, and at once when the
phone's network comes back. The next try is also set as an Android alarm, so
it happens while the phone is in deep sleep too, and a connection that has
sent nothing for 90 seconds is dropped and tried again in the same way. The
app keeps the phone awake for at most 30 seconds for each try.

**Samsung phones.** Samsung's own battery saving can put an app to sleep
even when Android lets it run in the background. On a Samsung Galaxy phone,
open **Settings > Battery > Background usage limits** (on older One UI
versions, **Settings > Device care > Battery > Background usage limits**) and
add MTG Assistant Gateway to **Never sleeping apps**. Make sure it is not in
**Sleeping apps** or **Deep sleeping apps**. The Push notifications card on
the Account page says this too.

The same connection brings new Archidekt alerts (comments, replies,
follows) from 0.7.46, while **From Archidekt** is set to **Alerts and push** on
the card: the gateway looks for them only for members whose phone is connected
now or was in the last 12 hours. Nothing in the app changed for this; a
pressed alert opens its deck, forum thread or profile in the app.

**Push test on an emulator.** The `Android push test` workflow
(`.github/workflows/android-push-test.yml`) runs `android/scripts/push-test.sh`
on an Android 15 emulator against a small stand-in gateway
(`android/scripts/push_test_gateway.py`). It covers a message, one message per
deck replaced and withdrawn, swiping the app away from Recents, dismissing
the ongoing notification, Doze, an app update, a reboot, a message missed
while offline, a force stop (`am force-stop`, the nearest adb step to
Android's Stop button) and opening the app again, and the gateway switching
push notifications off. It also pulls the page down to reload it, presses a
keyboard's refresh key, and takes a photo with the emulator's camera and hands
it to the page. Passing on an emulator with a stand-in gateway does not show
that a real phone behaves the same. The test also takes launcher screenshots at
phone and Fold widths. The debug build it tests trusts a certificate made for
that run only; a release build never does. A 24 hour battery test needs a real
phone.

## 2. Using it

The app shows the gateway's pages: home, account, proposals, scan, and whatever
else your gateway serves. A few things are native:

- **This app, on the Account page** (your picture, top right):
  *Scan cards*, *Reload*, *Open a copied link*, *Change gateway*
  and *Check for app updates* (with the installed version). They are in the
  app's own menu too, and in the round button's menu (the round button shows
  only over pages that aren't the gateway's).
- **Share** on a deck's More menu opens the phone's own share sheet with the
  deck's Archidekt link; from Android 14 the sheet also offers *Open on
  Archidekt*, *Copy gateway link* and *Copy deck list*, and on older Androids
  the gateway link is added to the shared text.
  The same actions sit on a round button at the bottom right while a
  page that is not the gateway's is showing (the sign-in service, say); on
  the gateway's own pages the button stays out of the way of the bottom tab
  bar.
- **Layout.** The gateway's pages know they are in the app (the app adds
  `MTGAssistant/<version>` to the browser's user agent) and never show the
  website footer. Navigation follows Android's window size classes: under
  600 px wide (a phone, a folded foldable) the bottom tab bar; from 600 px (an
  unfolded foldable, a tablet, a wide split-screen pane) a navigation rail
  down the left edge with the same places (Home, Decks, Binder, Assistant),
  then Scan, Precons and Forum, and Alerts at its foot; the rail
  has no More, since every page is on it. The rules track the live
  window, so folding, rotating, split screen and pop-up windows re-flow at
  once without a reload.
- **Pull to refresh.** On a page that shows a list (Home, Decks, a deck page,
  Binder, Binder › Lists and each of its lists, Proposals, History, Reports,
  Alerts, Precons, Card search, the Forum and its sections, a member's profile), pulling down from
  the very top shows an orange disc under the top bar; letting go past the
  threshold loads the page again and reads it from Archidekt instead of the
  copy the gateway keeps for a while. On a deck page a pull always reads the
  deck from Archidekt (a pull within three seconds of the last read shows that
  read). The app tells the gateway it was a pull with its own `X-MTG-Pull`
  header; the reads still wait their turn in the gateway's shared Archidekt
  pacer and count against your own Archidekt limit. A pull loads the page's
  address again, so a page shown after sending a form never sends the form
  twice. It is not offered on forms, a forum thread (it has the reply box), the
  deck editor or the scanner, and a touch that starts inside an open box, a
  menu, or a part of the page that scrolls on its own never pulls the page;
  nor does any touch while a box on the page holds words you typed and haven't
  sent, so a pull never throws them away.
- **Back** goes back a page; on the first page it leaves the app.
- **Links to your gateway** from other apps open in the app: share a gateway
  link to it from the browser's share sheet, or, when the operator built the
  app with App Links ([section 12](#12-app-links-opening-gateway-links-in-the-app)),
  just tap the link. Sharing a whole message works too (from Discord, say): the
  app opens the first link in it that is either on your gateway or an
  `archidekt.com/decks/...` deck link, which opens that deck's page on your
  gateway. Any other link is not opened, and the app says where the link it
  got goes (its site) and which links it takes; share those to your browser
  instead. Discord's **Share** on a whole message may hand over only a link to
  the message on discord.com; the app then says so. Long-press the
  archidekt.com link inside the message and share that link, or copy it.
- **Open a copied link** (the Account page's **App** card, or the round
  button's menu) opens the link on the
  clipboard under the same rules: a page on your gateway, or an
  `archidekt.com/decks/...` deck link as that deck's page on your gateway.
  Nothing else is opened, and the app says what the clipboard held.
- **Links to other sites** (Archidekt, Scryfall) open in your browser. Pages on
  the gateway, and on the one sign-in service the gateway's sign-in redirects
  you to, stay in the app. Links to other apps (`mailto:` and the like) open
  only when you tap them.
- **Sign-in** happens in your phone's browser, shown over the app (a Custom
  Tab), not in the app's own web view: that is where passkeys, your password
  manager's autofill (Bitwarden and the like) and "Sign in with ..." buttons
  work, exactly as they do on the website. The browser first shows a page
  from your gateway: *An app asked to sign in to “your gateway's name”.*
  Press **Continue** only if you just pressed Sign in in this app (any app
  on the phone can open that page, and the one that did gets the sign-in);
  **Cancel** ends it. When you are done at the sign-in service, the
  browser closes and you are back in the app, signed in. That needs a browser
  with Auth Tabs, such as Chrome: the app uses your default browser when it
  has them, else Chrome when it came with the phone (as a system app), and
  never any other app that says it has them, so on a phone whose default is
  Samsung Internet the sign-in opens in Chrome if the phone came with it.
  With neither, the sign-in opens in your default browser as before, and its
  last page has a button: tap **Open the MTG Assistant Gateway app** there.
  Right after you signed in during that sign-in (after **Sign out**, say),
  the gateway sends the browser straight to the app instead, so you don't see
  that page where the browser allows it. My activity lists each time the
  page was shown. If the browser is already signed in to the sign-in service,
  you may not be asked anything after **Continue**. Only when the browser can't confirm the app
  belongs to the gateway does the app try once more in a way where the sign-in
  service asks you to sign in (your passkey, say). The browser itself stays
  signed out of the gateway.
  Whether a passkey or autofill works is up to your browser and password
  manager: if it works on the website in that browser, it works here. If you
  would rather sign in inside the app, the sign-in page has a link for that;
  passkeys and autofill may not work there. With a gateway older than this
  app version, sign-in runs inside the app as before.
- **Staying signed in.** The app's sign-in is a browser session like the
  website's, so it ends the same way: after a week unused (each use keeps it
  going, up to 30 days after you signed in; the owner sets both on the
  gateway's Settings page, under **Sign-in**),
  when you use **Sign out on all my devices** on the `/logout` page, within a
  minute after the owner removes you from the gateway's group (the gateway
  checks with the sign-in service as you use it), and once
  after the owner upgrades the gateway to 0.6.1, and when the sign-in
  service asks for a new sign-in on this phone (your other devices and AI
  apps stay signed in). The page you land on says which of these it was,
  with Sign in. If the sign-in service can't be reached, pages say so and
  ask you to try again later.
- **Downloads** (CSV export, the skill zip) land in your Downloads folder. If
  your sign-in has ended in the meantime, the app says so instead of saving a
  sign-in page; reload, sign in and download again.
- **File pickers** (photo and CSV import) open for the gateway's pages only.
  Where a page takes several files, you can pick several. A HEIC or HEIF photo
  (what Samsung's camera saves when **High efficiency pictures** is on) reaches
  the page as a JPEG, so the scanner can read it, and a JPEG over 4,096 px on
  its long side (a 50 or 200 MP photo) reaches it as a smaller JPEG of about
  4,000 px, upright, so the page never has to open a picture of hundreds of
  megabytes.
- **The /scan page's own camera** works inside the app: the app asks for camera
  permission once, and grants it to the gateway's pages only.
- **Look and theme.** The app's own screens (setup, error, menu) use the pages'
  palette, and the status bar and navigation bar show the pages' top bar and
  bottom tab bar colours. On Android 10-14 that comes from the app's theme; on
  Android 15 and later, where apps draw under transparent bars, the app paints
  those two strips itself so the result looks the same. The app follows the
  phone's Light / Dark setting. A switch while the app is open re-themes the
  app's own screens at the next page you open, so the page in use (an editor
  with unsaved edits, an open camera panel) is never reloaded under you. The pages follow the setting too unless you pick Light
  or Dark under Look on the Account page, which wins inside the app as well.
  The camera screen is always dark, over the black viewfinder.
- **Launcher.** The icon's label is "MTG Gateway" (the full name does not fit
  most launchers). Long-press the icon for shortcuts to **My decks**, **Scan
  page** and **Proposals** on your gateway. They are there from install, before
  the app has been opened; each opens that page on the gateway address you
  saved, or the address screen if none is set yet. If the app was open, the
  page it was showing is replaced, so save an edit in progress first.
- **If the gateway never loads** (moved, gone, mistyped port), the error
  screen offers **Change gateway** next to **Retry**, so another address can
  be typed without clearing the app's data. **Back** on the address screen
  returns to the page when a gateway was already set.
- **Back online.** When a page could not load because the phone was offline
  (or the gateway could not be reached), the app loads it again by itself as
  soon as the phone's connection comes back, once; **Retry** still works at any
  time. A page that loaded is never reloaded for this.

## 3. Scanning with the phone camera

**Once the gateway finds cards by their picture (0.7.47), the app doesn't open
a camera of its own.** The `/scan` page finds cards with its own live camera,
and the app shows that page as it is: the menu's **Scan cards** opens it, and
the camera starts there (the app asks for the camera permission the first
time). What follows is how the app scans while the gateway still reads titles:
an older gateway, or a 0.7.47 gateway still learning the card pictures after an
upgrade.

The gateway's `/scan` page already reads cards from a photo (see
[SCANNING.md](SCANNING.md)). The app's camera screen just takes a better photo
than a browser can, then hands it to that page, which keeps running underneath:

1. On the scan page, the orange shutter or the viewfinder (inside the app they
   open the phone camera, and the page doesn't start a camera of its own), or
   the menu's **Scan cards**. The app opens `/scan` if you
   aren't on it. The page's **Auto** switch opens the phone camera with Auto
   already on (step 4).
2. Fill the dashed card outline with the card: that holds the phone about
   15 cm (6 in) from it, as on the website, where a phone's main lens still
   focuses. Controls, each shown only when
   the camera reports it (the app uses CameraX, Google's camera library, and
   asks it what the camera can do):
   - **Flash** on/off (the button reads *Flash: On* or *Flash: Off*; called
     Torch before 0.7.47).
   - **Flash brightness** slider. Shown when CameraX reports adjustable
     torch strength, which it does on Android 15 or later for cameras with more
     than one level. Earlier Android versions can only set torch strength while
     no app has the camera open, so with the preview running the slider isn't
     offered there.
   - **Zoom**, within the range the camera reports.
   - **Exposure** (exposure compensation).
3. Tap **Shoot**. The photo goes to the scan page, which finds the card, reads
   the name and the set line and looks it up, exactly as the page's Photo
   button would. The camera stays open: the result appears as a line over the
   viewfinder. A match waits on the page with **Add** and the printing picker;
   tap **Done** to see it.
4. Or turn **Auto** on (the button reads *Auto: On*) and hold up one card after another. This is the page's
   continuous mode with the phone camera: a clean read of a name no other card's
   name begins with is added to the list without a tap and shown over the
   viewfinder with **Undo**; the same card is not added again while it stays in
   view; a shaky read is kept for a tap on the page (*Not sure*); a read with no
   match goes to the page's unidentified list. When the page finds no card
   outline in four shots in a row, it reads the dashed box anyway and keeps
   what it found for a tap (*Not sure*), never adding it on its own. Each shot is taken as soon as the
   page has finished with the previous one. **Done** closes the camera; the
   list tab shows what was added, or the camera tab shows a read that waits.
5. When a shot finds no card and shooting has stopped, **Save this photo**
   keeps that photo, exactly as the page got it, in the phone's
   Pictures › MTG Gateway (no permission to give). Send it to whoever runs
   your gateway: it carries a note of where the dashed box was, whether the
   camera reported focus, and what the shot came to, so they can see why the
   card wasn't found.

The photo never leaves the phone except as the page's normal lookups to your
gateway (and a photo you save yourself): it's decoded in the page, which sends what its own camera would send,
the text it read plus the small art fingerprint that tells printings apart.

## 4. Foldables and large screens

- The app keeps the page alive across fold, unfold and rotation (no reload), and
  lets the system size it freely, so it follows the screen you're using.
- Layout of the pages is the gateway's responsibility: they are responsive, and
  wide windows (unfolded foldables, tablets) get the navigation rail and the
  pages' wide layouts, whatever the window's position or orientation.
- **Half-folded postures** are detected with Jetpack WindowManager. With the
  camera open, fold the phone half way and stand it on the table (tabletop
  posture): the viewfinder moves to the upper half and the controls to the flat
  lower half, so you can prop the phone up and feed cards under the lens. Held
  like a book (hinge upright), the viewfinder takes the left page and the
  controls the right. Flat or fully open, the controls sit over the bottom of
  the viewfinder as on any phone. A hinge too close to an edge of the panel is
  ignored rather than leaving a sliver of screen for one side.
- Written against the WindowManager API; the split geometry has unit tests
  (`FoldSplit`), and the half-folded layout still awaits a report from a real
  foldable.

## 5. What it needs from the gateway

The app talks only to pages and endpoints the gateway already serves:

| Used for | Endpoint |
|---|---|
| Checking the address at setup | `GET /healthz` (expects JSON with `"status": "ok"`) |
| Signing in through the browser | `GET /login` (in the app, a page that hands the sign-in to the browser; in the browser, the page whose Continue, `POST /login`, goes on to the sign-in service), then `GET /login/app-return` (where the browser hands the one-time code back) and `POST /login/app` with the code ([section 13](#13-privacy-and-security-notes)) |
| Everything else | the normal pages, loaded in the app |
| Phone-camera scans | the `/scan` page's `window.__scan` hooks (`flattenCard`, `flatTitleRegion`, `infoRegionOf`, `scanRegion`, `showTab`, `noCardFrame`, `undoLastAdd`, and `noOutlineFrame` where the page has it) and its `scan:*` events; the page calls the app's `openCamera` and, from 0.7.46, `openCameraAuto` |
| Sign-in return and App Links | `GET /.well-known/assetlinks.json`: the gateway vouches for the app it ships (its package ID and signing certificate), with no setting |
| Keeping the sign-in page in the app | `GET /.well-known/mtg-gateway` (the sign-in address the gateway advertises; an older gateway without it still works) |
| Updates | `GET /app/latest.json` (the version, size and checksums of the APK the gateway ships), then `GET /app/mtg-assistant-gateway.apk`, both with the app's sign-in ([Updates](#updates)) |
| Push notifications | `GET /app/notifications/stream` with the phone's notification key, held open by the app's foreground service ([Push notifications](#push-notifications)) |

The pages work with any gateway version; the phone-camera hand-off needs a scan
page that has those hooks (the edge-detection scan page with continuous mode,
and later), and the app says so instead of retrying when they are missing, or
when the gateway has no `/scan` page at all. Pages the app does not know about
(deck pages, history, admin) are simply pages: whatever the gateway serves
shows in the app, and a gateway without them shows its own 404. The `/app`
download page is new in the gateway version that introduced the app.

The hand-off is covered by a test in the gateway's own suite
(`tests/test_scan_browser.py`, `test_android_glue_drives_the_real_page`): the
exact script the app installs, lifted from `ScanGlue.kt`, runs in headless
Chromium against the real page with synthetic card photos.

## 6. How the app is distributed

Nothing here costs money or needs an account with anyone:

- **From each gateway.** The gateway image ships the APK the release build
  produced and serves it at `/app/mtg-assistant-gateway.apk` behind the normal sign-in, with the
  setup page's Android section (`/install?for=android`; `/app` leads there) showing the version,
  the file checksum and the signing certificate fingerprint. Self-hosters therefore give out
  the app from their own deployment. If you build your own, mount it over the image's copy
  ([Adding the app to a gateway](#adding-the-app-to-a-gateway)).
- **From the GitHub release.** The release workflow attaches
  `mtg-assistant-gateway-release.apk`, `mtg-assistant-gateway-release.aab` and `mtg-assistant-gateway.json` to the version's
  GitHub release when the release signing secrets are set
  ([section 9](#9-releasing-the-ci-build-and-the-gateway-image)). Anyone can
  download them there.
- **Not Google Play.** Publishing there needs a developer account with a
  one-time fee, and the app's users all have accounts on a private gateway
  anyway. An app bundle is still produced in case that changes.
- **Not F-Droid.** As far as the maintainers know, F-Droid only accepts apps
  under a free and open-source licence, and this project's PolyForm
  Noncommercial licence isn't one. Check against F-Droid's inclusion policy
  before relying on that.
- **Updates in the app.** The app updates itself from the gateway it is set up
  for ([Updates](#updates)), so after the first install nobody downloads it by hand.
- **Obtainium** (a free app that watches a URL for new APKs) can also track the
  project's GitHub releases page. It can't track a gateway's download,
  because that needs the gateway sign-in.

## 7. Building the app

The sources are in [`android/`](../android/): a standard Gradle project (Kotlin,
AndroidX, CameraX, WindowManager) with the Android Gradle plugin. The build
needs Java 17 or newer and the Android SDK; the script fetches the SDK for you
when none is installed.

### From the command line

```bash
android/scripts/build.sh debug                  # android/out/mtg-assistant-gateway-debug.apk
android/scripts/build.sh release --throwaway    # release APK + .aab, one-off key, sideloading only
android/scripts/test.sh                         # JVM unit tests
```

With no `ANDROID_HOME` (or `ANDROID_SDK_ROOT`, or `sdk.dir` in
`android/local.properties`) the script downloads Google's command-line tools
(pinned, SHA-256 checked) into `android/.tools/sdk`, accepts the SDK licences
on your behalf ([terms](https://developer.android.com/studio/terms)) and installs
platform 36 and build tools 36. The Gradle wrapper then downloads Gradle and the
libraries on first use. Expect a few hundred megabytes and a few minutes the
first time; later builds are quick. Output goes to `android/out/` (not
committed). A release build signed with your own key, which also writes the
`mtg-assistant-gateway.json` the gateway's `/app` page reads:

```bash
RELEASE_KEYSTORE=/path/to/mtg-assistant-release.jks RELEASE_KEY_ALIAS=mtgassistant \
RELEASE_STORE_PASS=... RELEASE_KEY_PASS=... android/scripts/build.sh release
```

Set `APP_LINKS_HOST=mtg.example.com` as well to build the App Links flavor
([section 12](#12-app-links-opening-gateway-links-in-the-app)).

The release build is shrunk with R8 (about 2 MB); the debug build is not.

### With Android Studio

Open the `android` folder in Android Studio and let it sync; the plugin
versions in `android/build.gradle.kts` are the ones the maintainers build with.
Release signing reads `android/keystore.properties` (ignored by git):

```
storeFile=/path/to/mtg-assistant-release.jks
storePassword=...
keyAlias=mtgassistant
keyPassword=...
```

The App Links flavor is `applinks`; pass `-PappLinksHost=mtg.example.com` in
the Gradle command line or `gradle.properties`, or build `plain`.

## 8. Signing: your release key

Android only installs an update over an existing app when both are signed with
the same key, so one key per release line is the rule: make it once, back it up,
and sign every release with it. Losing it means users must uninstall and
reinstall (and lose the app's saved gateway address, nothing more).

```bash
keytool -genkeypair -v -keystore mtg-assistant-release.jks -alias mtgassistant \
  -keyalg RSA -keysize 2048 -validity 10000
```

`keytool` comes with any Java install (on Windows, for example the free
Eclipse Temurin JDK; the command is the same in PowerShell on one line, without
the `\`). It asks for a password and a name; the name is printed in the
certificate, so a project name is enough. On current Java versions the file is
a PKCS12 keystore with one password for both the store and the key, so the
key password is the same as the store password. Keep the `.jks` file and its
password outside the repository, for example in a password manager, with a
backup copy somewhere else. Never commit a
keystore: `android/.gitignore` already excludes `*.jks` and `*.keystore`.

The certificate's SHA-256 fingerprint, which developer registration
([section 10](#10-googles-developer-verification)) and App Links
([section 12](#12-app-links-opening-gateway-links-in-the-app)) need (the
release build prints it too):

```bash
keytool -list -v -keystore mtg-assistant-release.jks -alias mtgassistant | grep SHA256
```

The sideload build in `android/out/` from `--throwaway` is signed with a key
generated at build time (`android/out/throwaway.keystore`). It's for trying the
app, not for a release line: a later build with your real key won't install over
it.

## 9. Releasing: the CI build and the gateway image

Every update to `main` is a release ([VERSIONS.md](VERSIONS.md)). The CI workflow
signs the app for each release (pushes to `main` and manual runs from `main`
only), in the job `android`, which runs in the GitHub **environment**
`android-release`. Keep the signing secrets in that environment, not as
repository secrets (Settings, Environments, `android-release`, Environment
secrets):

| Secret | Value |
|---|---|
| `ANDROID_KEYSTORE_B64` | the keystore file, base64: `base64 -w0 mtg-assistant-release.jks` (Linux), `base64 -i mtg-assistant-release.jks` (macOS), or in Windows PowerShell `[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\mtg-assistant-release.jks")) \| Set-Clipboard`, which copies it straight to the clipboard |
| `ANDROID_KEY_ALIAS` | the alias, `mtgassistant` above |
| `ANDROID_STORE_PASS` | the keystore password |
| `ANDROID_KEY_PASS` | the key password (the same as the keystore password for a keystore made as above) |

Paste each value straight into GitHub's secret form; never into a chat, an
issue or a file in the repository.

With the secrets set, a release build runs the unit tests, builds and signs the APK
with the runner's Android SDK, copies
the APK into `docker/app-dist/` so the published image serves it at `/app`, and
the release job attaches APK, bundle and `mtg-assistant-gateway.json` to the
version's GitHub release, with the signing certificate's SHA-256 in its notes. Without the
secrets the job prints a notice and the image ships without the app; the `/app`
page then says so. The job adds a few minutes of Actions time per release.

The job's `if:` keeps other branches out of the signing job, but it is not a
security boundary on its own: anyone with write access can push a branch whose
workflow file says something else. What actually protects the key is the
environment, so set it up like this:

- **Deployment branches and tags**: *Selected branches and tags*, with the
  branch rule `main`. Runs from any other ref then never receive the secrets.
- **Required reviewers** (optional): yourself (or whoever may release), so
  every signing run waits for an approval in the Actions tab. The release waits
  with it: the image and the GitHub release follow only once you approve, so
  leave it off if releases should publish without you.
- Delete any repository-level copies of the four `ANDROID_*` secrets, and
  protect `main` (Settings, Rules) so that only people you trust can change it.

If the environment doesn't exist yet, GitHub creates it unprotected on the
first run, so create and protect it before the first release.

Inside the job, the keystore is decoded, used and deleted in one step (a shell
`trap` removes it even when the build fails, and a following step checks it is
gone), and every action the workflow uses is pinned to a full commit SHA, so a
moved tag upstream can't run new code next to the key. The signing
certificate's SHA-256 is written into `mtg-assistant-gateway.json` as `cert_sha256`, shown on
the run's summary and appended to the GitHub release notes, which is the
independent value people compare `/app` against
([section 1](#1-getting-the-app)).

Pull requests that change `android/` (and aren't drafts) run a separate
`android-check` job: a debug build, the unit tests and a release build signed
with a throwaway key (which also checks the certificate digest), with no
secrets and a read-only token, so build-script and Kotlin changes are exercised before they
are merged rather than first in the signing job. Pull requests that don't touch
`android/` skip it.

Two build settings have a history. `android/gradle.properties` gives the
Gradle daemon a 3 GB heap and a 1 GB metaspace ceiling: `android-check` once
lost its daemon to a JVM crash as lint started, with a 2 GB heap and no
ceiling, and the job keeps the crash log if it happens again.
`android/app/proguard-rules.pro` keeps the methods the scan page calls through
the WebView bridge; Android's default rules already keep them, so the rule only
states the intent.

`android/build.gradle.kts` names the Kotlin version because Android Gradle
plugin 9.5 compiles Kotlin itself and would otherwise use 2.2.10; from 9.6 on,
2.5.0 is its own default. The Kotlin documentation lists 2.5.0 as fully
supported up to Gradle 9.8.1 and plugin 9.4.1, so the newer Gradle and plugin
here rest on this project's own build, unit tests, lint and emulator test.

One optional repository **variable** (not secret), `ANDROID_APP_LINKS_HOST`,
set to your gateway's hostname, makes the release build the App Links flavor
([section 12](#12-app-links-opening-gateway-links-in-the-app)).

## 10. Google's developer verification

Google is introducing identity verification for the developers of apps installed
on certified Android devices (devices with Google Play services), including
apps installed outside Google Play. The points below are what Google's
"Android developer verification" pages on developer.android.com, its FAQ and
the account guides said when read on 2026-10-05. Google is still changing the
programme, so check those pages before relying on any of it:

- **Timeline.** From September 30, 2026, apps whose package names aren't
  registered to a verified developer can't be installed *from the participating
  app stores* in Brazil, Indonesia, Singapore and Thailand on certified devices
  running Android 7 or later. Google's FAQ says that deadline applies only to
  those stores: sideloading and other stores are not affected by it. The
  verification requirement is to be "expanded globally for all apps on
  certified Android devices in 2027".
- **Free option.** A **limited distribution account** in the Android Developer
  Console is free, needs a Google account with 2-step verification and a legal
  name and address but **no government ID**, and lets a developer share apps
  with **up to 20 devices** that their owners explicitly authorise (a QR code or
  link handshake). Google describes it for hobbyists sharing with family and
  friends with no commercial intent, which matches this project.
- **Paid option.** A **full distribution account** costs US$25 (one-time) and
  needs identity verification. Google Play's own registration fee is the same
  amount.
- **Power users.** Google says an "advanced flow", launched August 2026, lets a
  user choose to install apps from developers who are not registered after a one-time setup.
- **Registration** ties a package name to the SHA-256 fingerprint of its signing
  key. If several developers use the same package name with different keys,
  Google allocates the name by install counts.

**What this means for free distribution of MTG Assistant Gateway.** As Google described it on
that date, nothing changes today for users outside the four countries above,
and sideloading isn't affected anywhere until the 2027 global rollout. For 2027: a gateway operator who signs
the app with their own key can keep it free by registering the package name
under a limited distribution account (20 devices is the ceiling; friends of one
gateway fit, a public user base doesn't), or their users can turn on the
advanced flow. Because registration is per package name and per key, an
operator who builds and signs their own copy should also give it their own
package ID ([section 11](#11-the-package-id)) rather than share
`local.mtgassistantgateway.app` with other operators' keys. The maintainers will revisit
this when Google publishes the 2027 details.

## 11. The package ID

Every Android app has a package ID (also called application ID), a dotted
name like `local.mtgassistantgateway.app`. Android uses it as the app's permanent
identity: two apps with the same ID are the same app, so an update must keep it,
and two different apps can't share it on one phone. It is **not** shown to
users and has nothing to do with the display name (MTG Assistant Gateway) or the gateway
address.

The usual convention is a domain you control, reversed, plus a name. This app is
sideloaded, not published in a store, so it doesn't need one:
`local.mtgassistantgateway.app` is a neutral name that belongs to no domain or person.
It lives in one file, `android/app/application-id.txt`; the Gradle build reads it from
there. Change it and rebuild: the build records the ID next to the APK, and a gateway that
ships your build ([section 1](#1-getting-the-app)) hands the browser sign-in back to that ID by itself. The launcher shortcuts in
`android/app/src/main/res/xml/shortcuts.xml` name the ID too (Android reads them without the
app's resources, so it is written out there): change it there as well; the app's unit tests
fail until both match. The Kotlin package name
(`local.mtgassistantgateway.app`, where the source lives) stays as it is: the manifest
names the app's screens in full, so they don't depend on the package ID. Operators who sign
their own builds should pick their own ID
(see [section 10](#10-googles-developer-verification)).

## 12. App Links: opening gateway links in the app

Android can hand https links to a site straight to an app, with no "open with"
prompt, once the site has vouched for the app. Because the gateway address is
typed in, not built in, the standard build claims no links: it is the same APK
for every gateway. An operator who wants their gateway's links to open in the
app builds the **applinks** flavor for their own host and publishes the
matching statement on the gateway:

1. Build with `APP_LINKS_HOST=mtg.example.com` (or set the
   `ANDROID_APP_LINKS_HOST` repository variable for the CI build). The
   resulting APK claims `https://mtg.example.com/...`.
2. Ship that APK from the gateway ([section 1](#1-getting-the-app)).
   The gateway serves `/.well-known/assetlinks.json` itself, naming the
   package ID and the signing certificate the build
   recorded in `mtg-assistant-gateway.json` next to the APK; nothing to set.
   The package name must match `android/app/application-id.txt`.
3. Install the app. Android checks the statement at install time; after that a
   tap on a gateway link opens the page in the app. If verification fails
   (wrong fingerprint, the file not served, the gateway behind a sign-in wall
   for that path), the link opens in the browser as before, and the app's page
   in Settings, **Open by default**, says why.

Without App Links, a gateway link can still be shared to the app from the
browser's share sheet, and the app opens it. Links to other sites are ignored,
and so is any link that arrives before the app has been set up: the address
screen is shown without a prefill, so a link can't pick your gateway for you.

## 13. Privacy and security notes

- The app has no server of its own and no analytics. It stores the gateway
  address, the sign-in address that gateway advertised, the check value of a
  browser sign-in in progress, when it last looked for an update, your
  notification key, with a reference to the last message it got and to the
  ones already shown (not the messages themselves),
  and whether it has already asked Android for the notification permission
  and to run in the background. It asks for internet and
  camera (it does not ask to install apps: an update is saved to your Downloads
  and you open it there), and for
  the network state (`ACCESS_NETWORK_STATE`, granted at install without asking),
  only to notice the connection coming back while a page has failed to load.
  For push notifications it asks for `POST_NOTIFICATIONS` (to show your messages;
  Android 13 and later ask you when you get push notifications on this phone),
  `FOREGROUND_SERVICE` and `FOREGROUND_SERVICE_SPECIAL_USE` (the service that
  keeps the connection to the gateway open while the app is closed),
  `RECEIVE_BOOT_COMPLETED` (to start that service again after the phone
  restarts), `WAKE_LOCK` (to keep the phone awake for a moment while a message
  is shown, and for at most 30 seconds while it connects again) and `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` (to ask you once to let
  the app run in the background, so battery saving doesn't cut the
  connection); all but `POST_NOTIFICATIONS` are granted at install.
  The update check talks to the app's own gateway only ([Updates](#updates)). Sign-in cookies live in the system WebView's cookie store
  for this app only. None of it is backed up or copied to a new phone: backup
  is off, and from Android 12 the data-extraction rules also exclude everything
  from cloud backup and device-to-device transfer, so a new phone signs in
  afresh.
- `https` is required for the gateway address, and cleartext traffic is off in
  the manifest.
- **Signing in through the browser** follows the usual pattern for native
  apps (RFC 8252, with a PKCE-style check). The app makes a random secret for
  each sign-in, keeps it on the phone, and sends only its SHA-256 with the
  browser's `/login`. That address does not go to the sign-in service by
  itself: any app on the phone can open it, so it shows a page naming the
  gateway, and only its **Continue** goes on. Continue posts a one-use token
  that only this browser holds in a cookie (`SameSite=Lax`, ten minutes), so
  neither a link nor another site's page can press it for you; **Cancel**
  spends the token. After the sign-in service, the gateway sets no cookie in
  the browser and keeps a one-time code for two minutes, and sends the browser
  to `/login/app-return?code=...` on its own address. Where a browser on the
  phone has Auth Tabs, the app opened the sign-in in one that returns on that
  address: the browser hands it back, and closes, only to the app the
  gateway's `/.well-known/assetlinks.json` names (Digital Asset Links), so no
  other app gets the code. Only if the browser reports that it could not
  confirm the app (or the gateway's address has a port, which an Auth Tab can't
  return on) does the app try again with an Auth Tab on its own scheme, which
  gets `mtgassistant-signin://signin?code=...` back with no such check. Any
  app could open that kind of Auth Tab at the gateway's `/login` with a secret
  of its own, so for these sign-ins the gateway asks the sign-in service to
  make you sign in (`prompt=login` and `max_age=0`), and does not take its
  word for it: the sign-in service's ID token must say you signed in after
  that try started (`auth_time`, with 5 seconds allowed for clocks that
  differ, so the two machines' clocks must agree). If it doesn't,
  or the sign-in service sends no `auth_time`, the gateway makes no code and
  the app finishes in a Custom Tab instead.
  In a Custom Tab, `/login/app-return?code=...` is a page whose button opens the app
  through an `intent:` link naming the app's package ID, so Android
  hands it only to the installed app with that ID. Any app can open the
  gateway's `/login` with a secret of its own in a plain browser tab, and a
  browser still signed in to the sign-in service passes straight through, so
  the page follows the link once by itself (where the browser allows) only
  when that sign-in asked for a new sign-in (`prompt=login`, `max_age=0`,
  after a sign-out on the device) and the ID token shows one made during it;
  otherwise it waits for your tap under its warning. Chrome opens an
  `intent:` link only from a navigation a person started, which the page's
  script is not, so when the app says it opened a Custom Tab
  (`app_return=intent`) and such a sign-in was made, `/auth/callback`
  redirects to the same link itself (the end of the navigation your Sign-in
  press started), with the page as its `browser_fallback_url`. That gives no
  app anything the scheme leg above doesn't already give under the same
  proof. The link
  relies on the browser honouring the package in `intent:` links, which
  Chrome does (other browsers not checked). The one-time code is in these
  addresses, so a reverse proxy that logs full addresses (many do by default)
  may keep `/login/app-return`'s in its access log;
  the gateway's own log never records it, and it is useless there: it works
  only with the app's secret, once, within two minutes.
  The app then posts the code with its secret to `/login/app`, and only then
  is the session created, in the app. The code is worthless without the
  secret, works once, and one wrong try burns it. `/login/app` accepts posts
  only from the app (its user agent, never from another site's page), so
  nobody can sign your browser in to their account with a code of theirs.
  The browser's own sign-in at the
  sign-in service stays signed in, as on the website; the app's **Sign out**
  makes the next sign-in ask for your credentials again.
- JavaScript runs only for pages the WebView loads, and the native bridge the
  app exposes to pages (`MtgNative`) answers only the gateway's own page: the
  app notes which page is showing when a call arrives and checks again before
  acting, so a page that calls on its way out can't act on the gateway page
  that replaces it (Android's framework WebView puts the object on every page;
  the origin-scoped alternative needs AndroidX). Camera permission and the file
  picker are for the gateway's origin only; file access from pages is off;
  mixed content is blocked.
- Pages from other sites never load inside the app, so a link can't put a
  look-alike page behind the app's chrome. The one exception is the sign-in
  service: a single https origin, the one the gateway advertises at
  `/.well-known/mtg-gateway` (the app reads it from your gateway each time it
  starts and keeps it with the gateway address). A gateway too old to have
  that page falls back to the redirect that directly follows a gateway
  `/login`. The sign-in service's pages stay in the app only during a
  sign-in; any further site it redirects to opens in the browser. On the page
  where you approve or deny connecting an AI application, Approve and sign in continues
  in the app only to that sign-in service, and Deny, which goes back to the
  application's own site, always opens in the browser. A page from another
  site that slips in without the app being asked (the redirect after a form)
  is stopped and handed to the browser, and the app goes back to the gateway;
  if that happens again within a few seconds the app unloads the page and
  shows Retry. A page can send at most one link to the browser every few
  seconds without a tap, so it can never open tab after tab. Once a sign-in finishes,
  the app forgets the pages it went through, so Back doesn't land on the
  sign-in service's old login page.
- Links to other apps leave the app only when tapped in the page itself (not
  in a frame, not from a redirect or a script), and only to apps that accept
  links from a browser, as in Chrome.
- Downloads are fetched by the app itself from the gateway, with the gateway's
  cookies and without following redirects, so the cookies never go to another
  host. (Android's DownloadManager would re-send them to wherever a redirect
  pointed.)
- The gateway serves the APK and its page behind the normal sign-in, so the file
  isn't an anonymous download. `/app` shows the file's SHA-256 and the signing
  certificate's SHA-256, but both come from the gateway, the same place as the
  file: the file checksum is only a download-integrity check, and someone who
  can replace the APK can replace both values too. The real check on a first
  install is comparing the certificate fingerprint with the one published in
  the GitHub release ([section 1](#1-getting-the-app)); after that, Android
  refuses updates signed with a different key.

## 14. Not done yet

- **Device coverage is thin.** The app has been installed and signed in on
  one phone; the camera controls, the photo hand-off and the fold layouts are
  how the code is written and unit-tested, not yet something observed working
  on a device.
- **Camera choice**: CameraX's default back camera. Phones with several back
  cameras may prefer another one.
- **Developer registration** for 2027 ([section 10](#10-googles-developer-verification))
  is the operator's step, not something the build can do.
- **A Trusted Web Activity** instead of the WebView was considered and left
  out: it would hand the pages to Chrome, where the app's camera panel, its
  photo hand-off and its bridge cannot reach them.
