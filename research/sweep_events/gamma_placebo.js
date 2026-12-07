/**
 * Does the dealer-gamma regime at the print change the sweep's edge?
 *
 * Same matched-placebo design as edge_tests.js / badge_placebo.js: for every real
 * trigger, buy the identical contract shape (ticker, moneyness, DTE, direction) on 40
 * random dates at least 5 sessions clear of any trigger, priced naively at the signal
 * date's IV and — the honest version — scaled to the vol regime on the control's own
 * date. The pairs are built with the same seed, so they are the same pairs.
 *
 * The regime comes from gamma_regime.py (out/dashboard/gamma.js): Quant Data's gamma
 * by strike snapshotted at the trigger minute, reduced to net gamma under the vendor's
 * sign (calls +, puts -) and under a flow-inferred sign, normalised by sigma / $ADV.
 *
 * PRE-REGISTERED CLAIM (one): split the paired set into terciles of flow-signed,
 * normalised net gamma. The bottom tercile (dealers short gamma, hedging amplifies the
 * move) beats its placebos by more than the top tercile does, on the vol-adjusted
 * column. Everything after section A is exploratory and is labelled as such.
 */
'use strict';
const path = require('path');
const ROOT = path.resolve(__dirname, '..', '..');
const DASH = path.join(ROOT, 'out', 'dashboard');
global.window = {};
require(path.join(DASH, 'trades.js'));
require(path.join(DASH, 'bars.js'));
require(path.join(DASH, 'gamma.js'));
const T = global.window.TRADES, B = global.window.BARS, G = global.window.GAMMA;

function ncdf(x){const t=1/(1+0.2316419*Math.abs(x)),d=0.3989423*Math.exp(-x*x/2);
  const p=d*t*(0.3193815+t*(-0.3565638+t*(1.781478+t*(-1.821256+t*1.330274))));return x>0?1-p:p;}
function bs(S,K,tau,sig,r){if(tau<=1e-7||sig<=0)return r==='CALL'?Math.max(0,S-K):Math.max(0,K-S);
  const sq=sig*Math.sqrt(tau),d1=(Math.log(S/K)+0.5*sig*sig*tau)/sq,d2=d1-sq;
  return r==='CALL'?S*ncdf(d1)-K*ncdf(d2):K*ncdf(-d2)-S*ncdf(-d1);}
const mean=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:0;
const sd=a=>{const m=mean(a);return Math.sqrt(a.reduce((s,x)=>s+(x-m)**2,0)/Math.max(1,a.length-1));};
const pct=(v,d=1)=>(v>0?'+':'')+(100*v).toFixed(d)+'%';
const lcg=s=>()=>((s=(Math.imul(s,1664525)+1013904223)>>>0)/4294967296);
function lb(a,m){let lo=0,hi=a.length;while(lo<hi){const mid=(lo+hi)>>1;if(a[mid]<m)lo=mid+1;else hi=mid;}return lo;}
function sessionStarts(b){const s=[0];for(let i=1;i<b.t.length;i++)if(b.t[i]-b.t[i-1]>120)s.push(i);return s;}

const RV={};
for(const tk in B){const b=B[tk],st=sessionStarts(b);
  const cl=st.map((s,k)=>b.c[(k+1<st.length?st[k+1]-1:b.t.length-1)]);
  const rv=new Array(cl.length).fill(null);
  for(let i=20;i<cl.length;i++){const r=[];for(let j=i-19;j<=i;j++)r.push(Math.log(cl[j]/cl[j-1]));rv[i]=sd(r)*Math.sqrt(252);}
  RV[tk]={st,cl,rv};}
function sessOf(tk,ts){const b=B[tk],st=RV[tk].st;const i=lb(b.t,ts);let s=0;
  for(let k=0;k<st.length;k++)if(st[k]<=i)s=k;return s;}

