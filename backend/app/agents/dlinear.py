"""Stage 1 — DLinear forecasts from the trained per-model PyTorch models (inference only, numpy).

Training happens in scripts/train_dlinear.py (PyTorch), once per data update, and writes each
target's weights to data/models/dlinear/<data_version>/<target>.json. This module loads the latest
trained models and runs inference on the current inputs (stage1_data.assemble), so the models are
reused until they are retrained. If the data has changed since training, inference still runs with
the stored weights on the new data and the result is flagged "재학습 필요".

Both agents start from these numbers: the LLM persona reads them directly, and stage 3 combines them
with the stage 2 ontology knowledge. Nothing here reads the ontology.
"""

from __future__ import annotations

import json
from functools import lru_cache
from statistics import median
from typing import Any

import numpy as np

from app.agents import stage1_data as D

MODELS = D.ROOT / "data/models/dlinear"
PATH_MONTHS = 24
REVIN_EPS = 1e-5
BUCKETS = (1, 3, 6, 12)


def _run(model: dict, rows: np.ndarray, steps: int) -> list[float]:
    """Same arithmetic as scripts/train_dlinear.infer: decompose each window, two linear maps, roll forward."""
    mean, std = np.array(model["mean"]), np.array(model["std"])
    lb, h, k = model["lookback"], model["horizon"], model["kernel"]
    wt, bt = np.array(model["state"]["trend.weight"]), np.array(model["state"]["trend.bias"])
    ws, bs = np.array(model["state"]["seasonal.weight"]), np.array(model["state"]["seasonal.bias"])
    z = list((rows - mean) / std)
    out: list[float] = []
    pad = (k - 1) // 2
    with np.errstate(all="ignore"):  # macOS Accelerate raises spurious matmul warnings; outputs are checked below
        while len(out) < steps:
            raw = np.array(z[-lb:])
            if model.get("revin"):  # each window scaled by its own mean and spread (RevIN), as in training
                mu, sd = raw.mean(axis=0), np.sqrt(raw.var(axis=0) + REVIN_EPS)
            else:
                mu, sd = 0.0, 1.0
            x = (raw - mu) / sd
            padded = np.vstack([np.repeat(x[:1], pad, 0), x, np.repeat(x[-1:], pad, 0)])
            trend = np.stack([padded[i:i + k].mean(axis=0) for i in range(lb)])
            y = (wt @ trend.reshape(-1) + bt + ws @ (x - trend).reshape(-1) + bs).reshape(h, -1) * sd + mu
            for row in y:
                z.append(row)
                out.append(max(0.0, float(row[0] * std[0] + mean[0])))
    if not np.all(np.isfinite(out)):
        raise ValueError("non-finite DLinear output")
    return out[:steps]


# --- one-step DLinear (current design): all channels in, this car's next month out -----------------

PROJECT_MONTHS = 3  # other channels beyond the first month: same month a year earlier × the latest 3 months' YoY ratio


def clean(values: np.ndarray, months: list[str], abnormal: set[str]) -> np.ndarray:
    """Every run of abnormal months (ontology event windows: pre-buy, demand gap, strike, plant switch) replaced, in
    every channel, by the mean of the 3 months before the run (the 3 months after it when the run starts the data)."""
    out = values.astype(float).copy()
    i, n = 0, len(months)
    while i < n:
        if months[i] not in abnormal:
            i += 1
            continue
        j = i
        while j < n and months[j] in abnormal:
            j += 1
        ref = list(range(max(0, i - 3), i)) or [k for k in range(j, min(n, j + 3))]
        ref = [k for k in ref if months[k] not in abnormal]
        if ref:
            out[i:j] = values[ref].mean(axis=0)
        i = j
    return out


