CARD_MENU_CSS = """
.ctxmenu{position:fixed;z-index:58;min-width:220px;max-width:min(20rem,calc(100vw - 1rem));overflow:auto;
  overscroll-behavior:contain;border:1px solid var(--border)}
:is(.ctxmenu,.msel-list,.suggest-list,.pickm-pop){scroll-padding-block:2.5rem}
:is(.ctxmenu,.msel-list,.suggest-list,.pickm-pop).more-start::before,
:is(.ctxmenu,.msel-list,.suggest-list,.pickm-pop).more-end::after{content:"";flex:none;position:sticky;z-index:1;
  --fade:min(1.25rem,24px);height:var(--fade);pointer-events:none}
:is(.ctxmenu,.msel-list,.suggest-list,.pickm-pop).more-start::before{top:calc(-1 * var(--menu-top,.3rem));
  margin-bottom:calc(-1 * var(--fade));
  background:linear-gradient(to top,transparent,var(--fade-top,var(--surface-2)) 90%)}
.pickm-pop.more-start::before,.pickm-pop.more-end::after{display:block}
:is(.ctxmenu,.msel-list,.suggest-list,.pickm-pop).more-end::after{bottom:calc(-1 * var(--menu-end,.3rem));
  margin-top:calc(-1 * var(--fade));
  background:linear-gradient(to bottom,transparent,var(--fade-end,var(--surface-2)) 90%)}
.ctxmenu .head{text-transform:none;letter-spacing:0;font-size:1rem;color:var(--text);white-space:normal;
  overflow-wrap:break-word;padding-bottom:.35rem;border-bottom:1px solid var(--border);margin-bottom:.25rem}
.ctxmenu .ghead{padding:.55rem 1rem .15rem;font-size:.75rem;font-weight:700;text-transform:uppercase;
  letter-spacing:.04em;color:var(--menu-head)}
.ctxmenu .ic,.ctxmenu .i{width:max(18px,1.2857em);height:max(18px,1.2857em);
  min-width:0;min-height:0;flex:none;
  color:var(--orange-text);fill:none;
  stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ctxmenu .danger .i{color:currentColor}
.ctxmenu button.ghead.fold > svg.i{width:max(18px,1.7143em);height:max(18px,1.7143em)}
.ctxmenu a,.ctxmenu button,.ctxmenu .item{white-space:normal;min-height:38px}
.ctxmenu.cs-menu{display:flex;flex-direction:column;max-height:calc(100vh - 16px)}
.cs-scrim{display:none}
@media (max-width:599.98px){
  .cs-scrim{display:block;position:fixed;inset:0;z-index:57;background:var(--scrim)}
  .cs-scrim[hidden]{display:none}
  html .ctxmenu.cs-menu.under{bottom:auto;border:0}
  .ctxmenu.cs-menu:not(.under){left:0!important;right:0;top:auto!important;bottom:0;width:auto;min-width:0;
    max-width:none;max-height:85vh;border-radius:var(--radius-sheet) var(--radius-sheet) 0 0;
    --menu-end:calc(.75rem + env(safe-area-inset-bottom));padding-bottom:var(--menu-end)}
}
.wbtn{display:inline-flex;align-items:center;gap:.3rem;
  margin:0;height:32px;min-height:32px;padding:0 .55rem;border-radius:999px;border:1px solid
  var(--control-border);background:var(--surface);color:var(--text);font-size:.8rem;font-weight:700;
  line-height:1.25;box-shadow:var(--shadow);cursor:pointer}
.wbtn svg{width:max(15px, 1.0714em);height:max(15px, 1.0714em);fill:none;stroke:currentColor;stroke-width:2.2;
  flex:none}
.wbtn:hover{border-color:var(--text-muted)}
.wbtn.on{color:var(--green-text);border-color:var(--green-text);
  box-shadow:inset 0 0 0 99px var(--green-tint),var(--shadow)}
.wbtn[aria-busy=true]{opacity:.6}
.wbtn.icon span{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.wbtn.icon{padding:0;justify-content:center;width:32px}
.suggest-list li[role=option][data-name]{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
.suggest-list li.watchable{position:relative;padding-right:3.25rem}
.suggest-list li.watchable > .wbtn{position:absolute;right:.5rem;top:50%;transform:translateY(-50%);
  box-shadow:none}
.suggest-list li.watchable > .wbtn.on{box-shadow:inset 0 0 0 99px var(--green-tint)}
  .wbtn{height:var(--ctl);min-height:var(--ctl);min-width:var(--ctl)}
  .wbtn.icon{width:var(--ctl)}
  .suggest-list li.watchable{padding-right:4rem}
  .ctxmenu a,.ctxmenu button,.ctxmenu .item{min-height:var(--ctl)}
  .menu a,.menu button,.menu .item,details.dd .menu a,details.dd .menu button,details.dd .menu .item{
    min-height:var(--ctl)}
.ctxmenu .ic-slot{display:inline-block;width:max(18px,1.2857em);height:max(18px,1.2857em);flex:none}
.toast.cards-toast{max-height:calc(100dvh - var(--tab-room,0px) - 2.5rem);z-index:201}
.toast.cards-toast .btn,.toast.cards-toast .acts button{margin:0}
.toast.cards-toast a.btn{text-decoration:none}
.toast.cards-toast .btn{min-height:var(--ctl)}
.toast.cards-toast .ok{width:1.15em;height:1.15em;vertical-align:-.2em;margin-right:.35em;fill:none;
  stroke:var(--green-text);stroke-width:2.4}
"""

