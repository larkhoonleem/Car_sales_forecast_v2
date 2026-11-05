"""Train a DLinear sales baseline and save a monthly forecast plot.

This is the focused, single-series version of the DLinear workflow in
Demand_forecast_v5: train on a target's history, forecast future months, and
plot actuals beside the forecast. All-zero rows at the end of the supplied
wide dataset are treated as placeholders for unknown future sales.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset


ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "data" / "car_sales_monthly.csv"
OUTPUT_DIR = ROOT / "output"


class DLinear(nn.Module):
    """Classic DLinear: decompose each window, then linearly project both parts."""

    def __init__(self, lookback: int, horizon: int, moving_avg: int = 25):
        super().__init__()
        if moving_avg % 2 == 0:
            moving_avg += 1
        self.moving_avg = moving_avg
        self.trend_projection = nn.Linear(lookback, horizon)
        self.seasonal_projection = nn.Linear(lookback, horizon)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x has shape [batch, lookback]. Replicate padding keeps the length fixed.
        pad = (self.moving_avg - 1) // 2
        padded = nn.functional.pad(x.unsqueeze(1), (pad, pad), mode="replicate")
        trend = nn.functional.avg_pool1d(padded, kernel_size=self.moving_avg).squeeze(1)
        seasonal = x - trend
        return self.trend_projection(trend) + self.seasonal_projection(seasonal)


def load_series(path: Path, target: str) -> pd.Series:
    df = pd.read_csv(path)
    if "year_month" not in df or target not in df:
        raise ValueError(f"'{target}' must be a column in {path}")
    dates = pd.to_datetime(df["year_month"], format="%Y-%m")
    values = pd.to_numeric(df[target], errors="coerce")
    series = pd.Series(values.to_numpy(dtype=float), index=dates, name=target)
    # The source file has zero-filled future rows. Sales are nonzero historically;
    # first zero after the final observed sale and later rows are placeholders.
    observed = series.ne(0) & series.notna()
    if not observed.any():
        raise ValueError(f"No observed non-zero sales found for {target}")
    observed_dates = observed[observed].index
    first_observed, last_observed = observed_dates[0], observed_dates[-1]
    series = series.loc[first_observed:last_observed].asfreq("MS")
    if series.isna().any():
        missing_dates = series[series.isna()].index.strftime("%Y-%m").tolist()
        raise ValueError(f"Missing interior sales observations for {target}: {missing_dates[:5]}")
    return series


def make_windows(values: np.ndarray, lookback: int, horizon: int):
    xs, ys = [], []
    for end in range(lookback, len(values) - horizon + 1):
        xs.append(values[end - lookback : end])
        ys.append(values[end : end + horizon])
    if not xs:
        raise ValueError("Not enough history for the selected lookback and horizon")
    return np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.float32)


def fit_forecast(series: pd.Series, lookback: int, horizon: int, epochs: int, seed: int):
    torch.manual_seed(seed)
    values = series.to_numpy(dtype=np.float32)
    mean, scale = float(values.mean()), float(values.std() or 1.0)
    normalized = (values - mean) / scale
    xs, ys = make_windows(normalized, lookback, horizon)

    # Keep the latest rolling windows for validation, as in v5's held-out window.
    val_count = min(6, max(1, len(xs) // 5))
    x_train, y_train = xs[:-val_count], ys[:-val_count]
    x_val, y_val = xs[-val_count:], ys[-val_count:]
    if len(x_train) == 0:
        x_train, y_train = xs, ys
        x_val, y_val = xs[-1:], ys[-1:]

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(x_train), torch.from_numpy(y_train)),
        batch_size=32,
        shuffle=False,
    )
    model = DLinear(lookback, horizon)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-6)
    loss_fn = nn.MSELoss()
    best_loss, best_state, stale = float("inf"), None, 0
    for _ in range(epochs):
        model.train()
        for xb, yb in train_loader:
            optimizer.zero_grad()
            loss_fn(model(xb), yb).backward()
            nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
        model.eval()
        with torch.no_grad():
            val_loss = loss_fn(model(torch.from_numpy(x_val)), torch.from_numpy(y_val)).item()
        if val_loss < best_loss:
            best_loss, best_state, stale = val_loss, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            stale += 1
            if stale >= 20:
                break
    if best_state is not None:
        model.load_state_dict(best_state)

    # Estimate a descriptive interval from errors on held-out rolling windows.
    model.eval()
    with torch.no_grad():
        val_pred = model(torch.from_numpy(x_val)).numpy()
        next_pred = model(torch.from_numpy(normalized[-lookback:]).reshape(1, -1)).numpy()[0]
    residuals = (y_val - val_pred) * scale
    lower_err, upper_err = np.quantile(residuals, [0.1, 0.9])
    pred = next_pred * scale + mean
    return pred, pred + lower_err, pred + upper_err


def save_plot(series: pd.Series, forecast: pd.DataFrame, target: str, path: Path):
    fig, ax = plt.subplots(figsize=(12, 5.2))
    ax.plot(series.index, series.values, color="#f07820", label="actual", linewidth=1.8)
    ax.plot(forecast.index, forecast["forecast"], color="#1676d2", label="forecast", linewidth=2)
    ax.fill_between(
        forecast.index, forecast["lower"], forecast["upper"],
        color="#1676d2", alpha=0.18, label="validation residual range",
    )
    ax.axvline(series.index[-1], color="#777", linestyle="--", linewidth=1)
    ax.set_title(target.replace("_", " "))
    ax.set_ylabel("Monthly sales")
    ax.grid(True, alpha=0.35)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA_PATH)
    parser.add_argument("--target", default="Toyota_Camry")
    parser.add_argument("--horizon", type=int, default=12)
    parser.add_argument("--lookback", type=int, default=24)
    parser.add_argument("--epochs", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    series = load_series(args.data, args.target)
    pred, lower, upper = fit_forecast(series, args.lookback, args.horizon, args.epochs, args.seed)
    dates = pd.date_range(series.index[-1] + pd.offsets.MonthBegin(1), periods=args.horizon, freq="MS")
    forecast = pd.DataFrame({"forecast": pred, "lower": lower, "upper": upper}, index=dates)

    run_dir = OUTPUT_DIR / pd.Timestamp.now().strftime("%Y%m%d")
    run_dir.mkdir(parents=True, exist_ok=True)
    stem = f"Dlinear_{args.target}"
    forecast.rename_axis("date").to_csv(run_dir / f"{stem}.csv", float_format="%.2f")
    save_plot(series, forecast, args.target, run_dir / f"{stem}_monthly.png")
    print(f"Observed through {series.index[-1]:%Y-%m}; forecast saved under {run_dir}")


if __name__ == "__main__":
    main()
