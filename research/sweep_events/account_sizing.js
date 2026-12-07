/**
 * How the sweep strategy behaves at $10k, $25k and $100k — the numbers behind
 * ACCOUNT_SIZING.md.
 *
 * Re-implements the Exit Lab's simulation so the account walk-forward and the
 * hedge sit on the same paths the dashboard draws: the real vendor fill at the
 * confirmation timestamp, Black-Scholes marks off the vol implied by that fill
 * along 15-minute closes, settlement at real intrinsic.
 *
 * Positions are held to expiry here on purpose. No exit rule in this research
 * survived out-of-sample validation (see stopping.md), so the sizing and hedge
 * findings are deliberately not made to depend on one.
 *
 *     python research/sweep_events/build_dashboard_trades.py
 *     python research/sweep_events/dashboard_data.py
 *     node    research/sweep_events/account_sizing.js
 */
'use strict';
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..');
const DASH = path.join(ROOT, 'out', 'dashboard');

global.window = {};
require(path.join(DASH, 'trades.js'));
require(path.join(DASH, 'bars.js'));
const T = global.window.TRADES, B = global.window.BARS;

// ---- assumptions (change here, not in the prose) ---------------------------
const COMMISSION = 0.65;      // $ per contract, each side
const SPREAD_SHARE = 0.5;     // share of the print's own bid-ask paid, split across the two sides
const SPX_PER_SPY = 10;       // SPX level ~= SPY x 10, for /MES sizing
const MES_MULT = 5;           // /MES is $5 x SPX
const BOOT = 2000;

const CONFIGS = [
  {acct: 10000, cap: 600, maxOpen: 3},
  {acct: 10000, cap: 1000, maxOpen: 4},
  {acct: 25000, cap: 1500, maxOpen: 5},
  {acct: 25000, cap: 2500, maxOpen: 4},
  {acct: 100000, cap: 5000, maxOpen: 8},
  {acct: 100000, cap: 10000, maxOpen: 6},
];

// ---- Black-Scholes ---------------------------------------------------------
function ncdf(x) {
  const t = 1 / (1 + 0.2316419 * Math.abs(x)), d = 0.3989423 * Math.exp(-x * x / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))));
  return x > 0 ? 1 - p : p;
}
function bs(S, K, tau, sig, right) {
  if (tau <= 1e-7 || sig <= 0) return right === 'CALL' ? Math.max(0, S - K) : Math.max(0, K - S);
  const sq = sig * Math.sqrt(tau), d1 = (Math.log(S / K) + 0.5 * sig * sig * tau) / sq, d2 = d1 - sq;
  return right === 'CALL' ? S * ncdf(d1) - K * ncdf(d2) : K * ncdf(-d2) - S * ncdf(-d1);
}
function bsDelta(S, K, tau, sig, right) {
  if (tau <= 1e-7 || sig <= 0) return right === 'CALL' ? (S > K ? 1 : 0) : (S < K ? -1 : 0);
  const d1 = (Math.log(S / K) + 0.5 * sig * sig * tau) / (sig * Math.sqrt(tau));
  return right === 'CALL' ? ncdf(d1) : ncdf(d1) - 1;
}

// ---- paths -----------------------------------------------------------------
const paths = new Map();
T.forEach((tr, idx) => {
  if (!tr.simulable || tr.entry_iv == null) return;
  const b = B[tr.ticker];
  if (!b) return;
  const i0 = b.t.findIndex(x => x >= tr.confirm_ts);
  if (i0 < 0) return;
  const o = {t: [], S: [], mark: [], tau: []};
  for (let i = i0; i < b.t.length && b.t[i] < tr.expiry_close; i++) {
    const tau = Math.max(0, (tr.expiry_close - (b.t[i] + 15))) / (60 * 24 * 365);
    o.t.push(b.t[i]); o.S.push(b.c[i]); o.tau.push(tau);
    o.mark.push(bs(b.c[i], tr.strike, tau, tr.entry_iv, tr.right));
  }
  if (!o.t.length) return;
  o.open = tr.exit_spot == null;
  o.settle = o.open
    ? o.mark[o.mark.length - 1]
    : (tr.right === 'CALL' ? Math.max(0, tr.exit_spot - tr.strike) : Math.max(0, tr.strike - tr.exit_spot));
  paths.set(idx, o);
});

