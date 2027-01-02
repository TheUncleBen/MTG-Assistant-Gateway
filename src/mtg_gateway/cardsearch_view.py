from __future__ import annotations

from typing import Any

from . import cardquery as cq
from . import prefs, ui
from . import searchpanel as sp
from .archidekt import shown_name
from .deckpage import mana_html
from .theme import UNPRICED_HTML, icon
from .theme import esc as _esc

VIEWS = ("grid", "list")

CROSS_CSS = """
.sp-xlink-sm{display:none;margin:.75rem 0 0}
@media (max-width:599.98px){ .sp-xlink-sm{display:block} .sp-xlink-sm .btn{display:flex;
  justify-content:center;margin:0} }
"""


def cross_small(text: str, href: str, icon_name: str) -> str:
    link = f"<a class='btn btn-plain' href='{_esc(href)}'>{icon(icon_name)} {_esc(text)}</a>"
    return f"<p class='sp-xlink-sm'>{link}</p>"


CARDS_CSS = """
.ui-head + .cs-panel{margin-top:.5rem}
.cs-panel .fg.mv{container-type:inline-size}
.cs-panel .fg.mv .range input{min-width:calc(2.6em + 4rem + 4px)}
.cs-panel .fg.mv .range{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr)}
@container (max-width:17em){
  .cs-panel .fg.mv .range{grid-template-columns:minmax(0,1fr)}
  .cs-panel .fg.mv .range > span{display:none}
  .cs-panel .fg.mv .range > *{grid-column:1} }
.cs-panel > form.cs{display:contents}
.cs-panel > .readonly{margin:0}
.cs-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,15.5rem),1fr));gap:1rem 1.25rem;
  align-items:start}
.cs-grid > .field,.cs-grid > fieldset{margin:0;min-width:0}
@media (min-width:600px){.cs-grid > .rowset{grid-column:1 / -1}}
.cs .row3 .msel-btn,.cs .row2 .msel-btn{min-width:0;width:100%}
.cs legend,.cs .lbl{display:block;font-weight:700;margin:0 0 .35rem;padding:0}
.cs .hint{display:block;color:var(--text-muted);font-size:.86rem;margin:.3rem 0 0}
.cs .wide{grid-column:1/-1}
.cs .tog.txt{padding:.25rem .8rem}
.cs .inline{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem}
.cs .inline select,.cs .inline input,.cs .inline .msel-btn{width:auto;flex:1 1 7rem;min-width:0}
.cs .rows{display:flex;flex-direction:column;gap:.5rem}
.cs .row3{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr) minmax(0,.8fr) auto;gap:.4rem;
  align-items:center}
.cs .row2{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr) auto;gap:.4rem;align-items:center}
.cs .rm{margin:0;width:var(--ctl);min-height:var(--ctl);height:var(--ctl);padding:0;display:inline-flex;
  align-items:center;justify-content:center}
.cs .add-row{margin:.5rem 0 0;align-self:flex-start}
.spanel .fmtrow{--gw:30em}
.spanel .fmtrow .body{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}
.spanel .fmtrow .rows{flex:1 1 280px;min-width:0}
.spanel .fmtrow .add-row{flex:0 1 auto;max-width:100%;margin:0;display:inline-flex;align-items:center;
  gap:.3rem;height:auto;min-height:var(--ctl);padding:.3em 1rem;text-align:left}
.spanel .fmtrow .row2{grid-template-columns:minmax(0,1fr) minmax(0,1.6fr) auto}
.spanel .fgrid > .cs-pick{--gw:15.714em}
.spanel .fgrid > .fg.mv{--gw:12em}
.cs .cs-pick{position:relative;min-width:0;gap:.35rem}
.cs .cs-pick > .lbl{margin:0}
.cs .chips{display:flex;flex-wrap:wrap;gap:.35rem;margin:0;padding:0;list-style:none}
.cs .chips:empty{display:none}
.cs .chips li.not{border-style:dashed}
.cs .chips .pol{margin:0;min-height:1.6rem;height:1.6rem;padding:0 .45rem;border-radius:.8rem;
  font-size:.78rem;
  font-weight:700;letter-spacing:.02em}
.cs .chips li.not .pol{background:var(--red-tint);color:var(--red-text);border-color:var(--red-text)}
.cs .chips .nm{padding:0 .3rem;white-space:normal;overflow-wrap:break-word;min-width:0}
.cs .chips .x{margin:0;width:1.75rem;min-height:1.75rem;height:1.75rem;padding:0;border-radius:50%;
  display:inline-flex;align-items:center;justify-content:center;border:0;background:none;color:var(--text)}
.cs .chips .x:hover,.cs .chips .x:focus-visible{background:var(--surface-3)}
.cs .opts{position:absolute;left:0;right:0;top:100%;z-index:30;margin:.25rem 0 0;padding:.25rem 0;
  list-style:none;
  max-height:18rem;overflow:auto;overscroll-behavior:contain;background:var(--surface);
  border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow)}
.cs .opts[hidden]{display:none}
.cs .opts li{display:flex;justify-content:space-between;gap:.75rem;align-items:center}
.cs .opts li small{color:var(--text-muted);white-space:nowrap}
.cs .checks{display:flex;flex-wrap:wrap;gap:.5rem 1.25rem}
.cs .checks label{display:inline-flex;align-items:center;gap:.4rem;min-height:var(--ctl);margin:0;
  font-weight:400}
details.cs-more{margin:0;border-top:1px solid var(--border-soft);padding-top:.25rem}
details.cs-more > .cs-grid{margin:.5rem 0 0}
.cs h3.sub{grid-column:1/-1;margin:calc(.75rem + max(0px,1rem - 14px)) 0 0}
.cs-results[aria-busy=true]{opacity:.55;transition:opacity .2s}
.cs-status{margin:0 0 .9rem}
.cs-status:empty{display:none}
.cs-warn{margin:0 0 .9rem}
.cs-more-wrap{display:flex;flex-direction:column;align-items:center;gap:.5rem;margin:.5rem 0 1.5rem}
.cs-more-wrap[hidden]{display:none}
.cs-more-wrap .muted{font-size:.9rem}
.cs-more-wrap button{margin:0;min-width:12rem}
.cardgrid{--tile-max:185px;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,168px),1fr));
  gap:1rem .9rem;
  list-style:none;margin:0 0 1rem;padding:0}
html .cardgrid:not(.collgrid){--least:max(168px,7.8em);--a:max(168px,8.4em);--m:max(185px,8.4em);
  --col:max(var(--least),min(var(--tile-min),calc((min(var(--room),100cqi) - var(--g)) / 2 - 1px)));
  --ap:168px;--mp:185px;--pic:var(--mp);
  grid-template-columns:repeat(auto-fill,
    minmax(min(100%,max(var(--least),min(var(--tile-min),50% - var(--g) / 2 - 1px))),1fr))}
html[data-card-size=s] .cardgrid:not(.collgrid){--least:max(126px,7.8em);--a:var(--least);
  --m:max(139px,7.8em);--ap:126px;--mp:139px}
html[data-card-size=l] .cardgrid:not(.collgrid){--least:max(227px,7.8em);--a:max(227px,9.4em);
  --m:max(250px,9.4em);--ap:227px;--mp:250px}
@supports (width:calc(1px * round(down,tan(atan2(9px,2px)),1))){
  html .cardgrid:not(.collgrid){
    --fits-p:max(1,round(down,tan(atan2(var(--room) + var(--g),var(--ap) + var(--g))),1));
    --pic:min(var(--mp),max(calc((var(--room) + var(--g)) / var(--fits-p) - var(--g)),var(--small)))} }
.cardgrid:not(.collgrid) .cc > :is(.picwrap,.pic){width:min(100%,var(--pic))}
.cardgrid .cc{display:flex;flex-direction:column;gap:.5rem;min-width:0}
.cardgrid .pic,.cardlist .pic{all:unset;display:block;cursor:pointer;position:relative;aspect-ratio:5/7;
  border-radius:4.5%;overflow:hidden;background:var(--surface-2);border:2px solid var(--card-border);
  box-sizing:border-box}
.cardgrid .pic:focus-visible,.cardlist .pic:focus-visible,.cardlist .nmb:focus-visible{outline:3px solid
  var(--focus);outline-offset:2px}
.cardgrid .pic img,.cardlist .pic img{width:100%;height:100%;display:block;object-fit:cover}
.cardgrid .pic .ph,.cardlist .pic .ph:not(.img-fallback-mini){position:absolute;inset:0;display:grid;
  grid-template-columns:minmax(0,1fr);align-content:center;padding:.5rem;text-align:center;font-weight:700;
  color:var(--text);overflow-wrap:break-word;font-size:.85rem}
.cardgrid .pic:has(> .ph){overflow:visible;min-height:auto}
.cardgrid .pic > .ph{position:relative;inset:auto;min-height:100%;border-radius:inherit}
.cardgrid .side{display:contents}
.cardgrid .meta{display:flex;flex-direction:column;gap:.15rem;min-width:0}
.cardgrid .meta{padding-top:max(0px,(var(--ctl) - 1.25em) / 2 - 7px)}
.cardgrid .nm{display:grid;grid-template-columns:minmax(0,1fr) auto;
  grid-template-rows:auto 1.4em;align-items:start;gap:.2rem .4rem;font-weight:700;
  line-height:1.25;overflow-wrap:break-word;min-width:0}
.cardgrid .nm > span:first-child{grid-column:1;grid-row:1;min-width:0;min-height:2.5em}
.cardgrid .nm .mana{grid-column:1 / -1;grid-row:2;min-width:0;flex-wrap:nowrap;overflow:hidden;
  max-width:100%;height:1.4em}
.cardgrid .nm .kebab{grid-column:2;grid-row:1;margin-top:calc((1.25em - var(--ctl)) / 2)}
.cardgrid:not(.collgrid) .nm.wide-word{display:flex;flex-wrap:wrap;align-items:center}
.cardgrid:not(.collgrid) .nm.wide-word > span:first-child{flex:1 1 100%}
.cardgrid:not(.collgrid) .nm.wide-word .mana{flex:0 1 auto;flex-wrap:wrap;height:auto;
  min-height:1.4em;overflow:visible;row-gap:.15rem}
.cardgrid:not(.collgrid) .nm.wide-word .kebab{margin:0 0 0 auto}
.cardgrid:not(.collgrid) .cc{display:grid;grid-row:span 5;grid-template-columns:minmax(0,1fr);
  grid-template-rows:subgrid;row-gap:0}
.cardgrid:not(.collgrid) .cc > :first-child{margin-bottom:.5rem}
.cardgrid:not(.collgrid) .cc > .side > .meta{
    display:grid;grid-row:2 / span 3;grid-template-columns:minmax(0,1fr);
  grid-template-rows:subgrid;row-gap:0}
.cardgrid:not(.collgrid) .cc > .side > .meta > :not(.nm){margin-top:.15rem}
.cardgrid:not(.collgrid) .cc > .side > .add{grid-row:5;margin-top:.5rem;align-self:start}
.cardgrid:not(.collgrid) .nm{align-content:space-between}
.cardgrid:not(.collgrid):not(:has(.pr)) .cc{grid-row:span 4}
.cardgrid:not(.collgrid):not(:has(.pr)) .cc > .side > .meta{grid-row:2 / span 2}
.cardgrid:not(.collgrid):not(:has(.pr)) .cc > .side > .add{grid-row:4;margin-top:0}
.cardgrid .ty,.cardgrid .pr{font-size:.86rem;color:var(--text-muted);overflow-wrap:break-word}
.cardgrid .ty{line-height:1.3;min-height:2.6em}
.cardgrid:not(.collgrid) :is(.nm:not(.wide-word) > span:first-child,.ty){min-height:0}
.cardgrid:not(.collgrid) .nm:not(.wide-word){grid-template-rows:auto auto}
.cardgrid:not(.collgrid) .nm:not(.wide-word) .kebab{margin-bottom:calc((1.25em - var(--ctl)) / 2)}
.cardgrid .add,.cardlist .add{margin:0;min-width:0}
.cardgrid .add{width:100%;margin-top:auto}
.cardgrid .add{padding-inline:max(8px,.4em)}
.cardgrid .add > span,.cardlist .add > span{min-width:0}
.cardlist.cardlist{--cols:var(--w-pic) minmax(0,2.2fr) minmax(0,2fr) 5.5rem 5.5rem 5.5rem 12.75rem;
  list-style:none;padding:0;overflow:hidden}
.cardlist > .tr{gap:.5rem 1rem}
.cardlist{--w-pic:44px}
html[data-card-size=s] .cardlist{--w-pic:31.5px}
html[data-card-size=l] .cardlist{--w-pic:56.7px}
.cardlist .pic{width:44px;border-width:1px;border-radius:6%}
.cardlist .nmc{position:relative;display:flex;flex-wrap:wrap;align-items:center;gap:.15rem .5rem;
  min-width:0;min-height:var(--ctl);padding-right:var(--ctl-icon)}
.cardlist .nmc > .kebab.inline{position:absolute;inset:0 0 0 auto;margin:auto 0}
.cardlist .nmb{all:unset;display:block;align-content:center;min-width:min(100%,var(--ctl));
  min-height:var(--ctl);text-wrap:balance;cursor:pointer;font-weight:700;
  overflow-wrap:break-word;color:var(--link)}
.cardlist .nmb:hover{text-decoration:underline}
.cardlist .mana{flex-wrap:wrap;min-width:0;row-gap:.15rem}
.cardlist .ty{overflow-wrap:break-word;min-width:0}
.cardlist .num{font-variant-numeric:tabular-nums;min-width:0}
.cardlist .add{padding:0 .7rem;min-width:var(--ctl)}
.cardlist .info{display:contents}
@container (max-width:64em){
  .cardlist.cardlist > .tr{grid-template-columns:var(--w-pic) minmax(0,1fr) auto;
  grid-template-areas:"pic name acts" "pic info info";align-items:start;gap:.25rem .75rem}
  .cardlist.cardlist > .tr.hd{display:none}
  .cardlist .pic{grid-area:pic}
  .cardlist .nmc{grid-area:name}
  .cardlist .nmc > .kebab.inline{bottom:auto;margin:0}
  .cardlist .info{grid-area:info;display:flex;flex-wrap:wrap;gap:.1rem .9rem;font-size:.86rem;
    color:var(--text-muted);min-width:0}
  .cardlist .info > :empty{display:none}
  .cardlist :is(.acts,.tr > .add){grid-area:acts}
  .cardlist .add > span{display:none}
}
@container (max-width:20em){
  .cardlist.cardlist > .tr{grid-template-columns:var(--w-pic) minmax(0,1fr);
  grid-template-areas:"pic name" "pic info" "acts acts"}
  .cardlist :is(.acts,.tr > .add){justify-self:end}
}
@media (max-width:599.98px){
  .cs .sp-filters .opts{z-index:1}
  .cs .row3{grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,5rem) auto}
}
.cs .rows{container-type:inline-size}
@container (max-width:30em){
  .cs .rows .row3{grid-template-columns:minmax(0,1fr) auto}
  .cs .rows .row3 > .rm{grid-column:2;grid-row:1}
  .cs .rows .row3 > :is(select + select,.msel-btn ~ .msel-btn){grid-column:1 / -1}
  .cs .rows .row3 > input{grid-column:1 / -1}
  .cs .rowset.rowset .add-row{flex:1 1 100%;width:100%;justify-content:center} }
@container (max-width:26em){
  .cs .rows .row2{grid-template-columns:minmax(0,1fr) auto}
  .cs .rows .row2 > .rm{grid-column:2;grid-row:1}
  .cs .rows .row2 > :is(select + select,.msel-btn ~ .msel-btn){grid-column:1 / -1} }
.adform .two{display:grid;grid-template-columns:6rem minmax(0,1fr);gap:.9rem}
.mtgbox .body .adform .two > .field{margin:0}
@container (max-width:20em){ .adform .two{grid-template-columns:minmax(0,1fr)} }
.adform .msg{font-size:.93rem;color:var(--text-muted);min-height:1.2em}
.adform .msg.err{color:var(--red-text);font-weight:700}
.adform .note{font-size:.9rem;color:var(--text-muted)}
.cs-hint{margin:0 0 .9rem}
.cs-out:not(:has(:is(.cardgrid,.cardlist) > *)) > .cs-hint{display:none}
.cs-hint .h-mouse,.cs-hint .h-pic{display:none}
.cs-hint .h-pic svg.i{vertical-align:-.15em}
html[data-card-size=s] .cs-hint .h-pic,html:has(.cardlist) .cs-hint .h-pic{display:inline}
@media (hover:hover) and (pointer:fine){.cs-hint .h-mouse{display:inline}.cs-hint .h-touch{display:none}}
.picwrap{position:relative;display:block}
.picwrap > .pic{width:100%}
.wbtn{position:absolute;z-index:1;top:.4rem;right:.4rem}
html[data-card-size=s] .cardgrid .wbtn span{position:absolute;width:1px;height:1px;
  overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
html[data-card-size=s] .cardgrid .wbtn{padding:0;justify-content:center;width:32px}
.cardlist .acts{display:flex;align-items:center;gap:.4rem}
.cardlist .wbtn{position:static;width:var(--ctl);height:var(--ctl);min-height:var(--ctl);
  border-radius:var(--radius);box-shadow:none}
.cardlist .wbtn.on{box-shadow:inset 0 0 0 99px var(--green-tint)}
html[data-card-size=s] .cardgrid .wbtn{width:var(--ctl)}
@container (max-width:466px){
  html[data-card-size=l] .cardgrid:not(.collgrid) .nm > span:first-child{min-height:0}
  html[data-card-size=l] .cardgrid:not(.collgrid) .nm > .mana:empty{display:none} }
@container (max-width:20em){
  html[data-card-size=l] .cardgrid:not(.collgrid) .nm > span:first-child{min-height:0}
  html[data-card-size=l] .cardgrid:not(.collgrid) .nm > .mana:empty{display:none} }
@media (max-width:420px){
  html:not([data-card-size=l]) .cardgrid{grid-template-columns:repeat(2,minmax(0,1fr))}
  @container (max-width:20em){
    html:not([data-card-size=l]) .cardgrid{grid-template-columns:minmax(0,1fr);--pic-w:calc(50% - 6.3px);
      --tile-max:none}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm > span:first-child{min-height:0}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm > .mana:empty{display:none}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc{
      display:flex;flex-flow:row wrap;gap:max(.5rem,(var(--ctl) - 1.1rem) / 2) var(--g);
      max-width:none;
      align-items:flex-start}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > :first-child{margin-bottom:0}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side{display:flex;flex-direction:column;
      flex:1 1 auto;width:min-content;min-width:0;gap:max(.5rem,(var(--ctl) - 1.1rem) / 2)}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side > .meta{display:flex;margin:0;
      padding-top:0}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side > .add{margin-top:0}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm{display:flex;flex-wrap:wrap;
      align-items:center}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm > span:first-child{flex:1 1 100%}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm > .mana{flex:0 1 auto;flex-wrap:wrap;
      height:auto;min-height:1.4em;overflow:visible;row-gap:.15rem}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .nm > .kebab{
      width:44px;min-width:44px;margin:calc((1.4em - var(--ctl)) / 2) 0 calc((1.4em - var(--ctl)) / 2) auto}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .meta:has(.mana:empty) > .nm{display:contents}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side > .meta:has(.mana:empty){display:grid;
      grid-template:auto auto / minmax(min-content,1fr) auto}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .meta:has(.mana:empty) .nm > span:first-child{
      grid-area:1 / 1 / 2 / -1}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .meta:has(.mana:empty) .pr{grid-column:1 / -1}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .meta:has(.mana:empty) .kebab{grid-area:2 / 2}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .meta:has(.mana:empty) .ty{grid-area:2 / 1} }
  @container (max-width:17em){
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side{display:contents}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side > .meta{flex:1 1 auto;width:min-content;
      min-width:0}
    html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > .side > .add{flex:1 0 100%} }
  html:not([data-card-size=l]) .cardgrid .cc > :is(.picwrap,.pic){width:min(var(--pic-w,100%),var(--m))}
  html:not([data-card-size=l]) .cardgrid:not(.collgrid) .cc > :is(.picwrap,.pic){
    width:min(var(--pic-w,100%),var(--mp))}
  html:not([data-card-size=l]) .cardgrid .wbtn span{position:absolute;width:1px;height:1px;
    overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
  html:not([data-card-size=l]) .cardgrid .wbtn{padding:0;justify-content:center;width:32px}}
@media (max-width:420px){html:not([data-card-size=l]) .cardgrid .wbtn{width:var(--ctl)}
  html:not([data-card-size=l]) .cs-hint .h-pic{display:inline}}
.cardgrid .pic img{-webkit-touch-callout:none}
"""

