#!/usr/bin/env python3
"""Make the kinetic rules general (any car maker) and add the oil, conflict and macro rules.

Edits in place:
  data/evidence/report_reasoning/causal_patterns.json  heuristics: general texts for H1-H14, H11 removed,
                                                        H15-H19 added (origin "manual") with supporting chains
  data/ontology/mechanisms.json                         maker names removed from texts, M31-M34 added, links,
                                                        heuristic -> mechanism map (H11 removed, H15-H19 added)
Run inside the backend (needs report chains):  python scripts/generalize_rules.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.agents import report_reasoning as rr  # noqa: E402

PATTERNS = ROOT / "data/evidence/report_reasoning/causal_patterns.json"
MECHANISMS = ROOT / "data/ontology/mechanisms.json"

RULES = {
    "H1": "친환경차 보조금·세액공제 자격이 확대되면 EV 판매와 믹스가 높아지고, 자격을 잃으면 EV 판매가 줄되 리스·플릿 전환이나 제조사 인센티브로 일부 방어된다.",
    "H2": "반도체·핵심부품·물류 부족이나 파업·화재·라인 중단이 생기면 해당 생산지 차량의 당기 판매가 줄고, 정상화가 확인되면 이후 판매가 반등한다.",
    "H3": "딜러·차종 재고가 부족하면 수요가 강해도 실제 판매는 잠재수요를 밑돌고, 재고가 회복되면 판매가 늘어난다.",
    "H4": "수요가 공급을 웃돌면 재고와 인센티브가 낮아지고, 생산 정상화로 재고가 쌓이면 인센티브가 다시 늘어 판매를 떠받친다.",
    "H5": "주력 시장의 수요가 둔화하거나 경쟁이 심해지면 점유율 방어를 위한 인센티브와 판매비용이 늘고, 세그먼트 안 점유율 변화가 차종 판매를 좌우한다.",
    "H6": "수요가 강한 세그먼트(SUV·HEV·고급차 등)에 신차가 출시되고 공급이 늘면 그 차종과 브랜드의 판매·점유율이 오르고, 같은 세그먼트 경쟁차의 판매는 줄어든다.",
    "H7": "관세 부과나 보조금·세액공제 종료가 예고되면 종료 전에는 선수요로 판매가 늘고, 종료 후에는 수요 공백과 높은 기저로 판매가 줄어든다.",
    "H8": "관세가 차량 가격과 부품 원가에 반영되면 수입차 수요와 수출 판매가 줄고, 현지 생산 확대·공급 재배치·인센티브 축소가 대응 변수가 된다.",
    "H9": "금리·차량 가격·월 납입액이 오르면 구매여력이 약해져 판매 회복이 제한되고, 금리 하락과 할인 확대가 함께 나타나면 판매가 늘어난다.",
    "H10": "전년의 공급 차질·파업·판매 집중이 만든 기저를 따로 조정해, 낮은 기저에서는 증가율을 높이고 높은 기저에서는 실제 수요가 양호해도 성장률을 낮춘다.",
    "H12": "백오더와 초과수요가 충분할 때 부품 수급·생산·재고가 회복되면 늘어난 생산이 빠르게 판매로 전환된다.",
    "H13": "EV·HEV 신차가 출시돼도 초기 램프업, 생산지 전환, 늦은 출시로 실제 출하 기간이 짧으면 당기 판매 기여는 제한적이다.",
    "H14": "영업일·판매일 변화는 실질 수요와 분리해 판매량을 보정하며, 일수가 부족해 줄어든 실적을 구조적 부진으로 해석하지 않는다.",
    "H15": "휘발유·경유 가격(유가)이 오르면 내연기관차의 연료비 부담이 커져 EV·HEV 수요가 늘고, 유가가 내리면 EV의 연료비 이점이 줄어 EV 수요가 약해진다. EV 판매에 가장 큰 영향을 주는 변수로 먼저 확인한다.",
    "H16": "산유국·해상 운송로가 걸린 전쟁·분쟁이 일어나면 유가 상승을 통해 EV 수요를 높이지만, 공급망·물류 차질과 소비심리 위축으로 신차 수요 전체는 낮출 수 있어 두 경로를 함께 본다.",
    "H17": "경기와 소비자 심리가 나빠지면 내구재인 신차 구매를 미뤄 판매가 줄고, 경기와 심리가 회복되면 미뤄 둔 수요가 돌아와 판매가 늘어난다.",
    "H18": "물가 상승률이 높으면 실질 구매력이 떨어지고 금리 인상 압력이 커져 신차 판매가 줄며, 물가가 안정되면 판매 회복을 돕는다.",
    "H19": "실업률이 오르면 가계 소득과 신용이 약해져 신차 판매가 줄고, 고용이 개선되면 판매를 떠받친다.",
}
# Report chains that support each new rule (claim or quote mentions the driver)
TOPICS = {
    "H15": r"유가|휘발유|가솔린|연료비|기름값|oil price|gas price|gasoline|fuel price",
    "H16": r"(?<!무역)(?<!가격 )(?<!가격)전쟁|(?<!무역)분쟁|이란|호르무즈|중동 사태|우크라이나|홍해|지정학|(?<!trade )war\b|conflict|Hormuz",
    "H17": r"소비심리|소비 심리|경기 둔화|경기 침체|경기 회복|매크로|소비 부진|consumer sentiment|consumer confidence|recession|economic",
    "H18": r"물가|인플레이션(?! ?감축)|inflation(?! reduction)|CPI",
    "H19": r"실업|고용|일자리|unemployment|jobs|labor market",
}
NEW_MECHANISMS = [
    {"id": "M31", "name": "연료비(유가)와 EV 경제성", "driver": "fuel_price", "direction": "up",
     "description": "휘발유·경유 가격이 오르면 내연기관차의 주행비가 늘어 EV·HEV의 총소유비용 우위가 커지고 전동화 차량 구매가 늘어난다. 유가가 내리면 반대로 EV 수요가 약해진다."},
    {"id": "M32", "name": "지정학 분쟁과 에너지·공급망 충격", "driver": "conflict", "direction": "mixed",
     "description": "산유국·해상 운송로가 걸린 전쟁·분쟁은 유가를 끌어올리고 해운·부품 공급을 흔들며, 소비자 불안과 원가 상승을 함께 부른다."},
    {"id": "M33", "name": "물가 상승과 실질 구매력 하락", "driver": "inflation", "direction": "down",
     "description": "물가가 오르면 가계의 실질 소득이 줄고 금리 인상 압력이 커져 고가 내구재인 신차 구매가 늦어진다."},
    {"id": "M34", "name": "고용·가계소득 약화", "driver": "employment", "direction": "down",
     "description": "실업이 늘면 가계 소득과 대출 심사가 약해져 신차 구매 여력이 줄어든다. 고용이 좋아지면 반대로 구매가 늘어난다."},
]
NEW_LINKS = [
    {"source": "M32", "target": "M31", "relation": "causes", "rationale": "분쟁으로 원유 공급 우려가 커지면 유가와 소비자 연료 가격이 오른다."},
    {"source": "M32", "target": "M19", "relation": "causes", "rationale": "분쟁 지역의 해상 운송로가 막히면 부품·완성차 물류가 늦어진다."},
    {"source": "M32", "target": "M1", "relation": "causes", "rationale": "전쟁 불확실성과 에너지 가격 상승은 소비심리를 낮춘다."},
    {"source": "M31", "target": "M27", "relation": "amplifies", "rationale": "연료비가 오르면 친환경차 선호가 강해진다."},
    {"source": "M33", "target": "M10", "relation": "causes", "rationale": "물가 상승은 금리 인상과 차량 가격 상승으로 이어져 구매여력을 압박한다."},
    {"source": "M34", "target": "M1", "relation": "causes", "rationale": "고용이 약해지면 소비심리와 차량 구매 의향이 낮아진다."},
]
HEURISTIC_MECHANISMS = {"H15": ["M31", "M27"], "H16": ["M32", "M31", "M19"], "H17": ["M1", "M12"], "H18": ["M33", "M10"], "H19": ["M34", "M1"]}

MAKER = [  # maker-specific wording → general wording (mechanism texts)
    (r"현대차·기아(?:의|가|는|와)?\s*", ""), (r"현대·기아(?:의|가|는)?\s*", ""), (r"현대차(?:의|가|는)?\s*", ""), (r"기아(?:의|가|는)?\s*", ""),
    (r"제네시스", "고급 브랜드"), (r"\s{2,}", " "),
]


def general(text: str) -> str:
    for pattern, repl in MAKER:
        text = re.sub(pattern, repl, text)
    return text.strip()


def main() -> None:
    p = json.loads(PATTERNS.read_text(encoding="utf-8"))
    chains = rr._all_chains()
    by_id = {h["id"]: h for h in p["heuristics"] if h["id"] != "H11"}
    for hid, text in RULES.items():
        if hid in by_id and by_id[hid].get("origin") != "manual":
            by_id[hid]["rule"] = text
            continue
        # the claim must name the driver; the quote only fills up when fewer than 6 claims do
        in_claim = [c for c in chains if re.search(TOPICS[hid], c["claim"], re.I)]
        in_quote = [c for c in chains if c not in in_claim and re.search(TOPICS[hid], c.get("quote", ""), re.I)]
        found = sorted(in_claim, key=lambda c: c["date"], reverse=True)[:12]
        if len(found) < 6:
            found += sorted(in_quote, key=lambda c: c["date"], reverse=True)[:6 - len(found)]
        groups: dict[str, int] = {}
        for c in found:
            groups[c.get("source_group", "korea_broker")] = groups.get(c.get("source_group", "korea_broker"), 0) + 1
            p["chain_index"].setdefault(c["id"], {k: c.get(k) for k in ("id", "date", "brokerage", "entity", "region", "claim", "quote",
                                                                          "mechanism", "direction", "source_url", "source_group", "segment")})
        by_id[hid] = {"rule": text, "chain_ids": [c["id"] for c in found], "source_groups": groups, "id": hid, "origin": "manual"}
        print(hid, len(found), "chains")
    p["heuristics"] = sorted(by_id.values(), key=lambda h: int(h["id"][1:]))
    PATTERNS.write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")

    m = json.loads(MECHANISMS.read_text(encoding="utf-8"))
    for x in m["mechanisms"]:
        x["description"] = general(x["description"])
        x["name"] = general(x["name"])
    for link in m["links"]:
        link["rationale"] = general(link["rationale"])
    have = {x["id"] for x in m["mechanisms"]}
    m["mechanisms"] += [{**x, "pattern_ids": [], "chains": 0, "origin": "manual"} for x in NEW_MECHANISMS if x["id"] not in have]
    pairs = {(l["source"], l["target"]) for l in m["links"]}
    m["links"] += [{**l, "pattern_ids": [], "origin": "manual"} for l in NEW_LINKS if (l["source"], l["target"]) not in pairs]
    rules = {h["id"]: h for h in m["heuristics"] if h["id"] != "H11"}
    for hid, mids in HEURISTIC_MECHANISMS.items():
        rules[hid] = {"id": hid, "mechanism_ids": mids}
    m["heuristics"] = sorted(rules.values(), key=lambda h: int(h["id"][1:]))
    MECHANISMS.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    left = [x["id"] for x in m["mechanisms"] if re.search(r"현대|기아|제네시스", x["description"] + x["name"])]
    print("heuristics", [h["id"] for h in p["heuristics"]], "| mechanisms", len(m["mechanisms"]), "| maker words left in", left)


if __name__ == "__main__":
    main()
