"""PyMuPDF text extraction for analyst reports.

Works on PDF text blocks instead of a flat page dump: narrative blocks are kept
and their wrapped lines re-joined, table/chart blocks are dropped except the
brokerage's own sales-volume (and FX) rows, and everything after the
compliance/back-matter section is cut. The result is what the LLM reads.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

_HANGUL = re.compile(r"[가-힣]")
_NUMBER_CELL = re.compile(r"^\(?[-+]?[\d,]*\.?\d+\)?\s*(%|%p|x|배)?$")
_PERIOD_CELL = re.compile(r"^(\d{4}[EFP]?|\d[QH]\d{2}[EFP]?|\d{2}\.\d{1,2}|\d{4}\.\d{1,2})$")
_VOLUME_LABEL = re.compile(
    r"(판매량|판매 ?대수|글로벌 ?판매|도매 ?판매|소매 ?판매|출하|생산량|Sales volume|Wholesale|Retail|KRW/USD|원/달러)",
    re.IGNORECASE,
)
_GROWTH_LABEL = re.compile(r"^\(?%?\s*(yoy|YoY|증감률|성장률)", re.IGNORECASE)
_BACK_MATTER = re.compile(
    r"^\s*(Compliance Notice|투자등급 및 적용 ?기준|투자의견 및 목표주가 변동|투자의견 변동내역|"
    r"재무상태표|Financial Statements?|본 조사분석자료는|당사는 (본|동) 자료)"
)


def _join_lines(lines: list[str]) -> str:
    """Re-join wrapped lines; Korean justified text often breaks mid-word."""
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out and _HANGUL.match(out[-1]) and _HANGUL.match(line[0]):
            out += line
        else:
            out += (" " if out else "") + line
    return out


def _table_rows(lines: list[str]) -> list[list[str]]:
    """Group a table block's cells into rows: a label cell followed by value cells."""
    rows: list[list[str]] = []
    for cell in (c.strip() for c in lines):
        if not cell:
            continue
        is_value = bool(_NUMBER_CELL.match(cell) or _PERIOD_CELL.match(cell) or cell in {"-", "n/a", "NA"})
        if is_value and rows:
            rows[-1].append(cell)
        else:
            rows.append([cell])
    return rows


def _is_narrative(lines: list[str]) -> bool:
    text = " ".join(lines)
    hangul = len(_HANGUL.findall(text))
    digits = sum(ch.isdigit() for ch in text)
    if hangul < 12:
        return False
    # Narrative lines are long; table blocks are many short cells.
    avg_line = sum(len(l) for l in lines) / max(1, len(lines))
    return avg_line >= 18 and digits / max(1, len(text)) < 0.35


def _paragraphs(lines: list[tuple[float, float, float, str]]) -> list[str]:
    """Rebuild paragraphs from narrative line blocks: by column, top to bottom, split on gaps."""
    columns: dict[int, list[tuple[float, float, float, str]]] = {}
    for x0, y0, y1, text in lines:
        columns.setdefault(round(x0 / 25), []).append((x0, y0, y1, text))
    paragraphs: list[str] = []
    for key in sorted(columns):
        current: list[str] = []
        last_bottom = None
        for x0, y0, y1, text in sorted(columns[key], key=lambda item: item[1]):
            height = max(1.0, y1 - y0)
            if last_bottom is not None and y0 - last_bottom > min(height, 14) * 0.6:
                paragraphs.append(_join_lines(current))
                current = []
            current.extend(text.split("\n"))
            last_bottom = y1
        if current:
            paragraphs.append(_join_lines(current))
    return [p for p in paragraphs if p]


def extract_report_text(pdf_path: Path) -> tuple[str, str]:
    """Return (full_text, llm_text).

    full_text is every text line, used to verify quotes; llm_text is the
    filtered narrative plus volume/FX table rows that is sent to the model.
    """
    full_parts: list[str] = []
    kept: list[str] = []
    stopped = False
    with pymupdf.open(pdf_path) as doc:
        for page_no, page in enumerate(doc):
            narrative: list[tuple[float, float, float, str]] = []
            short_lines: list[tuple[float, float, float, str]] = []
            table_rows: list[str] = []
            last_header: list[str] | None = None
            after_volume = False
            for x0, y0, x1, y1, text, _, block_type in page.get_text("blocks", sort=True):
                if block_type != 0 or not text.strip():
                    continue
                lines = [l for l in text.split("\n") if l.strip()]
                full_parts.append("\n".join(lines))
                if stopped:
                    continue
                if page_no > 0 and any(_BACK_MATTER.match(l) for l in lines):
                    stopped = True
                    continue
                if _is_narrative(lines):
                    narrative.append((x0, y0, y1, "\n".join(lines)))
                    continue
                if len(lines) == 1 and len(_HANGUL.findall(lines[0])) >= 2:
                    short_lines.append((x0, y0, y1, lines[0]))
                for row in _table_rows(lines):
                    values = row[1:]
                    if len(values) >= 3 and sum(bool(_PERIOD_CELL.match(v)) for v in values) >= len(values) - 1:
                        last_header = row  # period header of the following table rows
                        after_volume = False
                    elif len(values) >= 3 and (_VOLUME_LABEL.search(row[0]) or (after_volume and _GROWTH_LABEL.match(row[0]))):
                        if last_header:
                            table_rows.append("  ".join(last_header))
                            last_header = None
                        table_rows.append("  ".join(row))
                        after_volume = bool(_VOLUME_LABEL.search(row[0]))
                    else:
                        after_volume = False
            # A short last line of a paragraph ("…으로 예상한다.") fails the narrative test on its
            # own; keep it when it sits in a narrative column right below a narrative line.
            for line in short_lines:
                if any(abs(line[0] - n[0]) < 3 and 0 <= line[1] - n[2] < (n[2] - n[1]) * 1.2 for n in narrative):
                    narrative.append(line)
            kept.extend(_paragraphs(narrative))
            kept.extend(table_rows)
    return "\n".join(full_parts), "\n\n".join(kept)