def one_step(model: dict, window: np.ndarray) -> float:
    """window: the last L months of every channel (raw units, cleaned) → this car's next month (raw units)."""
    mean, std = np.array(model["mean"]), np.array(model["std"])
    lb, k = model["lookback"], model["kernel"]
    z = (window[-lb:] - mean) / std
    mu, sd = z.mean(axis=0), np.sqrt(z.var(axis=0) + REVIN_EPS)
    x = (z - mu) / sd
    pad = (k - 1) // 2
    padded = np.vstack([np.repeat(x[:1], pad, 0), x, np.repeat(x[-1:], pad, 0)])
    trend = np.stack([padded[i:i + k].mean(axis=0) for i in range(lb)])
    wt, bt = np.array(model["state"]["trend.weight"]).reshape(-1), float(np.array(model["state"]["trend.bias"]).reshape(-1)[0])
    ws, bs = np.array(model["state"]["seasonal.weight"]).reshape(-1), float(np.array(model["state"]["seasonal.bias"]).reshape(-1)[0])
    with np.errstate(all="ignore"):
        y = float(wt @ trend.T.reshape(-1) + bt + ws @ (x - trend).T.reshape(-1) + bs)
    return max(0.0, (y * sd[0] + mu[0]) * std[0] + mean[0])


def one_step_path(model: dict, rows: np.ndarray, steps: int) -> list[float]:
    """Roll the one-step model forward. Month 1 uses actual inputs only. From month 2 the car's own input is the
    model's previous prediction, and every other channel is projected as the same month a year earlier × the ratio of
    its latest 3 months to the same 3 months a year earlier (no model)."""
    hist = [r.astype(float) for r in rows]
    n0 = len(hist)
    c = rows.shape[1]
    ratio = np.ones(c)
    if n0 >= 12 + PROJECT_MONTHS:
        now, then = rows[-PROJECT_MONTHS:].sum(axis=0), rows[-12 - PROJECT_MONTHS:-12].sum(axis=0)
        ratio = np.where(then > 0, now / np.where(then > 0, then, 1), 1.0)
    out = []
    for _ in range(steps):
        y = one_step(model, np.array(hist))
        out.append(y)
        nxt = hist[-12] * ratio if len(hist) >= 12 else hist[-1].copy()
        nxt = np.array(nxt, dtype=float)
        nxt[0] = y
        hist.append(nxt)
    if not np.all(np.isfinite(out)):
        raise ValueError("non-finite DLinear output")
    return out


# --- univariate DLinear in sales units (current design): this car's last L months → its next month ---------

def features(window: np.ndarray, kernel: int) -> np.ndarray:
    """DLinear's inputs for one window of the car's own sales (units, no scaling): trend = moving average (replicate
    padding), remainder = sales − trend, then a 1 for the bias. Length 2L + 1."""
    x = np.asarray(window, dtype=float)
    pad = (kernel - 1) // 2
    padded = np.concatenate([np.repeat(x[:1], pad), x, np.repeat(x[-1:], pad)])
    trend = np.array([padded[i:i + kernel].mean() for i in range(len(x))])
    return np.concatenate([trend, x - trend, [1.0]])


def raw_step(model: dict, series: np.ndarray) -> float:
    """series: the car's cleaned monthly sales up to now → next month (units, never below 0)."""
    w = np.array(model["coef"], dtype=float)
    return max(0.0, float(features(series[-model["lookback"]:], model["kernel"]) @ w))


def raw_path(model: dict, series: np.ndarray, steps: int) -> list[float]:
    """Roll forward: each predicted month is appended to the input for the next."""
    s = list(np.asarray(series, dtype=float))
    out = []
    for _ in range(steps):
        y = raw_step(model, np.array(s))
        out.append(y)
        s.append(y)
    if not np.all(np.isfinite(out)):
        raise ValueError("non-finite DLinear output")
    return out


def latest_version() -> str | None:
    pointer = MODELS / "latest.json"
    if not pointer.exists():
        return None
    p = json.loads(pointer.read_text(encoding="utf-8"))
    return p.get("folder") or p["data_version"]


@lru_cache(maxsize=4)
def _load(version: str) -> tuple[dict, dict[str, dict]]:
    folder = MODELS / version
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    models = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json") if p.stem != "manifest"}
    return manifest, models


