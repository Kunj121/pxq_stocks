"""Render the dashboard page for one ticker from its engine payload.

    python -m research.fundamentals.dashboard NVDA
    -> out/fundamentals/<TICKER>_tearsheet.html

Kept as a renderer rather than a hand-written page so any ticker in the store
produces the same sheet. The payload is embedded in the file, so the page needs
no network access once published.

Chart choices worth stating, since the dataviz rules forbid the obvious shortcut:

* **Revenue and margin are two charts, not one with two axes.** A dual-axis chart
  lets the author slide one series against the other until the story looks right;
  the crossing point is an artefact of the scales. Stacked panels over a shared
  quarter axis carry the same comparison honestly.
* **The attribution chart shares one x domain across all four windows**, so the
  1-year bar is visually larger than the 5-day one because it *is* larger.
  Per-window autoscaling would make a 1% move and a 30% move look identical.
* Market/sector/own-name separate cleanly for protan and deutan vision but sit in
  the 6-8 tritan floor band, so identity never rests on hue alone: every segment
  carries a direct numeric label, and a table view mirrors the whole chart.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from .sources import ROOT, STORE

OUT = ROOT / "out" / "fundamentals"

TEMPLATE = r"""<title>PXQ Tear Sheet</title>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@500;600;700&family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
:root{
  --bg:#F5F7FA; --surface:#FFFFFF; --surface-2:#FAFBFD; --surface-3:#EFF2F6;
  --border:#E2E6EC; --border-strong:#CFD5DE;
  --ink:#11161E; --ink-2:#4C5563; --ink-3:#818A99;
  --accent:#3B5BDB; --accent-soft:#E7ECFD;
  --c-market:#4C6EF5; --c-sector:#B35C00; --c-own:#AE3EC9;
  --good:#2B8A3E; --warn:#A16207; --bad:#C92A2A;
  --good-bg:#E9F6EC; --warn-bg:#FBF3E2; --bad-bg:#FBEBEB;
  --grid:#EDF0F4;
  --mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,monospace;
  --sans:"IBM Plex Sans",system-ui,-apple-system,Segoe UI,sans-serif;
  --display:"Archivo","IBM Plex Sans",system-ui,sans-serif;
}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
  --bg:#0D1015; --surface:#151A21; --surface-2:#1A1F27; --surface-3:#202632;
  --border:#262D38; --border-strong:#39424F;
  --ink:#E9EDF3; --ink-2:#A3ACBA; --ink-3:#717A89;
  --accent:#5C7CFA; --accent-soft:#1B2438;
  --c-market:#5C7CFA; --c-sector:#C77700; --c-own:#BE4BDB;
  --good:#51CF66; --warn:#D9A441; --bad:#FF6B6B;
  --good-bg:#14261A; --warn-bg:#2A2114; --bad-bg:#2A1719;
  --grid:#1F2530;
}}
:root[data-theme="dark"]{
  --bg:#0D1015; --surface:#151A21; --surface-2:#1A1F27; --surface-3:#202632;
  --border:#262D38; --border-strong:#39424F;
  --ink:#E9EDF3; --ink-2:#A3ACBA; --ink-3:#717A89;
  --accent:#5C7CFA; --accent-soft:#1B2438;
  --c-market:#5C7CFA; --c-sector:#C77700; --c-own:#BE4BDB;
  --good:#51CF66; --warn:#D9A441; --bad:#FF6B6B;
  --good-bg:#14261A; --warn-bg:#2A2114; --bad-bg:#2A1719;
  --grid:#1F2530;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
  font-size:15px;line-height:1.55;-webkit-font-smoothing:antialiased}
.wrap{max-width:1080px;margin:0 auto;padding-inline:16px;padding-block:28px 64px;
  display:flex;flex-direction:column;gap:26px}
h1,h2,h3{font-family:var(--display);margin:0;text-wrap:balance;letter-spacing:-.01em}
.num{font-family:var(--mono);font-variant-numeric:tabular-nums}
.eyebrow{font-family:var(--mono);font-size:10.5px;text-transform:uppercase;
  letter-spacing:.11em;color:var(--ink-3);font-weight:500}

/* masthead ---------------------------------------------------------------- */
.mast{display:flex;flex-wrap:wrap;gap:20px 34px;align-items:flex-end;
  justify-content:space-between;padding-bottom:22px;
  border-bottom:2px solid var(--border-strong)}
.mast-id h1{font-size:clamp(34px,8vw,50px);font-weight:700;line-height:1}
.mast-id .sub{color:var(--ink-2);font-size:13.5px;margin-top:7px}
.mast-id .sub b{color:var(--ink);font-weight:600}
.mast-score{text-align:right}
.mast-score .val{font-family:var(--display);font-size:clamp(38px,9vw,54px);
  font-weight:700;line-height:1;letter-spacing:-.02em}
.mast-score .val small{font-size:.42em;font-weight:500;color:var(--ink-3);
  letter-spacing:0}
.band{display:inline-block;margin-top:6px;padding:3px 10px;border-radius:2px;
  font-family:var(--mono);font-size:10.5px;text-transform:uppercase;
  letter-spacing:.1em;font-weight:600;background:var(--surface-3);color:var(--ink-2)}
.band[data-b="strong"],.band[data-b="good"]{background:var(--good-bg);color:var(--good)}
.band[data-b="fair"]{background:var(--warn-bg);color:var(--warn)}
.band[data-b="weak"],.band[data-b="poor"]{background:var(--bad-bg);color:var(--bad)}

.tickers{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}
.tickers button{font-family:var(--mono);font-size:12px;font-weight:600;
  letter-spacing:.04em;padding:5px 13px;background:var(--surface);
  border:1px solid var(--border-strong);color:var(--ink-2);cursor:pointer;
  border-radius:2px}
