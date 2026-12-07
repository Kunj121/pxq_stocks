/**
 * Is the sweep edge real? Six tests designed to be able to say no.
 *
 * The decisive one is a matched placebo: for every real trigger, buy the SAME
 * contract shape (same ticker, same moneyness, same DTE, same direction) on 40
 * random dates at least 5 sessions clear of any trigger. If random dates pay the
 * same, the sweep carried no information and we are only measuring what owning
 * ATM options on these names did over this period.
 *
 * Controls are priced two ways:
 *   naive     - at the IV implied by the signal's own fill
 *   vol-adj   - that IV scaled by (realized vol on the control date / realized
 *               vol on the signal date), 20-session trailing
 * The naive version flatters the signal: sweeps print when vol is elevated, so
 * pricing a random-date entry at the signal's IV makes the control too expensive
 * and its return too bad. The vol-adjusted column is the honest one.
 *
 *     python research/sweep_events/build_dashboard_trades.py
 *     python research/sweep_events/dashboard_data.py
 *     node    research/sweep_events/edge_tests.js
 *
 * See EDGE_TESTS.md for the results and what they mean.
 */
'use strict';
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const DASH = path.join(ROOT, 'out', 'dashboard');
global.window = {};
require(path.join(DASH, 'trades.js'));
require(path.join(DASH, 'bars.js'));
const T = global.window.TRADES, B = global.window.BARS;

const N_CTRL = 40;       // random dates per real trigger (higher = less control-draw noise)
const GAP_SESS = 5;       // keep controls clear of any real trigger
const RV_WINDOW = 20;     // sessions of trailing realized vol
const BOOT = 2000;

// ---------------------------------------------------------------- primitives
function ncdf(x){const t=1/(1+0.2316419*Math.abs(x)),d=0.3989423*Math.exp(-x*x/2);
  const p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return x>0?1-p:p;}
function bs(S,K,tau,sig,r){if(tau<=1e-7||sig<=0)return r==='CALL'?Math.max(0,S-K):Math.max(0,K-S);
  const sq=sig*Math.sqrt(tau),d1=(Math.log(S/K)+0.5*sig*sig*tau)/sq,d2=d1-sq;
  return r==='CALL'?S*ncdf(d1)-K*ncdf(d2):K*ncdf(-d2)-S*ncdf(-d1);}
function bsDelta(S,K,tau,sig,r){if(tau<=1e-7||sig<=0)return r==='CALL'?(S>K?1:0):(S<K?-1:0);
  const d1=(Math.log(S/K)+0.5*sig*sig*tau)/(sig*Math.sqrt(tau));return r==='CALL'?ncdf(d1):ncdf(d1)-1;}
const mean=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:0;
const sd=a=>{const m=mean(a);return Math.sqrt(a.reduce((s,x)=>s+(x-m)**2,0)/Math.max(1,a.length-1));};
const med=a=>{const s=[...a].sort((x,y)=>x-y);return s.length?s[Math.floor(s.length/2)]:0;};
const pct=(v,d=1)=>(v>0?'+':'')+(100*v).toFixed(d)+'%';
const lcg=s=>()=>((s=(Math.imul(s,1664525)+1013904223)>>>0)/4294967296);
function lb(a,m){let lo=0,hi=a.length;while(lo<hi){const mid=(lo+hi)>>1;if(a[mid]<m)lo=mid+1;else hi=mid;}return lo;}
function sessionStarts(b){const s=[0];for(let i=1;i<b.t.length;i++)if(b.t[i]-b.t[i-1]>120)s.push(i);return s;}

// trailing realized vol per ticker, indexed by session
const RV={};
for(const tk in B){
  const b=B[tk], st=sessionStarts(b);
  const cl=st.map((s,k)=>b.c[(k+1<st.length?st[k+1]-1:b.t.length-1)]);
  const rv=new Array(cl.length).fill(null);
  for(let i=RV_WINDOW;i<cl.length;i++){
    const r=[]; for(let j=i-RV_WINDOW+1;j<=i;j++) r.push(Math.log(cl[j]/cl[j-1]));
    rv[i]=sd(r)*Math.sqrt(252);
  }
  RV[tk]={st,cl,rv};
}
function sessOf(tk,ts){const b=B[tk],st=RV[tk].st;const i=lb(b.t,ts);let s=0;
  for(let k=0;k<st.length;k++)if(st[k]<=i)s=k;return s;}