RARITY_NAMES = dict(cq.RARITIES)


def _opts(choices: Any, chosen: str) -> str:
    return "".join(
        f"<option value='{_esc(v)}'{' selected' if v == chosen else ''}>{_esc(label)}</option>"
        for v, label in choices
    )


def _toggle(name: str, value: str, label: str, checked: bool) -> str:
    return (
        f"<label class='tog txt'><input type='checkbox' name='{name}' value='{_esc(value)}'"
        f"{' checked' if checked else ''}><span>{_esc(label)}</span></label>"
    )


def _picker(
    key: str, label: str, values: list[str], *, source: str, signed: bool, placeholder: str, hint: str = ""
) -> str:
    chips = ""
    for v in values:
        neg = signed and v.startswith("-")
        core = v[1:] if neg else v
        pol = (
            f"<button type='button' class='pol' aria-pressed='{'true' if neg else 'false'}' "
            f"title='Switch between IS and NOT'>{'NOT' if neg else 'IS'}</button>"
            if signed
            else ""
        )
        chips += (
            f"<li class='{'not' if neg else ''}' data-v='{_esc(core)}'>{pol}"
            f"<span class='nm'>{_esc(core)}</span>"
            f"<input type='hidden' name='{key}' value='{_esc(v)}'>"
            f"<button type='button' class='x' aria-label='Remove {_esc(core)}'>{icon('x')}</button></li>"
        )
    hint_html = f"<span class='hint'>{_esc(hint)}</span>" if hint else ""
    return (
        f"<div class='field cs-pick' data-picker='{key}' data-source='{source}'"
        f"{' data-signed' if signed else ''}><label class='lbl' for='p-{key}'>{_esc(label)}</label>"
        f"<ul class='chips' aria-label='{_esc(label)} chosen'>{chips}</ul>"
        f"<input id='p-{key}' type='text' name='{key}' autocomplete='off'{ui.hint_attrs(placeholder)} "
        f"role='combobox' aria-expanded='false' aria-autocomplete='list' aria-controls='o-{key}'>"
        f"<ul class='opts' id='o-{key}' role='listbox' hidden></ul>{hint_html}</div>"
    )