.tickers button:hover{border-color:var(--accent);color:var(--accent)}
.tickers button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.tickers button[aria-current="true"]{background:var(--ink);color:var(--bg);
  border-color:var(--ink)}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(118px,1fr));
  gap:1px;background:var(--border);border:1px solid var(--border)}
.fact{background:var(--surface);padding:11px 13px}
.fact dt{font-family:var(--mono);font-size:9.5px;text-transform:uppercase;
  letter-spacing:.09em;color:var(--ink-3);margin:0 0 3px}
.fact dd{margin:0;font-family:var(--mono);font-size:15px;font-weight:500}

section{display:flex;flex-direction:column;gap:13px}
.head{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:baseline;
  justify-content:space-between}
.head h2{font-size:19px;font-weight:600}
.head .note{font-size:12.5px;color:var(--ink-3);max-width:62ch}
.lede{font-size:14px;color:var(--ink-2);max-width:74ch;margin:0}
.panel{background:var(--surface);border:1px solid var(--border);padding:16px}

/* weight table ------------------------------------------------------------ */
.wt{display:flex;flex-direction:column}
.wt-row{display:grid;grid-template-columns:96px 52px 1fr 46px;gap:12px;
  align-items:center;padding:9px 0;border-bottom:1px solid var(--grid)}
.wt-row:last-child{border-bottom:0}
.wt-row .nm{font-weight:600;font-size:13.5px;text-transform:capitalize}
.wt-row .wq{font-family:var(--mono);font-size:11px;color:var(--ink-3)}
.track{position:relative;height:9px;background:var(--surface-3);overflow:hidden}
.track>i{position:absolute;inset:0 auto 0 0;background:var(--accent);
  border-radius:0 4px 4px 0;display:block}
.wt-row .sc{font-family:var(--mono);font-size:14px;font-weight:600;text-align:right}
.wt-row .sc.na{color:var(--ink-3);font-weight:400}
.cov{font-family:var(--mono);font-size:10.5px;color:var(--ink-3)}

/* metric grid ------------------------------------------------------------- */
.mgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));
  gap:1px;background:var(--border);border:1px solid var(--border)}
.m{background:var(--surface);padding:10px 12px;display:flex;
  justify-content:space-between;align-items:baseline;gap:10px}
.m .lb{font-size:12.5px;color:var(--ink-2)}
.m .vl{font-family:var(--mono);font-size:13.5px;font-weight:500;white-space:nowrap}
.m .vl em{font-style:normal;color:var(--ink-3);font-size:11px;margin-left:5px}
.m.off .vl{color:var(--ink-3)}

/* charts ------------------------------------------------------------------ */
figure{margin:0;display:flex;flex-direction:column;gap:9px}
figcaption{font-size:12.5px;color:var(--ink-3)}
.chart{width:100%;display:block;overflow:visible}
.chart text{font-family:var(--mono);font-size:10px;fill:var(--ink-3)}
.chart text.val{fill:var(--ink-2);font-weight:500}
.chart text.big{fill:var(--ink);font-size:11.5px;font-weight:600}
.chart .grid{stroke:var(--grid);stroke-width:1}
.chart .axis{stroke:var(--border-strong);stroke-width:1}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center}
.legend span{display:inline-flex;align-items:center;gap:6px;font-size:12px;
  color:var(--ink-2)}
.legend i{width:11px;height:11px;border-radius:2px;display:block}

.win{border-top:1px solid var(--grid);padding-top:13px}
.win:first-child{border-top:0;padding-top:0}
.win-hd{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;
  margin-bottom:4px}
.win-hd .lab{font-family:var(--mono);font-size:11px;font-weight:600;
  text-transform:uppercase;letter-spacing:.08em;color:var(--ink-3);min-width:26px}
.win-hd .tot{font-family:var(--mono);font-size:17px;font-weight:600}
.win-hd .vd{font-size:12.5px;color:var(--ink-2);flex:1 1 260px}
.pos{color:var(--good)}.neg{color:var(--bad)}

/* tables ------------------------------------------------------------------ */
.scroll{overflow-x:auto;border:1px solid var(--border);background:var(--surface)}
table{border-collapse:collapse;width:100%;font-size:13px;min-width:520px}
th,td{padding:8px 11px;text-align:right;border-bottom:1px solid var(--grid);
  white-space:nowrap}
th{font-family:var(--mono);font-size:9.5px;text-transform:uppercase;
  letter-spacing:.08em;color:var(--ink-3);font-weight:500;
  background:var(--surface-2);position:sticky;top:0}
td:first-child,th:first-child{text-align:left}
td.cause{text-align:left;white-space:normal;min-width:260px;color:var(--ink-2);
  font-size:12.5px}
tbody tr:last-child td{border-bottom:0}
td.n{font-family:var(--mono);font-variant-numeric:tabular-nums}
.tag{font-family:var(--mono);font-size:9.5px;text-transform:uppercase;
  letter-spacing:.06em;padding:2px 6px;border-radius:2px;background:var(--surface-3);
  color:var(--ink-2)}
.tag.e{background:var(--accent-soft);color:var(--accent)}

/* flags ------------------------------------------------------------------- */
.flags{display:flex;flex-direction:column;gap:1px;background:var(--border);
  border:1px solid var(--border)}
.flag{background:var(--surface);display:flex;gap:11px;align-items:flex-start;
  padding:11px 13px;font-size:13.5px;line-height:1.5}
.flag .dot{flex:0 0 auto;width:7px;height:7px;border-radius:50%;margin-top:7px}
.flag .lv{font-family:var(--mono);font-size:9.5px;text-transform:uppercase;
  letter-spacing:.07em;flex:0 0 46px;margin-top:2px;font-weight:600}
.flag[data-l="red"] .dot{background:var(--bad)} .flag[data-l="red"] .lv{color:var(--bad)}
.flag[data-l="amber"] .dot{background:var(--warn)} .flag[data-l="amber"] .lv{color:var(--warn)}
.flag[data-l="green"] .dot{background:var(--good)} .flag[data-l="green"] .lv{color:var(--good)}

