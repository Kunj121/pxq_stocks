/**
 * Do golden (badge ∩ ISO) sweeps mark JUMPS?
 *
 * jump_sweeps.md §6 answered "no" for the trigger set as a whole — 12.8% of signal
 * windows reach a 20% favourable move within ten sessions against 12.7% at random,
 * on 305 filled triggers. It never isolated the vendor badge, and a fixed 20%
 * threshold means different things on a 90-vol name and a 25-vol one.
 *
 * This re-asks it on the current ~1,100-trade log, with the badge split, three ways:
 *   1. vol-standardised tails  - P(move >= k sigma), sigma from the name's own
 *                                trailing vol scaled to the horizon
 *   2. sign-agnostic           - |move|, since a jump hypothesis need not call the
 *                                direction
 *   3. priced                  - realised vol vs the IV paid, and an ATM straddle:
 *                                the tradeable form of "a jump is coming"
 *
 * CONTROL DESIGN — the thing that makes or breaks this test.
 * The obvious design (random sessions on the same ticker, kept clear of any signal)
 * collapses here: sweeps are dense on the names that matter. NVDA has 224 sessions,
 * 82 of them signal sessions, and only 9 that sit >=5 sessions from every signal;
 * MU has 10, TSLA 17. Drawing 40 "random" windows from 9 candidates samples the same
 * handful of quiet periods over and over, and those quiet periods are systematically
 * unlike the rest of the tape.
 *
 * So the control here is UNCONDITIONAL: every session on the same ticker, measured in
 * the same direction, as the benchmark that signal sessions must beat. Overlap with
 * signal windows is left in on purpose — it biases *against* finding an effect (a
 * session one day after a signal inherits most of the same forward window), which is
 * the conservative direction. GAP is reported at 0 and 5 so the sensitivity is visible.
 *
 * Everything is aggregated per (ticker, direction) and averaged across tickers, then
 * bootstrapped by ticker, because NVDA/MU/TSLA alone are a third of the log.
 *
 *     node research/sweep_events/jump_tests.js
 */
'use strict';
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const DASH = path.join(ROOT, 'out', 'dashboard');
global.window = {};
require(path.join(DASH, 'trades.js'));
require(path.join(DASH, 'bars.js'));
const T = global.window.TRADES, B = global.window.BARS;

const RV_WINDOW = 20, HORIZON = 10, BOOT = 2000;
const GAPS = [0, 5];            // sessions of separation required of a control

function ncdf(x){const t=1/(1+0.2316419*Math.abs(x)),d=0.3989423*Math.exp(-x*x/2);
  const p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return x>0?1-p:p;}
function bs(S,K,tau,sig,r){if(tau<=1e-7||sig<=0)return r==='CALL'?Math.max(0,S-K):Math.max(0,K-S);
  const sq=sig*Math.sqrt(tau),d1=(Math.log(S/K)+0.5*sig*sig*tau)/sq,d2=d1-sq;
  return r==='CALL'?S*ncdf(d1)-K*ncdf(d2):K*ncdf(-d2)-S*ncdf(-d1);}
const mean=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:0;
const sd=a=>{const m=mean(a);return Math.sqrt(a.reduce((s,x)=>s+(x-m)**2,0)/Math.max(1,a.length-1));};
const pct=(v,d=1)=>(v>0?'+':'')+(100*v).toFixed(d)+'%';
const p0=v=>(100*v).toFixed(1)+'%';
const lcg=s=>()=>((s=(Math.imul(s,1664525)+1013904223)>>>0)/4294967296);
function lb(a,m){let lo=0,hi=a.length;while(lo<hi){const mid=(lo+hi)>>1;if(a[mid]<m)lo=mid+1;else hi=mid;}return lo;}
function sessionStarts(b){const s=[0];for(let i=1;i<b.t.length;i++)if(b.t[i]-b.t[i-1]>120)s.push(i);return s;}

const D={};
for(const tk in B){
  const b=B[tk], st=sessionStarts(b);
  const cl=st.map((s,k)=>b.c[(k+1<st.length?st[k+1]-1:b.t.length-1)]);
  const rv=new Array(cl.length).fill(null);
  for(let i=RV_WINDOW;i<cl.length;i++){
    const r=[];for(let j=i-RV_WINDOW+1;j<=i;j++)r.push(Math.log(cl[j]/cl[j-1]));
    rv[i]=sd(r)*Math.sqrt(252);
  }
  D[tk]={st,cl,rv,b};
}
function sessOf(tk,ts){const st=D[tk].st,b=D[tk].b;const i=lb(b.t,ts);let s=0;
  for(let k=0;k<st.length;k++)if(st[k]<=i)s=k;return s;}