const real=[];
T.forEach(tr=>{
  if(!tr.simulable||tr.entry_iv==null||tr.exit_spot==null)return;
  const b=B[tr.ticker]; if(!b)return;
  const s0=sessOf(tr.ticker,tr.confirm_ts), rv0=RV[tr.ticker].rv[s0]; if(!rv0)return;
  const tau=Math.max(0,(tr.expiry_close-tr.confirm_ts))/(60*24*365);
  const entry=bs(tr.confirm_spot,tr.strike,tau,tr.entry_iv,tr.right); if(!(entry>0))return;
  const settle=tr.right==='CALL'?Math.max(0,tr.exit_spot-tr.strike):Math.max(0,tr.strike-tr.exit_spot);
  real.push({tr,ticker:tr.ticker,s0,rv0,iv:tr.entry_iv,mny:tr.strike/tr.confirm_spot,right:tr.right,
    dteMin:tr.expiry_close-tr.confirm_ts,ret:settle/entry-1,dir:tr.direction,
    g:G[tr.ticker+'|'+tr.entry_ts]||null, premium:tr.sweep_premium,
    week:Math.floor(tr.confirm_ts/(60*24*7))});
});

const rnd=lcg(20260925);
const trig={}; real.forEach(r=>(trig[r.ticker]=trig[r.ticker]||[]).push(r.s0));
const pairs=[];
for(const r of real){
  const b=B[r.ticker], st=RV[r.ticker].st, cA=[], cB=[];
  let tries=0;
  while(cA.length<40&&tries<900){
    tries++;
    const si=Math.floor(rnd()*st.length); if(si<20)continue;
    if((trig[r.ticker]||[]).some(x=>Math.abs(si-x)<=5))continue;
    const i=st[si], t0=b.t[i], tEnd=t0+r.dteMin;
    if(tEnd>b.t[b.t.length-1])continue;
    const j=lb(b.t,tEnd); if(j>=b.t.length)continue;
    const S0=b.c[i], K=S0*r.mny, ST=b.c[Math.max(0,j-1)], tau=r.dteMin/(60*24*365);
    const rvC=RV[r.ticker].rv[si]; if(!rvC)continue;
    const settle=r.right==='CALL'?Math.max(0,ST-K):Math.max(0,K-ST);
    const eA=bs(S0,K,tau,r.iv,r.right);
    const eB=bs(S0,K,tau,Math.max(0.05,r.iv*(rvC/r.rv0)),r.right);
    if(eA>0)cA.push(settle/eA-1);
    if(eB>0)cB.push(settle/eB-1);
  }
  if(cA.length&&cB.length) pairs.push({r,g:r.g,dNaive:r.ret-mean(cA),dVol:r.ret-mean(cB)});
}

const withG=pairs.filter(p=>p.g&&p.g.net_flow!=null);
const withN=withG.filter(p=>p.g.net_flow_norm!=null);
console.log(`matched pairs built: ${pairs.length}; with a gamma profile ${withG.length}; with sigma/ADV ${withN.length}`);
console.log(`flow sign differs from vendor on ${(100*mean(withG.map(p=>p.g.sign_differs?1:0))).toFixed(0)}% of pairs`
  + ` (calls flipped ${(100*mean(withG.map(p=>p.g.s_c===-1?1:0))).toFixed(0)}%, puts flipped ${(100*mean(withG.map(p=>p.g.s_p===1?1:0))).toFixed(0)}%)`);