/* limits ------------------------------------------------------------------ */
.limits{background:var(--surface-2);border:1px solid var(--border);
  border-left:3px solid var(--warn);padding:15px 17px}
.limits ol{margin:9px 0 0;padding-left:20px;display:flex;flex-direction:column;
  gap:7px;font-size:13px;color:var(--ink-2);max-width:88ch}
.limits h2{font-size:15px}

/* controls ---------------------------------------------------------------- */
button.tg{font-family:var(--mono);font-size:10.5px;text-transform:uppercase;
  letter-spacing:.08em;padding:5px 11px;background:var(--surface);
  border:1px solid var(--border-strong);color:var(--ink-2);cursor:pointer;
  border-radius:2px}
button.tg:hover{border-color:var(--accent);color:var(--accent)}
button.tg:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
button.tg[aria-pressed="true"]{background:var(--accent-soft);color:var(--accent);
  border-color:var(--accent)}

.tip{position:fixed;z-index:9;pointer-events:none;opacity:0;transition:opacity .1s;
  background:var(--surface);border:1px solid var(--border-strong);
  padding:7px 10px;font-size:12px;box-shadow:0 5px 18px rgba(8,12,20,.14);
  border-radius:3px;max-width:250px}
.tip .t{font-family:var(--mono);font-size:10px;color:var(--ink-3);
  text-transform:uppercase;letter-spacing:.07em}
.tip .v{font-family:var(--mono);font-weight:600}
foot{display:block;font-size:12px;color:var(--ink-3);border-top:1px solid var(--border);
  padding-top:16px;line-height:1.7}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
</style>

<div class="wrap">
  <header class="mast">
    <div class="mast-id">
      <nav class="tickers" id="tickers" aria-label="Ticker"></nav>
      <div class="eyebrow" id="asof"></div>
      <h1 id="tkr"></h1>
      <div class="sub" id="prof"></div>
    </div>
    <div class="mast-score">
      <div class="eyebrow">weighted score</div>
      <div class="val num" id="score"></div>
      <div class="band" id="band"></div>
    </div>
  </header>

  <dl class="facts" id="facts"></dl>

  <section>
    <div class="head">
      <h2>What the score is made of</h2>
      <p class="note">Weights are judgement, not fitted to returns. Bar length is
        the bucket's 0&ndash;100 sub-score; the fraction is how many of its inputs
        the data actually supported.</p>
    </div>
    <div class="panel wt" id="wt"></div>
    <div class="mgrid" id="mgrid"></div>
  </section>

  <section>
    <div class="head">
      <h2>Why it moved</h2>
      <button class="tg" id="attrToggle" aria-pressed="false">Table</button>
    </div>
    <p class="lede">Each window's return split into market beta, sector excess and
      what is left over. Betas are re-fitted daily on the prior 120 sessions, so no
      day is judged against a beta drawn from itself. <b>A move that is all beta is
      a non-event</b> &mdash; only the own-name term needs a company explanation.</p>
    <div class="panel">
      <div class="legend" id="attrLegend"></div>
      <div id="attrChart"></div>
    </div>
    <div class="scroll" id="attrTable" hidden></div>
  </section>

  <section>
    <div class="head">
      <h2>Days it moved on its own</h2>
      <p class="note">Sessions whose residual cleared 2&sigma; of the rolling fit.
        Earnings are matched by report date; a same-day headline is a candidate, not
        a proven cause.</p>
    </div>
    <div class="scroll" id="events"></div>
  </section>

  <section>
    <div class="head"><h2>Reported history</h2></div>
    <div class="panel" style="display:flex;flex-direction:column;gap:22px">
      <figure><figcaption id="revCap"></figcaption><div id="revChart"></div></figure>
      <figure><figcaption>Net margin, % of revenue, same quarters</figcaption>
        <div id="mgnChart"></div></figure>
    </div>
  </section>

  <section>
    <div class="head">
      <h2>Valuation against its own history</h2>
      <p class="note">Reconstructed, not vendor-served: no source carries a
        historical multiple. Earnings are dated by when they were public.</p>
    </div>
    <div class="panel"><figure><figcaption id="peCap"></figcaption>
      <div id="peChart"></div></figure></div>
    <div class="mgrid" id="valGrid"></div>
  </section>

  <section>
    <div class="head"><h2>Earnings surprise</h2></div>
    <div class="panel"><figure><figcaption>Reported EPS against estimate, % surprise</figcaption>
      <div id="surChart"></div></figure></div>
  </section>

  <section>
    <div class="head">
      <h2>News that carried weight</h2>
      <p class="note">Scored from topic tags. The vendor's per-ticker sentiment
        field is effectively unpopulated &mdash; all-neutral across the recent
        window &mdash; so it is deliberately unused.</p>
    </div>
    <div class="panel"><figure><figcaption id="topCap"></figcaption>
      <div id="topChart"></div></figure></div>
    <div class="scroll" id="newsTable"></div>
  </section>

  <section>
    <div class="head"><h2>Flags</h2>
      <p class="note">Written against raw values, because averaging inside a bucket
        is what hides them.</p></div>
    <div class="flags" id="flags"></div>
  </section>

  <section class="limits">
    <h2>What this cannot tell you</h2>
    <ol id="limits"></ol>
  </section>

  <foot id="foot"></foot>
</div>

<div class="tip" id="tip"></div>

