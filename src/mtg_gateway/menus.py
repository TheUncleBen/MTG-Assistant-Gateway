MENUS_CSS = """
.kebab,button.kebab{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl-icon);
  height:var(--ctl);min-height:0;min-width:0;padding:0;margin:0;border:0;border-radius:50%;
  background:transparent;color:var(--text-muted);box-shadow:none;cursor:pointer}
.kebab:hover,.kebab:focus-visible,button.kebab:hover{background:var(--surface-2);color:var(--text)}
.kebab svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);fill:none;stroke:currentColor;stroke-width:2;
  stroke-linecap:round}
ul.decklist .deck{position:relative;-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
ul.decklist .deck > .kebab{position:absolute;right:min(.4rem,6px);
  top:calc(var(--deck-thumb,175px) + .5rem + (75px - var(--ctl)) / 2)}
ul.decklist .deck .info{padding-right:calc(var(--ctl) + .75rem)}
ul.decklist.grid .deck :is(.info,.tags){padding-inline:min(.75rem,12px)}
ul.decklist.grid .deck:has(> .kebab):not(.wide-word) .info .text{padding-right:calc(var(--ctl-icon) - .25rem)}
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
.ui-table .tr .kebab{flex:none;align-self:center}
.ui-head.phead{align-items:center;justify-content:space-between;margin:0 0 12px}
.ui-head.phead .acts{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.ui-head.phead .acts .btn,.ui-head.phead .acts button{margin:0}
.ui-head.phead .acts > .btn,.ui-head.phead .acts > button,.ui-head.phead .acts > details{flex:1 1 auto}
.ui-head.phead > h1{flex-grow:1000}
.ui-head.phead > .acts{flex:1 1 auto;justify-content:flex-end}
.ui-head.phead .acts > details > summary{width:100%;box-sizing:border-box;justify-content:center}
@media (max-width:599.98px){
  .ui-head.bnhead{display:grid;grid-template-columns:1fr}
  .ui-head.bnhead.phead:has(> .acts > :only-child){display:flex} }
.ctxmenu .mqty{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem;padding:.15rem .5rem .15rem 1rem;
  min-height:38px}
.ctxmenu .mqty .lbl{flex:1 0 auto;color:var(--text-muted);padding-left:calc(max(18px, 1.2857em) + .6rem)}
.ctxmenu .mqty .steps{display:inline-flex;align-items:center;gap:0;margin-left:auto}
.ctxmenu .mqty .n{min-width:max(24px,2ch);text-align:center;font-variant-numeric:tabular-nums}
.ctxmenu button.step{width:var(--ctl);min-width:var(--ctl);height:var(--ctl);min-height:var(--ctl);padding:0;
  justify-content:center;border:1px solid var(--control-border);border-radius:var(--radius);
  background:var(--surface);font-size:1.15rem;font-weight:700;line-height:1}
.ctxmenu button.step:hover:not(:disabled){background:var(--border)}
.xtabs [role=tab]{flex:1 1 auto}
.mtgbox .body > .xtabs.xtabs{flex:none;margin-bottom:1rem}
@media (min-width:600px){ .mtgbox .body > .xtabs:not(.seg-col){width:max-content;max-width:100%} }
.cardview .rulings > .notice.again{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem}
.cardview .notice.again > .btn{margin:0}
.xpane textarea{min-height:12rem;margin:0;display:block}
.xpane + .xpane{margin-top:1rem}
@media (max-width:599.98px){
  .mtgbox .body:has(> .xpane){display:flex;flex-direction:column}
  .mtgbox .body > .xpane:not([hidden]){flex:1 0 auto;display:flex;flex-direction:column}
  .mtgbox .body > .xpane textarea{flex:1 0 auto;max-height:none} }
"""