def _text_field(key: str, label: str, value: str, *, placeholder: str = "", hint: str = "") -> str:
    hint_html = f"<span class='hint' id='h-{key}'>{_esc(hint)}</span>" if hint else ""
    described = f" aria-describedby='h-{key}'" if hint else ""
    return (
        f"<div class='field'><label for='f-{key}'>{_esc(label)}</label>"
        f"<input id='f-{key}' type='text' name='{key}' value='{_esc(value)}' maxlength='{cq.MAX_TEXT}' "
        f"{ui.hint_attrs(placeholder)} autocomplete='off'{described}>{hint_html}</div>"
    )


def _stat_row(stat: str, cmp: str, value: str) -> str:
    return (
        "<div class='row3' data-row='stat'>"
        f"<select name='st' aria-label='Stat'>{_opts(cq.STATS, stat)}</select>"
        f"<select name='sto' aria-label='Comparison'>"
        + _opts([(k, label) for k, _op, label in cq.COMPARE], cmp)
        + "</select>"
        f"<input type='text' inputmode='decimal' name='stv' value='{_esc(value)}' aria-label='Value' "
        "placeholder='Value' maxlength='7'>"
        f"<button type='button' class='rm' aria-label='Remove this line'>{icon('x')}</button></div>"
    )


def _price_row(cur: str, cmp: str, value: str) -> str:
    return (
        "<div class='row3' data-row='price'>"
        f"<select name='pc' aria-label='Currency'>{_opts(cq.CURRENCIES, cur)}</select>"
        f"<select name='po' aria-label='Comparison'>"
        + _opts([(k, label) for k, _op, label in cq.PRICE_COMPARE], cmp)
        + "</select>"
        f"<input type='text' inputmode='decimal' name='pv' value='{_esc(value)}' aria-label='Amount' "
        "placeholder='Amount' maxlength='7'>"
        f"<button type='button' class='rm' aria-label='Remove this line'>{icon('x')}</button></div>"
    )