<script id="payload" type="application/json">__PAYLOAD__</script>
<script>
(function(){
"use strict";
const ALL = JSON.parse(document.getElementById("payload").textContent);
const TICKERS = Object.keys(ALL).sort();
const SVGNS = "http://www.w3.org/2000/svg";
const $ = s => document.querySelector(s);

// Which ticker was last open is a per-viewer convenience, so localStorage is
// the right home for it — but it can throw or come back empty in a private
// window or during thumbnail capture, so every access is guarded and the page
// falls back to the first ticker rather than failing to render.
const KEY = "pxq.fundamentals.ticker";
const remember = t => { try{ localStorage.setItem(KEY,t); }catch(e){} };
const recall = () => { try{ return localStorage.getItem(KEY); }catch(e){ return null; } };
let tableOn = false;

function applyToggle(){
  const t = $("#attrToggle");
  t.setAttribute("aria-pressed", String(tableOn));
  t.textContent = tableOn ? "Chart" : "Table";
  $("#attrTable").hidden = !tableOn;
  $("#attrChart").parentElement.hidden = tableOn;
}
$("#attrToggle").addEventListener("click", () => { tableOn = !tableOn; applyToggle(); });

/* ---- formatting ---- */
const sgn = (v,d=1) => (v>=0?"+":"−") + Math.abs(v).toFixed(d);
const pc  = (v,d=1) => v==null ? "n/a" : sgn(v,d) + "%";
const f1  = (v,d=1) => v==null ? "n/a" : v.toFixed(d);
function ord(v){
  if(v==null) return "n/a";
  const n = Math.round(v);
  if(n%100>=11 && n%100<=13) return n+"th";
  return n + ({1:"st",2:"nd",3:"rd"}[n%10] || "th");
}
function money(v){
  if(v==null) return "n/a";
  const a = Math.abs(v);
  if(a>=1e12) return "$"+(v/1e12).toFixed(2)+"T";
  if(a>=1e9)  return "$"+(v/1e9).toFixed(1)+"B";
  if(a>=1e6)  return "$"+(v/1e6).toFixed(0)+"M";
  return "$"+v.toFixed(0);
}
const cls = v => v==null ? "" : (v>=0 ? "pos" : "neg");
function el(tag,attrs,txt){
  const n = document.createElementNS(SVGNS,tag);
  for(const k in attrs) n.setAttribute(k,attrs[k]);
  if(txt!=null) n.textContent = txt;
  return n;
}
function svg(w,h){
  const s = el("svg",{viewBox:`0 0 ${w} ${h}`,class:"chart",
    preserveAspectRatio:"xMidYMid meet"});
  s.style.height = h+"px"; s.style.maxWidth = "100%";
  return s;
}

/* ---- tooltip ---- */
const tip = $("#tip");
function showTip(e,label,value,extra){
  tip.innerHTML = `<div class="t">${label}</div><div class="v">${value}</div>`
    + (extra?`<div style="color:var(--ink-2);margin-top:3px">${extra}</div>`:"");
  tip.style.opacity = 1;
  const r = tip.getBoundingClientRect();
  let x = e.clientX + 13, y = e.clientY - r.height - 9;
  if(x + r.width > innerWidth - 8) x = e.clientX - r.width - 13;
  if(y < 8) y = e.clientY + 15;
  tip.style.left = x+"px"; tip.style.top = y+"px";
}
const hideTip = () => { tip.style.opacity = 0; };
function hoverable(node,label,value,extra){
  node.style.cursor = "crosshair";
  node.addEventListener("pointermove", e => showTip(e,label,value,extra));
  node.addEventListener("pointerleave", hideTip);
}

/* ---- render one ticker ---- */
function render(D){
const P = D.profile, S = D.score;
$("#tkr").textContent = D.ticker;
$("#asof").textContent = "fundamental tear sheet · generated " + D.generated;
$("#prof").innerHTML = `<b>${P.sector||"—"}</b> · ${P.industry||"—"}`
  + (P.ceo?` · ${P.ceo}`:"")
  + (P.employees?` · ${P.employees.toLocaleString()} employees`:"");
$("#score").innerHTML = S.score==null ? "n/a"
  : Math.round(S.score) + "<small>/100</small>";
$("#band").textContent = S.band;
$("#band").dataset.b = S.band;

const facts = [
  ["price", P.price==null?"n/a":"$"+P.price.toFixed(2)],
  ["market cap", money(P.market_cap)],
  ["trailing p/e", f1(D.valuation?.pe?.current)],
  ["p/e pctile", ord(D.valuation?.pe?.percentile)],
  ["p/s", f1(D.valuation?.ps?.current)],
  ["52-week", (P.low_52!=null&&P.high_52!=null)
    ? P.low_52.toFixed(0)+"–"+P.high_52.toFixed(0) : "n/a"],
  ["market beta", f1(D.attribution?.beta_market_latest,2)],
  ["sector proxy", D.attribution?.peer || "none"],
];
$("#facts").innerHTML = facts.map(([k,v]) =>
  `<div class="fact"><dt>${k}</dt><dd>${v}</dd></div>`).join("");

/* ---- weight table ---- */
$("#wt").innerHTML = S.contributions.map(c => {
  const has = c.score!=null;
  return `<div class="wt-row">
    <span class="nm">${c.bucket}</span>
    <span class="wq">w ${c.weight.toFixed(2)}</span>
    <span class="track">${has?`<i style="width:${c.score.toFixed(1)}%"></i>`:""}</span>
    <span class="sc ${has?"":"na"}">${has?Math.round(c.score):"n/a"}</span>
  </div>`;
}).join("") + `<div class="wt-row" style="border-top:1px solid var(--border-strong)">
    <span class="nm" style="font-family:var(--display)">composite</span>
    <span class="wq cov">${(S.weight_coverage*100).toFixed(0)}% wt</span>
    <span class="track"><i style="width:${(S.score||0).toFixed(1)}%"></i></span>
    <span class="sc">${S.score==null?"n/a":Math.round(S.score)}</span>
  </div>`;

/* ---- bucket metrics ---- */
const rows = [];
for(const b in D.buckets){
  for(const m of D.buckets[b].metrics){
    rows.push(`<div class="m ${m.raw==null?"off":""}">
      <span class="lb">${m.label}</span>
      <span class="vl">${m.raw==null?"no data"
        :(m.unit==="x"?m.raw.toFixed(2)+"×"
         :m.unit==="pct"?ord(m.raw)
         :m.unit===""?m.raw.toFixed(2)
         :m.raw.toFixed(1)+m.unit)}${m.score!=null
        ?`<em>${Math.round(m.score)}</em>`:""}</span></div>`);
  }
}
$("#mgrid").innerHTML = rows.join("");

/* ---- attribution ---- */
const WK = [["market","--c-market","Market beta"],
            ["sector","--c-sector","Sector excess"],
            ["own","--c-own","Own name"]];
$("#attrLegend").innerHTML = WK.map(([k,v,l]) =>
  `<span><i style="background:var(${v})"></i>${l}</span>`).join("")
  + `<span style="color:var(--ink-3)">one shared scale across all windows</span>`;

const wins = D.attribution.windows || {};
const order = ["5d","1m","3m","1y"].filter(k => wins[k]);
// Scale on the three DRAWN components only. Including the window total
// wastes the axis whenever the total dwarfs its parts — AMD's 1y total is
// +279% against components of 78-108pp, which squashed every bar on the chart.
let dom = 0;
for(const k of order){
  const w = wins[k];
  dom = Math.max(dom, Math.abs(w.market_pct), Math.abs(w.sector_pct),
                 Math.abs(w.idio_pct));
}
dom = Math.max(dom*1.18, 2);

const host = $("#attrChart");
host.replaceChildren();
for(const k of order){
  const w = wins[k];
  const box = document.createElement("div");
  box.className = "win";
  const tc = cls(w.total_pct);
  box.innerHTML = `<div class="win-hd">
      <span class="lab">${k}</span>
      <span class="tot ${tc}">${pc(w.total_pct)}</span>
      <span class="vd">${w.verdict}</span>
    </div>`;

  const W = 700, ROW = 17, PAD = 9;
  const H = PAD*2 + ROW*3;
  const s = svg(W,H);
  const LBL = 120, RGT = 58;
  const mid = LBL + (W-LBL-RGT)/2;
  const half = (W-LBL-RGT)/2;
  const x = v => mid + (v/dom)*half;

  s.appendChild(el("line",{x1:mid,x2:mid,y1:2,y2:H-2,class:"axis"}));
  const vals = [["market",w.market_pct],["sector",w.sector_pct],["own",w.idio_pct]];
  vals.forEach(([key,v],i) => {
    const y = PAD + i*ROW, h = 10;
    const col = `var(--c-${key})`;
    const x0 = Math.min(mid,x(v)), wd = Math.max(Math.abs(x(v)-mid),1.2);
    const g = el("g",{});
    const r = el("rect",{x:x0,y:y,width:wd,height:h,fill:col,
      rx:2.5,ry:2.5});
    g.appendChild(r);
    const lab = WK.find(a => a[0]===key)[2];
    g.appendChild(el("text",{x:LBL-10,y:y+h-1.5,"text-anchor":"end"},lab));
    // Place the value outside the bar end, but flip it inside when that would
    // run into the row label or off the right edge. A long bar (NVDA's -34.3pp
    // own-name term over 1y) otherwise prints its value straight through
    // "Own name". The halo keeps it legible whichever side it lands on.
    const txt = sgn(v)+"pp", wEst = txt.length*6.0;
    let tx = v>=0 ? x(v)+6 : x(v)-6, anchor = v>=0 ? "start" : "end";
    if(v>=0 && tx+wEst > W-4){ tx = x(v)-6; anchor = "end"; }
    if(v<0  && tx-wEst < LBL+6){ tx = x(v)+6; anchor = "start"; }
    g.appendChild(el("text",{x:tx,y:y+h-1.5,"text-anchor":anchor,class:"val",
      "paint-order":"stroke",stroke:"var(--surface)","stroke-width":3,
      "stroke-linejoin":"round"}, txt));
    hoverable(g, `${k} · ${lab}`, sgn(v)+" pp",
      key==="own" ? "residual after market and sector" : null);
    s.appendChild(g);
  });
  box.appendChild(s);
  host.appendChild(box);
}

/* attribution table view (secondary encoding for the CVD floor band) */
$("#attrTable").innerHTML = `<table><thead><tr>
  <th>Window</th><th>Total</th><th>Market</th><th>Sector</th><th>Own name</th>
  <th>Beta mkt</th><th>R&sup2;</th><th>Reading</th></tr></thead><tbody>`
  + order.map(k => { const w = wins[k]; return `<tr>
      <td>${k}</td>
      <td class="n ${cls(w.total_pct)}">${pc(w.total_pct)}</td>
      <td class="n">${sgn(w.market_pct)}</td>
      <td class="n">${sgn(w.sector_pct)}</td>
      <td class="n">${sgn(w.idio_pct)}</td>
      <td class="n">${f1(w.beta_market_mean,2)}</td>
      <td class="n">${f1(w.r2_mean,2)}</td>
      <td class="cause">${w.verdict}</td></tr>`; }).join("")
  + `</tbody></table>`;
applyToggle();

/* ---- event log ---- */
const ev = D.attribution.events || [];
$("#events").innerHTML = !ev.length
  ? `<table><tbody><tr><td class="cause">No session cleared the 2&sigma; bar.</td></tr></tbody></table>`
  : `<table><thead><tr><th>Date</th><th>Move</th><th>Own name</th><th>z</th>
      <th>Probable cause</th></tr></thead><tbody>`
    + ev.slice(0,14).map(e => `<tr>
        <td class="n">${e.date}</td>
        <td class="n ${cls(e.move_pct)}">${pc(e.move_pct)}</td>
        <td class="n ${cls(e.idio_pct)}">${pc(e.idio_pct)}</td>
        <td class="n">${sgn(e.z,1)}</td>
        <td class="cause">${e.cause
          ? `<span class="tag ${e.cause_kind==="earnings"?"e":""}">${e.cause_kind}</span> ${e.cause}`
          : `<span style="color:var(--ink-3)">no candidate in the news window</span>`}</td>
      </tr>`).join("") + `</tbody></table>`;

/* ---- reported history ---- */
const rev = D.revenue_history || [];
$("#revCap").textContent = `Quarterly revenue, $B · ${rev.length} reported quarters`;
(function(){
  $("#revChart").replaceChildren();
  if(!rev.length) return;
  const W = 700, H = 150, L = 42, R = 8, T = 10, B = 26;
  const s = svg(W,H);
  const max = Math.max(...rev.map(r => r.revenue))/1e9;
  const bw = (W-L-R)/rev.length;
  const y = v => H-B-(v/max)*(H-T-B);
  for(let i=0;i<=4;i++){
    const v = max*i/4, yy = y(v);
    s.appendChild(el("line",{x1:L,x2:W-R,y1:yy,y2:yy,class:"grid"}));
    s.appendChild(el("text",{x:L-7,y:yy+3.5,"text-anchor":"end"},v.toFixed(0)));
  }
  rev.forEach((r,i) => {
    const v = r.revenue/1e9, h = Math.max((H-B)-y(v),1);
    const g = el("g",{});
    g.appendChild(el("rect",{x:L+i*bw+bw*0.16,y:y(v),width:bw*0.68,height:h,
      fill:"var(--accent)",rx:2.5,ry:2.5}));
    hoverable(g, r.label, "$"+v.toFixed(1)+"B",
      r.revenue_yoy!=null ? pc(r.revenue_yoy)+" YoY" : null);
    s.appendChild(g);
    if(i%4===0 || i===rev.length-1)
      s.appendChild(el("text",{x:L+i*bw+bw/2,y:H-9,"text-anchor":"middle"},
        r.label.replace("FY","")));
  });
  s.appendChild(el("line",{x1:L,x2:W-R,y1:H-B,y2:H-B,class:"axis"}));
  $("#revChart").appendChild(s);
})();

(function(){
  $("#mgnChart").replaceChildren();
  if(!rev.length) return;
  const W = 700, H = 118, L = 42, R = 8, T = 10, B = 22;
  const s = svg(W,H);
  const vs = rev.map(r => r.net_margin).filter(v => v!=null);
  const max = Math.max(...vs, 10), min = Math.min(...vs, 0);
  const bw = (W-L-R)/rev.length;
  const y = v => H-B-((v-min)/(max-min))*(H-T-B);
  [min,(min+max)/2,max].forEach(v => {
    const yy = y(v);
    s.appendChild(el("line",{x1:L,x2:W-R,y1:yy,y2:yy,class:"grid"}));
    s.appendChild(el("text",{x:L-7,y:yy+3.5,"text-anchor":"end"},v.toFixed(0)+"%"));
  });
  let d = "";
  rev.forEach((r,i) => {
    if(r.net_margin==null) return;
    const px = L+i*bw+bw/2;
    d += (d?" L":"M") + px + " " + y(r.net_margin);
  });
  s.appendChild(el("path",{d:d,fill:"none",stroke:"var(--c-own)","stroke-width":2,
    "stroke-linejoin":"round","stroke-linecap":"round"}));
  rev.forEach((r,i) => {
    if(r.net_margin==null) return;
    const px = L+i*bw+bw/2, py = y(r.net_margin);
    const c = el("circle",{cx:px,cy:py,r:i===rev.length-1?4:2.6,
      fill:"var(--c-own)",stroke:"var(--surface)","stroke-width":2});
    hoverable(c, r.label, r.net_margin.toFixed(1)+"% net margin",
      r.gross_margin!=null?r.gross_margin.toFixed(1)+"% gross":null);
    s.appendChild(c);
  });
  const last = rev[rev.length-1];
  if(last.net_margin!=null)
    s.appendChild(el("text",{x:W-R-2,y:y(last.net_margin)-9,"text-anchor":"end",
      class:"big"}, last.net_margin.toFixed(1)+"%"));
  s.appendChild(el("line",{x1:L,x2:W-R,y1:H-B,y2:H-B,class:"axis"}));
  $("#mgnChart").appendChild(s);
})();

/* ---- valuation ---- */
const V = D.valuation || {};
const mh = D.multiple_history || [];
$("#peCap").textContent = V.pe && V.pe.available
  ? `Trailing P/E, log scale · ${V.pe.start} to ${V.pe.end} · dashed lines mark the 10th, 50th and 90th percentile`
  : "No reconstructed P/E history available";
(function(){
  $("#peChart").replaceChildren();
  const pts = mh.filter(p => p.pe!=null && p.pe>0);
  if(pts.length < 12 || !V.pe?.available) return;
  const W = 700, H = 190, L = 42, R = 46, T = 12, B = 24;
  const s = svg(W,H);
  const lo = Math.min(...pts.map(p => p.pe)), hi = Math.max(...pts.map(p => p.pe));
  const ly = v => Math.log10(v);
  const y = v => H-B-((ly(v)-ly(lo))/(ly(hi)-ly(lo)))*(H-T-B);
  const x = i => L + (i/(pts.length-1))*(W-L-R);

  const ticks = [];
  for(let e=Math.floor(ly(lo)); e<=Math.ceil(ly(hi)); e++)
    for(const m of [1,2,5]){ const v = m*Math.pow(10,e);
      if(v>=lo && v<=hi) ticks.push(v); }
  ticks.forEach(v => {
    s.appendChild(el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),class:"grid"}));
    s.appendChild(el("text",{x:L-7,y:y(v)+3.5,"text-anchor":"end"},v.toFixed(0)));
  });
  [["p10",V.pe.p10],["median",V.pe.median],["p90",V.pe.p90]].forEach(([nm,v]) => {
    if(v==null||v<lo||v>hi) return;
    s.appendChild(el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),
      stroke:"var(--border-strong)","stroke-width":1,"stroke-dasharray":"3 3"}));
    s.appendChild(el("text",{x:W-R+5,y:y(v)+3.5},nm));
  });
  let d = "";
  pts.forEach((p,i) => { d += (d?" L":"M") + x(i) + " " + y(p.pe); });
  s.appendChild(el("path",{d:d,fill:"none",stroke:"var(--c-market)","stroke-width":2,
    "stroke-linejoin":"round"}));
  const li = pts.length-1;
  s.appendChild(el("circle",{cx:x(li),cy:y(pts[li].pe),r:4.5,fill:"var(--c-market)",
    stroke:"var(--surface)","stroke-width":2}));
  s.appendChild(el("text",{x:x(li)-6,y:y(pts[li].pe)-9,"text-anchor":"end",class:"big"},
    pts[li].pe.toFixed(1)+"×"));
  [0,Math.floor(li/2),li].forEach(i =>
    s.appendChild(el("text",{x:x(i),y:H-8,
      "text-anchor":i===0?"start":i===li?"end":"middle"}, pts[i].date.slice(0,7))));

  const hit = el("rect",{x:L,y:T,width:W-L-R,height:H-T-B,fill:"transparent"});
  const cross = el("line",{x1:L,x2:L,y1:T,y2:H-B,stroke:"var(--border-strong)",
    "stroke-width":1,opacity:0});
  s.appendChild(cross); s.appendChild(hit);
  hit.style.cursor = "crosshair";
  hit.addEventListener("pointermove", e => {
    const bb = s.getBoundingClientRect();
    const rel = (e.clientX-bb.left)/bb.width*W;
    let i = Math.round((rel-L)/(W-L-R)*(pts.length-1));
    i = Math.max(0,Math.min(pts.length-1,i));
    cross.setAttribute("x1",x(i)); cross.setAttribute("x2",x(i));
    cross.setAttribute("opacity",1);
    showTip(e, pts[i].date, pts[i].pe.toFixed(1)+"× P/E",
      "close $"+pts[i].close.toFixed(2)
      + (pts[i].ps!=null?" · "+pts[i].ps.toFixed(1)+"× P/S":""));
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("opacity",0); hideTip(); });
  $("#peChart").appendChild(s);
})();

