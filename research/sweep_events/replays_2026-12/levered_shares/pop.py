import sys, pandas as pd
sys.path.insert(0, "/Users/kunjshah/Downloads/pxq_stocks/research/quantdata")
import backtest_execution as bx
p = bx.population(None, None)
p["dte"] = pd.to_numeric(p["dte"], errors="coerce")
p = p[p.dte < 3]
p["cached"] = p.apply(lambda r: bx.cache_path(r).is_file(), axis=1)
p.to_pickle("pop02.pkl")
print(len(p), "AUTO prints 0-2 dte; cached tapes", int(p.cached.sum()))
print(p.groupby([p.session.str[:4], "contractType"]).size().unstack())
print("tickers:", p.ticker.value_counts().head(10).to_dict())