function terciles(set,key){
  const v=set.map(p=>p.g[key]).sort((a,b)=>a-b);
  const lo=v[Math.floor(v.length/3)], hi=v[Math.floor(2*v.length/3)];
  return {lo:set.filter(p=>p.g[key]<lo), mid:set.filter(p=>p.g[key]>=lo&&p.g[key]<hi),
          hi:set.filter(p=>p.g[key]>=hi), cut:[lo,hi]};
}
function rep(label,set,key){
  if(set.length<20){console.log(`  ${label.padEnd(40)} n=${String(set.length).padStart(4)}  (too few)`);return null;}
  const v=set.map(x=>x[key]), se=sd(v)/Math.sqrt(v.length);
  const raw=mean(set.map(x=>x.r.ret));
  console.log(`  ${label.padEnd(40)} n=${String(v.length).padStart(4)}  raw ${pct(raw).padStart(8)}  diff ${pct(mean(v)).padStart(8)}  t=${(mean(v)/se).toFixed(2).padStart(6)}`);
  return {m:mean(v),se,n:v.length};
}
function did(label,a,b){
  if(!a||!b){console.log(`  ${label}: not computable`);return;}
  const d=a.m-b.m, se=Math.sqrt(a.se**2+b.se**2);
  console.log(`  ${label.padEnd(40)} ${pct(d).padStart(8)}  SE ${pct(se)}  t=${(d/se).toFixed(2)}`
    + `  95% CI [${pct(d-1.96*se)}, ${pct(d+1.96*se)}]`);
}
function cl(label,set,keyFn,key){
  const g={}; set.forEach(x=>{(g[keyFn(x)]=g[keyFn(x)]||[]).push(x[key]);});
  const keys=Object.keys(g), r2=lcg(3), out=[];
  for(let b=0;b<2000;b++){const v=[];for(let i=0;i<keys.length;i++)v.push(...g[keys[(r2()*keys.length)|0]]);out.push(mean(v));}
  out.sort((a,b)=>a-b);
  console.log(`  ${label.padEnd(40)} clusters=${String(keys.length).padStart(4)}  95% CI [${pct(out[50])}, ${pct(out[1950])}]`);
}
function describe(label,set){
  const mu=100*set.filter(p=>p.r.ticker==='MU').length/Math.max(1,set.length);
  const names=new Set(set.map(p=>p.r.ticker)).size;
  const med=a=>{const s=[...a].sort((x,y)=>x-y);return s[Math.floor(s.length/2)];};
  console.log(`  ${label.padEnd(40)} n=${String(set.length).padStart(4)}  names=${String(names).padStart(3)}  MU ${mu.toFixed(0)}%`
    + `  median net/ADV·σ ${(100*med(set.map(p=>p.g.net_flow_norm))).toFixed(2)}%  BULL ${(100*mean(set.map(p=>p.r.dir==='BULL'?1:0))).toFixed(0)}%`);
}

console.log('\n=== A. PRE-REGISTERED: terciles of flow-signed net gamma (sigma/ADV normalised), vol-adjusted ===');
const A=terciles(withN,'net_flow_norm');
console.log(`  cuts at ${(100*A.cut[0]).toFixed(2)}% and ${(100*A.cut[1]).toFixed(2)}% of a day's volume`);
describe('bottom (dealers short gamma)',A.lo); describe('middle',A.mid); describe('top (dealers long gamma)',A.hi);
const aL=rep('bottom tercile',A.lo,'dVol'), aM=rep('middle tercile',A.mid,'dVol'), aH=rep('top tercile',A.hi,'dVol');
did('CLAIM: bottom − top',aL,aH);

console.log('\n=== B. exploratory: the same split, naive placebo column ===');
did('bottom − top (naive)',rep('bottom tercile',A.lo,'dNaive'),rep('top tercile',A.hi,'dNaive'));

console.log('\n=== C. exploratory: vendor sign instead of flow sign, vol-adjusted ===');
const C=terciles(withN,'net_vendor_norm');
did('bottom − top (vendor sign)',rep('bottom tercile',C.lo,'dVol'),rep('top tercile',C.hi,'dVol'));

console.log('\n=== D. exploratory: gamma AHEAD of the move (+-5% on the sweep side), flow sign ===');
const ahead=withN.filter(p=>p.g.ahead_net_flow!=null);
const intoNeg=ahead.filter(p=>p.g.ahead_net_flow<0), intoPos=ahead.filter(p=>p.g.ahead_net_flow>=0);
did('into negative − into positive',rep('moving into negative gamma',intoNeg,'dVol'),rep('moving into positive gamma',intoPos,'dVol'));

console.log('\n=== E. exploratory: local (+-5%) net gamma terciles, flow sign ===');
const E=terciles(withN.filter(p=>p.g.local_net_flow_norm!=null),'local_net_flow_norm');
did('bottom − top (local)',rep('bottom tercile',E.lo,'dVol'),rep('top tercile',E.hi,'dVol'));