$("#valGrid").innerHTML = [
  ["Trailing P/E now", f1(V.pe?.current)+"×"],
  ["Its own median", f1(V.pe?.median)+"×"],
  ["Percentile of own history", ord(V.pe?.percentile)],
  ["Range seen", V.pe?.available?f1(V.pe.min)+"–"+f1(V.pe.max)+"×":"n/a"],
  ["Trailing P/S now", f1(V.ps?.current)+"×"],
  ["P/S percentile", ord(V.ps?.percentile)],
  ["Vendor P/B (today only)", f1(V.vendor_pb)+"×"],
  ["Share-count basis", V.shares_basis || "n/a"],
].map(([k,v]) => `<div class="m"><span class="lb">${k}</span>
  <span class="vl">${v}</span></div>`).join("");

/* ---- surprise ---- */
(function(){
  $("#surChart").replaceChildren();
  const es = (D.earnings||[]).filter(e => e.actual!=null && e.surprise_pct!=null);
  if(!es.length) return;
  const W = 700, H = 132, L = 42, R = 8, T = 14, B = 30;
  const s = svg(W,H);
  const mx = Math.max(...es.map(e => Math.abs(e.surprise_pct)), 5)*1.25;
  const bw = (W-L-R)/es.length;
  const y = v => T + (1-(v+mx)/(2*mx))*(H-T-B);
  const zero = y(0);
  [mx,0,-mx].forEach(v => {
    s.appendChild(el("line",{x1:L,x2:W-R,y1:y(v),y2:y(v),
      class: v===0?"axis":"grid"}));
    s.appendChild(el("text",{x:L-7,y:y(v)+3.5,"text-anchor":"end"},sgn(v,0)+"%"));
  });
  es.forEach((e,i) => {
    const v = e.surprise_pct;
    const top = v>=0 ? y(v) : zero, h = Math.max(Math.abs(y(v)-zero),1.2);
    const g = el("g",{});
    g.appendChild(el("rect",{x:L+i*bw+bw*0.2,y:top,width:bw*0.6,height:h,
      fill: v>=0 ? "var(--good)" : "var(--bad)", rx:2.5,ry:2.5}));
    hoverable(g, e.label + " · " + e.report_date,
      sgn(v)+"% surprise",
      "actual "+e.actual.toFixed(2)+" vs est "+e.estimate.toFixed(2));
    s.appendChild(g);
    s.appendChild(el("text",{x:L+i*bw+bw/2,y:v>=0?top-5:top+h+11,
      "text-anchor":"middle",class:"val"}, sgn(v,0)));
    s.appendChild(el("text",{x:L+i*bw+bw/2,y:H-9,"text-anchor":"middle"},
      e.label.replace("FY","")));
  });
  $("#surChart").appendChild(s);
})();

