#!/usr/bin/env python3
"""Stage 1: one DLinear model per target (vehicle × market) — the car's own last L months of sales in, its next month out.

No other input series and no normalisation of any kind: inputs and output are in sales units.
Model: the window is split into trend (moving average, replicate padding) and remainder; two linear maps (plus a bias)
give the next month. Parameters: 2 × L + 1. Fitted exactly by (ridge) least squares in PyTorch (torch.linalg.solve,
float64); the penalty is λ = α · mean diagonal of FᵀF, α from the grid, so it is comparable across cars without
rescaling the data. The bias is not penalised.

Policy-distorted months (data/models/dlinear/abnormal_months.json, from the ontology's event windows: pre-buy, demand
gap, strike, plant switch) are never a training answer; as inputs they are replaced by the level of the 3 months
before the run (backend dlinear.clean).

Setting: the same for every car — L = 12 months, no penalty (α = 0) (L = 6, then 3, only when 12 leaves fewer than 8 training
examples). No backtest and no setting selection.
Band: the final model's training residuals (actual − fitted, 10% and 90%) × √(months ahead).
Months beyond the first: rolled forward with the model's own predictions (backend dlinear.raw_path).

Artifacts:
  data/models/dlinear/<data_version>-uni/<target>.json   coefficients, residual band, training record
  data/models/dlinear/<data_version>-uni/manifest.json   summary of the run
  data/models/dlinear/latest.json                        pointer to the folder in use

Usage: .venv/bin/python scripts/train_dlinear.py [--targets T1,T2]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.agents import stage1_data as D  # noqa: E402  (plain csv module)
from app.agents import dlinear as I  # noqa: E402  (numpy inference shared with the backend)
from app.agents.dlinear import features  # noqa: E402

OUT = ROOT / "data/models/dlinear"
ABNORMAL = OUT / "abnormal_months.json"
LOOKBACKS = (12, 6, 3)   # 12 for every car; shorter only when the history has too few examples
ALPHA = 0.0   # no penalty: plain least squares (minimum-norm solution, since trend + remainder = sales)
MIN_EXAMPLES = 8
PATH_MONTHS = 24


def kernel_for(lookback: int) -> int:
    return {24: 7, 12: 5, 6: 3}.get(lookback, 3)


def fit(series: np.ndarray, months: list[str], abnormal: set[str], lookback: int, alpha: float) -> dict | None:
    """Least squares on every month i ≥ L that is not abnormal: features of months i−L..i−1 → sales in month i."""
    k = kernel_for(lookback)
    idx = [i for i in range(lookback, len(series)) if months[i] not in abnormal]
    if len(idx) < MIN_EXAMPLES:
        return None
    F = torch.tensor(np.stack([I.features(series[i - lookback:i], k) for i in idx]), dtype=torch.float64)
    y = torch.tensor(np.array([series[i] for i in idx]), dtype=torch.float64)
    G = F.T @ F
    p = G.shape[0]
    pen = torch.eye(p, dtype=torch.float64) * (alpha * torch.diagonal(G)[:-1].mean() if alpha else 0.0)
    pen[-1, -1] = 0.0  # no penalty on the bias
    if alpha:
        coef = torch.linalg.solve(G + pen, F.T @ y)
    else:
        coef = torch.linalg.lstsq(F, y.unsqueeze(1), driver="gelsd").solution.squeeze(1)  # minimum-norm exact fit
    resid = F @ coef - y
    return {"kind": "univariate", "lookback": lookback, "horizon": 1, "kernel": k, "alpha": alpha,
            "coef": coef.tolist(), "fit": {"examples": len(idx), "rmse_units": round(float(torch.sqrt((resid ** 2).mean())), 1)}}


def train_target(name: str, data: dict, abnormal: set[str]) -> dict:
    """One fixed setting for every car (no backtest, no selection): lookback 12, no penalty, a shorter lookback only
    when the history has too few training examples. The band comes from the final model's training residuals."""
    raw = np.array(data["values"], dtype=float)[:, 0]
    months = data["months"]
    series = I.clean(raw[:, None], months, abnormal)[:, 0]
    started = time.time()
    model, used = None, None
    for lb in LOOKBACKS:
        model = fit(series, months, abnormal, lb, ALPHA)
        if model:
            used = lb
            break
    if not model:
        return {"target": name, "status": "insufficient", "reason": f"이력 {len(series)}개월 — 학습 예제 {MIN_EXAMPLES}개 미만"}
    k = model["kernel"]
    coef = np.array(model["coef"])
    idx = [i for i in range(used, len(series)) if months[i] not in abnormal]
    resid = np.array([raw[i] - features(series[i - used:i], k) @ coef for i in idx])  # actual − fitted, sales units
    q10, q90 = (float(np.quantile(resid, 0.1)), float(np.quantile(resid, 0.9))) if len(resid) else (0.0, 0.0)
    forecast = I.raw_path(model, series, PATH_MONTHS)
    return {"target": name, "status": "ok", "label": data["label"], "market": data["market"], "brand": data["brand"],
            "channels": ["target"], "channel_sources": data["sources"], "notes": data["notes"],
            "first": data["first"], "last": data["last"], "window": [used, 1], **model,
            "abnormal": sorted(abnormal), "residual_q": [round(q10, 1), round(q90, 1)],
            "training": {"kind": "univariate", "inputs": "이 차종 판매만 (정규화 없음)", "method": "최소제곱 (PyTorch)",
                         "setting": f"고정: 입력 {used}개월, 벌점 없음" + ("" if used == LOOKBACKS[0] else f" (이력이 짧아 {LOOKBACKS[0]}개월 대신)"),
                         "months": len(series), "examples": model["fit"]["examples"], "lookback": used, "alpha": ALPHA,
                         "excluded_months": [m for m in months if m in abnormal], "fit_rmse_units": model["fit"]["rmse_units"],
                         "residual_q": [round(q10, 1), round(q90, 1)]},
            "forecast": [round(v, 1) for v in forecast], "forecast_months": [D.shift(months[-1], i) for i in range(1, PATH_MONTHS + 1)],
            "seconds": round(time.time() - started, 2)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--targets", default="")
    args = parser.parse_args()
    data = D.assemble()
    abnormal = json.loads(ABNORMAL.read_text(encoding="utf-8"))["targets"] if ABNORMAL.exists() else {}
    wanted = [t for t in data if not args.targets or t in args.targets.split(",")]
    version = D.data_version()
    folder_name = f"{version}-uni"
    code = hashlib.sha256(Path(__file__).read_bytes() + (ROOT / "backend/app/agents/stage1_data.py").read_bytes()
                          + (ROOT / "backend/app/agents/dlinear.py").read_bytes()).hexdigest()[:12]
    folder = OUT / folder_name
    folder.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name in wanted:
        if data[name]["status"] != "ok":
            result = {"target": name, "status": "missing", "reason": data[name]["reason"]}
        else:
            result = train_target(name, data[name], set(abnormal.get(name, {})))
        (folder / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        summary[name] = {k: result.get(k) for k in ("status", "reason", "window", "last", "seconds")} | (
            {"setting": result["training"]["setting"], "examples": result["training"]["examples"],
             "rmse": result["training"]["fit_rmse_units"], "next6": [round(x) for x in result["forecast"][:6]]}
            if result["status"] == "ok" else {})
        print(name, json.dumps(summary[name], ensure_ascii=False), flush=True)
    manifest = {"data_version": version, "folder": folder_name, "code_version": code,
                "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "torch": torch.__version__,
                "settings": {"kind": "univariate", "inputs": "target only", "normalisation": "none", "method": "ridge least squares",
                             "lookback": "12 (6 or 3 if too few examples)", "alpha": ALPHA, "min_examples": MIN_EXAMPLES, "backtest": "none",
                             "band": "final model training residuals (10%/90%) × √(months ahead)",
                             "path_months": PATH_MONTHS, "abnormal": "excluded as answers, inputs replaced by the 3 months before the run"},
                "targets": summary}
    if args.targets and (folder / "manifest.json").exists():
        old = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        manifest["targets"] = old["targets"] | summary
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "latest.json").write_text(json.dumps({"data_version": version, "folder": folder_name, "trained_at": manifest["trained_at"]}),
                                     encoding="utf-8")
    print("saved", folder)


if __name__ == "__main__":
    main()