def _format_row(status: str, fmt: str) -> str:
    return (
        "<div class='row2' data-row='format'>"
        f"<select name='fs' aria-label='Legality'>{_opts(cq.FORMAT_STATUS, status)}</select>"
        "<select name='f' aria-label='Format'><option value=''>Any format</option>"
        f"{_opts(cq.FORMATS, fmt)}</select>"
        f"<button type='button' class='rm' aria-label='Remove this line'>{icon('x')}</button></div>"
    )


def _rows(kind: str, label: str, rows_html: list[str], add_label: str, *, group: bool = False) -> str:
    cls = "fg fmtrow rowset" if group else "rowset"
    legend = "l" if group else ""
    return (
        f"<fieldset class='{cls}' data-rows='{kind}' data-max='{cq.MAX_ROWS}'>"
        f"<legend class='{legend}'>{_esc(label)}</legend>"
        + ("<div class='body'>" if group else "")
        + f"<div class='rows'>{''.join(rows_html)}</div>"
        f"<button type='button' class='add-row' data-add-row='{kind}'>{icon('plus')} "
        f"<span class='tx'>{_esc(add_label)}</span></button>" + ("</div>" if group else "") + "</fieldset>"
    )


FOLD_FILTERS_WIDE = True


def filters_html(f: cq.Filters, *, view: str, total: int | None = None, folded: bool = True) -> str:
    fold: bool | None = (not folded) if FOLD_FILTERS_WIDE else None
    games = "".join(_toggle("g", g, label, g in f.games) for g, label in cq.GAMES)
    stat_rows = [_stat_row(*row) for row in f.stats] or [_stat_row("pow", "ge", "")]
    price_rows = [_price_row(*row) for row in f.prices] or [_price_row("usd", "le", "")]
    format_rows = [_format_row(*row) for row in f.formats] or [_format_row("legal", "")]
    main = sp.filter_grid(
        [
            sp.colours_group(
                label="Colors",
                name="c",
                chosen=f.colors,
                mode_name="cmp",
                mode_options=[(k, label) for k, (_op, label) in cq.COLOR_COMPARE.items()],
                mode_value=f.color_cmp,
            ),
            _picker(
                "t",
                "Type",
                f.types,
                source="types",
                signed=True,
                placeholder="Creature, Goblin, Equipment…|Goblin, Equipment…|Goblin…",
            ),
            sp.group(
                "Mana value",
                "<div class='range'>"
                f"<input type='text' inputmode='decimal' name='mv' value='{_esc(f.mv_min)}' "
                "aria-label='Mana value from' placeholder='From' maxlength='5'><span>to</span>"
                f"<input type='text' inputmode='decimal' name='mvx' value='{_esc(f.mv_max)}' "
                "aria-label='Mana value to' placeholder='To' maxlength='5'></div>",
                cls="mv",
            ),
            sp.colours_group(
                label="Commander colors",
                name="id",
                chosen=f.identity,
                mode_name="idm",
                mode_options=[(k, label) for k, (_op, label) in cq.IDENTITY_COMPARE.items()],
                mode_value=f.identity_cmp,
                hint="cards that fit a commander of these colors",
            ),
            _rows("format", "Format", format_rows, "Add a format", group=True),
            sp.pick_group(
                label="Rarity", name="r", options=cq.RARITIES, chosen=f.rarity, none_text="Any rarity"
            ),
            _picker(
                "s",
                "Set",
                f.sets,
                source="sets",
                signed=False,
                placeholder="Set name or code|Set or code|Set",
            ),
        ]
    )
    more = (
        "<details class='cs-more' id='cs-more-filters'"
        + (" open" if _more_used(f) else "")
        + "><summary class='fold-btn'>More filters</summary><div class='cs-grid'>"
        "<h3 class='sub'>Card text</h3>"
        + _text_field(
            "o",
            "Rules text",
            f.oracle,
            placeholder="destroy target|destroy",
            hint="Use ~ for the card's own name.",
        )
        + _text_field(
            "m", "Mana cost", f.mana, placeholder="{2}{G}{G}", hint="Symbols like {W}, {2} or {R/G}."
        )
        + _text_field("ft", "Flavor text", f.flavor)
        + _text_field("lore", "Lore Finder", f.lore, hint="Searches every part of the card for these words.")
        + "<h3 class='sub'>Stats and prices</h3>"
        + _rows("stat", "Power, toughness, loyalty and mana value", stat_rows, "Add a stat")
        + _rows("price", "Price", price_rows, "Add a price")
        + "<h3 class='sub'>Printing</h3>"
        + f"<fieldset><legend>Games</legend><input type='hidden' name='g' value='any'>"
        f"<div class='pills ui-chips'>{games}</div>"
        "<span class='hint'>Paper only unless you pick Arena or Magic Online too.</span></fieldset>"
        + _picker(
            "b", "Block or group", f.blocks, source="blocks", signed=False, placeholder="Block name|Block"
        )
        + _text_field("a", "Artist", f.artist)
        + "<div class='field'><label for='f-lang'>Language</label>"
        f"<select id='f-lang' name='lang'>{_opts(cq.LANGUAGES, f.lang)}</select></div>"
        + "<h3 class='sub'>Criteria</h3>"
        + _picker(
            "is",
            "Add a criterion",
            f.criteria,
            source="criteria",
            signed=True,
            placeholder="Foil, Full Art, Reprint…|Foil, Reprint…|Foil…",
        )
        + "<fieldset><legend>Matching</legend><div class='checks'>"
        f"<label><input type='checkbox' name='tany' value='1'{' checked' if f.types_any else ''}> "
        "Any of the types</label>"
        f"<label><input type='checkbox' name='isany' value='1'{' checked' if f.criteria_any else ''}> "
        "Any of the criteria</label></div>"
        "<span class='hint'>Unticked, a card must have every type and criterion picked.</span></fieldset>"
        + "<h3 class='sub'>Results</h3>"
        + "<div class='field'><label for='f-prefer'>Prefer printing</label>"
        f"<select id='f-prefer' name='prefer'>{_opts(cq.PREFER, f.prefer)}</select></div>"
        + "<fieldset><legend>Show</legend><div class='checks'>"
        f"<label><input type='checkbox' name='prints' value='1'{' checked' if f.prints else ''}> "
        "Every printing</label>"
        f"<label><input type='checkbox' name='extras' value='1'{' checked' if f.extras else ''}> "
        "Extra cards (tokens, planes, schemes)</label></div></fieldset>"
        + _text_field(
            "x",
            "Scryfall syntax",
            f.syntax,
            placeholder="o:draw t:creature|o:draw",
            hint="Added to everything picked above.",
        )
        + "</div></details>"
    )
    sheet = sp.filters_sheet(
        main + more + cross_small("Search decks instead", "/search", "decks"),
        show_html="<button type='button' class='btn-primary sp-show'>Show cards</button>",
        clear_html="<button type='button' class='sp-clear'>Clear filters</button>",
        folded=folded if FOLD_FILTERS_WIDE else None,
        pref=prefs.CARDS_FILTERS if FOLD_FILTERS_WIDE else "",
    )
    return (
        "<form id='cs-form' class='cs' method='get' action='/cards' role='search' autocomplete='off' "
        f"data-view='{_esc(view)}' data-count-own>"
        + sp.name_row(
            label="Name",
            name="q",
            value=f.name,
            placeholder="Name|",
            input_id="c-q",
            search_label="Search cards",
            cross_html=sp.cross_link("Search decks instead", "/search", "decks"),
            attrs=f" maxlength='{cq.MAX_TEXT}'",
            fold=fold,
        )
        + sheet
        + results_bar_html(f, view=view, total=total)
        + "<noscript><button type='submit' class='btn-primary'>Search</button></noscript></form>"
    )