BOX_CSS = """
.mtgbox [hidden]{display:none!important}
html.mtgbox-open,html.mtgbox-open body{overflow:hidden}
.mtgbox-scrim{position:fixed;inset:0;z-index:95;background:var(--scrim);display:flex;align-items:center;
  justify-content:center;padding:1rem;opacity:0;transition:opacity .18s ease-out}
.mtgbox-scrim.in{opacity:1}
.mtgbox-scrim.out{pointer-events:none}
.mtgbox{display:flex;flex-direction:column;width:min(100%,30rem);max-height:calc(100vh - 2rem);
  max-height:calc(100dvh - 2rem);padding:.75rem min(1.25rem,18px) 1.25rem;background:var(--surface);
  color:var(--text);
  border:1px solid var(--border-soft);border-radius:var(--radius-box);box-shadow:var(--shadow-box)}
.mtgbox-scrim > .mtgbox{transform:translateY(10px) scale(.98);
  transition:transform .22s cubic-bezier(.2,.8,.3,1)}
.mtgbox-scrim.in > .mtgbox{transform:none}
.mtgbox.wide{width:min(100%,56rem)}
@media (max-width:599.98px){ .mtgbox.wide > .body:has(> .loading:only-child){flex-basis:100vh} }
.mtgbox{--th:1.25rem;--tp:max(.45rem, calc((44px - 1.3 * var(--th)) / 2));
  --xt:max(0px, calc(var(--tp) + .65 * var(--th) - var(--ctl) / 2));
  --shut-w:max(var(--ctl-icon), var(--ctl));--shut-h:var(--ctl);--shut-top:calc(.75rem + var(--xt));
  --shut-in:calc(min(1.25rem, 18px) - .5rem)}
.mtgbox .bh{position:relative;
  min-height:var(--ctl);margin:0 -.5rem .5rem 0;flex:none}
:is(.mtgbox .bh h2,.addsheet h3){margin:0;text-wrap:balance;font-size:var(--th,1.25rem);line-height:1.3;
  overflow-wrap:break-word;padding:var(--tp) var(--bh-out,.5rem) .45rem 0}
.mtgbox .bh::before{content:"";float:right;width:max(var(--ctl-icon) + .5rem, 2.4375em);
  height:max(var(--ctl), var(--tp) + .65 * var(--th) + var(--ctl) / 2)}
.mtgbox .bxhold{position:sticky;top:0;z-index:3;height:0;margin-right:-.5rem;flex:none;
  background:var(--surface)}
.mtgbox :is(.bh,.bxhold) > .bx{position:absolute;top:var(--xt);right:0}
.mtgbox .bx,.mtgbox a.bx,.printpick .close.icon-only{display:inline-flex;align-items:center;
  justify-content:center;flex:none;width:var(--ctl-icon);
  height:var(--ctl);min-height:var(--ctl);min-width:var(--ctl);padding:0;margin:0;border:0;border-radius:50%;
  background:transparent;color:var(--text-muted);box-shadow:none;cursor:pointer;text-decoration:none}
:is(.mtgbox .bx,.printpick .close.icon-only):is(:hover,:focus-visible){
  background:var(--surface-2);color:var(--text)}
:is(.mtgbox .bx,.printpick .close.icon-only):focus-visible{outline-offset:-2px}
:is(.mtgbox .bx,.printpick .close.icon-only,.cardview .close) svg{width:max(20px, 1.4286em);
  height:max(20px, 1.4286em);fill:none;stroke:currentColor; stroke-width:2;stroke-linecap:round}
.mtgbox[data-locked=true] .bx{display:none}
html .cardview .head h3{overflow-wrap:anywhere}
html .cardview .acts > :is(a,button):not(.btn-outline-danger) > svg.i{color:var(--orange-text)}
html .cardview :is(.info,.acts,.box) > .notice{margin-block:0}
.mtgbox > h2{margin:0 0 .75rem;font-size:1.25rem}
.mtgbox .body{flex:1 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain;overflow-wrap:break-word;
  margin:-4px;padding:4px}
.mtgbox .body.more-end,.mtgbox.flow.more-end,.cardview :is(.box,.info).more-end,.qtyscroll.more-end{
  -webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - min(2.5rem,24px)),transparent);
  mask-image:linear-gradient(to bottom,#000 calc(100% - min(2.5rem,24px)),transparent)}
.mtgbox .body.more-start:not(.more-end),.cardview .info.more-start:not(.more-end),
.qtyscroll.more-start:not(.more-end){
  -webkit-mask-image:linear-gradient(to bottom,transparent,#000 min(2.5rem,24px));
  mask-image:linear-gradient(to bottom,transparent,#000 min(2.5rem,24px))}
.mtgbox .body.more-start.more-end,.cardview .info.more-start.more-end,.qtyscroll.more-start.more-end{
  -webkit-mask-image:linear-gradient(to bottom,transparent,#000 min(2.5rem,24px),
    #000 calc(100% - min(2.5rem,24px)),transparent);
  mask-image:linear-gradient(to bottom,transparent,#000 min(2.5rem,24px),
    #000 calc(100% - min(2.5rem,24px)),transparent)}
.mtgbox.flow,.cardview .box{scroll-padding-top:calc(var(--shut-top) + var(--shut-h) + 1.5rem)}
:has(> .xhold){scroll-padding-top:calc(var(--xp) + var(--xh) + 1.5rem)}
.xhold{position:sticky;top:0;z-index:3;height:0;margin-bottom:calc(-1 * var(--xg));flex:none;display:flex;
  align-items:flex-start;justify-content:flex-end;background:var(--surface)}
.mtgbox.flow .bxhold,.cardview .hold{--from:calc(var(--xt,0px) - var(--shut-top));
  --strip:calc(var(--shut-top) + var(--shut-h) + .25rem);--side:calc(-1 * var(--shut-in))}
.xhold{--from:calc(-1 * var(--xp));--strip:calc(var(--xp) + var(--xh) + .25rem);--side:calc(-1 * var(--xi))}
:is(.mtgbox.flow .bxhold,.cardview .hold,.xhold)::before,
:is(.mtgbox.flow .bxhold,.cardview .hold,.xhold)::after{content:"";position:absolute;z-index:-1;
  right:var(--side);width:100vw}
:is(.mtgbox.flow .bxhold,.cardview .hold,.xhold){--gone:min(var(--strip),var(--cut,0px));--low:var(--strip)}
:is(.mtgbox.flow .bxhold,.cardview .hold,.xhold)::before{top:var(--from);
  height:min(var(--strip),calc(var(--roll,0px) * 99));
  background:linear-gradient(var(--surface),var(--surface)) bottom/100% var(--gone) no-repeat,
    linear-gradient(var(--surface),var(--surface)) right/calc(var(--ctl-icon) - var(--side)) 100% no-repeat}
:is(.mtgbox.flow .bxhold,.cardview .hold,.xhold)::after{top:calc(var(--from) + var(--low));
  height:min(1.25rem,var(--cut,0px));pointer-events:none;
  background:linear-gradient(var(--box-bg,var(--surface)),transparent)}
@media (max-width:700px){ @container not (max-width:22em){
  .cardview .shut > .hold{--low:var(--gone)}
  .cardview .shut > .hold::before{top:var(--from);height:calc(var(--gone) * 99);
    max-height:calc(var(--strip) + min(1.25rem,var(--gone)));
    background:linear-gradient(var(--surface),var(--surface)) top/100% var(--gone) no-repeat,
      linear-gradient(var(--surface) var(--strip),transparent) right top/55vw 100% no-repeat} }
  @container (max-width:22em){
    .cardview .shut > .hold{--gone:min(var(--strip),calc(var(--roll,0px) * 99))} } }
.xhold + *{flex:none;min-height:var(--xh)}
.printpick .ppfiltbtn > .chev{transition:transform .15s}
.printpick .ppfiltbtn[aria-expanded=true] > .chev{transform:rotate(180deg)}
@media (prefers-reduced-motion:reduce){ .printpick .ppfiltbtn > .chev{transition:none} }
.mtgbox-scrim::before,.cardview::before{content:"";position:absolute;z-index:-1;display:none;
  pointer-events:none;left:var(--ux,0);top:var(--uy,0);width:var(--uw,0);height:var(--uh,0);
  border-radius:var(--ur,0);background:var(--box-bg,var(--surface))}
.mtgbox-scrim.under::before,.cardview.under::before{display:block}
.mtgbox.flow{overflow-y:auto;overscroll-behavior:contain}
.mtgbox.flow .body{flex:none;overflow:visible}
.mtgbox.flow.pins{scroll-padding-bottom:var(--pin,0px)}
.mtgbox.flow.pins.more-end{-webkit-mask-image:none;mask-image:none}
.mtgbox.flow.pins .acts{position:sticky;bottom:calc(-1 * var(--foot));z-index:2;
  margin-top:.5rem;padding-top:.5rem;
  background:var(--box-bg,var(--surface));--foot:calc(1.25rem + env(safe-area-inset-bottom));
  padding-bottom:var(--foot);margin-bottom:calc(-1 * var(--foot))}
.mtgbox.flow.pins.more-end .acts::before{content:"";position:absolute;left:0;right:0;bottom:100%;
  height:min(2.5rem,24px);pointer-events:none;
  background:linear-gradient(transparent,var(--box-bg,var(--surface)))}
.mtgbox.flow.pins > .boxnote{position:sticky;bottom:calc(var(--pin,0px) - 1.25rem);z-index:2}
.mtgbox.flow.pins > .boxnote.error{
  background:linear-gradient(var(--red-tint),var(--red-tint)),var(--box-bg,var(--surface))}
.mtgbox.flow.pins > .boxnote.ok{
  background:linear-gradient(var(--green-tint),var(--green-tint)),var(--box-bg,var(--surface))}
.mtgbox .body textarea{max-height:min(50vh,50dvh)}
@media (max-width:599.98px){ .mtgbox .body > .xtabs{flex:none}
  .mtgbox:not(.flow) .body .xpane textarea{field-sizing:content;max-height:none}
  .mtgbox.flow:not(.pins) .body > .xpane textarea{max-height:max(min(12rem,70vh),min(50vh,50dvh))} }
.mtgbox.flow.pins .body textarea{field-sizing:content;max-height:none}
@media (min-width:600px){ .mtgbox .body .xpane textarea{field-sizing:content;
  min-height:min(12rem,max(9rem,100vh - 19rem));
  max-height:min(50vh,max(9rem,100vh - 19rem))} }
@media (min-width:600px),(max-height:500px){ .mtgbox.flow.pins .body .xpane textarea{
  max-height:min(50vh,max(9rem,100vh - 19rem))} }
.mtgbox .body .stack{display:flex;flex-direction:column;gap:.75rem}
.mtgbox .body p{margin:0;line-height:1.45}
.mtgbox .body p + p{margin-top:.5rem}
.mtgbox .body .stack > p + p{margin-top:-.25rem}
.mtgbox .body .af + p{margin-top:.75rem}
.mtgbox .body ul{margin:0;padding-left:1.25rem}
.mtgbox .body ul li{margin:.2rem 0}
.mtgbox .body :is(ul:not([class]) > li,.field .hint){line-height:1.45}
.mtgbox .body .field{margin:0}
.mtgbox .body label.reason{display:flex;flex-direction:column;gap:.3rem;margin:.75rem 0 0;font-weight:700}
.mtgbox .body .field + :is(.field,p),.mtgbox .body .tree ~ p{margin-top:.75rem}
.mtgbox .body label.reason textarea{font:inherit;font-weight:400;font-size:1rem;min-height:0;
  height:calc(2lh + 1rem);margin:0}
.mtgbox .body p + .field,.mtgbox .body .field + p[hidden] + p{margin-top:.75rem}
.mtgbox .body .stack > :is(.field,.tree,p) + .field,.mtgbox .body .stack > :is(.field,.tree) + p,
.mtgbox .body .stack > .field + p[hidden] + p{margin-top:0}
.mtgbox .body textarea:is(.cardlines,[name=paste],[readonly]){min-height:min(16rem,40vh)}
.mtgbox .body .files{display:flex;flex-wrap:wrap;gap:.5rem;margin:0}
.mtgbox .body .files .btn{margin:0}
.mtgbox .body .segc{display:flex;flex-wrap:nowrap;margin:0 0 .5rem}
.mtgbox .body .segc > [role=tab]{flex:1 1 auto;white-space:nowrap;overflow-wrap:normal}
.mtgbox .body p + .tree{margin-top:.5rem}
.mtgbox .tree{display:flex;flex-direction:column;gap:.1rem;margin-inline:-4px}
.mtgbox .tree label{display:flex;align-items:center;gap:.5rem;min-height:var(--ctl);margin:0;
  padding:max(0px,.6em - 8.4px) 4px;flex:none;font-weight:400;
  border-radius:var(--radius);cursor:pointer;overflow-wrap:break-word}
.mtgbox .tree label:hover{background:var(--surface-2)}
.mtgbox .tree label > .nm{min-width:0;overflow-wrap:break-word}
.mtgbox .tree{container-type:inline-size}
.mtgbox .tree label > .nm{flex:1 1 0}
@container (max-width:14em){ .mtgbox .tree label{gap:min(.5rem,8px);padding-right:0} }
@container (max-width:9.5em){
  .mtgbox .tree label > input[type=radio]{width:max(1.1rem,20px);height:max(1.1rem,20px)}
  .mtgbox .tree svg.i.i{width:max(18px,.8em);height:max(18px,.8em)} }
.mtgbox .tree svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);flex:none;color:var(--orange-text);
  fill:none;stroke:currentColor;
  stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mtgbox .boxnote{margin:.75rem 0 0}
.mtgbox .acts{display:flex;flex-wrap:wrap-reverse;justify-content:flex-end;gap:.5rem;margin-top:1rem}
.mtgbox .acts > :is(button,.btn){flex:0 1 var(--even,auto);justify-content:center}
.turned.turned.turned.turned{flex-wrap:wrap}
.turned.turned.turned.turned > *{order:0}
.mtgbox .acts.measure > :is(button,.btn){flex:none!important;width:max-content!important}
.mtgbox .acts > :not(button,.btn,form,.dx-gap){order:1;flex:1 1 100%}
.mtgbox .acts:empty{display:none}
.mtgbox .acts.lone > :is(button,.btn){flex-grow:1}
.mtgbox .acts.lone:not(.turned) > :is(button,.btn):last-child,
.mtgbox .acts.lone.turned > :is(button,.btn):first-child{flex-basis:100%}
.mtgbox .acts button,.mtgbox .acts .btn{margin:0;max-width:100%;overflow-wrap:anywhere}
.mtgbox .acts svg.i{width:max(18px,1.2857em);height:max(18px,1.2857em);fill:none;stroke:currentColor;
  stroke-width:2}
.mtgbox .loading,.mtgbox .progress{display:flex;align-items:center;gap:.6rem}
.mtgbox .loading::before,.mtgbox .progress::before{content:'';width:1rem;height:1rem;flex:none}
@media (prefers-reduced-motion:reduce){
  .mtgbox-scrim,.mtgbox-scrim > .mtgbox{transition:none}}
.ui-box[hidden]{display:none}
.ui-box:not(.in-scrim){margin:0 0 1rem;border:1px solid var(--card-border);border-radius:var(--radius-panel);
  box-shadow:none;width:auto;max-height:none}
.ui-box:not(.in-scrim) [data-cancel]{display:none}
@media (min-width:600px){
  .mtgbox-scrim{padding-top:var(--bar-room,60px)}
  .mtgbox{max-height:calc(100vh - var(--bar-room,60px) - 1rem);
    max-height:calc(100dvh - var(--bar-room,60px) - 1rem)} }
@media (max-width:599.98px){
  .mtgbox-scrim{align-items:flex-end;padding:0 0 var(--tab-room,0px)}
  .mtgbox,.mtgbox.wide{width:100%;max-height:calc(100vh - var(--tab-room,0px) - var(--bar-room,60px));
    max-height:calc(100dvh - var(--tab-room,0px) - var(--bar-room,60px));border:0;
    border-radius:var(--radius-box) var(--radius-box) 0 0;
    padding-bottom:calc(1.25rem + env(safe-area-inset-bottom))}
  .mtgbox-scrim > .mtgbox{transform:translateY(100%)}
  .mtgbox-scrim.in > .mtgbox{transform:none}
  .mtgbox .acts{justify-content:stretch}
  .mtgbox .acts:not(:has(> :not([hidden]) ~ :not([hidden]))){justify-content:flex-end}
  .mtgbox .acts > :is(button,.btn){flex:1 1 var(--even,0)}
  .mtgbox .acts:not(:has(> :not([hidden]) ~ :not([hidden]))) > :is(button,.btn){flex:0 1 auto}
  .mtgbox .acts :is(button,.btn):focus-visible{outline-offset:-4px}
  .mtgbox .acts :is(button,.btn):is(.primary,.danger,.btn-primary,.btn-danger):focus-visible{
    outline-color:currentColor}
}
"""