// ---- one round trip, per contract ------------------------------------------
const trips = [...paths.keys()].map(idx => {
  const tr = T[idx], p = paths.get(idx), entry = tr.entry_price;
  if (!(entry > 0)) return null;
  const half = (tr.swept_spread > 0 ? tr.swept_spread : 0) * SPREAD_SHARE / 2;
  const cm = COMMISSION / 100;
  const eIn = entry + half + cm, eOut = Math.max(0, p.settle - half - cm);
  return {
    idx, tr, p, eIn, eOut,
    cost: eIn * 100,
    pnl: (eOut - eIn) * 100,
    ret: eOut / eIn - 1,
    entryT: tr.confirm_ts,
    exitT: tr.expiry_close,
    beta: tr.beta,
  };
}).filter(Boolean).sort((a, b) => a.entryT - b.entryT);

// ---- helpers ---------------------------------------------------------------
const fmt = v => (v < 0 ? '-' : '') + '$' + Math.abs(v).toLocaleString('en-US', {maximumFractionDigits: 0});
const pct = (v, d = 1) => (v > 0 ? '+' : '') + (100 * v).toFixed(d) + '%';
const mean = a => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0);
const median = a => { const s = [...a].sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const lcg = s => () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296);
function lowerBound(arr, m) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (arr[mid] < m) lo = mid + 1; else hi = mid; }
  return lo;
}

/** Cash-account walk: enter in time order, release cash at expiry, respect the caps. */
function walk(acct, cap, maxOpen) {
  let cash = acct, peak = acct, dd = 0;
  const taken = [], live = [];
  let tooDear = 0, atCap = 0, noCash = 0;
  for (const r of trips) {
    for (let k = live.length - 1; k >= 0; k--) {
      if (live[k].exitT <= r.entryT) { cash += live[k].eOut * 100; live.splice(k, 1); }
    }
    if (r.cost > cap) { tooDear++; continue; }
    if (live.length >= maxOpen) { atCap++; continue; }
    if (r.cost > cash) { noCash++; continue; }
    cash -= r.cost; live.push(r); taken.push(r);
    const equity = cash + live.reduce((a, x) => a + x.eIn * 100, 0);
    peak = Math.max(peak, equity);
    dd = Math.min(dd, (equity - peak) / peak);
  }
  for (const l of live) cash += l.eOut * 100;
  return {end: cash, dd, taken, tooDear, atCap, noCash};
}

/** One contract per signal, so a trade's dollar P&L does not depend on equity:
 *  resample the taken sequence and re-walk. */
function bootstrap(taken, acct, n = BOOT) {
  const rnd = lcg(42), ends = [], lows = [];
  for (let b = 0; b < n; b++) {
    let eq = acct, low = acct;
    for (let i = 0; i < taken.length; i++) {
      const t = taken[(rnd() * taken.length) | 0];
      if (t.cost > eq) continue;
      eq += t.pnl; low = Math.min(low, eq);
    }
    ends.push(eq); lows.push(low);
  }
  ends.sort((a, b) => a - b); lows.sort((a, b) => a - b);
  return {ends, lows};
}

/** Beta-adjusted exposure of the open book at each SPY session close, plus the
 *  P&L of one net SPY leg rebalanced there. */
function hedgeWalk(taken) {
  const S = B.SPY;
  const starts = [0];
  for (let i = 1; i < S.t.length; i++) if (S.t[i] - S.t[i - 1] > 120) starts.push(i);
  const closes = starts.map((s, k) => (k + 1 < starts.length ? starts[k + 1] - 1 : S.t.length - 1));
  const days = [];
  let cum = 0, prevShares = 0, prevSpy = null, noBeta = 0;
  for (const ci of closes) {
    const now = S.t[ci], spy = S.c[ci];
    if (prevSpy !== null) cum += prevShares * (spy - prevSpy);
    let net = 0, gross = 0, open = 0;
    for (const r of taken) {
      if (now < r.entryT || now > r.exitT) continue;
      if (r.beta == null || isNaN(r.beta)) { noBeta++; continue; }
      const j = Math.min(lowerBound(r.p.t, now), r.p.t.length - 1);
      const d = bsDelta(r.p.S[j], r.tr.strike, r.p.tau[j], r.tr.entry_iv, r.tr.right);
      const x = r.beta * d * 100 * r.p.S[j];
      net += x; gross += Math.abs(x); open++;
    }
    if (open) days.push({t: now, spy, net, gross});
    prevShares = spy > 0 ? -net / spy : 0;
    prevSpy = spy;
  }
  return {days, hedgePnL: cum, noBeta};
}