/** Forward window from session s0, measured on daily closes. */
function win(tk,s0,dirSign,iv){
  const d=D[tk];
  if(s0<RV_WINDOW||s0+HORIZON>=d.cl.length) return null;
  const rv=d.rv[s0]; if(!rv) return null;
  const S0=d.cl[s0];
  let up=0,dn=0;
  for(let k=1;k<=HORIZON;k++){const r=d.cl[s0+k]/S0-1; if(r>up)up=r; if(r<dn)dn=r;}
  const fav=dirSign>0?up:-dn, absMax=Math.max(up,-dn);
  const sigma=rv*Math.sqrt(HORIZON/252);
  const rr=[];for(let k=1;k<=HORIZON;k++)rr.push(Math.log(d.cl[s0+k]/d.cl[s0+k-1]));
  const rvReal=sd(rr)*Math.sqrt(252);
  const K=S0, tau=HORIZON/252;
  // Priced at the window's OWN trailing vol, for signal and control alike, so the
  // straddle comparison is apples-to-apples and needs no vendor IV for controls.
  // `ivEdgePaid` additionally scores the signal against the vol it actually paid.
  const cost=bs(S0,K,tau,rv,'CALL')+bs(S0,K,tau,rv,'PUT');
  return {fav,absMax,end:dirSign*(d.cl[s0+HORIZON]/S0-1),sigma,rvTrail:rv,rvReal,
    favSig:fav/sigma,absSig:absMax/sigma,
    straddle:cost>0?Math.abs(d.cl[s0+HORIZON]-K)/cost-1:null,
    ivEdge:rvReal-rv,
    ivEdgePaid:iv!=null?rvReal-iv:null};
}

// -------------------------------------------------------------- signal set
const sig=[];
T.forEach(tr=>{
  if(!tr.simulable||tr.entry_iv==null||!D[tr.ticker])return;
  const s0=sessOf(tr.ticker,tr.confirm_ts);
  const dirSign=tr.direction==='BULL'?1:-1;
  const w=win(tr.ticker,s0,dirSign,tr.entry_iv); if(!w)return;
  sig.push({ticker:tr.ticker,s0,dirSign,dir:tr.direction,iv:tr.entry_iv,
    badge:tr.isGoldenSweep===true,...w});
});
const nB=sig.filter(s=>s.badge).length;
console.log(`signals with a ${HORIZON}-session forward window: ${sig.length}  (badged ${nB}, unbadged ${sig.length-nB})`);

// control pool: every session on the same ticker, same direction, at each GAP
const sigSess={};
sig.forEach(s=>{const k=s.ticker+'|'+s.dirSign;(sigSess[k]=sigSess[k]||new Set()).add(s.s0);});
function controls(ticker,dirSign,iv,gap){
  const d=D[ticker], key=ticker+'|'+dirSign, ss=sigSess[key]||new Set(), out=[];
  for(let c=RV_WINDOW;c+HORIZON<d.cl.length;c++){
    if(gap===0){ if(ss.has(c)) continue; }
    else { let near=false; for(const x of ss) if(Math.abs(c-x)<=gap){near=true;break;} if(near) continue; }
    const w=win(ticker,c,dirSign,null);
    if(w) out.push(w);
  }
  return out;
}

/**
 * Aggregate per (ticker, direction): mean of signal windows vs mean of control
 * windows, then average those cell-level differences across cells, bootstrapped
 * by ticker. One dense name cannot dominate.
 */
function cells(set,gap,valFn){
  const g={};
  set.forEach(s=>{const k=s.ticker+'|'+s.dirSign;(g[k]=g[k]||[]).push(s);});
  const out=[];
  for(const k in g){
    const [ticker,ds]=k.split('|'), dirSign=+ds, members=g[k];
    const sv=members.map(valFn).filter(v=>v!=null&&!isNaN(v));
    if(!sv.length) continue;
    const ctrl=controls(ticker,dirSign,mean(members.map(m=>m.iv)),gap);
    const cv=ctrl.map(valFn).filter(v=>v!=null&&!isNaN(v));
    if(cv.length<10) continue;
    out.push({ticker,dirSign,nSig:sv.length,nCtrl:cv.length,s:mean(sv),c:mean(cv),d:mean(sv)-mean(cv)});
  }
  return out;
}
function report(label,set,gap,valFn,fmt=pct){
  const cs=cells(set,gap,valFn);
  if(cs.length<10){console.log(`  ${label.padEnd(26)} (only ${cs.length} cells)`);return;}
  const ds=cs.map(c=>c.d), se=sd(ds)/Math.sqrt(ds.length);
  const byTk={}; cs.forEach(c=>{(byTk[c.ticker]=byTk[c.ticker]||[]).push(c.d);});
  const keys=Object.keys(byTk), r=lcg(11), boot=[];
  for(let b=0;b<BOOT;b++){const v=[];for(let i=0;i<keys.length;i++)v.push(...byTk[keys[(r()*keys.length)|0]]);boot.push(mean(v));}
  boot.sort((a,b)=>a-b);
  console.log(`  ${label.padEnd(26)} cells=${String(cs.length).padStart(3)}`
    + `  signal ${fmt(mean(cs.map(c=>c.s))).padStart(8)}`
    + `  all-sessions ${fmt(mean(cs.map(c=>c.c))).padStart(8)}`
    + `  diff ${fmt(mean(ds)).padStart(8)} t=${(mean(ds)/se).toFixed(2).padStart(5)}`
    + `  CI [${fmt(boot[Math.floor(BOOT*0.025)])}, ${fmt(boot[Math.floor(BOOT*0.975)])}]`);
}