BELL_CSS = """
.ui-search > .go[aria-busy=true] > svg.i{display:none}
.mtgbox-scrim ~ .ctxmenu{z-index:97}
.mtgbox-scrim ~ .cs-scrim{z-index:96}
.al-list{list-style:none;margin:0;padding:0;container:al/inline-size}
.al-row{position:relative;display:flex;align-items:stretch;gap:.25rem;
  border-top:1px solid var(--border-soft);-webkit-touch-callout:none}
.al-list > .al-row:first-child{border-top:0}
.al-row.unread{background:color-mix(in srgb,var(--orange) 4%,transparent);
  box-shadow:inset 3px 0 0 var(--orange)}
.al-main{flex:1 1 auto;min-width:0;display:flex;gap:.75rem;align-items:flex-start;
  padding:.7rem .5rem .7rem .75rem;color:var(--text);text-decoration:none;min-height:var(--ctl)}
.al-main:hover .al-title{text-decoration:underline}
.al-ic{flex:none;width:max(36px,2.5714em);height:max(36px,2.5714em);border-radius:50%;display:grid;place-items:center;
  background:var(--surface-2);color:var(--text)}
.al-ic svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em)}
.al-ic.k-waiting{background:var(--orange-tint);color:var(--orange-text)}
.al-ic.k-price{background:var(--green-tint);color:var(--green-text)}
.al-ic.k-report{background:var(--surface-2);color:var(--text)}
.al-ic.k-account{background:var(--red-tint);color:var(--red-text)}
.al-body{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:.1rem;overflow-wrap:break-word}
.al-meta{display:flex;flex-wrap:wrap;align-items:center;column-gap:.6rem;font-size:.86rem;color:var(--text-muted)}
.al-meta > .as-one{display:inline-flex;align-items:start;column-gap:.6rem}
.al-type{font-weight:700;color:var(--text)}
.al-title{font-weight:700;line-height:1.3}
.al-row:not(.unread) .al-title{font-weight:600}
.al-text{color:var(--text-muted);line-height:1.4}
.al-dot{flex:none;width:max(8px,.5em);height:max(8px,.5em);border-radius:50%;background:var(--orange);margin-right:-.3rem;
  margin-top:calc((1lh - max(8px,.5em)) / 2)}
.al-row details.al-menu,.al-row .al-kebab{flex:none;position:relative;align-self:center;margin-right:.25rem}
@container al (max-width:14em){
  .al-main{display:grid;grid-template-columns:auto minmax(0,1fr);gap:.2rem .75rem;align-items:center}
  .al-body{display:contents}
  .al-title,.al-text{grid-column:1 / -1;min-width:0;overflow-wrap:break-word}
  .al-row:has(> :is(.al-menu,.al-kebab)) .al-meta{margin-right:calc(var(--ctl-icon) - .25rem);
    column-gap:.45rem}
  .al-meta > .as-one{column-gap:.45rem}
  .al-row > :is(details.al-menu,.al-kebab){position:absolute;
    top:calc(.7rem + 1.2857em - var(--ctl) / 2);right:0} }
.al-row details.al-menu > summary{list-style:none}
.al-row details.al-menu > summary::-webkit-details-marker{display:none}
.al-row details.al-menu .menu{position:absolute;right:0;top:calc(100% + .25rem);width:max-content;
  max-width:min(20rem,calc(100vw - 16px))}
.al-row details.al-menu .menu form{margin:0}
.al-row details.al-menu .menu button{display:flex;align-items:center;gap:.6rem;width:100%;
  min-height:var(--ctl);
  padding:0 1rem;border:0;border-radius:0;background:transparent;color:var(--text);box-shadow:none;
  text-align:left;font-weight:400}
.al-row details.al-menu .menu button:hover{background:var(--surface-3)}
.al-empty{text-align:center;padding:1.5rem 1rem}
.al-empty > svg.i{width:max(32px,2.2857em);height:max(32px,2.2857em);color:var(--green-text)}
.al-empty p{margin:.35rem 0}
.al-card{padding:0;overflow:hidden}
.al-card > .notice{margin:.75rem}
.al-head{flex-wrap:wrap;gap:.5rem 1rem}
.al-acts{flex:0 1 auto;min-width:0;display:flex;flex-wrap:wrap;gap:.5rem}
.al-acts form:has(> button:disabled){display:none}
.al-acts:has(button:not(:disabled)){--al-row:33em;width:min(100%,var(--al-row))}
.al-acts:has(button:not(:disabled)) > *{flex:1 1 calc((var(--al-row) - 100%) * 999)}
.al-acts form{margin:0;display:flex}
.al-acts .btn,.al-acts button{margin:0;min-height:var(--ctl);display:inline-flex;align-items:center;gap:.4rem;
  width:100%;justify-content:center;text-align:center}
.al-acts .al-short{display:none}
@media (max-width:599.98px){
  .al-acts:has(button:not(:disabled)){--al-row:19.5em;width:100%}
  .al-acts:has(button:not(:disabled)) :is(.btn,button){white-space:nowrap}
  .al-acts:has(button:not(:disabled)) svg.i{display:none}
  .al-acts .al-long{display:none}
  .al-acts .al-short{display:inline}
}
.al-linknote{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;margin:0 0 .75rem}
.al-linknote p{margin:0}
.bell-badge{white-space:nowrap;margin-left:.3rem}
.bell-foot{margin:.75rem 0 0}
.al-foot{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;margin:.75rem 0 0}
.al-foot > .bell-foot{flex:1000 1 26em;margin:0;min-width:0;text-wrap:wrap}
.al-foot > .btn{flex:1 1 auto;min-width:0;margin:0;justify-content:center;white-space:normal;
  text-align:center;height:auto}
.al-boxacts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,9.4em),1fr));gap:.5rem;
  margin:0 0 .6rem}
.al-boxacts button{margin:0;min-height:var(--ctl);display:inline-flex;align-items:center;
  justify-content:center;gap:.4rem;text-align:center}
.al-boxlist{border:1px solid var(--border-soft);border-radius:var(--radius-lg,12px);overflow:hidden}
.al-boxlist > .notice{margin:.6rem}
.mtgbox .body .al-list{margin:0;padding:0}
.mtgbox .body .al-list > li{margin:0}
.al-boxlist .al-text{overflow-wrap:break-word}
.mtgbox .body .bell-foot{margin-top:.75rem}
.notice.upd{position:relative;padding-right:calc(1rem + var(--ctl-icon))}
.notice.upd form.nx{position:absolute;top:50%;right:.25rem;transform:translateY(-50%);margin:0}
.notice.upd form.nx .close,.notice.once .close{width:var(--ctl-icon);height:var(--ctl);
  min-height:var(--ctl);padding:0;border:0;
  border-radius:50%;background:transparent;color:inherit;font-size:1.4rem;line-height:1;box-shadow:none}
.notice.once{position:relative;padding-right:calc(1rem + 44px)}
.notice.once > .close{position:absolute;top:50%;right:.25rem;transform:translateY(-50%);margin:0}
.notice.once > .close::before{content:"×"}
"""