def _more_used(f: cq.Filters) -> bool:
    return bool(
        f.oracle
        or f.mana
        or f.flavor
        or f.lore
        or f.stats
        or f.prices
        or f.games != ["paper"]
        or f.blocks
        or f.artist
        or f.lang
        or f.criteria
        or f.types_any
        or f.criteria_any
        or f.prefer
        or f.prints
        or f.extras
        or f.syntax
    )


def count_text(total: int | None, *, shown: bool, prints: bool = False) -> str:
    if shown and total is not None:
        return f"{total:,} {'printing' if prints else 'card'}{'' if total == 1 else 's'}"
    return "Cards"


def results_bar_html(f: cq.Filters, *, view: str, total: int | None) -> str:
    return sp.results_bar(
        count_html=sp.count_html(count_text(total, shown=f.chosen(), prints=f.prints), count_id="cs-count"),
        sort_html=sp.sort_group(
            order_name="order",
            orders=cq.ORDERS,
            order=f.order,
            order_id="f-order",
            dir_name="dir",
            dirs=cq.DIRECTIONS,
            direction=f.dir,
        ),
        view_html=sp.view_group(view),
        clear_html="<button type='button' class='btn sp-clear clr'>Clear filters</button>",
        cls="cards",
    )


def _price(card: dict[str, Any]) -> str:
    prices = card.get("prices") or {}
    for key, fmt in (("usd", "${}"), ("usd_foil", "${} foil"), ("usd_etched", "${} etched"), ("eur", "€{}")):
        if prices.get(key):
            return fmt.format(prices[key])
    return ""