// ------------------------------------------------------------- real triggers
// Priced BS-in / intrinsic-out at the vol implied by the real fill, so the
// placebo can be priced identically. entry_iv was implied FROM the fill, so this
// reproduces the real fill by construction (the sanity check below confirms it).
const real=[];
T.forEach(tr=>{
  if(!tr.simulable||tr.entry_iv==null||tr.exit_spot==null)return;
  const b=B[tr.ticker]; if(!b)return;
  const s0=sessOf(tr.ticker,tr.confirm_ts), rv0=RV[tr.ticker].rv[s0];
  const tau=Math.max(0,(tr.expiry_close-tr.confirm_ts))/(60*24*365);
  const entry=bs(tr.confirm_spot,tr.strike,tau,tr.entry_iv,tr.right); if(!(entry>0))return;
  const settle=tr.right==='CALL'?Math.max(0,tr.exit_spot-tr.strike):Math.max(0,tr.strike-tr.exit_spot);
  real.push({tr,ticker:tr.ticker,s0,rv0,iv:tr.entry_iv,K:tr.strike,right:tr.right,
    S0:tr.confirm_spot,tau,entry,settle,ret:settle/entry-1,
    mny:tr.strike/tr.confirm_spot,dteMin:tr.expiry_close-tr.confirm_ts,
    dir:tr.direction,beta:tr.beta,badge:tr.isGoldenSweep===true,
    premium:tr.sweep_premium,absdelta:Math.abs(tr.sweep_delta),realEntry:tr.entry_price,
    week:Math.floor(tr.confirm_ts/(60*24*7)),
    month:new Date(tr.confirm_ts*60000).toISOString().slice(0,7)});
});
const rSig=real.map(r=>r.ret);
console.log(`real triggers priced: ${real.length}`);
console.log(`  BS-entry vs actual fill, median abs diff ${(100*med(real.map(r=>Math.abs(r.entry/r.realEntry-1)))).toFixed(2)}%  (sanity: ~0)`);
console.log(`  mean return held to expiry, gross: ${pct(mean(rSig))}`);
console.log(`  IV(signal) / realized vol(${RV_WINDOW}d): median ${med(real.filter(r=>r.rv0).map(r=>r.iv/r.rv0)).toFixed(2)}`);

// -------------------------------------------- TEST 1: matched placebo
const rnd=lcg(20260924);
const trig={}; real.forEach(r=>(trig[r.ticker]=trig[r.ticker]||[]).push(r.s0));
const ctrlAll=[], pairs=[];
for(const r of real){
  const b=B[r.ticker], st=RV[r.ticker].st, cA=[], cB=[];
  let tries=0;
  while(cA.length<N_CTRL&&tries<N_CTRL*25){
    tries++;
    const si=Math.floor(rnd()*st.length); if(si<RV_WINDOW)continue;
    if((trig[r.ticker]||[]).some(x=>Math.abs(si-x)<=GAP_SESS))continue;
    const i=st[si], t0=b.t[i], tEnd=t0+r.dteMin;
    if(tEnd>b.t[b.t.length-1])continue;
    const j=lb(b.t,tEnd); if(j>=b.t.length)continue;
    const S0=b.c[i], K=S0*r.mny, ST=b.c[Math.max(0,j-1)], tau=r.dteMin/(60*24*365);
    const settle=r.right==='CALL'?Math.max(0,ST-K):Math.max(0,K-ST);
    const eA=bs(S0,K,tau,r.iv,r.right);
    if(eA>0){cA.push(settle/eA-1); ctrlAll.push(settle/eA-1);}
    const rvC=RV[r.ticker].rv[si];
    if(rvC&&r.rv0){const eB=bs(S0,K,tau,Math.max(0.05,r.iv*(rvC/r.rv0)),r.right);
      if(eB>0)cB.push(settle/eB-1);}
  }
  if(cA.length) pairs.push({r,dNaive:r.ret-mean(cA),dVol:cB.length?r.ret-mean(cB):null});
}
const volPairs=pairs.filter(p=>p.dVol!=null);
console.log('\n=== TEST 1 - matched placebo (same contract shape, random dates) ===');
console.log(`  signal   n=${rSig.length}  mean ${pct(mean(rSig))}  median ${pct(med(rSig))}  win ${(100*rSig.filter(x=>x>0).length/rSig.length).toFixed(0)}%`);
console.log(`  placebo  n=${ctrlAll.length}  mean ${pct(mean(ctrlAll))}  median ${pct(med(ctrlAll))}  win ${(100*ctrlAll.filter(x=>x>0).length/ctrlAll.length).toFixed(0)}%`);
function rep(label,set,key){
  if(set.length<20){console.log(`  ${label.padEnd(34)} n=${String(set.length).padStart(4)}  (too few)`);return null;}
  const v=set.map(x=>x[key]), se=sd(v)/Math.sqrt(v.length);
  console.log(`  ${label.padEnd(34)} n=${String(v.length).padStart(4)}  diff ${pct(mean(v)).padStart(8)}  t=${(mean(v)/se).toFixed(2).padStart(6)}`);
  return {m:mean(v),se};
}
console.log('  paired difference (signal minus its own placebos):');
rep('naive (control at signal IV)',pairs,'dNaive');
rep('vol-regime adjusted',volPairs,'dVol');