/* ---- news ---- */
const N = D.news || {};
const WEIGHTED = {"buybacks":2,"earnings beats":2,"upgrades":1.5,"contracts":1,
  "dividends":.6,"initiation":.5,"long ideas":.4,"reiteration":.2,
  "price target":.3,"m&a":.3,"short ideas":-.5,"regulations":-.8,
  "short sellers":-.8,"legal":-1,"termination":-1,"offerings":-1.5,
  "downgrades":-1.5,"earnings misses":-2};
$("#topCap").textContent =
  `${N.articles||0} articles over ${N.window_days||0} days · `
  + `${(N.material||[]).length} carried a directional topic · `
  + `net ${sgn(N.density||0,2)} per 10 articles`;
(function(){
  $("#topChart").replaceChildren();
  const tc = N.topic_counts || {};
  const items = Object.keys(tc).filter(k => WEIGHTED[k])
    .map(k => ({k, n:tc[k], w:WEIGHTED[k], signal:tc[k]*WEIGHTED[k]}))
    .sort((a,b) => Math.abs(b.signal)-Math.abs(a.signal)).slice(0,9);
  if(!items.length) return;
  const W = 700, ROW = 22, L = 130, R = 60, T = 6;
  const H = T*2 + items.length*ROW;
  const s = svg(W,H);
  const mx = Math.max(...items.map(i => Math.abs(i.signal)))*1.15;
  const mid = L + (W-L-R)/2, half = (W-L-R)/2;
  const x = v => mid + (v/mx)*half;
  s.appendChild(el("line",{x1:mid,x2:mid,y1:2,y2:H-2,class:"axis"}));
  items.forEach((it,i) => {
    const y = T+i*ROW+4, h = 11;
    const g = el("g",{});
    g.appendChild(el("rect",{x:Math.min(mid,x(it.signal)),y:y,
      width:Math.max(Math.abs(x(it.signal)-mid),1.2),height:h,
      fill: it.signal>=0 ? "var(--good)" : "var(--bad)", rx:2.5,ry:2.5}));
    g.appendChild(el("text",{x:L-10,y:y+h-1.5,"text-anchor":"end"},it.k));
    g.appendChild(el("text",{x:it.signal>=0?x(it.signal)+6:x(it.signal)-6,
      y:y+h-1.5,"text-anchor":it.signal>=0?"start":"end",class:"val"},
      it.n+"× "+sgn(it.w,1)));
    hoverable(g, it.k, it.n+" articles",
      "topic weight "+sgn(it.w,1)+" · contributes "+sgn(it.signal,1));
    s.appendChild(g);
  });
  $("#topChart").appendChild(s);
})();