def _stats(card: dict[str, Any]) -> str:
    if card.get("power") or card.get("toughness"):
        return f"{card.get('power', '')}/{card.get('toughness', '')}"
    if card.get("loyalty"):
        return f"Loyalty {card['loyalty']}"
    return ""


def _pic_attrs(card: dict[str, Any]) -> str:
    name = str(card.get("name") or "")
    img = card.get("image_normal") or card.get("image_small") or ""
    set_code = str(card.get("set") or "").upper()
    printing = f"{set_code} {card.get('collector_number') or ''}".strip()
    legal = "commander" if card.get("legal_commander") == "legal" else ""
    return (
        f" data-card='{_esc(name)}'"
        + (f" data-img='{_esc(img)}'" if img else "")
        + f" data-set='{_esc(printing)}'"
        f" data-type='{_esc(card.get('type_line') or '')}'"
        f" data-mana='{_esc(card.get('mana_cost') or '')}'"
        + (f" data-rarity='{_esc(card['rarity'])}'" if card.get("rarity") else "")
        + (f" data-legal='{legal}'" if legal else "")
        + (f" data-scry='{_esc(card['scryfall_uri'])}'" if card.get("scryfall_uri") else "")
    )


MANA_ROOM = "<span class='mana'></span>"


def _cost(card: dict[str, Any]) -> str:
    name, cost = str(card.get("name") or ""), str(card.get("mana_cost") or "")
    return mana_html(shown_name(cost) if shown_name(name) != name else cost)