// ------------------------------- TEST 2: how many independent bets is this?
function clusterBoot(items,keyFn,valFn,seed=7){
  const g={}; items.forEach(x=>{(g[keyFn(x)]=g[keyFn(x)]||[]).push(valFn(x));});
  const keys=Object.keys(g), r2=lcg(seed), out=[];
  for(let b=0;b<BOOT;b++){const v=[];for(let i=0;i<keys.length;i++)v.push(...g[keys[(r2()*keys.length)|0]]);out.push(mean(v));}
  out.sort((a,b)=>a-b);
  return {n:keys.length,lo:out[Math.floor(BOOT*0.025)],hi:out[Math.floor(BOOT*0.975)]};
}
function cl(label,items,keyFn,valFn){
  const c=clusterBoot(items,keyFn,valFn);
  console.log(`  ${label.padEnd(34)} clusters=${String(c.n).padStart(4)}  95% CI [${pct(c.lo)}, ${pct(c.hi)}]`);
}
console.log('\n=== TEST 2 - how many independent bets is this really? ===');
const seIid=sd(rSig)/Math.sqrt(rSig.length);
console.log(`  naive iid on raw returns           n=${rSig.length}  95% CI [${pct(mean(rSig)-1.96*seIid)}, ${pct(mean(rSig)+1.96*seIid)}]`);
cl('raw returns, by ticker',real,r=>r.ticker,r=>r.ret);
cl('raw returns, by week',real,r=>r.week,r=>r.ret);
cl('raw returns, by ticker x week',real,r=>r.ticker+'|'+r.week,r=>r.ret);
cl('vol-adj paired, by ticker',volPairs,x=>x.r.ticker,x=>x.dVol);
cl('vol-adj paired, by ticker x week',volPairs,x=>x.r.ticker+'|'+x.r.week,x=>x.dVol);

// --------------------------------------- TEST 3: is it just market beta?
console.log('\n=== TEST 3 - does it survive hedging out the market? ===');
const S=B.SPY, sst=sessionStarts(S);
const closes=sst.map((s,k)=>k+1<sst.length?sst[k+1]-1:S.t.length-1);
let cum=0,prevSh=0,prevSpy=null;
const optPnL=real.reduce((a,r)=>a+(r.settle-r.entry)*100,0);
const withBeta=real.filter(r=>r.beta!=null&&!isNaN(r.beta));
for(const ci of closes){
  const now=S.t[ci], spy=S.c[ci];
  if(prevSpy!==null)cum+=prevSh*(spy-prevSpy);
  let e=0;
  for(const r of withBeta){
    const b=B[r.ticker];
    if(now<r.tr.confirm_ts||now>r.tr.expiry_close)continue;
    const j=Math.min(lb(b.t,now),b.t.length-1);
    const tau=Math.max(0,(r.tr.expiry_close-now))/(60*24*365);
    e+=r.beta*bsDelta(b.c[j],r.K,tau,r.iv,r.right)*100*b.c[j];
  }
  prevSh=spy>0?-e/spy:0; prevSpy=spy;
}
console.log(`  unhedged option P&L (1 contract each): $${optPnL.toFixed(0)}`);
console.log(`  SPY hedge leg:                        $${cum.toFixed(0)}`);
console.log(`  beta-neutral residual:                $${(optPnL+cum).toFixed(0)}  (${pct((optPnL+cum)/Math.abs(optPnL||1),0)} of gross)`);