console.log('\n=== F. robustness on A: excluding MU, and excluding the top 3 names ===');
const T3=['MU','TSLA','LLY'];
did('bottom − top, ex-MU',rep('bottom, ex-MU',A.lo.filter(p=>p.r.ticker!=='MU'),'dVol'),rep('top, ex-MU',A.hi.filter(p=>p.r.ticker!=='MU'),'dVol'));
did('bottom − top, ex-top3',rep('bottom, ex-top3',A.lo.filter(p=>!T3.includes(p.r.ticker)),'dVol'),rep('top, ex-top3',A.hi.filter(p=>!T3.includes(p.r.ticker)),'dVol'));

console.log('\n=== G. robustness on A: direction split ===');
rep('bottom BULL',A.lo.filter(p=>p.r.dir==='BULL'),'dVol'); rep('bottom BEAR',A.lo.filter(p=>p.r.dir==='BEAR'),'dVol');
rep('top BULL',A.hi.filter(p=>p.r.dir==='BULL'),'dVol'); rep('top BEAR',A.hi.filter(p=>p.r.dir==='BEAR'),'dVol');

console.log('\n=== H. clustered CIs on the vol-adjusted paired difference ===');
cl('bottom tercile, by ticker',A.lo,x=>x.r.ticker,'dVol');
cl('bottom tercile, by ticker x week',A.lo,x=>x.r.ticker+'|'+x.r.week,'dVol');
cl('top tercile, by ticker',A.hi,x=>x.r.ticker,'dVol');
cl('top tercile, by ticker x week',A.hi,x=>x.r.ticker+'|'+x.r.week,'dVol');

console.log('\n=== I. how many independent bets does each tercile hold? ===');
for(const [k,s] of [['bottom',A.lo],['middle',A.mid],['top',A.hi]])
  console.log(`  ${k.padEnd(8)} ${new Set(s.map(p=>p.r.ticker)).size} tickers, ${new Set(s.map(p=>p.r.ticker+'|'+p.r.week)).size} ticker-weeks`);

// Clustered bootstrap on the DIFFERENCE bottom − top: resample clusters within each
// tercile independently, 2000 draws, so the interval respects name concentration.
function clDid(label,a,b,keyFn,key){
  const grp=s=>{const g={};s.forEach(x=>{(g[keyFn(x)]=g[keyFn(x)]||[]).push(x[key]);});return Object.values(g);};
  const ga=grp(a), gb=grp(b), r2=lcg(7), out=[];
  for(let i=0;i<2000;i++){
    const va=[],vb=[];
    for(let j=0;j<ga.length;j++)va.push(...ga[(r2()*ga.length)|0]);
    for(let j=0;j<gb.length;j++)vb.push(...gb[(r2()*gb.length)|0]);
    out.push(mean(va)-mean(vb));}
  out.sort((x,y)=>x-y);
  console.log(`  ${label.padEnd(40)} 95% CI [${pct(out[50])}, ${pct(out[1950])}]  share<0 ${(100*out.filter(x=>x<0).length/2000).toFixed(0)}%`);
}
console.log('\n=== J. clustered CIs on the DIFFERENCE bottom − top (section A) ===');
clDid('by ticker',A.lo,A.hi,x=>x.r.ticker,'dVol');
clDid('by ticker x week',A.lo,A.hi,x=>x.r.ticker+'|'+x.r.week,'dVol');
clDid('by ticker, ex-MU',A.lo.filter(p=>p.r.ticker!=='MU'),A.hi.filter(p=>p.r.ticker!=='MU'),x=>x.r.ticker,'dVol');

console.log('\n=== K. is it gamma, or just the trailing flow sign? split on the sign alone ===');
const sellBoth=withN.filter(p=>p.g.s_c===1&&p.g.s_p===1), buyBoth=withN.filter(p=>p.g.s_c===-1&&p.g.s_p===-1);
const mixed=withN.filter(p=>!(p.g.s_c===p.g.s_p));
rep('customers net SOLD both legs (20d)',sellBoth,'dVol');
rep('mixed',mixed,'dVol');
rep('customers net BOUGHT both legs (20d)',buyBoth,'dVol');
did('bought − sold',rep('bought both',buyBoth,'dVol'),rep('sold both',sellBoth,'dVol'));
// and gamma magnitude WITHIN a fixed sign: top vs bottom half of |net| among the sold-both set
const halves=(set,key)=>{const v=set.map(p=>Math.abs(p.g[key])).sort((a,b)=>a-b);const m=v[Math.floor(v.length/2)];
  return {small:set.filter(p=>Math.abs(p.g[key])<m),big:set.filter(p=>Math.abs(p.g[key])>=m)};};