def _backtest_stats(model: dict) -> dict[str, Any]:
    """Absolute % error of 1/3/6/12-month totals at the retrained past cutoffs, and per-step error ratios for the band."""
    stats, ratios = {}, {}
    for h in BUCKETS:
        errs = []
        for run in model.get("backtest", []):
            rows = run["path"][:h]
            if len(rows) == h and all(r["actual"] is not None for r in rows) and sum(r["actual"] for r in rows):
                errs.append(abs(sum(r["forecast"] for r in rows) / sum(r["actual"] for r in rows) - 1) * 100)
        stats[str(h)] = {"n": len(errs), "median_ape": round(median(errs), 1) if errs else None}
    for run in model.get("backtest", []):
        for i, r in enumerate(run["path"]):
            if r["actual"] and r["forecast"] is not None:
                ratios.setdefault(i, []).append(r["actual"] / r["forecast"] if r["forecast"] else None)
    return {"buckets": stats, "step_ratios": {i: [x for x in v if x is not None] for i, v in ratios.items()}}


def current() -> dict[str, Any]:
    """Every target's DLinear result on the current data, with training and backtest records."""
    version = latest_version()
    now = D.data_version()
    inputs = D.assemble()
    if not version:
        return {"status": "untrained", "data_version": now, "targets": {},
                "note": "학습된 DLinear 모델 없음 — scripts/train_dlinear.py로 학습하세요."}
    manifest, models = _load(version)
    out: dict[str, Any] = {}
    for name, data in inputs.items():
        m = models.get(name)
        if not m or m.get("status") != "ok":
            out[name] = {"status": (m or {}).get("status", "untrained"), "reason": (m or {}).get("reason") or data.get("reason") or "모델 없음"}
            continue
        if data.get("status") != "ok":
            out[name] = {"status": "missing", "reason": data["reason"]}
            continue
        rows = np.array(data["values"], dtype=float)
        kind = m.get("kind")
        one = kind in ("one_step", "univariate")
        if kind == "univariate":  # the car's own sales only
            rows = clean(rows[:, :1], data["months"], set(m.get("abnormal", [])))[:, 0]
            path = raw_path(m, rows, PATH_MONTHS)
        elif one:
            rows = clean(rows, data["months"], set(m.get("abnormal", [])))
            path = one_step_path(m, rows, PATH_MONTHS)
        else:
            path = _run(m, rows, PATH_MONTHS)
        months = [D.shift(data["last"], i) for i in range(1, PATH_MONTHS + 1)]
        lower, upper = [], []
        if kind == "univariate":  # no backtest: the final model's training residuals (10% / 90%) × √(months ahead)
            q10, q90 = m.get("residual_q", [0.0, 0.0])
            for i, v in enumerate(path):
                lower.append(round(max(0.0, v + q10 * (i + 1) ** 0.5)))
                upper.append(round(max(0.0, v + q90 * (i + 1) ** 0.5)))
            bt = {"buckets": {str(h): {"n": 0, "median_ape": None} for h in BUCKETS}}
        else:
            bt = _backtest_stats(m)
            for i, v in enumerate(path):
                r = sorted(bt["step_ratios"].get(min(i, 11), []))
                lo, hi = (r[int(len(r) * 0.1)], r[min(len(r) - 1, int(len(r) * 0.9))]) if len(r) >= 4 else (0.75, 1.25)
                widen = 1.0 if i < 12 else 1.5
                lower.append(round(max(0.0, v * (1 - (1 - lo) * widen))))
                upper.append(round(v * (1 + (hi - 1) * widen)))
        lb = m["lookback"]
        fitted = {}
        for i in range(lb, len(rows)):  # one-step-ahead fit inside the history (for the chart)
            fitted[data["months"][i]] = round(raw_step(m, rows[:i]) if kind == "univariate" else one_step(m, rows[:i]) if one
                                              else _run(m, rows[:i], 1)[0])
        out[name] = {
            "status": "ok", "label": data["label"], "market": data["market"], "brand": data["brand"],
            "window": m["window"], "trained_on_last_month": m["last"], "last_month": data["last"],
            "channels": data["channels"], "channel_labels": D.CHANNEL_LABELS, "channel_sources": data["sources"],
            "notes": data["notes"], "training": m["training"],
            "months": months, "forecast": [round(v) for v in path], "lower": lower, "upper": upper,
            "fitted": fitted, "backtest": bt["buckets"],
            "backtest_runs": [{"cutoff": r["cutoff"], "path": [{"month": p["month"], "forecast": round(p["forecast"])} for p in r["path"]]}
                              for r in m.get("backtest", [])],
        }
    trained_on = manifest.get("data_version", version)
    return {"status": "ok" if trained_on == now else "stale", "data_version": now, "model_version": version,
            "trained_at": manifest["trained_at"], "torch": manifest.get("torch"), "settings": manifest["settings"],
            "note": "" if trained_on == now else f"모델은 데이터 {trained_on}로 학습됨, 현재 데이터는 {now} — 재학습 필요 (저장된 가중치로 추론 중)",
            "targets": out}


