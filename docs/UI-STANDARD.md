# UI standard: one look for every page

Every page of the gateway (website, Android app, phones, the Fold, tablets, computers) is built
from the same pieces. A page keeps what it is for: its own sections, controls and data. What it
does not get is a look of its own for a piece the whole site shares. A page that needs a piece the
standard does not have adds it to the standard (here and in `theme.py`), not to the page.

Two tools hold the standard:

- `python -m tests.ui_cohesion OUT` draws every page and records each piece's measured look
  (size, weight, corners, edges, fill, padding). Each role below lists how many looks it may
  have. `tests/test_ui_cohesion_browser.py` fails when a page brings a new one.
- `python -m tests.ui_clicks OUT` presses every button, link, chip, tab and menu item on every
  page, from a fresh page each time, and reports any that do nothing, throw a script error or
  lead to a failed request.

The UI matrix (`tests/ui_matrix.py`) checks each page on every screen (phone to 1920 px, light
and dark, 100% and 200% text, side panels and dialogs open) for overflow, contrast, 44 px touch
targets, menus, stranded controls, wrapping switches, cut-short names, titles, blue that is not a
link, disabled controls without a reason, the Android offer inside the app, a lone last word, a
capsule inside a sentence, a Save away from its place and a control under 3:1. Each check is a
rule in `tests/issue_rules.py`. `tests/test_longest_text_browser.py` lays out the longest real
text (the longest real card name, 141 characters) at every phone and tablet size, at 100% and 200%.

Platform conventions lead (iOS Human Interface Guidelines, Material 3 for Android), themed with
Archidekt's look wherever it fits.

## Colour

Blue is for links only. A button, a label, a notice, a chip or a row is never blue. A status label
has no blue colour (`ui.label` has none); an information notice is neutral grey with a muted edge.
Charts and their legends keep their own series colours.

## Type (root 14 px)

