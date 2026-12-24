MENUS_CSS = """
.kebab,button.kebab{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl-icon);
  height:var(--ctl);min-height:0;min-width:0;padding:0;margin:0;border:0;border-radius:50%;
  background:transparent;color:var(--text-muted);box-shadow:none;cursor:pointer}
.kebab:hover,.kebab:focus-visible,button.kebab:hover{background:var(--surface-2);color:var(--text)}
.kebab svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);fill:none;stroke:currentColor;stroke-width:2;
  stroke-linecap:round}
ul.decklist .deck{position:relative;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
ul.decklist .deck > .kebab{position:absolute;right:.4rem;
  top:calc(var(--deck-thumb,175px) + .5rem + (75px - var(--ctl)) / 2)}
ul.decklist .deck .info{padding-right:calc(var(--ctl) + .75rem)}
ul.decklist.grid .deck .info{padding-right:.75rem}
ul.decklist.grid .deck .info .name{padding-right:calc(var(--ctl-icon) - .25rem)}
ul.decklist.grid .deck.wide-word .info .name{padding-right:0}
ul.decklist.list .deck > .kebab{top:50%;transform:translateY(-50%)}
ul.decklist.list .deck a{padding-right:calc(var(--ctl) + .5rem)}
ul.decklist.list .deck .info{padding-right:.75rem}
ul.folderlist .folder{position:relative;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
ul.folderlist .folder a{padding-right:calc(var(--ctl) + .85rem)}
ul.folderlist .folder > .kebab{position:absolute;right:.4rem;top:50%;transform:translateY(-50%)}
.home .recent .rd{position:relative;display:block;min-width:0}
.home .recent .rd > .kebab{position:absolute;right:.25rem;top:.25rem;color:#fff;background:rgba(0,0,0,.55)}
.home .recent .rd > .kebab:hover,.home .recent .rd > .kebab:focus-visible{background:rgba(0,0,0,.75)}
.cardgrid .nm .kebab.inline,.cardlist .nmc .kebab.inline{width:34px;height:34px;margin-left:auto}
.cardgrid .nm .kebab.inline,.cardlist .nmc .kebab.inline{width:var(--ctl-icon);height:var(--ctl)}
.ui-table .tr .act + .kebab,.ui-table .tr .kebab{flex:none;align-self:center}
.ui-table .title > .kebab.inline{float:right;margin:-6px 0 0 .25rem;width:34px;height:34px}
.ui-table .title .kebab.inline{width:var(--ctl-icon);height:var(--ctl)}
.ui-head.phead{align-items:center;justify-content:space-between;margin:0 0 12px}
.ui-head.phead .acts{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.ui-head.phead .acts .btn,.ui-head.phead .acts button{margin:0}
.ui-head.phead .acts > .btn,.ui-head.phead .acts > button,.ui-head.phead .acts > details{flex:1 1 auto}
.ui-head.phead > h1{flex-grow:1000}
.ui-head.phead > .acts{flex:1 1 auto;justify-content:flex-end}
.ui-head.phead .acts > details > summary{width:100%;box-sizing:border-box;justify-content:center}
.ui-head.hubhead{gap:12px}
@media (max-width:599.98px){
  .ui-head.hubhead,.ui-head.bnhead{display:grid;grid-template-columns:1fr}
  .ui-head.bnhead.phead:has(> .acts > :only-child){display:flex}
  .ui-head:is(.hubhead,.bnhead) .acts{display:flex;flex-wrap:wrap;gap:8px}
  .ui-head:is(.hubhead,.bnhead) .acts > .btn,.ui-head:is(.hubhead,.bnhead) .acts > button,
  .ui-head:is(.hubhead,.bnhead) .acts > form,
  .ui-head:is(.hubhead,.bnhead) .acts > details{flex:1 1 5.5em;min-width:min(100%,5.5em)}
  .ui-head:is(.hubhead,.bnhead) .acts > form > button,
  .ui-head:is(.hubhead,.bnhead) .acts > details > summary{width:100%} }
.ctxmenu .mqty{display:flex;align-items:center;gap:.25rem;padding:.15rem .5rem .15rem 1rem;min-height:38px}
.ctxmenu .mqty .lbl{flex:1;color:var(--text-muted);padding-left:calc(max(18px, 1.2857em) + .6rem)}
.ctxmenu .mqty .n{min-width:2ch;text-align:center;font-variant-numeric:tabular-nums}
.ctxmenu .mqty button.step{width:var(--ctl);min-height:var(--ctl);padding:0;justify-content:center;
  border:1px solid var(--control-border);border-radius:var(--radius);font-weight:700}
"""