def _add_button(card: dict[str, Any], *, can_add: bool, reason: str, printing: bool) -> str:
    name = str(card.get("name") or "")
    shown = shown_name(name)
    pin = ""
    if printing and card.get("set") and card.get("collector_number"):
        pin = f" data-set-code='{_esc(card['set'])}' data-number='{_esc(card['collector_number'])}'"
    return (
        f"<button type='button' class='btn add' data-add='{_esc(name)}'{pin}"
        + ("" if can_add else f" disabled title='{_esc(reason)}' aria-describedby='cs-noadd'")
        + f" aria-label='Add {_esc(shown)} to a deck'>{icon('plus')}<span>Add to\u00a0deck</span></button>"
    )


HINT_HTML = (
    "<p class='ui-hint cs-hint' id='cs-hint'>Watch a card with its "
    f"<span class='h-pic'>{icon('eye')} </span><b>Watch</b> button, or "
    "<span class='h-touch'>press and hold it</span><span class='h-mouse'>right-click it</span> for more.</p>"
)
HINT_APP_HTML = HINT_HTML


def watch_button(card: dict[str, Any], *, watched: frozenset[str], printing: bool = False) -> str:
    name = str(card.get("name") or "")
    shown = shown_name(name)
    pin = ""
    on = _norm(name) in watched
    if printing and card.get("set") and card.get("collector_number"):
        pin = f" data-set-code='{_esc(card['set'])}' data-number='{_esc(card['collector_number'])}'"
        on = _print_key(card["set"], card["collector_number"]) in watched
    if on:
        return (
            f"<button type='button' class='wbtn on' data-watch='{_esc(name)}'{pin} aria-pressed='true' "
            f"aria-label='{_esc(shown)} is on your watchlist' title='On your watchlist'>"
            f"{icon('check')}<span>On your watchlist</span></button>"
        )
    return (
        f"<button type='button' class='wbtn' data-watch='{_esc(name)}'{pin} aria-pressed='false' "
        f"aria-label='Watch {_esc(shown)}' title='Watch {_esc(shown)}'>"
        f"{icon('eye')}<span>Watch</span></button>"
    )


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


_PRINT = "#print "