TOPSEARCH_CSS = """
.topbar .topsearch{display:none;margin:0;flex:0 1 20rem;min-width:min(9rem,30vw)}
.topbar .topsearch .box{position:relative;display:grid;
  grid-template-columns:minmax(min(9rem,30vw),20rem) auto}
.topbar .topsearch .box > input{grid-column:1 / -1}
.topbar .topsearch .box > .suggest{grid-column:1 / -1}
.topbar .topsearch .box > svg.i{position:absolute;left:min(.75rem,11px);top:50%;transform:translateY(-50%);
  z-index:1;width:max(16px,1.1429em);height:max(16px,1.1429em);
  color:var(--navbar-muted);pointer-events:none}
.topbar .topsearch .box input{height:36px;
  padding:0 min(.9rem,13px) 0 calc(min(.75rem,11px) + max(16px, 1.1429em) + 6px);border-radius:18px;
  background:rgba(255,255,255,.1);border-color:rgba(255,255,255,.42);color:var(--navbar-text)}
.topbar .topsearch .box input{height:auto;min-height:var(--ctl);padding-top:.3em;padding-bottom:.3em;
  border-radius:22px}
.topbar .topsearch .box input::placeholder{color:var(--navbar-muted)}
.topbar .topsearch .box input:focus{background:var(--surface);color:var(--text);
  border-color:var(--orange);outline-offset:1px}
.topbar .topsearch .box input:focus::placeholder{color:var(--text-muted)}
.topbar .topsearch .box:focus-within > svg.i{color:var(--orange-ctl)}
.topbar .topsearch .suggest-list{left:auto;right:0;width:min(27rem,calc(100vw - 2rem));
  max-height:min(26rem,70vh);color:var(--text);font-weight:400;text-align:left}
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .topbar .topsearch{display:block} }
@media (min-width:600px){ body.app .topbar .topsearch{display:block} }
@media (min-width:900px){ .topbar .topsearch{display:block} .topbar .searchbtn{display:none} }
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .topbar .right{flex:1 1 auto;justify-content:flex-end} .topbar .left{flex:0 1 auto}
  .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto} }
@media (min-width:600px){
  body.app .topbar .right{flex:1 1 auto;justify-content:flex-end} body.app .topbar .left{flex:0 1 auto}
  body.app .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto} }
@media (min-width:900px){
  body:not(.app) .topbar .right{flex:1 1 auto;justify-content:flex-end}
  body:not(.app) .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto 0 1rem} }
@media (max-width:599.98px){
  body.search-open .topbar .topsearch{display:block;position:absolute;left:0;right:0;top:100%;
    padding:.5rem max(1rem,env(safe-area-inset-right)) .6rem max(1rem,env(safe-area-inset-left));
    background:var(--navbar-bg);box-shadow:var(--shadow);flex:none;min-width:0}
  body.search-open .topbar .topsearch::after{content:"";position:absolute;left:0;right:0;top:100%;height:24px;
    z-index:-1;pointer-events:none;background:linear-gradient(to bottom,var(--navbar-bg),transparent)}
  body.search-open .topbar .topsearch .suggest-list{left:0;right:0;width:auto}
  body.search-open .topbar .searchbtn{color:var(--orange)} }
@media (min-width:600px) and (max-width:899.98px) and (hover:hover) and (pointer:fine){
  body:not(.app) .topbar .searchbtn{display:inline-flex}
  body:not(.app).search-open .topbar .topsearch{display:block;position:absolute;left:0;right:0;top:100%;
    padding:.5rem 1.25rem .6rem;background:var(--navbar-bg);box-shadow:var(--shadow);flex:none;min-width:0;
    max-width:none;margin:0}
  body:not(.app).search-open .topbar .topsearch::after{content:"";position:absolute;left:0;right:0;top:100%;
    height:24px;z-index:-1;pointer-events:none;
    background:linear-gradient(to bottom,var(--navbar-bg),transparent)}
  body:not(.app).search-open .topbar .topsearch .suggest-list{left:0;right:0;width:auto}
  body:not(.app).search-open .topbar .searchbtn{color:var(--orange)} }
@media (min-width:600px){
  body.navrail:not(.app) .topbar .searchbtn{display:none}
  body.navrail:not(.app) .topbar .topsearch{display:block;flex:1 1 auto;max-width:40rem;margin:0 auto}
  body.navrail:not(.app) .topbar{--bar-bell:calc(8px + max(44px,3rem))}
  body.navrail:not(.app) .topbar .wrap{flex-wrap:nowrap;padding-bottom:0}
  body.navrail:not(.app) .topbar .right{flex:1 1 auto;justify-content:flex-end;padding-left:0;min-width:0}
  body.navrail:not(.app) .topbar a.bell{display:inline-flex}
  body.navrail:not(.app) .tabbar > a.bell{display:none}
  @container topbar (width >= 30.6em){ body.navrail:not(.app) .topbar .brand .word{display:inline} }
  body:is(.app,.navrail) .topbar .left{flex:0 1000 auto;min-width:max(var(--ctl-bar,44px),1.7857rem)}
  body:is(.app,.navrail) .topbar .brand{flex:0 1000 auto}
  body:is(.app,.navrail) .topbar .right{flex-basis:0;min-width:auto}
  body:is(.app,.navrail) .topbar .topsearch{min-width:min(8.1rem + 51px,100cqw - 7.8rem)} }
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .topbar .left{flex:0 1000 auto;min-width:max(var(--ctl-bar,44px),1.7857rem)}
  .topbar .brand{flex:0 1000 auto}
  body:not(.app) .topbar .right{flex-basis:0;min-width:auto}
  body .topbar .topsearch{min-width:min(8.1rem + 51px,100cqw - 7.8rem)} }
@media (min-width:900px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  body:not(.app) .topbar .topsearch{margin-left:min(1rem,14px)} }
@media (min-width:600px){
  body .topbar.named .brand .word{display:inline}
  body .topbar.nameless .brand{max-width:max(44px,1.7857rem)}
  body .topbar.named.named .right{padding-left:max(0px,8px - .25rem)}
  body .topbar.named.named .topsearch{min-width:calc(4.3rem + 32px);margin-left:0} }
@media (min-width:600px) and (not ((pointer:coarse) or (hover:none))){
  body .topbar.named .topsearch{contain:inline-size} }
:is(.suggest-list,.cs .opts) li:is(.head,.grp){padding:.5rem 1rem .2rem;font-size:.78rem;
  font-weight:700;text-transform:uppercase;
  letter-spacing:.04em;color:var(--menu-head);cursor:default}
:is(.suggest-list,.cs .opts) li:is(.head,.grp):hover{background:none}
:is(.suggest-list,.cs .opts) li:is(.head,.grp):not(:first-child){border-top:1px solid var(--border-soft);
  margin-top:.25rem;
  padding-top:.6rem}
.suggest-list li.go{display:flex;align-items:center;gap:.6rem}
.suggest-list li.go svg.i{color:var(--orange-text);flex:none}
"""