const hs=halves(sellBoth,'net_flow_norm');
did('sold both: big |gamma| − small',rep('sold both, big |gamma|',hs.big,'dVol'),rep('sold both, small |gamma|',hs.small,'dVol'));
const hb=halves(buyBoth,'net_flow_norm');
did('bought both: big |gamma| − small',rep('bought both, big |gamma|',hb.big,'dVol'),rep('bought both, small |gamma|',hb.small,'dVol'));

console.log('\n=== M. sign-free: GROSS gamma relative to liquidity (K says magnitude, not sign) ===');
withN.forEach(p=>{p.g.gross_adv=p.g.gross/p.g.adv_prior; p.g.sig=p.g.sigma_prior;});
for(const [label,key] of [['gross x sigma / $ADV','gross_norm'],['gross / $ADV (no sigma)','gross_adv'],['sigma alone','sig']]){
  const M=terciles(withN,key);
  console.log(`  -- ${label}: cuts ${key==='sig'?(100*M.cut[0]).toFixed(2)+'% / '+(100*M.cut[1]).toFixed(2)+'%':(100*M.cut[0]).toFixed(2)+'% / '+(100*M.cut[1]).toFixed(2)+'%'}`);
  const lo=rep('  bottom tercile (light)',M.lo,'dVol'); rep('  middle',M.mid,'dVol'); const hi=rep('  top tercile (heavy)',M.hi,'dVol');
  did('  light − heavy',lo,hi);
  clDid('  light − heavy, clustered by ticker',M.lo,M.hi,x=>x.r.ticker,'dVol');
  clDid('  light − heavy, by ticker x week',M.lo,M.hi,x=>x.r.ticker+'|'+x.r.week,'dVol');
  did('  light − heavy, BULL only',rep('  light BULL',M.lo.filter(p=>p.r.dir==='BULL'),'dVol'),rep('  heavy BULL',M.hi.filter(p=>p.r.dir==='BULL'),'dVol'));
  did('  light − heavy, BEAR only',rep('  light BEAR',M.lo.filter(p=>p.r.dir==='BEAR'),'dVol'),rep('  heavy BEAR',M.hi.filter(p=>p.r.dir==='BEAR'),'dVol'));
  console.log(`  light: ${new Set(M.lo.map(p=>p.r.ticker)).size} names, MU ${(100*M.lo.filter(p=>p.r.ticker==='MU').length/M.lo.length).toFixed(0)}%;  heavy: ${new Set(M.hi.map(p=>p.r.ticker)).size} names, MU ${(100*M.hi.filter(p=>p.r.ticker==='MU').length/M.hi.length).toFixed(0)}%`);
  const xl=M.lo.filter(p=>p.r.ticker!=='MU'), xh=M.hi.filter(p=>p.r.ticker!=='MU');
  did('  light − heavy, ex-MU',rep('  light, ex-MU',xl,'dVol'),rep('  heavy, ex-MU',xh,'dVol'));
  clDid('  light − heavy, ex-MU, by ticker',xl,xh,x=>x.r.ticker,'dVol');
  const x3l=M.lo.filter(p=>!T3.includes(p.r.ticker)), x3h=M.hi.filter(p=>!T3.includes(p.r.ticker));
  did('  light − heavy, ex-top3',rep('  light, ex-top3',x3l,'dVol'),rep('  heavy, ex-top3',x3h,'dVol'));
  clDid('  light − heavy, ex-top3, by ticker',x3l,x3h,x=>x.r.ticker,'dVol');
}

console.log('\n=== L. baseline: direction alone, whole paired set ===');
did('BULL − BEAR',rep('all BULL',withN.filter(p=>p.r.dir==='BULL'),'dVol'),rep('all BEAR',withN.filter(p=>p.r.dir==='BEAR'),'dVol'));
