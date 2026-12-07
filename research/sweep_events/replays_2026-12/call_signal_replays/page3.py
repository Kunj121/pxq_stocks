import re
h = open("orig.html").read()
# drop the publish-time skeleton wrapper so the page is our own source again
h = h[h.index("<title>"):h.rindex("</body>")]
data = open("data3.json").read().replace("</", "<\\/")
h = re.sub(r'(<script type="application/json" id="data">)(.*?)(</script>)', lambda m: m.group(1) + data + m.group(3), h, count=1, flags=re.S)
def rep(a, b):
    global h
    assert h.count(a) == 1, a[:80]; h = h.replace(a, b)
rep('''<p class="sub">Every 2026 AUTO call print in two strategies, replayed on the contract's own quote tape: when the signal printed, where a mid-limit order would have rested and filled, and where the live exit rule sold.</p>''',
    '''<p class="sub">Every 2026 AUTO call print in these strategies, replayed on the contract's own quote tape: when the signal printed, where a mid-limit order would have rested and filled, and where the exit rule sold. The 0.3σ tab is the rule the paper trader runs on 0–1 day calls since Dec 6.</p>''')
rep('''<span class="legend"><span style="--c:var(--eq-1)">¼ Kelly (live)</span><span style="--c:var(--eq-2)">full Kelly</span><span class="dash" style="--c:var(--eq-3)">full Kelly, entries 2 pts worse</span></span>''',
    '''<span class="legend" id="eqlegend"></span>''')
rep('''<span><i class="ln" style="--c:var(--win)"></i>target</span>''',
    '''<span><i class="ln" style="--c:var(--win)"></i>target</span><span id="oldkey" hidden><i class="ln" style="--c:var(--ink-3)"></i>old 0.2σ target</span>''')
rep('''<p class="note">Replay rules, as run live: the order goes in 40 s after the print, rests at the mid for up to 10 minutes and fills when the tape trades at or through it. Exit sells at the bid on the first of: target (+0.2σ of the option's one-hour move), the stop band (−0.2σ × √hours to 15:50, live only after the first hour), or 15:50. Live fills have run about 2 points worse than this replay.</p>''',
    '''<p class="note" id="note"></p>''')
rep('''    ["Avg per lot", pct(strat.mean), "live exit rule"], ["Win rate", strat.win + "%", ""],''',
    '''    ["Avg per lot", pct(strat.mean), strat.vs != null ? `${pct(strat.vs)} vs the 0.2σ exit` : `${strat.z}σ exit`], ["Win rate", strat.win + "%", ""],''')
rep('''    ["¼ Kelly", usd(last("q")), "from $100k"],
    ["Full Kelly", usd(last("k")), "8.6% a trade"], ["Full Kelly, real fills", usd(last("kr")), "entries 2 pts worse"]];''',
    '''    ...strat.cards.map(([k, key, n]) => [k, usd(last(key)), n])];''')
rep('''  const series = [["q", "--eq-1", ""], ["k", "--eq-2", ""], ["kr", "--eq-3", "5 4"]];''',
    '''  const series = strat.series.map(([k, , c, d]) => [k, c, d]);
  $("eqlegend").innerHTML = strat.series.map(([, lab, c, d]) => `<span class="${d ? "dash" : ""}" style="--c:var(${c})">${lab}</span>`).join("");''')
rep('''    tip.innerHTML = `${s === "2026-01-01" ? "start" : fmtDate(s)}<br>¼ Kelly ${usd(strat.eq.q[j][1])}<br>full ${usd(strat.eq.k[j][1])}<br>real fills ${usd(strat.eq.kr[j][1])}`;''',
    '''    tip.innerHTML = `${s === "2026-01-01" ? "start" : fmtDate(s)}` + strat.series.map(([k, lab]) => `<br>${lab} ${usd(strat.eq[k][j][1])}`).join("");''')
rep('''  el("text", { x: x(t.entry.t) + 4, y: y(t.target) - 5, style: "fill:var(--win)" }, g).textContent = `target ${px(t.target)}`;''',
    '''  el("text", { x: x(t.entry.t) + 4, y: y(t.target) - 5, style: "fill:var(--win)" }, g).textContent = `target ${px(t.target)} (${strat.z}σ)`;
  if (t.target_old != null) {
    el("line", { x1: x(t.entry.t), x2: x(Math.min(t.exit.t, x1)), y1: y(t.target_old), y2: y(t.target_old), stroke: "var(--ink-3)", "stroke-width": 1, "stroke-dasharray": "2 3" }, g);
    el("text", { x: x(t.entry.t) + 4, y: y(t.target_old) + 13, style: "fill:var(--ink-3)" }, g).textContent = `old 0.2σ ${px(t.target_old)} → would have made ${pct(t.ret_old)}`;
  }''')
rep('''  const vals = vis.flatMap(p => [p[1], p[2]]).concat([t.signal.px, t.entry.px, t.exit.px, t.target]);''',
    '''  const vals = vis.flatMap(p => [p[1], p[2]]).concat([t.signal.px, t.entry.px, t.exit.px, t.target], t.target_old != null ? [t.target_old] : []);''')
rep('''function render() { tabs(); stats(); equity(); list(); select(cur); }''',
    '''function note() {
  $("oldkey").hidden = strat.z !== 0.3;
  $("note").textContent = `Replay rules, as run live: the order goes in 40 s after the print, rests at the mid for up to 10 minutes and fills when the tape trades at or through it. Exit sells at the bid on the first of: target (+${strat.z}σ of the option's one-hour move), the stop band (−0.2σ × √hours to 15:50, live only after the first hour), or 15:50. Live fills have run about 2 points worse than this replay.` +
    (strat.z === 0.3 ? " The 0.3σ target was chosen on these same 34 trades (16 of them MU), so this tab is in-sample; the paper trader logs the 0.2σ exit beside it on every new lot." : "");
}
function render() { tabs(); stats(); note(); equity(); list(); select(cur); }''')
open("call-signal-replays.html", "w").write(h)
print(len(h))