const BADGE=sig.filter(s=>s.badge), PLAIN=sig.filter(s=>!s.badge);

for(const gap of GAPS){
  console.log(`\n################  control = all same-ticker sessions, gap ${gap}  ################`);

  console.log(`\n=== 1. Vol-standardised tails (move in units of the name's own ${HORIZON}-session sigma) ===`);
  for(const k of [1,2,3]){
    console.log(` favourable >= ${k} sigma`);
    report('all signals',sig,gap,s=>s.favSig>=k?1:0,p0);
    report('badged (badge n ISO)',BADGE,gap,s=>s.favSig>=k?1:0,p0);
    report('unbadged ISO',PLAIN,gap,s=>s.favSig>=k?1:0,p0);
  }

  console.log(`\n=== 2. Sign-agnostic: a big move in EITHER direction ===`);
  for(const k of [2,3]){
    console.log(` |move| >= ${k} sigma`);
    report('all signals',sig,gap,s=>s.absSig>=k?1:0,p0);
    report('badged',BADGE,gap,s=>s.absSig>=k?1:0,p0);
    report('unbadged',PLAIN,gap,s=>s.absSig>=k?1:0,p0);
  }

  console.log(`\n=== 3. Fixed thresholds (comparable to jump_sweeps.md §6) ===`);
  for(const k of [0.10,0.20]){
    console.log(` favourable >= ${(100*k).toFixed(0)}%`);
    report('all signals',sig,gap,s=>s.fav>=k?1:0,p0);
    report('badged',BADGE,gap,s=>s.fav>=k?1:0,p0);
    report('unbadged',PLAIN,gap,s=>s.fav>=k?1:0,p0);
  }

  console.log(`\n=== 4. Magnitudes ===`);
  report('best favourable move',sig,gap,s=>s.fav);
  report('  badged',BADGE,gap,s=>s.fav);
  report('  unbadged',PLAIN,gap,s=>s.fav);
  report('|move|, sign-agnostic',sig,gap,s=>s.absMax);
  report('  badged',BADGE,gap,s=>s.absMax);
  report('where it ends',sig,gap,s=>s.end);
  report('  badged',BADGE,gap,s=>s.end);

  console.log(`\n=== 5. Priced: was the option cheap for what followed? ===`);
  report('realised - trailing vol',sig,gap,s=>s.ivEdge);
  report('  badged',BADGE,gap,s=>s.ivEdge);
  report('  unbadged',PLAIN,gap,s=>s.ivEdge);
  const paid=v=>v.filter(x=>x!=null);
  const sp=paid(sig.map(s=>s.ivEdgePaid)), bp=paid(BADGE.map(s=>s.ivEdgePaid));
  console.log(`  realised vol minus the IV actually paid (signals only, no control):`
    + ` all ${pct(mean(sp))}  badged ${pct(mean(bp))}`);
  report('ATM straddle return',sig,gap,s=>s.straddle);
  report('  badged',BADGE,gap,s=>s.straddle);
  report('  unbadged',PLAIN,gap,s=>s.straddle);
}

// how thin does the conventional control design get?
console.log('\n=== control-pool diagnostic (why the gap-5 design fails) ===');
const diag=[];
for(const k in sigSess){
  const [tk,ds]=k.split('|'); const d=D[tk]; if(!d) continue;
  const ss=sigSess[k]; let elig=0, tot=0;
  for(let c=RV_WINDOW;c+HORIZON<d.cl.length;c++){tot++;
    let near=false;for(const x of ss)if(Math.abs(c-x)<=5){near=true;break;}
    if(!near)elig++;}
  diag.push({tk,dir:+ds>0?'BULL':'BEAR',nSig:ss.size,tot,elig});
}
diag.sort((a,b)=>b.nSig-a.nSig);
diag.slice(0,8).forEach(x=>console.log(`  ${x.tk.padEnd(6)} ${x.dir}  signal sessions ${String(x.nSig).padStart(3)}`
  +`  of ${String(x.tot).padStart(4)} usable  -> only ${String(x.elig).padStart(3)} survive a +/-5 gap`));