def _print_key(set_code: object, number: object) -> str:
    return f"{_PRINT}{str(set_code).lower()} {str(number).lower()}"


def watched_names(rows: list[dict[str, Any]]) -> frozenset[str]:
    out = {_norm(str(r.get("name") or "")) for r in rows}
    out |= {
        _print_key(r["set_code"], r["collector_number"])
        for r in rows
        if r.get("set_code") and r.get("collector_number")
    }
    return frozenset(out)


def watched_name_list(watched: frozenset[str]) -> list[str]:
    return sorted(n for n in watched if not n.startswith(_PRINT))


def shown_type(line: str) -> str:
    return line.replace(" — ", "\u00a0— ")


def card_tile_html(
    card: dict[str, Any],
    *,
    can_add: bool,
    reason: str,
    printing: bool = False,
    watched: frozenset[str] | None = None,
) -> str:
    name = str(card.get("name") or "")
    img = card.get("image_normal") or card.get("image_small") or ""
    body = (
        f"<img src='{_esc(img)}' alt='' loading='lazy' decoding='async'>"
        if img
        else f"<span class='ph'>{_esc(shown_name(name))}</span>"
    )
    extra = ""
    if printing:
        where = f"{str(card.get('set_name') or card.get('set') or '')} #{card.get('collector_number') or ''}"
        price = _price(card)
        extra = f"<span class='pr'>{_esc(where)}{' · ' + _esc(price) if price else ''}</span>"
    pic = (
        f"<button type='button' class='pic'{_pic_attrs(card)} "
        f"aria-label='{_esc(shown_name(name))}: show the card'>{body}</button>"
    )
    if watched is not None:
        pic = f"<span class='picwrap'>{pic}{watch_button(card, watched=watched, printing=printing)}</span>"
    return (
        f"<li class='cc'>{pic}<div class='side'>"
        f"<div class='meta'><span class='nm'><span>{_esc(shown_name(name))}</span>"
        f"{_cost(card) or MANA_ROOM}</span>"
        f"<span class='ty' title='{_esc(card.get('type_line') or '')}'>"
        f"{_esc(shown_type(str(card.get('type_line') or '')))}</span>{extra}</div>"
        + _add_button(card, can_add=can_add, reason=reason, printing=printing)
        + "</div></li>"
    )


def card_row_html(
    card: dict[str, Any],
    *,
    can_add: bool,
    reason: str,
    printing: bool = False,
    watched: frozenset[str] | None = None,
) -> str:
    name = str(card.get("name") or "")
    img = card.get("image_small") or card.get("image_normal") or ""
    body = (
        f"<img src='{_esc(img)}' alt='' loading='lazy' decoding='async'>"
        if img
        else f"<span class='ph'>{_esc(name[:1])}</span>"
    )
    where = f"{str(card.get('set') or '').upper()} {card.get('collector_number') or ''}".strip()
    rarity = RARITY_NAMES.get(str(card.get("rarity") or "")[:1], str(card.get("rarity") or "").title())
    kind = " · ".join(filter(None, (shown_type(str(card.get("type_line") or "")), _stats(card))))
    price = _price(card)
    return (
        f"<li class='tr'><button type='button' class='pic'{_pic_attrs(card)} "
        f"aria-label='{_esc(shown_name(name))}: show the card'>"
        f"{body}</button>"
        f"<span class='nmc'><button type='button' class='nmb' data-open>{_esc(shown_name(name))}</button>"
        f"{_cost(card)}</span>"
        "<span class='info'>"
        f"<span class='ty'>{_esc(kind)}</span>"
        f"<span class='set num' title='{_esc(card.get('set_name') or '')}'>{_esc(where)}</span>"
        f"<span class='rar'>{_esc(rarity)}</span>"
        f"<span class='price num'>{_esc(price) if price else UNPRICED_HTML}</span>"
        "</span>"
        + (
            ""
            if watched is None
            else "<span class='acts'>"
            + watch_button(card, watched=watched, printing=printing).replace(
                "class='wbtn", "class='wbtn icon", 1
            )
        )
        + _add_button(card, can_add=can_add, reason=reason, printing=printing)
        + ("" if watched is None else "</span>")
        + "</li>"
    )


LIST_HEAD = (
    "<li class='tr th hd' aria-hidden='true'><span></span><span>Card</span><span class='info'>"
    "<span>Type</span>"
    "<span>Set</span><span>Rarity</span><span>Price</span></span><span></span></li>"
)


def results_items_html(
    cards: list[dict[str, Any]],
    *,
    view: str,
    can_add: bool,
    reason: str,
    printing: bool,
    watched: frozenset[str] | None = None,
) -> str:
    one = card_row_html if view == "list" else card_tile_html
    return "".join(one(c, can_add=can_add, reason=reason, printing=printing, watched=watched) for c in cards)


def results_list_html(
    cards: list[dict[str, Any]],
    *,
    view: str,
    can_add: bool,
    reason: str,
    printing: bool,
    linked: bool,
    watched: frozenset[str] | None = None,
) -> str:
    items = results_items_html(
        cards, view=view, can_add=can_add, reason=reason, printing=printing, watched=watched
    )
    cls = "ui-table cardlist" if view == "list" else "cardgrid"
    head = LIST_HEAD if view == "list" else ""
    return (
        f"<ul class='{cls}' id='cardgrid' data-view='{view}'{' data-linked' if linked else ''}"
        f"{' data-printing' if printing else ''}>{head}{items}</ul>"
    )
