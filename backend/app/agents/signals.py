"""Manually placed market data the live persona reads as facts.

Inventory, MSRP, incentives, transaction prices, macro series and dated events go
in data/signals/ (format: data/signals/README.md). All files are optional; a
missing folder just means no data section in the prompt.

  *.csv        monthly series, long format: series,target,month,value[,unit,published_on,source]
  catalog.csv  one row per series: series,name,unit,description[,low,high,low_meaning,high_meaning]
  events.csv   dated events: date,target,event[,effect,source]

A row is shown only once it was public (published_on, or the end of its month
when published_on is blank). Latest values outside a catalog's low/high range are
flagged in code so the model does not have to compare numbers itself.
"""

from __future__ import annotations

import csv
import logging
import re
from dataclasses import dataclass, field
from datetime import date

from app.agents.persona import month_end, shift
from app.agents.report_research import PROJECT_ROOT

SIGNALS_DIR = PROJECT_ROOT / "data/signals"
CATALOG = "catalog.csv"
EVENTS = "events.csv"
MONTHS_SHOWN = 24
INDUSTRY = "industry"

log = logging.getLogger(__name__)


@dataclass
class Signals:
    rows: list[dict] = field(default_factory=list)       # series, target, month, value, unit, published_on, source
    catalog: dict[str, dict] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _month(text: str) -> str | None:
    match = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", text.strip())
    return f"{match[1]}-{int(match[2]):02d}" if match and 1 <= int(match[2]) <= 12 else None


def _day(text: str) -> str | None:
    try:
        return date.fromisoformat(text.strip()).isoformat()
    except ValueError:
        return None


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", "").replace("$", "").replace("%", "").strip())
    except ValueError:
        return None


def _read(path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(handle)]


def load_signals() -> Signals:
    signals = Signals()
    if not SIGNALS_DIR.exists():
        return signals
    for path in sorted(SIGNALS_DIR.glob("*.csv")):
        name = path.name
        try:
            rows = _read(path)
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            signals.warnings.append(f"{name}: 읽을 수 없음 ({exc})")
            continue
        if name == CATALOG:
            signals.catalog.update({r["series"]: r for r in rows if r.get("series")})
        elif name == EVENTS:
            for n, r in enumerate(rows, 2):
                day = _day(r.get("date", ""))
                if not day or not r.get("event"):
                    signals.warnings.append(f"{name}:{n}: date(YYYY-MM-DD)와 event가 필요함")
                    continue
                signals.events.append({**r, "date": day, "target": r.get("target") or INDUSTRY})
        else:
            for n, r in enumerate(rows, 2):
                month, value = _month(r.get("month", "")), _number(r.get("value", ""))
                published = _day(r["published_on"]) if r.get("published_on") else month and month_end(month).isoformat()
                if not (r.get("series") and r.get("target") and month and value is not None and published):
                    signals.warnings.append(f"{name}:{n}: series, target, month(YYYY-MM), 숫자 value가 필요함")
                    continue
                signals.rows.append({"series": r["series"], "target": r["target"], "month": month, "value": value,
                                     "unit": r.get("unit", ""), "published_on": published, "source": r.get("source") or name})
    for warning in signals.warnings:
        log.warning("signals: %s", warning)
    return signals


def _wanted(target: str, targets: list[str], question: str) -> bool:
    """Rows for the named targets, their brands and the market; everything when no target is named."""
    if not targets:
        return True
    lowered = target.lower()
    wanted = {t.lower() for t in targets} | {t.split("_")[0].lower() for t in targets} | {INDUSTRY}
    # market-level series (US, EU, GLOBAL) and brand supply series (e.g. "US:Kia") of the asked targets
    from app.agents import persona
    rows = [r for r in persona.TARGET_ROWS if r["target"] in targets]
    markets = {r["market"] for r in rows}
    wanted |= {"global"} | {m.lower() for m in markets} | {f"{m}:{t.split('_')[0]}".lower() for m in markets for t in targets}
    model = lowered.split("_", 1)[-1].replace("_", " ")
    return lowered in wanted or (len(model) > 2 and model in question.lower())


def _fmt(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 or value == int(value) else f"{value:,.2f}"


def _change(now: float, before: float | None) -> str:
    return f"{(now / before - 1) * 100:+.0f}%" if before else "n/a"


def _flag(value: float, meta: dict) -> str | None:
    low, high = _number(meta.get("low", "")), _number(meta.get("high", ""))
    if low is not None and value < low:
        return f"기준 {_fmt(low)} 미만 → {meta.get('low_meaning') or '낮음'}"
    if high is not None and value > high:
        return f"기준 {_fmt(high)} 초과 → {meta.get('high_meaning') or '높음'}"
    return None


def signals_section(signals: Signals, as_of: str, targets: list[str], question: str) -> tuple[str, int, int]:
    """Prompt section with the series and events public by as_of; returns (text, series shown, events shown)."""
    series: dict[tuple[str, str], dict[str, dict]] = {}
    for row in signals.rows:
        if row["published_on"] <= as_of and _wanted(row["target"], targets, question):
            # A later file wins for the same series/target/month (e.g. a revised figure)
            series.setdefault((row["series"], row["target"]), {})[row["month"]] = row
    lines, flags = [], []
    for (name, target), by_month in sorted(series.items()):
        meta = signals.catalog.get(name, {})
        months = sorted(by_month)[-MONTHS_SHOWN:]
        cells = []
        for m in months:
            value = by_month[m]["value"]
            prev_year = by_month.get(shift(m, -12), {}).get("value")
            prev_month = by_month.get(shift(m, -1), {}).get("value")
            cells.append(f"{m}:{_fmt(value)}(전년 {_change(value, prev_year)}, 전월 {_change(value, prev_month)})")
        latest = by_month[months[-1]]
        unit = meta.get("unit") or latest["unit"]
        label = meta.get("name") or name
        sources = sorted({by_month[m]["source"] for m in months})
        description = f" — {meta['description']}" if meta.get("description") else ""
        lines.append(f"[{name} | {target}] {label}{f' ({unit})' if unit else ''}{description}"
                     f" | 출처 {', '.join(sources)}\n  " + " ".join(cells))
        if flag := _flag(latest["value"], meta):
            flags.append(f"- {label} [{target}] {latest['month']} {_fmt(latest['value'])}{unit and ' ' + unit}: {flag}")

    start = shift(as_of[:7], -MONTHS_SHOWN) + "-01"
    events = sorted((e for e in signals.events if e["date"] >= start and _wanted(e["target"], targets, question)),
                    key=lambda e: e["date"])
    event_lines = []
    for e in events:
        effect = f" → {e['effect']}" if e.get("effect") else ""
        source = f" ({e['source']})" if e.get("source") else ""
        planned = " (예정)" if e["date"] > as_of else ""
        event_lines.append(f"- {e['date']}{planned} [{e['target']}] {e['event']}{effect}{source}")

    parts = ["## 시장 데이터 (data/signals, 수동 입력 · 괄호는 전년·전월 대비)",
             "\n".join(lines) or "(질문 대상의 데이터 없음)"]
    if flags:
        parts += ["### 코드가 계산한 신호 (최신값이 기준을 벗어남)", "\n".join(flags)]
    parts += ["### 이벤트 (최근 24개월과 예정)", "\n".join(event_lines) or "(없음)"]
    return "\n".join(parts), len(lines), len(event_lines)
