/**
 * Does the vendor's isGoldenSweep badge carry information the ISO screen does not?
 *
 * Same matched-placebo design as edge_tests.js: for every real trigger, buy the
 * identical contract shape (ticker, moneyness, DTE, direction) on 40 random dates
 * at least 5 sessions clear of any trigger. Controls are priced two ways —
 * naively at the signal date's IV, and scaled to the vol regime prevailing on the
 * control's own date, which is the honest version.
 *
 * The badge question is a difference-in-differences: badged trades beat their
 * placebos by X, unbadged by Y. The badge only adds information if X - Y > 0
 * once the usual suspects (MU, vol regime, clustering) are controlled.
 */
'use strict';
const path = require('path');
const ROOT = path.resolve(__dirname, '..', '..');
const DASH = path.join(ROOT, 'out', 'dashboard');
global.window = {};
require(path.join(DASH, 'trades.js'));
require(path.join(DASH, 'bars.js'));
const T = global.window.TRADES, B = global.window.BARS;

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

// trailing 20-session realized vol per ticker, for the vol-regime adjustment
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
    badge:tr.isGoldenSweep===true, premium:tr.sweep_premium,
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
  if(cA.length&&cB.length) pairs.push({r,dNaive:r.ret-mean(cA),dVol:r.ret-mean(cB)});
}

const BADGED=pairs.filter(p=>p.r.badge), PLAIN=pairs.filter(p=>!p.r.badge);
console.log(`matched pairs built: ${pairs.length}  (badged ${BADGED.length}, unbadged ${PLAIN.length})`);
console.log(`MU share — badged: ${(100*BADGED.filter(p=>p.r.ticker==='MU').length/BADGED.length).toFixed(0)}%`
  + `   unbadged: ${(100*PLAIN.filter(p=>p.r.ticker==='MU').length/PLAIN.length).toFixed(0)}%`);
const mp=s=>mean(s.map(p=>p.r.premium));
console.log(`mean sweep premium — badged $${(mp(BADGED)/1e6).toFixed(2)}M   unbadged $${(mp(PLAIN)/1e6).toFixed(2)}M`);

function rep(label,set,key){
  if(set.length<20){console.log(`  ${label.padEnd(36)} n=${String(set.length).padStart(4)}  (too few)`);return null;}
  const v=set.map(x=>x[key]), se=sd(v)/Math.sqrt(v.length);
  console.log(`  ${label.padEnd(36)} n=${String(v.length).padStart(4)}  diff ${pct(mean(v)).padStart(8)}  t=${(mean(v)/se).toFixed(2).padStart(6)}`);
  return {m:mean(v),se,n:v.length};
}
function did(label,a,b){           // difference in differences, unpaired
  if(!a||!b){console.log(`  ${label}: not computable`);return;}
  const d=a.m-b.m, se=Math.sqrt(a.se**2+b.se**2);
  console.log(`  ${label.padEnd(36)} badge − plain ${pct(d).padStart(8)}  SE ${pct(se)}  t=${(d/se).toFixed(2)}`
    + `  95% CI [${pct(d-1.96*se)}, ${pct(d+1.96*se)}]`);
}
function cl(label,set,keyFn,key){
  const g={}; set.forEach(x=>{(g[keyFn(x)]=g[keyFn(x)]||[]).push(x[key]);});
  const keys=Object.keys(g), r2=lcg(3), out=[];
  for(let b=0;b<2000;b++){const v=[];for(let i=0;i<keys.length;i++)v.push(...g[keys[(r2()*keys.length)|0]]);out.push(mean(v));}
  out.sort((a,b)=>a-b);
  console.log(`  ${label.padEnd(36)} clusters=${String(keys.length).padStart(4)}  95% CI [${pct(out[50])}, ${pct(out[1950])}]`);
}

console.log('\n=== A. naive placebo (control priced at the SIGNAL date IV) ===');
const aB=rep('badged',BADGED,'dNaive'), aP=rep('unbadged',PLAIN,'dNaive');
did('does the badge add anything?',aB,aP);

console.log('\n=== B. vol-regime adjusted (the honest version) ===');
const bB=rep('badged',BADGED,'dVol'), bP=rep('unbadged',PLAIN,'dVol');
did('does the badge add anything?',bB,bP);

console.log('\n=== C. vol-adjusted, excluding MU ===');
const exB=BADGED.filter(p=>p.r.ticker!=='MU'), exP=PLAIN.filter(p=>p.r.ticker!=='MU');
const cB=rep('badged, ex-MU',exB,'dVol'), cP=rep('unbadged, ex-MU',exP,'dVol');
did('does the badge add anything?',cB,cP);

console.log('\n=== D. vol-adjusted, excluding top 3 names ===');
const T3=['MU','TSLA','LLY'];
const dB=rep('badged, ex-top3',BADGED.filter(p=>!T3.includes(p.r.ticker)),'dVol');
const dP=rep('unbadged, ex-top3',PLAIN.filter(p=>!T3.includes(p.r.ticker)),'dVol');
did('does the badge add anything?',dB,dP);

console.log('\n=== E. direction split, vol-adjusted ===');
rep('badged BULL',BADGED.filter(p=>p.r.dir==='BULL'),'dVol');
rep('badged BEAR',BADGED.filter(p=>p.r.dir==='BEAR'),'dVol');
rep('unbadged BULL',PLAIN.filter(p=>p.r.dir==='BULL'),'dVol');
rep('unbadged BEAR',PLAIN.filter(p=>p.r.dir==='BEAR'),'dVol');

console.log('\n=== F. clustered CIs on the vol-adjusted paired difference ===');
cl('badged, by ticker',BADGED,x=>x.r.ticker,'dVol');
cl('badged, by ticker x week',BADGED,x=>x.r.ticker+'|'+x.r.week,'dVol');
cl('badged ex-MU, by ticker',exB,x=>x.r.ticker,'dVol');
cl('unbadged ex-MU, by ticker',exP,x=>x.r.ticker,'dVol');

console.log('\n=== G. how many independent names does the badged set have? ===');
console.log(`  badged: ${new Set(BADGED.map(p=>p.r.ticker)).size} tickers, ${new Set(BADGED.map(p=>p.r.ticker+'|'+p.r.week)).size} ticker-weeks`);
console.log(`  unbadged: ${new Set(PLAIN.map(p=>p.r.ticker)).size} tickers, ${new Set(PLAIN.map(p=>p.r.ticker+'|'+p.r.week)).size} ticker-weeks`);
const tot=BADGED.reduce((a,p)=>a+p.r.ret,0);
const byTk={}; BADGED.forEach(p=>{byTk[p.r.ticker]=(byTk[p.r.ticker]||0)+p.r.ret;});
const top=Object.entries(byTk).sort((a,b)=>b[1]-a[1]).slice(0,3);
console.log(`  badged raw-return concentration — top 3: ${top.map(([k,v])=>`${k} ${pct(v/Math.max(1,BADGED.length))}`).join(', ')}`);
