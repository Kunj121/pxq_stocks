"""TimesFM 3.0 zero-shot forecasts of SPY's daily log Parkinson variance, cached for vol_model.py.

For each session t the context is log Parkinson variance up to and including t, with log VIX²,
the return and |return| as past-only covariates (the base model's information set, less the
calendar dummies and the VIX change), horizon 5. The cache holds the five step forecasts and the
10/50/90 quantiles for step 1 and for the five-step mean. vol_model.py turns f1 into `tfm1` and
log(mean(exp(f1..f5))) into `tfm5`. TIMESFM.md has the test.

Incremental by default: forecasts every session after the cache's last, and re-does the cache's
last session (its bar may have been partial when it was forecast). --full rebuilds from --start
(2017-01-03, contexts of 250 sessions and up; about an hour on an M3 for 2,450 sessions).

Needs `timesfm[mlx]` (Apple silicon). The checkpoint google/timesfm-3.0-pytorch (about 1.3 GB)
downloads to ~/.cache/huggingface on first use.

    python research/sweep_events/timesfm_forecast.py            # extend the cache
    python research/sweep_events/timesfm_forecast.py --full     # rebuild it
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import vol_model as vm                    # noqa: E402  (build_panel, TFM_STORE)

CHECKPOINT = "google/timesfm-3.0-pytorch"
COVS = ["lvix2", "r", "absr"]
H = 5
BATCH = 64
QCOLS = ["q10_1", "q50_1", "q90_1", "q10_m5", "q50_m5", "q90_m5"]


def forecast(d: pd.DataFrame, positions: list[int]) -> pd.DataFrame:
    from timesfm3.mlx import TimesFM3Forecaster     # imported here so vol_model.py never needs MLX
    lrv = d.lrv1.values.astype(np.float32)
    cov = d[COVS].values.T.astype(np.float32)        # (3, T)
    model = TimesFM3Forecaster.from_pretrained(CHECKPOINT)
    rows, t0 = [], time.time()
    for b in range(0, len(positions), BATCH):
        pos = positions[b:b + BATCH]
        outs = model.predict_batch([lrv[: i + 1] for i in pos], horizon=H, return_quantiles=True,
                                   past_only_covariates=[cov[:, : i + 1] for i in pos])
        for i, o in zip(pos, outs):
            fc = np.asarray(o.forecast, dtype=np.float64).reshape(-1)[:H]
            q = np.asarray(o.quantiles, dtype=np.float64).reshape(H, 9)
            rows.append({"date": d.index[i], **{f"f{k + 1}": fc[k] for k in range(H)},
                         "q10_1": q[0, 0], "q50_1": q[0, 4], "q90_1": q[0, 8],
                         "q10_m5": q[:, 0].mean(), "q50_m5": q[:, 4].mean(), "q90_m5": q[:, 8].mean()})
        print(f"  {b + len(pos)}/{len(positions)}  {time.time() - t0:.0f}s", flush=True)
    return pd.DataFrame(rows).set_index("date")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--full", action="store_true", help="rebuild the cache from --start")
    ap.add_argument("--start", default="2017-01-03", help="first session of a full rebuild")
    a = ap.parse_args()

    d = vm.build_panel().dropna(subset=["lrv1"] + COVS)
    cache = pd.read_parquet(vm.TFM_STORE) if vm.TFM_STORE.exists() and not a.full else pd.DataFrame()
    if len(cache):
        cache = cache.iloc[:-1]                      # re-forecast the last cached session
        first = int(np.searchsorted(d.index.values, np.datetime64(cache.index[-1]))) + 1
    else:
        first = int(np.searchsorted(d.index.values, np.datetime64(pd.Timestamp(a.start))))
    positions = list(range(first, len(d)))
    if not positions:
        print(f"cache is current through {cache.index[-1].date()}"); return 0
    print(f"{len(positions)} sessions {d.index[first].date()} .. {d.index[-1].date()} · contexts {first + 1}..{len(d)}")

    new = forecast(d, positions)
    out = pd.concat([cache, new]).sort_index()
    out = out[~out.index.duplicated(keep="last")]
    out.index.name = "date"
    vm.TFM_STORE.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(vm.TFM_STORE)
    print(f"cache -> {vm.TFM_STORE} · {len(out)} sessions {out.index[0].date()} .. {out.index[-1].date()}")
    last = out.iloc[-1]
    print(f"latest ({out.index[-1].date()}): next-session vol {np.sqrt(np.exp(last.f1) * 252) * 100:.1f} "
          f"[{np.sqrt(np.exp(last.q10_1) * 252) * 100:.1f}, {np.sqrt(np.exp(last.q90_1) * 252) * 100:.1f}] · "
          f"five-session {np.sqrt(np.exp(np.log(np.exp(last[[f'f{k}' for k in range(1, 6)]].astype(float)).mean())) * 252) * 100:.1f} annualised vol points")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