// ------------------------------------- TEST 4: slices it ought to survive
console.log('\n=== TEST 4 - does it hold up in the slices it should? ===');
function slice(label,items){
  if(items.length<20){console.log(`  ${label.padEnd(24)} n=${String(items.length).padStart(4)}  (too few)`);return;}
  const v=items.map(x=>x.ret), se=sd(v)/Math.sqrt(v.length);
  console.log(`  ${label.padEnd(24)} n=${String(v.length).padStart(4)}  mean ${pct(mean(v)).padStart(8)}  t=${(mean(v)/se).toFixed(2).padStart(6)}`);
}
slice('BULL',real.filter(r=>r.dir==='BULL'));
slice('BEAR',real.filter(r=>r.dir==='BEAR'));
console.log('  -- dose-response: does a bigger sweep pay more? --');
const pq=[...real].sort((a,b)=>a.premium-b.premium);
for(let q=0;q<4;q++) slice(`premium Q${q+1}`,pq.slice(Math.floor(q*pq.length/4),Math.floor((q+1)*pq.length/4)));
const dq=[...real].sort((a,b)=>a.absdelta-b.absdelta);
for(let q=0;q<4;q++) slice(`|delta| Q${q+1}`,dq.slice(Math.floor(q*dq.length/4),Math.floor((q+1)*dq.length/4)));
console.log('  -- by month --');
const months={}; real.forEach(r=>(months[r.month]=months[r.month]||[]).push(r));
Object.keys(months).sort().forEach(m=>slice(m,months[m]));

// ----------------------------------------------- TEST 5: concentration
console.log('\n=== TEST 5 - concentration ===');
const byTk={}; real.forEach(r=>{byTk[r.ticker]=(byTk[r.ticker]||0)+(r.settle-r.entry)*100;});
const tot=Object.values(byTk).reduce((a,b)=>a+b,0);
const top=Object.entries(byTk).sort((a,b)=>b[1]-a[1]);
console.log(`  total $${tot.toFixed(0)} across ${top.length} tickers`);
console.log(`  top 3:  ${top.slice(0,3).map(([k,v])=>`${k} $${v.toFixed(0)}`).join(', ')}  = ${(100*top.slice(0,3).reduce((a,x)=>a+x[1],0)/tot).toFixed(0)}% of total`);
console.log(`  top 10: ${(100*top.slice(0,10).reduce((a,x)=>a+x[1],0)/tot).toFixed(0)}% of total`);
const T3=top.slice(0,3).map(x=>x[0]);
slice('excluding top 3 names',real.filter(r=>!T3.includes(r.ticker)));
console.log('  paired difference with the concentration removed:');
rep('vol-adj, excluding MU',volPairs.filter(x=>x.r.ticker!=='MU'),'dVol');
rep('vol-adj, excluding top 3',volPairs.filter(x=>!T3.includes(x.r.ticker)),'dVol');
rep('vol-adj, BULL',volPairs.filter(x=>x.r.dir==='BULL'),'dVol');
rep('vol-adj, BEAR',volPairs.filter(x=>x.r.dir==='BEAR'),'dVol');
cl('vol-adj ex-MU, by ticker',volPairs.filter(x=>x.r.ticker!=='MU'),x=>x.r.ticker,x=>x.dVol);

// ------------------------------------------- TEST 6: label permutation
console.log('\n=== TEST 6 - permutation: shuffle the direction labels ===');
const permRnd=lcg(99), perms=[];
const flipped=real.map(r=>{
  const right=r.right==='CALL'?'PUT':'CALL';
  const entry=bs(r.S0,r.K,r.tau,r.iv,right); if(!(entry>0))return null;
  const settle=right==='CALL'?Math.max(0,r.tr.exit_spot-r.K):Math.max(0,r.K-r.tr.exit_spot);
  return settle/entry-1;});
for(let p=0;p<BOOT;p++){
  const v=[]; for(let i=0;i<real.length;i++) v.push(permRnd()<0.5?real[i].ret:(flipped[i]??real[i].ret));
  perms.push(mean(v));
}
perms.sort((a,b)=>a-b);
const obs=mean(rSig), pctl=100*perms.filter(x=>x<obs).length/perms.length;
console.log(`  observed mean ${pct(obs)} sits at the ${pctl.toFixed(1)}th percentile of ${BOOT} random-direction books`);
console.log(`  random-direction book: mean ${pct(mean(perms))}  5th ${pct(perms[Math.floor(BOOT*0.05)])}  95th ${pct(perms[Math.floor(BOOT*0.95)])}`);
console.log(`  one-sided p = ${((100-pctl)/100).toFixed(3)}`);