$("#newsTable").innerHTML = !(N.material||[]).length
  ? `<table><tbody><tr><td class="cause">No article in the window carried a
      directional topic tag.</td></tr></tbody></table>`
  : `<table><thead><tr><th>Date</th><th>Weight</th><th>Topics</th>
      <th>Headline</th></tr></thead><tbody>`
    + N.material.slice(0,12).map(a => `<tr>
        <td class="n">${a.date}</td>
        <td class="n ${cls(a.weight)}">${sgn(a.weight,1)}</td>
        <td class="cause">${a.topics.map(t => `<span class="tag">${t}</span>`).join(" ")}</td>
        <td class="cause">${a.title}</td></tr>`).join("")
    + `</tbody></table>`;

/* ---- flags & limits ---- */
$("#flags").innerHTML = (D.flags||[]).map(f =>
  `<div class="flag" data-l="${f.level}"><span class="dot"></span>
    <span class="lv">${f.level}</span><span>${f.text}</span></div>`).join("")
  || `<div class="flag"><span>Nothing crossed a flag threshold.</span></div>`;
$("#limits").innerHTML = (D.limits||[]).map(l => `<li>${l}</li>`).join("");

const A = D.attribution || {};
$("#foot").innerHTML =
  `Fundamentals and filings via Robinhood MCP · prices via Alpaca `
  + `(split- and dividend-adjusted) · news via Quant Data.<br>`
  + `Attribution over ${A.sessions||0} sessions against ${A.market||"SPY"}`
  + (A.peer?` and ${A.peer}`:"")
  + `, betas re-fitted daily on the prior ${A.estimation_sessions||120} sessions. `
  + `Weights live in <span class="num">score.WEIGHTS</span>; `
  + `anchor tables in <span class="num">factors.ANCHORS</span>.`;
}