SEARCH_PANEL_CSS = """
.spanel{container:sp/inline-size;padding:14px;display:flex;flex-direction:column;gap:14px;margin:0 0 14px}
@media (min-width:600px){ .spanel{padding-inline:1rem} }
.spanel > form{display:contents}
.spanel .srow{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end}
@container sp (max-width:18em){
  .spanel .srow > :is(.btn,button),.spanel .rbar > :is(.btn,button,.g){flex:1 1 100%;margin:0}
  .spanel .rbar > :is(.btn,button){justify-content:center}
  .spanel .rbar > .segc{flex:none;display:flex}
  .spanel .rbar:has(> .cnt ~ .btn:where(:not(.clr))) > .segc,
  .precons .spanel .rbar > .segc{margin-inline:auto}
  .spanel .rbar > .segc > label{flex:1 1 0;justify-content:center}
  .spanel .rbar > .g > :is(.segc,.sizeseg,.ui-seg){flex:1 1 auto}
  .spanel .rbar > .g.cardsize{display:flex;flex:1 1 100%}
  .spanel .rbar > .g.cardsize > .sizeseg{display:flex;flex:1 1 auto}
  .spanel .rbar > .g.cardsize > .sizeseg > button{flex:1 1 0;justify-content:center} }
@container sp (min-width:18.001em){
  .spanel .srow:has(> .sp-name > .under){display:grid;grid-template-columns:minmax(0,1fr) auto;gap:0}
  .spanel .srow > .sp-name:has(> .under){display:contents}
  .spanel .sp-name:has(> .under) > :is(label,.under){grid-column:1 / -1}
  .spanel .srow:has(> .sp-name > .under) > :is(.btn,button){grid-column:2;grid-row:2;
    margin:0 0 0 8px} }
.spanel .sp-name{flex:1 1 16rem;min-width:0}
.spanel .sp-name > label{display:block;font-weight:700;margin:0 0 .35rem}
.spanel .sp-name .search{margin:0}
.spanel .sp-name .search > input{padding-right:min(1rem,4vw)}
.spanel .sp-name .under:empty, .spanel .sp-name .under .uh:empty{display:none}
.spanel .openhint{display:flex;align-items:center;gap:.6rem;margin-top:.5rem;padding:.35rem .35rem
  .35rem .7rem;
  border-radius:var(--radius);background:var(--orange-tint)}
.spanel .openhint span{flex:1;min-width:0;overflow-wrap:break-word}
.spanel .openhint .btn{margin:0;flex:none}
.spanel .xlink{margin:.5rem 0 0;min-height:var(--ctl);display:inline-flex;align-items:center;gap:.4rem;
  font-weight:600}
@media (min-width:600px){.spanel .under > .xlink{display:flex;justify-content:center} }
@media (min-width:600px){ @container sp (min-width:24.5em){
  .spanel .srow:has(> .sp-name > .under > .xlink){grid-template-columns:minmax(0,1fr) auto auto}
  .spanel .under:has(> .xlink){display:contents}
  .spanel .under:has(> .xlink) > .uh{grid-column:1 / -1}
  .spanel .under > .xlink{grid-column:2;grid-row:2;margin:0 0 0 8px}
  .spanel .srow:has(> .sp-name > .under > .xlink) > :is(.btn,button){grid-column:3} } }
@media (min-width:600px){ @container sp (max-width:18em){
  .spanel .sp-name:has(> .under > .xlink),.spanel .under:has(> .xlink){display:contents}
  .spanel .srow:has(> .sp-name > .under > .xlink) > .sp-name > :is(label,.search),
  .spanel .under > .xlink{flex:1 1 100%;margin:0}
  .spanel .under > .xlink{order:1} } }
.spanel .fbtn{display:none;margin:0;flex:none;height:var(--ctl);white-space:nowrap;gap:.4rem}
.spanel .fbtn .n{display:inline-flex;align-items:center;justify-content:center;min-width:1.4rem;height:1.4rem;
  padding:0 .35rem;border-radius:.7rem;background:var(--orange);color:var(--on-orange);font-size:.8rem;
  font-weight:700}
.spanel .fbtn .n:empty{display:none}
.spanel .fbtn.fold{display:inline-flex}
@media (min-width:600px){ .spanel .sp-filters.folded{display:none} }
.spanel .fgrid{display:flex;flex-wrap:wrap;gap:12px 16px;align-items:flex-start}
.spanel .fgrid > *{flex:1 1 var(--gw,10.714em);min-width:0;margin:0}
.spanel .fgrid:has(> :nth-child(4)) > .fg.colors{flex-basis:100%}
@container (max-width:24em){.spanel .fgrid:has(> :nth-child(4)) > .fg{flex-basis:100%}}
@container (max-width:42em){
  .spanel .fgrid:has(> :nth-child(4):last-child) > .fg:not(.colors){flex-basis:10em} }
@container (max-width:calc(30em + 31.9px)){
  .spanel .fgrid:has(> :nth-child(4):last-child) > .fg:not(.colors){flex-basis:100%} }
.spanel fieldset.fg{border:0;padding:0;margin:0;min-width:0;min-inline-size:0}
.spanel .fg .l{display:block;font-weight:700;margin:0 0 .35rem;padding:0}
.spanel .fg .l .hint{display:inline;font-weight:400;color:var(--text-muted);font-size:.86rem;margin:0}
.spanel .fg input,.spanel .fg select{margin:0}
.spanel .range{display:flex;gap:8px;align-items:center}
.spanel .range span{color:var(--text-muted)}
.spanel .range{flex-wrap:wrap}
.spanel .range input{flex:1 1 0;min-width:calc(3.2em + 2rem);width:auto}
.spanel .colors{container:colors/inline-size;--gw:var(--cw,50em)}
.spanel .colors .in{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start}
.spanel .pills{gap:8px;flex:0 1 auto;min-width:0;max-width:100%;margin:0}
.spanel .pills > .tog{flex:none}
.spanel .tog{margin:0;position:relative;display:inline-flex;align-items:center;gap:.4rem;
  min-height:var(--ctl);
  padding:.25rem .65rem .25rem .4rem;border:1px solid var(--control-border);
    border-radius:calc(var(--ctl) / 2);
  background:var(--surface);cursor:pointer;font-size:.9rem;font-weight:700;user-select:none;white-space:nowrap}
.spanel .tog input{position:absolute;opacity:0;inset:0;width:100%;height:100%;margin:0;cursor:pointer}
.spanel .tog > span{min-width:0}
.spanel .tog .pip{width:1.5rem;height:1.5rem}
.spanel .tog:has(input:checked){border-color:var(--orange-ctl);background:var(--orange-tint);font-weight:700}
.spanel .tog:has(input:focus-visible){outline:2px solid var(--focus);outline-offset:2px}
.spanel .tog:hover{border-color:var(--text-muted)}
.spanel .colors .slot{flex:1 1 12em;min-width:min(100%,12em);max-width:20em;position:relative;display:block}
@container colors (max-width:689.98px){
  .spanel .colors .in{flex-direction:column;flex-wrap:nowrap;align-items:stretch}
  .spanel .colors .slot{flex:none;width:100%;max-width:none} }
.pickm{position:relative}
.pickm-btn{display:flex;align-items:center;gap:.4rem;width:100%;height:auto;min-height:var(--ctl);
  padding:.3em calc(.75rem + max(18px,1.2857em)) .3em var(--field-x);
  border:1px solid var(--control-border);border-radius:var(--radius);color:var(--text);
  background:var(--surface) var(--chev) no-repeat right .75rem center/max(10px,.7143em) max(6px,.4286em);
  cursor:pointer;list-style:none;font-weight:400;box-sizing:border-box}
.pickm-btn::-webkit-details-marker{display:none}
.pickm-btn .v{flex:1 1 auto;min-width:0;overflow-wrap:break-word}
.pickm-btn > svg{display:none}
.pickm[open] > .pickm-btn{border-color:var(--orange-ctl)}
.pickm-btn:hover{background-color:var(--surface-2)}
.pickm-pop{position:absolute;left:0;top:calc(100% + 4px);z-index:25;min-width:100%;
  background:var(--surface-2);
  border:1px solid var(--border);border-radius:var(--radius-panel);box-shadow:var(--shadow);padding:4px 0}
.pickm-pop label:has(> input){display:flex;align-items:center;gap:.6rem;min-height:var(--ctl);
  padding:.2em 1rem;margin:0;white-space:normal;overflow-wrap:break-word;cursor:pointer;font-weight:400}
.pickm-pop label:hover{background:var(--border)}
.pickm-scrim{position:fixed;inset:0;z-index:199;background:var(--scrim)}
.pickm.sheet .pickm-pop{position:fixed;left:0;right:0;top:auto;bottom:0;z-index:200;min-width:0;
  max-height:min(70vh,70dvh);overflow:auto;overscroll-behavior:contain;border-bottom:0;
  border-radius:var(--radius-sheet) var(--radius-sheet) 0 0;padding:.5rem 0 calc(.5rem +
    env(safe-area-inset-bottom))}
:is(.mtgbox,.ds) .pickm-pop{position:static;margin-top:4px;max-height:calc(5.5 * var(--ctl));
  overflow:auto;box-shadow:none}
.mtgbox:is(.flow,.one-scroll) .pickm-pop{max-height:none!important}
.pickm-pop{--menu-end:4px;--menu-top:4px}
:is(.pickm.sheet .pickm-pop,.msel-list.sheet){--menu-top:.5rem;
  --menu-end:calc(.5rem + env(safe-area-inset-bottom))}
.spanel .rbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:8px 12px;
  border-top:1px solid var(--border-soft);padding-top:12px}
.spanel .rbar .cnt{margin:0 auto 0 0;min-width:0}
.spanel .rbar .g{display:inline-flex;align-items:center;gap:8px;flex:none;margin:0}
.spanel .rbar .cnt ~ .btn:where(:not(.clr)){margin:0}
.spanel .rbar .lbl{font-weight:400;color:var(--text-muted);margin:0;white-space:nowrap}
.spanel .rbar .sortw,.spanel .rbar .dirw,.spanel .rbar .sortcw{position:relative;display:block;min-width:0}
.spanel .rbar .sortw select,.spanel .rbar .dirw select,.spanel .rbar .sortcw select,
.spanel .rbar .sortw .msel-btn,.spanel .rbar .dirw .msel-btn,.spanel .rbar .sortcw .msel-btn{width:auto;
  max-width:100%;margin:0}
.spanel .rbar .sortw .msel-btn{min-width:8rem} .spanel .rbar .dirw .msel-btn{min-width:7rem}
.spanel .rbar .brk,.spanel .rbar .brka{display:none;flex-basis:100%;height:0;margin-top:-8px}
@media (min-width:600px){
  .spanel .rbar.cards .cnt{order:-1;flex-basis:100%} }
@container sp (max-width:57.141em){ .spanel .rbar{column-gap:8px}
  .spanel .rbar .sort > .lbl{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);
    white-space:nowrap} }
@container sp (max-width:47.141em){ .spanel .rbar .brk{display:block} }
@media (min-width:600px){ @container sp (max-width:47.141em){
  .spanel .rbar > .g.sort{flex:1 1 auto}
  .spanel .rbar > .g.sort > span{flex:1 1 auto}
  .spanel .rbar > .g.sort .msel-btn,.spanel .rbar > .g.sort select{width:100%} } }
@media (min-width:600px){ @container sp (min-width:47.143em) and (max-width:59.284em){
  .spanel .rbar:has(> .cnt ~ .btn:where(:not(.clr))) .brk{display:block} } }
@container sp (max-width:35.713em){ .spanel .rbar.cards .brk{display:none} .spanel .rbar.cards
  .brka{display:block} }
.spanel .rbar .g.sort > .lbl{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);
  white-space:nowrap}
.spanel .rbar .sort:has(.sortcw) :is(.sortw,.dirw){display:none}
:is(.spanel .rbar .g.sort,.ui-sort){display:inline-flex;align-items:center;gap:.4rem}
:is(.spanel .rbar .g.sort,.ui-sort)::before{content:"";flex:none;width:max(18px,1.25em);
  height:max(18px,1.25em);
  background:var(--text-muted);-webkit-mask:url(/static/sort.svg) center/contain no-repeat;
  mask:url(/static/sort.svg) center/contain no-repeat}
.spanel .rbar .more{margin:0 0 0 -4px}
.spanel .rbar .more[hidden]{display:none}
.spanel .rbar .clr{margin:0;white-space:nowrap}
.spanel .segc input{position:absolute;opacity:0;inset:0;margin:0;width:100%;height:100%;cursor:pointer}
.spanel .rbar .cardsize{display:inline-flex;align-items:center;gap:.5rem}
.spanel .rbar .cardsize .lbl{display:none}
@media (max-width:1279.98px){ .spanel .rbar .view .tx{display:none}
  .spanel .rbar .view label{width:var(--ctl);padding:0} }
.spanel .rbar.rb-icons .view .tx{display:none} .spanel .rbar.rb-icons .view label{width:var(--ctl);padding:0}
.spanel .sp-sheet-head,.spanel .sp-sheet-foot,.spanel .sheet-size{display:none}
.spanel .sp-filters{display:contents}
@media (max-width:599.98px){
  .spanel .fbtn{display:inline-flex}
  .spanel .sp-name{flex:1 1 10em}
  .spanel .xlink,.spanel .rbar .more,.spanel .rbar .size,
  .spanel .rbar .clr,.spanel .rbar .brk,.spanel .rbar .brka,.spanel .rbar.cards .brka{display:none}
  .spanel .rbar > .g.size.cardsize{display:none}
  .spanel .rbar > :is(.segc,.g.view){order:4} .spanel .rbar > .g.sort{order:5} .spanel .rbar > .clr{order:6}
  .spanel .rbar .sortcw{display:block;flex:1 1 7em;min-width:0}
  .spanel .rbar .g.sort{flex:1 1 7em;min-width:7em}
  .precons .spanel .rbar .cnt{flex:1 1 100%}
  .precons .spanel .rbar .sortcw,.precons .spanel .rbar .g.sort{flex:1 1 12em}
  .spanel .rbar:has(> .cnt ~ .btn:where(:not(.clr))) > .brka{display:block}
  @container sp (max-width:20em){
    .spanel .rbar .g.sort{flex:1 1 100%;min-width:0;order:5}
    .spanel .rbar .clr{order:6}
    .spanel .rbar > .segc{flex:none;display:flex}
    .spanel .rbar > .segc > label{flex:1 1 0;justify-content:center}
    .spanel .rbar:has(> .cnt ~ .btn:where(:not(.clr))) > .cnt{order:-2;flex:1 1 auto}
    .spanel .rbar:has(> .cnt ~ .btn:where(:not(.clr))) > .segc{order:-1;flex:none;margin-inline:auto}
  }
  @container sp (min-width:20.001em) and (max-width:23em){
    .spanel .rbar{column-gap:6px} .spanel .rbar .g.sort{gap:.35rem}
  }
  .spanel .rbar .sortw,.spanel .rbar .sortw select,.spanel .rbar .sortw .msel-btn,
  .spanel .rbar .sortcw select,.spanel .rbar .sortcw .msel-btn{width:100%;flex:1 1 auto}
  .spanel .rbar .sortcw .msel-btn{padding:.4rem 1.6rem .4rem var(--field-x);
    background-position:right .5rem center;height:auto;min-height:var(--ctl);white-space:normal}
  .spanel .rbar .sortcw .msel-btn .msel-txt{white-space:normal;overflow:visible;text-overflow:clip}
  .spanel .sp-filters{display:none;position:fixed;inset:0;z-index:80;margin:0;background:var(--bg);
    overflow:auto;
    overscroll-behavior:contain;
    padding:0 1rem calc(var(--sp-foot,5.5rem) + 1rem + env(safe-area-inset-bottom))}
  .spanel .sp-filters.open{display:block}
  .spanel .sp-filters.lite{top:auto;max-height:80vh;border-radius:var(--radius) var(--radius) 0 0;
    padding-bottom:0}
  .sp-scrim{position:fixed;inset:0;z-index:79;background:var(--scrim)}
  .spanel .sp-filters.lite .sp-sheet-foot{position:sticky;left:auto;right:auto;margin:1rem -1rem 0}
  .spanel .sp-filters .fgrid{display:flex;flex-direction:column;flex-wrap:nowrap;align-items:stretch}
  .spanel .sp-filters .fgrid > *{flex:none}
  .spanel .sp-sheet-head{display:flex;align-items:center;justify-content:space-between;gap:.75rem;
    position:sticky;
    top:0;z-index:2;background:var(--bg);padding:.75rem 0;border-bottom:1px solid var(--border);margin:0
      0 .75rem}
  .spanel .sp-sheet-head h2{margin:0}
  .spanel .sp-sheet-head .close{margin:0 calc((var(--ctl) - max(20px,1.4286em)) / -2) 0 0;
    width:var(--ctl-icon);min-height:var(--ctl);height:var(--ctl);min-width:var(--ctl);
    padding:0;border:0;background:transparent;box-shadow:none;color:var(--text-muted);
    border-radius:50%;display:inline-flex;align-items:center;justify-content:center}
  .spanel .sp-sheet-head .close:is(:hover,:focus-visible){background:var(--surface-2);color:var(--text)}
  .spanel .sp-sheet-head .close:focus-visible{outline-offset:-2px}
  .spanel .sp-sheet-head .close svg{width:max(20px,1.4286em);height:max(20px,1.4286em)}
  .spanel .sp-filters[tabindex='-1']:focus{outline:none}
  .spanel .sheet-size{display:block;margin:14px 0 0}
  .spanel .sheet-size .cardsize{display:flex;flex-direction:column;align-items:flex-start;gap:.35rem}
  .spanel .sheet-size .cardsize .lbl{font-weight:700}
  .spanel .sp-sheet-foot{display:flex;flex-wrap:wrap-reverse;gap:.5rem;position:fixed;left:0;right:0;bottom:0;
    z-index:3;
    background:var(--bg);
    border-top:1px solid var(--border);padding:.75rem 1rem calc(.75rem + env(safe-area-inset-bottom))}
  .spanel .sp-sheet-foot button,.spanel .sp-sheet-foot .btn{margin:0;flex:1 1 0;min-width:fit-content;
    max-width:100%;min-height:var(--ctl);display:inline-flex;align-items:center;justify-content:center;gap:.4rem}
  .spanel .sp-sheet-foot :is(.sp-clear[hidden] + .sp-show,.sp-show:only-child){flex:none;margin-left:auto}
  .spanel .sp-sheet-foot .sp-show > svg{width:max(18px,1.2857em);height:max(18px,1.2857em);flex:none}
  .spanel .sp-filters.more-end .sp-sheet-foot::before{content:"";position:absolute;left:0;right:0;
    bottom:100%;height:min(2.5rem,24px);background:linear-gradient(to bottom,transparent,var(--bg));
      pointer-events:none}
  .spanel .sp-sheet-foot .sp-clear[hidden]{display:none}
  .spanel .fmtrow .in button .tx{display:none}
  .spanel .fmtrow .in button{width:var(--ctl);padding:0} }
@media (min-width:600px){
  .spanel .rbar.rb > :is(.segc,.g.view,.g.size,.g.cardsize){order:4}
  .spanel .rbar.rb > .g.sort{order:5} .spanel .rbar.rb > .clr{order:6}
  .spanel .rbar.rb.rb-icons.rb-one > .clr.clr{flex:none}
  .spanel .rbar.rb.rb-one :is(.brk,.brka),.spanel .rbar.rb.rb-two .brk:is(.brk){display:none}
  .spanel .rbar.rb.rb-two .brka:is(.brka){display:block}
  .spanel .rbar.rb.cards:is(.rb-one,.rb-two) .cnt{order:0;flex-basis:auto}
  .spanel .rbar.rb.rb-one > .g.sort,.spanel .rbar.rb.rb-one > .g.sort > span{flex:none}
  .spanel .rbar.rb.rb-one > .g.sort :is(.msel-btn,select){width:auto}
  .spanel .rbar.rb.rb-two > .g.sort,.spanel .rbar.rb.rb-two > .g.sort > span{flex:1 1 auto}
  .spanel .rbar.rb.rb-two > .g.sort :is(.msel-btn,select){width:100%}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) .brk:is(.brk){display:none}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) .brka:is(.brka){display:block;order:4}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five) > :is(.segc,.g.view,.g.size,.g.cardsize){order:3}
  .spanel .rbar.rb.cards:is(.rb-three,.rb-four,.rb-five,.rb-six) .cnt{order:0;flex-basis:auto}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > :is(.g.sort,.clr){order:5}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort,
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort > span{flex:1 1 auto}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort :is(.msel-btn,select){width:100%}
  .spanel .rbar.rb.rb-six > .g.sort{flex:1 1 100%}
  .spanel .rbar.rb.rb-six > .cnt ~ .btn:where(:not(.clr)){flex:0 1 auto}
  .spanel .rbar.rb.rb-six:has(> .clr:not([hidden])) > .g.sort{flex-basis:auto}
  .spanel .rbar.rb.rb-six > :is(.segc,.g.view,.g.size,.g.cardsize){order:4}
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize){flex:none;margin-inline:auto}
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize):has(
    ~ :is(.segc,.g.view,.g.size,.g.cardsize)){margin-left:0;margin-right:auto}
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize)
    ~ :is(.segc,.g.view,.g.size,.g.cardsize){margin-left:auto;margin-right:0} }
html.sp-sheet-open,html.sp-sheet-open body{overflow:hidden}
.loadmore{display:flex;flex-direction:column;align-items:center;gap:.5rem;margin:.5rem 0 1.5rem}
.loadmore[hidden],.loadmore [hidden]{display:none}
.loadmore .muted{font-size:.9rem;margin:0}
.loadmore button{margin:0;min-width:min(12rem,calc(100vw - 2rem));max-width:100%;white-space:normal;
  height:auto;min-height:var(--ctl)}
"""