// ---- report ----------------------------------------------------------------
const span = (Math.max(...trips.map(t => t.entryT)) - Math.min(...trips.map(t => t.entryT))) / (60 * 24 * 365.25);
console.log(`${trips.length} simulable trades over ${span.toFixed(2)} years`);
console.log(`median contract cost ${fmt(median(trips.map(t => t.cost)))}\n`);

console.log('=== affordability is a stock picker ===');
console.log('cap        n     share  mean ret  median cost');
for (const cap of [600, 1000, 1500, 2500, 5000, 10000, Infinity]) {
  const a = trips.filter(t => t.cost <= cap);
  console.log(
    (cap === Infinity ? 'none' : fmt(cap)).padStart(8),
    String(a.length).padStart(5),
    (100 * a.length / trips.length).toFixed(0).padStart(5) + '%',
    pct(mean(a.map(t => t.ret))).padStart(9),
    fmt(median(a.map(t => t.cost))).padStart(12));
}

console.log('\n=== account walk-forward ===');
console.log('acct     cap     open  taken  end        ret    maxDD  P(end<start) P(halved)');
const walks = new Map();
for (const {acct, cap, maxOpen} of CONFIGS) {
  const w = walk(acct, cap, maxOpen);
  walks.set(`${acct}/${cap}`, w);
  const {ends, lows} = bootstrap(w.taken, acct);
  const n = ends.length;
  console.log(
    fmt(acct).padStart(8), fmt(cap).padStart(7), String(maxOpen).padStart(5),
    String(w.taken.length).padStart(6), fmt(w.end).padStart(10),
    pct(w.end / acct - 1, 0).padStart(7), pct(w.dd, 0).padStart(7),
    ((100 * ends.filter(x => x < acct).length / n).toFixed(0) + '%').padStart(12),
    ((100 * lows.filter(x => x < acct * 0.5).length / n).toFixed(0) + '%').padStart(10));
}

console.log('\n=== SPY hedge: exposure of the open book ===');
const spyNow = B.SPY.c[B.SPY.c.length - 1];
console.log(`SPY ${fmt(spyNow)} -> 1 share = ${fmt(spyNow)}, 1 /MES = ${fmt(spyNow * SPX_PER_SPY * MES_MULT)}\n`);
console.log('acct/cap        days  mean gross  mean net   netting  peak net    SPY sh  /MES   optPnL     hedgePnL');
for (const {acct, cap, maxOpen} of CONFIGS) {
  const w = walks.get(`${acct}/${cap}`);
  const h = hedgeWalk(w.taken);
  if (!h.days.length) { console.log(`${acct}/${cap}: no exposure`); continue; }
  const nets = h.days.map(d => Math.abs(d.net));
  const mg = mean(h.days.map(d => d.gross)), mn = mean(nets);
  const optPnL = w.taken.reduce((a, r) => a + r.pnl, 0);
  console.log(
    `${fmt(acct)}/${fmt(cap)}`.padEnd(15),
    String(h.days.length).padStart(5),
    fmt(mg).padStart(11), fmt(mn).padStart(10),
    ((100 * (1 - mn / mg)).toFixed(0) + '%').padStart(8),
    fmt(Math.max(...nets)).padStart(10),
    (mn / spyNow).toFixed(1).padStart(7),
    (mn / (spyNow * SPX_PER_SPY * MES_MULT)).toFixed(2).padStart(6),
    fmt(optPnL).padStart(10), fmt(h.hedgePnL).padStart(11));
}
console.log('\nHedge P&L over a single 236-session regime is noise — judge a hedge on');
console.log('drawdown and dispersion, never on the hedge leg\'s own P&L.');