def diagnostics() -> dict[str, Any]:
    """Every target's DLinear training result for review (no backtest): the fixed setting, training record, the
    final model's in-sample fit (each month predicted from the months before it with the final model), the latest
    3 months' fit against actual, the residual band and the forecast."""
    from statistics import mean
    from app.agents import onto_engine as E
    s1 = current()
    kb = E.load_kb()
    roles = {t["target"]: t for t in kb["targets"]}
    out = {}
    for tid, d in s1["targets"].items():
        t = roles.get(tid, {})
        row: dict[str, Any] = {"target": tid, "label": d.get("label") or t.get("label", tid), "market": d.get("market") or t.get("market"),
                               "role": t.get("role", ""), "competes_with": t.get("competes_with", ""), "status": d["status"]}
        if d["status"] != "ok":
            out[tid] = {**row, "reason": d.get("reason")}
            continue
        hist = {m: int(v) for m, v in kb["sales"].get(tid, {}).items() if m <= d["last_month"]}
        hm = sorted(hist)
        lb = d["window"][0]
        bad = E.abnormal_months(kb, t) if t else {}
        fit_rows = [{"month": m, "fitted": d["fitted"][m], "actual": hist[m], "error_pct": round((d["fitted"][m] / hist[m] - 1) * 100, 1),
                     "abnormal": m in bad} for m in hm if m in d["fitted"] and hist.get(m)]
        normal = [r for r in fit_rows if not r["abnormal"]]
        last3 = normal[-3:]
        next3 = mean(d["forecast"][:3])
        lvl3 = mean(hist[m] for m in hm[-3:]) if len(hm) >= 3 else None
        out[tid] = {**row,
                    "data": {"first": hm[0] if hm else None, "last": d["last_month"], "months": len(hm),
                             "unit": {"US": "미국 판매", "EU": "독일 KBA 등록(유럽 대리 지표)", "KR": "한국 국내 판매"}.get(row["market"], row["market"])},
                    "model": {"lookback": lb, "horizon": d["window"][1], "trained_on_last_month": d["trained_on_last_month"], "notes": d["notes"]},
                    "training": d["training"],
                    "history": hist, "fitted": d["fitted"],
                    "forecast": [{"month": m, "forecast": f, "lower": lo, "upper": hi}
                                 for m, f, lo, hi in list(zip(d["months"], d["forecast"], d["lower"], d["upper"]))[:12]],
                    "abnormal": {m: f"{e['name']} ({E.WINDOW_KIND.get(k, k)})" for m, (e, k) in sorted(bad.items())},
                    "fit_recent": fit_rows[-12:],
                    "diagnosis": {"fit_median_ape": round(median(abs(r["error_pct"]) for r in normal), 1) if normal else None,
                                  "recent_fit_bias_pct": round((sum(r["fitted"] for r in last3) / sum(r["actual"] for r in last3) - 1) * 100, 1) if last3 else None,
                                  "next3_avg": round(next3), "last3_avg": round(lvl3) if lvl3 is not None else None,
                                  "last_actual": hist[hm[-1]] if hm else None,
                                  "next3_vs_last3_pct": round((next3 / lvl3 - 1) * 100, 1) if lvl3 else None}}
    return {"model_version": s1.get("model_version"), "data_version": s1.get("data_version"), "trained_at": s1.get("trained_at"),
            "settings": s1.get("settings"), "targets": out}