/* ---- ticker switcher ---- */
let active = TICKERS.includes(recall()) ? recall() : TICKERS[0];
$("#tickers").innerHTML = TICKERS.map(t =>
  `<button type="button" data-t="${t}">${t}</button>`).join("");
function select(t){
  active = t; remember(t);
  for(const b of $("#tickers").children)
    b.setAttribute("aria-current", String(b.dataset.t === t));
  hideTip();
  render(ALL[t]);
  document.title = t + " Tear Sheet";
}
$("#tickers").addEventListener("click", e => {
  const b = e.target.closest("button[data-t]");
  if(b) select(b.dataset.t);
});
select(active);
})();
</script>
"""


def payload_for(ticker: str) -> dict:
    """Most recent engine payload for `ticker`."""
    found = sorted(OUT.glob(f"{ticker.upper()}_2*.json"))
    if not found:
        raise FileNotFoundError(
            f"no payload for {ticker} in {OUT} — run "
            f"`python -m research.fundamentals {ticker}` first")
    return json.loads(found[-1].read_text())


def build(tickers: list[str] | None = None) -> Path:
    """Render one sheet carrying every ticker, and return the file path.

    Defaults to every ticker in `data/fundamentals/` that has been run through
    the engine. One file and one URL: the page switches between tickers in the
    browser, because it cannot fetch anything. The artifact CSP blocks every
    host, and Robinhood is reachable only from Claude's tool layer regardless —
    so each ticker's payload has to be embedded at build time.
    """
    if tickers is None:
        tickers = sorted(d.name for d in STORE.iterdir()
                         if d.is_dir() and list(OUT.glob(f"{d.name}_2*.json")))
    tickers = [t.upper() for t in tickers]
    if not tickers:
        raise FileNotFoundError(
            f"no built tickers under {STORE} — run `python -m research.fundamentals <T>`")

    payloads = {t: payload_for(t) for t in tickers}
    # `</script>` inside any string field would terminate the data block early.
    blob = json.dumps(payloads).replace("</", "<\\/")
    html = TEMPLATE.replace("__PAYLOAD__", blob)
    OUT.mkdir(parents=True, exist_ok=True)
    out = OUT / "tearsheet.html"
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    path = build(args or None)
    carried = sorted(json.loads(
        path.read_text(encoding="utf-8").split('type="application/json">')[1]
            .split("</script>")[0].replace("<\\/", "</")).keys())
    print(f"{path}  ({path.stat().st_size:,d} bytes)")
    print(f"  carries {len(carried)}: {', '.join(carried)}")