| Role | Element | Look | Where |
|---|---|---|---|
| Page title | `h1` inside `ui.page_head` (`.ui-head`) | 2rem (28 px; 10vw at most, so on a phone it grows with large text only up to that limit; a single word wider than its box makes the title smaller first, see below; on a deck's banner at large text a title of more than four lines takes the full width and the owner stands above it, where that saves two lines or more), 700, no top margin; a count beside the title keeps the same limit | every page, once |
| Deck name on the deck's banner | `.banner h1.deckname` | 2rem, 5vw at most, never below a section heading; below 600 px 1.357rem (19 px), 6vw at most, never below 1rem; 700 | the deck page |
| Purpose line | `p.ui-sub` right under the title, before the head's actions on a phone (`ui.page_head` writes it so) | .93rem, muted, two lines at most on a phone at normal text size; at 200% it takes the lines it needs | every page that needs one |
| Section heading | `h2` | 1.2rem (17 px; 6vw at most, never below 1rem), 700, 1.5rem above (none when first), .5rem below | every section; a list's heading with its count (`ui.list_head`) |
| Group label | `h2.ui-group` | .8rem, 700, upper case, `--menu-head` | over an inset grouped list (Account, Binder, Install) |
| Sub-heading | `h3` | 1.05rem (6vw at most, never below 1rem), 700 | inside a section |

On every page no heading is bigger than the one above it, and none is smaller than the body text
(1rem), at every text size and width; group labels are labels, not headings, and stay small. A word
too long for its line makes its heading smaller first, but not smaller than the text or than a
heading below it: then the heading takes more lines and the word splits.

Every page opens with one visible `h1`, the place's name (Decks, Assistant, Binder), and a page
with a switch has the switch under the title (`ui.assistant_head`, `ui.binder_head`, the Decks
head): the switch names the part, so the title never repeats it. Exception, on purpose: the deck
page's title sits on the deck's art in white (the deck banner); the deck list's category headings
are part of the list.

A way back (`ui.back_link`) names its destination only: "Deck", "History", "Decks", never "Back
to …", and it sits above the title, also on a folder page. One thing has one name on every page
and screen: "My decks", "Clone deck", "Price alert defaults", "New deck / New folder / New
package" (a phone too).

## Text

A day is written short, "Dec 26", and with its year only when it is another year than now
("Dec 26, 2025"); it never breaks over two lines. One function writes it on each side:
`ui.day_text` in Python, `MtgText.day` in feedback.js.

One kind of apostrophe on every page: the straight one (').

Two numbers that are compared and look equal after rounding get one more decimal, or the words say that
they are the same.

Names and reading text always show in full and wrap: never "…", never a line clamp, never cut. A
select's chosen value and every small label wrap whole too.
On a narrow screen, where a small label's full text doesn't fit, it may be shortened, but only to its
entry in the owner's approved list of short texts (`SHORT` in static/topbar.js).

A search or form field shows its full hint. Only where that doesn't fit, at any text size, does it show
the longest shorter hint of this table that fits; where none fits, it shows the last one. "nothing"
means that the field is then empty: that is allowed only where a visible label or an icon (a search
field's magnifier) names the field. A field with neither keeps its hint, and its place is wide enough
for it (Value and Amount in the card search). No other hint has a shorter form. The top search has one more case, to make room for the gateway's name (see Top bar).

| Full hint | Shorter hints | Where |
|---|---|---|
| Cards and decks | Search | top search |
| Search your binder | Search, then nothing | Binder |
| Add a card | Name | deck page, the add field |
| Creature, Goblin, Equipment… | Goblin, Equipment…, then Goblin… | card search, Type |
| Set name or code | Set or code, then Set | card search, Set |
| destroy target | destroy | card search, Rules text |
| Block name | Block | card search, Block or group |
| Foil, Full Art, Reprint… | Foil, Reprint…, then Foil… | card search, Criteria |
| o:draw t:creature | o:draw | card search, Scryfall syntax |
| Filter by set name or code | Set or code | Printings, on the site, in Scan and in chat |
| Name or link | Name | deck search |
| Deck name | Name | the filter on Decks; "Delete deck" page |
| Package name | Name | the filter on Decks, Packages; "Add a package" box |
| (the deck's own name) | Deck name | "Delete deck" box |
| (the folder's own name) | Folder name, then Name | "Delete folder" box |
| Archidekt link or deck ID | Link or deck ID, then Link or ID | "Compare" box |
| Archidekt link or package ID | Link or ID | "Add a package" box |
| e.g. Removal | Removal | New category |
| Name | nothing | card search, My cards, Want, templates, tags, defaults, pins, custom cards |
| Search | nothing | Watchlist |
| List name | Name, then nothing | Lists |
| Search name | Name | Admin, activity by member |
| Search alerts | Search | Alerts |
| Cards by name | Cards | Card models |
| Section name | Name | Forum |
| Deck name | Deck | History |
| (an example contest address) | Contest link, then Link | "Contests" and "Withdraw" boxes |

Text wraps normally between words. A word breaks inside itself only when it is longer than its
whole line (`overflow-wrap:break-word`; `anywhere` would split "the_" off a name). `anywhere` is only for text
that must also shrink to its place: beside a control of fixed width, in a tile, in a button.
`break-all` is only for a link's address and a scanner's raw reading. In a heading such a word
makes the heading smaller first (see Page title). No phrase is set to `nowrap` (WCAG 1.4.10 Reflow
at 320 px and 200%); the only glue is targeted, by static/topbar.js: a number with its unit ("60 cards"), "(2)" with its label, "·" with
its neighbour, a link or a capsule with the full stop after it, and U+2011 (the non-breaking hyphen)
inside a hyphenated card name. A "·" stays with the word before it. Where that word leaves no room for
it, the word's last part goes to the next line with it: from its last "_", or its last letter where
the word is longer than its line. Only a whole word without "_" that just fits its line stays whole,
and the "·" then starts the next line. A run of text never ends with one
word alone on its last line (`text-wrap:pretty`, and the same script joins the last two words
where the browser leaves one alone; where that would leave the word before them alone on a line, it joins
three words or none). The first word is not left alone either; of three words the longer one of the
first and the last may stand alone. A card's or a deck's name as a title follows the same rule. No label, menu row or
heading is exempt. A line break that a person or a card's text wrote stays a line break.

No page has a footer. The Fan Content notice (Wizards of the Coast's Fan Content Policy) is on the
Guide.

## Large text (200%)

- Nothing disappears. Every word, picture, icon and control shown at normal text size is still there
  at 200%, and what no longer fits moves below. Two exceptions: the approved short texts and hints
  (see Text), and the gateway's name in the top bar (see Top bar). No column or pane is hidden: it
  moves below, through `ui.cell` and `stack_css`. Where a table hides its heading row, a number shows
  its own name.
- With scripts off, the phone's bottom menu stands in two rows where doubled text would make its
  labels overlap: up to 390 px wide. The bar with a proposal's buttons moves up with it. At every
  other width, and with scripts on, it is one row. The two rows follow the page's own text size:
  they don't come when the browser itself enlarges the text through its smallest font size.
- On a narrow screen, at any text size, a chart whose labels don't fit scrolls sideways inside its
  panel (`.chart-scroll`), so no label disappears. Words that belong together wrap together
  (`.as-one`), and a mana cost stays whole (`.pip-run`).
- Ordinary text really doubles. Five kinds of text have a limit: the headings that have one in the
  table under Type, the labels of the bottom menu, which grow as far as their tab has room, a
  card's name in an empty picture place, which takes the largest size that keeps every word whole,
  even if that is less than double, a message in an empty picture place ("Image unavailable",
  "Picture set, but it can't be shown right now"), which may grow less than double, and the number
  corner of a card, which keeps its size with the picture it stands on.

## Cards, marks and prices

- A card's picture keeps its size at large text; only the words grow. A card's name is always real
  text beside its picture.
- The green dot means you own a copy and F means foil, the one foil mark. Both sit on cards only
  (not in My Cards, where every card is yours), each with its accessible name and a tooltip, and
  the card viewer says each in words beside its mark ("You own a copy", "Foil"). On a deck's card
  pictures both stand at the bottom left, the F after the dot, clear of the power and toughness.
- After a card's name the dot and the F stand on the line of its last word. In Stacks they stand in a
  strip under the name, also on a card without a picture.
- The buttons on the Goldfish page are equal, the main one last; from 600 px on it never stands first.
- The number corner of a deck's card pictures shows only for 2 or more copies. It is a triangle of
  15.2% of the card's width with a number of 5.5%, so it ends before the printed name.
- A deck tile's picture fills its tile from edge to edge, on every screen and in every size.
- A grid of cards starts at the page's left edge; the room that is left over stands at its right.
- The type line and the mana cost in an empty picture place get smaller together with the card's name.
- The Maybeboard's heading looks like every other category's, with a "Not in deck" tag.
- A price tile with no price shows a large dash over "Not priced yet".
- A change of count reads "Add 1 X" or "Remove 1 X", never "Change +1/-1". A count that stays the same
  reads "1 → 1 X", never "Add 0 X", and is not counted as a change.
- On the review page the labels of a list ("Add", "Commander") share one column, so the names stand in
  line; a long label wraps at its spaces. Only a word too long for its place moves below its label.
- An Undo or Redo that takes longer than a second says "Undoing…" or "Redoing…" until it is done.
- The summary of a waiting change reads "1 added, 1 removed", never "+1 card, −1 card", and names
  what else changed: "1 printing changed", "2 categories changed" (`CHANGED_WORDS` in pages.py),
  never only "changed". The in-chat
  card takes these words from the code that writes the review page (`pages.card_summary`), so the two
  always say the same.
- An in-chat card fills the chat's width; its grids add columns as it widens.
- The buttons of one row of an in-chat card are equally wide, the main one last; where they don't fit they fill
  rows from the main one down. A row with a count keeps one arrangement at large text: picture and count,
  name, small line. A tag that doesn't fit behind the title's last line takes a line of its own. A card named
  "A // A" is named once.
- Every in-chat card takes its parts (button, chip, field, tag, list, box, steps, facts, way back) from
  static/cards/_base.css; a card file holds only its own layout. A deck's colors are lettered discs,
  named for screen readers. Dates are short, with the year only when it is another year.

## Parity

An extension matches the original: when a list gets a mode (Select, a sort, a filter), every kind
of row in it gets it in the same way (the Watchlist's deck rows tick like its card rows).

"Archidekt lists" is the name of that page, of the way back to it and of the first word on a place in it
("Archidekt lists, Category templates"). The switch at the top of Binder says "Lists".

The cards inside a chat follow the same rules: a mana cost is drawn as discs with a name for a screen
reader, never as written code; while a card asks a question, only the buttons of the question show; and
when a card draws itself again, the keyboard stays at the same place, or at the next one in order.

## Non-text contrast

A control's edge or fill, and the mark that shows its state (a tick box's edge, a switch's thumb
on its track or the track on the page), stand at 3:1 or more against what is next to them, in
light and dark (WCAG 2.2 1.4.11). Disabled and decorative pieces are exempt. Where the host's
border tokens are translucent and fall short (the in-chat cards), the control takes a stronger
colour. The matrix's `ctl-contrast` check measures it.

## Buttons

| Role | Class | Look |
|---|---|---|
| Main action (one per screen or panel) | `button.primary`, `.btn.btn-primary` | orange fill, dark words |
| Everything else | `button`, `.btn`, `.btn-plain` (the same look) | `--surface` fill, 1 px `--control-border`, text colour |
| Delete, Remove, Reject (before the final step) | `.btn-outline-danger` | red outline and words |
| Final "are you sure" step | `button.danger`, `.btn-danger` | solid red |
| Quiet (inside a toolbar or a row) | `button.secondary`, `.btn-ghost` | no fill and no edge until hovered |
| Icon only | `button.icon-only` | square, the control height at every text size, with an `aria-label` |
| Menu dots | `.kebab` | the three dots in `--text-muted`, square, no edge and no fill until pointed at |
| One fewer, one more | `.ui-step` | two square outlined buttons with the count (bold) between them, the same on every page |
| Link inside a sentence | `a.tlink` (`ui.text_link`) | plain underlined words in the link colour, no fill (WCAG 2.5.8 exempts a link in a sentence; the underline meets 1.4.1) |
| Row action | `.ui-cap` (`ui.cap_link`) | grey capsule: `--surface-2` fill, no edge, .86rem 600, 36 px drawn inside a 44 px tap area |
| Show more in place | `summary.fold-btn`, `.disc`, `button.disc` | the same capsule (same words, same room at the sides, a full pill at every text size) with a chevron that turns when open; where it fills its line, both its ends stand in line with its neighbours (How to update, Plain-text diff, More filters) |
| A tile row's summary on a phone | `ui.widgets` (`.glance-lbl`) | the one other disclosure: a full-width bar (panel edge, 44 px, an icon, the summary's words, a chevron at its end) that stands for the folded row of tiles ("At a glance", "15 waiting · 15 applied"); only below 600 px, only for a row of tiles |
| The way back a level | `ui.back_link` (`a.ui-cap.ui-back`) | the capsule with the back arrow, on a line of its own at the page's top left, above the title |

Which one: an action that stands for a page or a panel (Open, Review, Details, Open deck, Open
report, Test a pasted list) is a standard button, in a tile, a toolbar or a list row alike; on a
phone a list row's main action is its 44 px chevron. A capsule is only for a small action inside a
row or a list line (Why, Undo, Show oldest first, Group by deck), never inside a sentence: there a
link is plain underlined text (`ui.text_link`), and where it is a panel's or a card's main action
it is a button of its own under the sentence (`.ui-actions.center`: Show all, Read the thread on
Archidekt). The
same verb on the same page is the same piece. Every page that has a way back a level uses
`ui.back_link`; a trail of several levels (Guide, Forum, Lists, folders) is capsules with `›`
between them.

All of them: 1rem (14 px), 700, 1rem padding at the sides, `--radius` (5 px) corners, the
control height (`--ctl`, 44 px). A narrow row wraps whole buttons onto the next line
(`.even-rows`), it never squeezes a button's padding or font.

## Chips and tags

| Role | Class | Look |
|---|---|---|
| Filter or choice chip (pressable) | `.ui-chip` | pill, 44 px tall, .9rem 700, `--control-border`; chosen: orange tint and orange edge |
| A row of filter chips | `.ui-chips` (`ui.chips`) | one row on every screen that scrolls sideways when it does not fit, its end faded; never a chip alone on a second line |
| Status label | `.ui-lbl.<colour>` (`ui.label`) | a filled pill (never an outline), 24 px, .82rem 700, a colour and an icon: green, orange, red, grey (muted words), plain (text colour); no blue. A row of summary pills is all labels |
| Tag (a deck's or a card's tag, a count) | `.ui-tag` (`ui.tag`) | pill, 24 px, .82rem 600, `--surface-2` fill, no edge; never cut: a tag longer than its row wraps at its spaces at every width (whole words, still a pill, 12 px corners) |

## Panels and lists

| Role | Class | Look |
|---|---|---|
| Panel | `.panel`, `.card`, `.ui-card` | `--surface` fill, 1 px `--card-border`, `--radius-panel` (3 px), 1rem padding; on phones 14 px at the sides |
| Inset grouped list | `.ygrp .rows` (theme.py `ROW_CSS`: Account, Binder, Install, Admin) | `--group-bg`, `--radius-lg`, rows 44 px with a divider |
| Notice | `ui.notice` | tinted strip with a coloured left edge; the information notice is neutral grey |
| Quiet line with a picture (public, waits for you) | `quiet_line` | small grey words in a column of their own beside the picture |
| Something that waits or runs | `ui.need_row` (`.ui-need`: Home's "Needs you", a running test on the deck page) | a `.ui-card` with a picture in a fixed column, so the words of all boxes start at one edge; a small second line; its one button at the bottom right |
| Settings row | `.yrow` (`.lbl`, `.val`, `.ch`) | the label takes the room, the trailing value wraps in full beside it, the chevron stays at the row's end; where even that cannot fit, the row stacks |
| Plain list with lines | `.ui-lines` | rows with a divider and no fill; `.read` for text that is read (line height, no hover) |
| Table row | `.ui-table .tr` | the open row (`.open`) is `--surface-2` with an orange bar at the start; the chosen row (`.sel`, `.on`, `.mine`) is `--orange-tint`, without a bar; a row that opens something is a link or has `.go`, and only that one answers to the pointer |
| Suggestions | `.suggest-list`, `.cs .opts` | rows `--ctl` tall, the chosen one filled, a group's name (`.grp`) small and muted |
| Numbered steps | `ol.ui-steps` | the number in a circle at the start, the text beside it |
| Trail of places | `ol.crumbs` | "Decks › Commander"; the last place is the page's title, not a part of the trail |
| Tile / widget | `ui.widget` | as §3a of the dashboard rule; its label wraps beside its icon |
| Empty state | `ui.empty(title, text, action=None)` (`.ui-empty`) | a panel of its own, 1rem padding: one bold line (what is missing), one muted line (what to do), at most one standard button. It stands in for the whole list or table: no column header over nothing, no "None 0", and never inside another panel. Two short forms stay plain words where a panel would be larger than what it stands for: an empty zone on the Goldfish page keeps its two lines inside the zone, and an empty group of a settings page is one muted sentence ("No deck tags yet.") |
| A list's heading | `ui.list_head` (`.list-head`) | the `h2` with its count, a note at the row's end (the order, with its capsule), both centred on one 36 px row |

Where one side of a comparison is empty, a sentence says so ("Nothing is only in this deck"), never a
row "None 0".

No panel sits inside another panel's border. An empty group of rows is not drawn, unless it holds
its empty state (`ui.empty`) with its next step, or the sentence for an empty side. In the deck settings an
empty group is one muted sentence close under its heading.

A row's main action: "Open" goes to the item's own page, "Details" unfolds it in place, "Review" is
a change still waiting on you. The word stands on the button from 600 px on; below that the row
shows an arrow (`›`) in its place. Rows of one list share one look (a folder row is a deck row's panel).

## Fields

Every text box, number box, select and pick list (`.msel-btn`): the control height, `--radius`,
1 px `--control-border`, `--surface` fill, 1rem text. A text area: the same edge, fill and corners.
A name or a folder whose field grows to a second line (`textarea.oneline`) is a text box: 1rem text.

A field with its name above it is `.field` (the name is its `label` or `.lbl`, bold); a typed field
and a pick list start their text at the same place (`--field-x`) and weigh 400. A pasted or shown
card list is a text area in even letters (`textarea.cardlines`); every other text area has the
page's letters. A field that can't be changed has the `--surface-2` fill and a dashed edge. A
value's unit stands inside its field (`.ui-unit`). A date in a form is
filled as "Dec 29, 2026". A plus at its upper end is grey and names the limit. A mistake shows on a line right under its field
(`.field-err`; in a box, `box.fieldError`), with a red edge and the cursor in the field.

The arrow of a pick list and the bar of the row in hand have the color of the switches
(`--orange-ctl`). A list with more rows than fit fades at the end that goes on; every row in it is
at least `--ctl` high.

Every tick box and round choice is 20 px and grows with the text (`--tick`). With words it is
`.check`; alone in a table or on a tile it is `.chk`, a full `--ctl` square to press; as a chip it
is `.ui-chip` around its tick.

A select's or a pick list's chosen value shows in full and wraps where the box is narrower; a
row of filters (`ui.toolbar`) wraps whole controls onto the next row instead of squeezing one.

A search field is `ui.search_field` (`.ui-search`) on every page: the magnifier inside the field at
its left (its room grows with the icon at large text), no button beside it.

One sort control on every list (`.g.sort`, `.ui-sort`): the sort icon, then one box holding the
order and its direction; "Sort by" is its name for screen readers. A full-page form's Save ends
its row at the right (`.ui-actions.form-save`; full width on a phone), and in the Android app it
sits at the form's top right. A dialog's or a box's buttons sit at its bottom right, the main one
last (Material), on the website and in the app alike. That holds for a box with one button too: see
"Rows of controls". Where the field's form submits (Decks, Search, Cards, Precons, the
Binder's collection, the Guide), the magnifier is that form's submit button inside the field and
Enter submits; a list's filter has the plain magnifier and filters as you type.

## Switches

One look on every page: a grey track (`--seg-track`) with the chosen part as a raised pill
(`--seg-on`). Two sizes of it:

- The place switch and tabs (`.hubseg`): centred, or full width on a phone, never left hanging
  to one side. One row, always: parts equal in width when they all fit at the widest part's
  width, else at their own widths, else the row scrolls sideways (static/topbar.js picks). A part's
  words never wrap; a switch never breaks onto a second row. Where the chosen part fills the row, its side
  room shrinks (`.seg-peek`), and on the narrowest phones at large text its words too (to 0.8 at the least), so that about
  two letters of the next part are seen.
- The compact switch (`.ui-seg`; also `.sizeseg`, the search panel's `.segc`, `.budget`: Grid /
  List, S / M / L, a chart's range, a package's budget): the control height (44 px). It keeps its
  own width and ends its toolbar row on the Fold and a computer; nothing stretches it. Its parts
  stay on one line. Where they almost fit, their side room shrinks first (to .3rem, `.seg-tight`).
  Only where even a line of its own is too narrow for them (large text on a phone) may they stand under
  each other, one part a line, each whole. The Export box's switch (Text, CSV, Files …) is a compact switch.

## Rows of controls

A row of controls never leaves one control alone with empty space beside it: it shares the row,
takes the full width, or stands where the list below says; the button that goes on with a list (Load more)
sits in the middle. The middle of a card's
own column counts as the middle (the menu button under a card on the Goldfish page). One action beside a
page's title rides on the title's row on a phone too, as a top app bar's trailing action does, as long as the
title needs one line only.

In the stacks view a card keeps its size when only one category is left in view, and the gap between two
stacks is the same on every screen: room that is left over stands at the right. Only a category's
name of one long word makes its column wider than a card. From 600 px on, where that would leave one column,
the word gets smaller first (to 0.7 at the least, never under 12 px) so that two columns stand, and the count under it stays smaller than the word; it breaks only
where the whole row is too narrow for it.

On a deck's tile the menu button stands beside the text. Where it would cost a word its room, the button
moves to the first line below the name that has room for both, or else to a line of its own (`trailOf` in
static/topbar.js). A line has room for it only if its words need no extra line beside the button. Every tile
decides for itself: a tile without room does not move the button of its neighbors. A tile's side padding stops at 12 px. The CUSTOM badge of a card without a picture stands
below the type line. It takes at most 64% of the card's width, so on a small card it grows less than double.

On a phone's deck page Like, Bookmark, Comments and Proposals share one row, each with its icon above
its word (two and two at large text); Follow, on another member's deck, has the row below. On Home,
the buttons of a notice and of the connect panel stand at the right.

Where a lone button stands:

- In a notice: at the right. In a tile: at the bottom left. In a panel: at the bottom right, also on a
  small page of one panel (signed out, data deleted, not found) and in an empty part (`ui.empty`).
- The only button of a box (a dialog, a pop-up, an in-chat card) sits alone at the box's
  bottom right, at its own width, on every screen. In an in-chat card `.actions` does this.
- "Read the thread on Archidekt" on a forum thread and "Show all" stand in the middle under their sentence
  (`.ui-actions.center`): they go on with what was read, as Load more does.
- "Add to deck" in the card viewer on the Cards page stays below the card's text, where the deck page has
  its buttons, even when it is the only one.
- "Pictures" on the in-chat deck card stays above the list it changes, even when it is the card's only
  button.

Two or more buttons that share a row have the same width. Beside each other the main one is last, at the
right (in a page head "More", the menu of the other actions, stands after it); where they stand under each other the main one is on top. The buttons of a box on a phone, the profile
picture's sheet too, may fill the box's width that way.

Beside the list on a computer the buttons of a proposal stay in view. Where large text makes them too tall for
that, one button, "Review and apply", stays at the bottom right of the pane and goes to them.

Every list keeps a row's arrow and its menu dots side by side: beside the name, or on a line of their own at
the right where large text leaves no room for the name. A free place beside a card's short name is used for
its menu dots, also at large text.

The owner stands at the right of a deck's title; when the title's longest word needs the width, the owner stands
above it. A page head's buttons go below the title as soon as the title needs a second line. After a card's name
stand the green dot, then F, then the cost; on pictures the F stays at the bottom left. A color of the mana is
always shown as its mana symbol, also in a sentence. A value that is not known is a dash with the spoken words
"Not known"; a value that a card can't have (the cost of a land) stays empty. A lone count has no full stop;
sentences that follow each other have one each. An empty part inside a panel has two lines: what is missing
(bold), then what to do or why (quiet).

A comment and a reply use one form: the field, then one row with the sentence "Public under ..." at the left
and the main button at the right. The tile of the printing shown in the pane is always framed. In a stack the
owned dot and the foil mark stand in a strip under the card's name line, because only that part of a covered
card stays in view. A line of a proposal for a card with more than one row names the row (printing, finish,
category). On the scanner a message that doesn't fit above the capture bar moves the bar down while it shows.

A list that shows alone, without the pane it chooses for (the Binder on a phone), highlights no row.

## Pop-ups

The close button (x) stays in view at the pop-up's top right while a tall pop-up scrolls, also where
the title scrolls away. The content keeps that 44 px corner clear, so the button never covers a word
or a control. Words that scroll up beside it go away under a strip of the pop-up's own color, as high as
the button, with a short fade below it (`--cut`, set by static/topbar.js); no word is cut beside the x.
At large text a pop-up's title never gets smaller than the words below it.

A box taller than its room keeps its title and its buttons in view and scrolls what is between them. Only
where fewer than five lines would be left for that does the whole box scroll (a corner message: fewer than
three; with one button on a screen under 480 px high, fewer than one and a half). The field in use, or the tick a
box waits for, is scrolled into view when the box opens. The main button of a box has a picture chosen by its verb
(`VERBS` in static/box.js): Rename and Save the check, Delete the bin; Move the folder with an arrow
(`moveto`), Stop watching the crossed-out eye, Review the picture of the review page (`proposals`), Open and Show
an arrow (`next`), "Make it public" the person (`user`). Enter in a box with one text field presses its main
button, except where that button deletes. A card's or deck's name in a title or a sentence stands in quotes.

The text of a box has one look: a line height of 1.45 and .5rem between two paragraphs. A list in a
box that scrolls does not scroll by itself. A fade at the end of a box, a switch and of a menu is at most 24 px, so it
covers no word of a button or of the chosen part.

On a phone, the "More" group of a card's menu starts closed: one row, "More", opens it. On wider
screens the group is open.

A menu that is longer than its room ends at three quarters of a row and fades there, so that one sees it goes on. A red row
(remove, delete) has red words and a red picture on the menu's own ground; pointed at or in focus, it keeps
that ground. The pictures of all other rows are orange, also in a menu that opens
from a button with words. The title of a box that deletes is plain, like every other title, also where
the step can't be undone: the words and the red button say so.

A menu of three dots is a sheet from the bottom on a phone. A menu of a button with words (the report's
"More") opens under its button when it has up to 6 rows; a longer one is a sheet from the bottom on a phone, like
a menu of three dots. A pick list is as wide as its field, and its rows wrap; on a
touch screen it is a sheet from the bottom. The heading of that sheet is the field's label without "(required)". Arrow, Home and End keys
move through every menu. A menu that fits neither under nor over its button moves up until it is whole, and takes
the whole window where fewer than five rows would show beside the button. A long pick list on a touch screen
keeps its heading at the top while it scrolls.

A corner message has one look on every page: a 4 px edge at its left in the color of its kind, a warning
picture where something failed, the words,
a bare x at the top right and its buttons below the words, or beside them where one row holds them all. Its
words scroll inside it when it would cover more than half the screen.

A box that is closed forgets its messages: it opens again without an old one under a field. A field or
tick that a grey main button waits for is in view when the box opens.

## Icons

Icons grow with the text (`max(Npx, N/14 em)`), in lists, fields, the rail and the bell.

## Top bar

On a computer the top bar holds the places on one row. When they no longer fit (large text, a
narrow window) the side rail takes their place (`body.navrail`, static/topbar.js).

The logo, the row of places, the search field, the bell and the account button stand at least 8 px
apart at every width.

In a computer's window of 900 to 1,080 px, the gateway's name stands beside the logo wherever the search
field still holds its full hint beside it.

At 200% text on a touch screen 600 to 884 px wide, the gateway's name may not fit beside the logo.
Where the short hint "Search" makes room for it, the search field shows that hint, even if the full
hint would fit, and the name stays. That is from about 800 to 830 px upward; the exact width depends on
the font and the name. Below that, the bar shows only the logo. The name is always shown on Account details, under "This gateway".

## Page column

| Kind | Width | Pages |
|---|---|---|
| Wide (lists, dashboards, grids) | up to 1200 px | Home, Decks, Binder, Proposals, History, Reports, Watchlist, Search, Cards, Precons, the deck page, Admin |
| Narrow (forms, settings, grouped lists, reading) | 44rem (616 px) | Account and its pages, the Binder page where it is one column (a phone, an open Fold), Binder settings, Alerts, Card models, Scan, deck settings, Install |

Both are centred, with the page's gutter at the sides on a phone. Every wide page has the same
left edge: the title, the toolbar, the lists and the grids of `render(wide=True)` and of
`render(main_class="ui-wide")` sit in the one 1200 px column, centred on a 1920 px screen too.
Nothing grows past it (a grid that did left its head at the left on wide screens).

## Every button does something

A control that is shown can be pressed and does what it says. A control that cannot act right
now is either hidden (Undo and Redo until there is something to undo, the shutter with no camera)
or disabled with the reason beside it (`aria-describedby` naming the visible reason, as Commander
bracket's "Commander only"). A chart part with nothing behind it is a plain label, not a button.
The click sweep and the matrix's `disabled-no-reason` check hold this.

A form that works only with scripts says so in one sentence when scripts are off. A page that asks the
server again and again goes on after a lost answer, waits longer each time, and says so after five. A
form's count of unsaved changes and a list's bar read the fields again when the browser brings the page back.
In the app below 600 px the button beside a form's heading reads "Save"; its full name stays for screen
readers.

## Platform fit

The Android app's download is offered only to an Android browser: never inside the app, never to
iOS, Windows or Mac. Inside the app the guide says "Use this app". The main content is never a
technical value (a server address): it goes in a copy row or a fold.
