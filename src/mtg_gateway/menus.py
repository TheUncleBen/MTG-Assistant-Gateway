"""The styles of the menus and boxes every signed-in page shares (static/menus.js on top of
static/cardmenu.js): the ⋮ button on a deck tile, a folder tile, a Home deck and a table row, and the
quantity row in the Collection's card menu. Appended to theme.CSS; the menu panel itself is
theme.CARD_MENU_CSS and the boxes are theme.BOX_CSS (static/box.js)."""

MENUS_CSS = """
/* ⋮: a round 44 px button (the touch target, with a mouse too) */
.kebab,button.kebab{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl-icon);
  height:var(--ctl);min-height:0;min-width:0;padding:0;margin:0;border:0;border-radius:50%;
  background:transparent;color:var(--text-muted);box-shadow:none;cursor:pointer}
.kebab:hover,.kebab:focus-visible,button.kebab:hover{background:var(--surface-2);color:var(--text)}
.kebab svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);fill:none;stroke:currentColor;stroke-width:2;
  stroke-linecap:round}
/* a deck tile: the ⋮ at the end of the title line, under the picture at every card size (its height
   is --deck-thumb), outside the tile's link; a press and hold on the tile opens the same menu, so
   nothing is selected or called out under the finger */
ul.decklist .deck{position:relative;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
ul.decklist .deck > .kebab{position:absolute;right:.4rem;
  top:calc(var(--deck-thumb,175px) + .5rem + (75px - var(--ctl)) / 2)}
ul.decklist .deck .info{padding-right:calc(var(--ctl) + .75rem)}
/* a grid tile keeps the ⋮'s room beside the name only: the format and date lines under it take the
   tile's full width; where the name's longest word needs the room too (large text: "Commander"),
   the tile is marked wide-word (static/topbar.js), the name takes the line and the ⋮ moves to the
   end of the line under it, as the Collection's tiles and the categories do (loop pass 5, P19: one
   look, never a ⋮ alone on a line; P25: "Comma / nder") */
ul.decklist.grid .deck .info{padding-right:.75rem}
ul.decklist.grid .deck .info .name{padding-right:calc(var(--ctl) - .25rem)}
ul.decklist.grid .deck.wide-word .info .name{padding-right:0}
/* (where the name has its own line, the ⋮ sits at the end of the format line under it:
   .ww-trail, theme.py) */
ul.decklist.list .deck > .kebab{top:50%;transform:translateY(-50%)}
ul.decklist.list .deck a{padding-right:calc(var(--ctl) + .5rem)}
ul.decklist.list .deck .info{padding-right:.75rem}
/* a folder tile: the ⋮ before the lock, at the row's end */
ul.folderlist .folder{position:relative;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
ul.folderlist .folder a{padding-right:calc(var(--ctl) + .85rem)}
ul.folderlist .folder > .kebab{position:absolute;right:.4rem;top:50%;transform:translateY(-50%)}
/* Home's recent decks: the ⋮ over the picture's corner */
.home .recent .rd{position:relative;display:block;min-width:0}
.home .recent .rd > .kebab{position:absolute;right:.25rem;top:.25rem;color:#fff;background:rgba(0,0,0,.55)}
.home .recent .rd > .kebab:hover,.home .recent .rd > .kebab:focus-visible{background:rgba(0,0,0,.75)}
/* Card search: the ⋮ at the end of the name line of a tile or a row; the deck editor's rows and
   the Collection's keep their own buttons, the menu comes from a right-click or a hold */
.cardgrid .nm .kebab.inline,.cardlist .nmc .kebab.inline{width:34px;height:34px;margin-left:auto}
.cardgrid .nm .kebab.inline,.cardlist .nmc .kebab.inline{width:var(--ctl-icon);height:var(--ctl)}
/* a table row's ⋮ sits with its open action; in a proposal row, after the title's words */
.ui-table .tr .act + .kebab,.ui-table .tr .kebab{flex:none;align-self:center}
/* a title cell holding the row's ⋮ (the open action is the title's own link): the ⋮ floats at the
   cell's right on the title's first line, never on a line of its own under the status, and the
   lines below it keep the cell's full width */
.ui-table .title > .kebab.inline{float:right;margin:-6px 0 0 .25rem;width:34px;height:34px}
.ui-table .title .kebab.inline{width:var(--ctl-icon);height:var(--ctl)}
/* the My decks heading: + New folder and New deck at its end (New deck the one orange button) */
.ui-head.phead{align-items:center;justify-content:space-between;margin:0 0 12px}
.ui-head.phead .acts{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.ui-head.phead .acts .btn,.ui-head.phead .acts button{margin:0}
/* a row of actions that wraps (200% text on a tablet) fills each line evenly, never a lone button
   under the others (the owner's UI principles: balanced button rows) */
.ui-head.phead .acts > .btn,.ui-head.phead .acts > button,.ui-head.phead .acts > details{flex:1 1 auto}
/* the title takes the spare width of its line; actions that wrap under it (large text) fill their
   own line instead of sitting at its start (loop pass 1, P1.2: New custom card, New thread) */
.ui-head.phead > h1{flex-grow:1000}
.ui-head.phead > .acts{flex:1 1 auto;justify-content:flex-end}
/* a drop-down among them (Binder's More) grows with the row too: its button fills it, so the menu
   lines up with the button's edge, not the wider box's */
.ui-head.phead .acts > details > summary{width:100%;box-sizing:border-box;justify-content:center}
/* My decks: the switch starts the row (the Binder's pages, .bnhead: their heading), the actions
   end it; on a phone the switch takes the width and the three actions share the row under it, one
   third each */
.ui-head.hubhead{gap:12px}
@media (max-width:599.98px){
  .ui-head.hubhead,.ui-head.bnhead{display:grid;grid-template-columns:1fr}
  /* one action rides on the title's row, as on every page head (theme.py; loop pass 4, A22) */
  .ui-head.bnhead.phead:has(> .acts > :only-child){display:flex}
  /* three a row where each keeps whole words; fewer a row (one at 320 px with the browser's font
     doubled) rather than a word overflowing its button (final audit F02) */
  .ui-head:is(.hubhead,.bnhead) .acts{display:flex;flex-wrap:wrap;gap:8px}
  /* each takes an equal share of its line, so one left over on the last line fills it instead of
     sitting alone at half width (200% text: New deck and New folder, then New package) */
  .ui-head:is(.hubhead,.bnhead) .acts > .btn,.ui-head:is(.hubhead,.bnhead) .acts > button,
  .ui-head:is(.hubhead,.bnhead) .acts > form,
  .ui-head:is(.hubhead,.bnhead) .acts > details{flex:1 1 5.5em;min-width:min(100%,5.5em)}
  .ui-head:is(.hubhead,.bnhead) .acts > form > button,
  .ui-head:is(.hubhead,.bnhead) .acts > details > summary{width:100%} }
/* the Collection menu's quantity row: one fewer, the count, one more; the menu stays open */
.ctxmenu .mqty{display:flex;align-items:center;gap:.25rem;padding:.15rem .5rem .15rem 1rem;min-height:38px}
/* the label starts where the items' text does, after their 18 px icon and its .6rem gap */
.ctxmenu .mqty .lbl{flex:1;color:var(--text-muted);padding-left:calc(max(18px, 1.2857em) + .6rem)}
.ctxmenu .mqty .n{min-width:2ch;text-align:center;font-variant-numeric:tabular-nums}
.ctxmenu .mqty button.step{width:var(--ctl);min-height:var(--ctl);padding:0;justify-content:center;
  border:1px solid var(--control-border);border-radius:var(--radius);font-weight:700}
"""
