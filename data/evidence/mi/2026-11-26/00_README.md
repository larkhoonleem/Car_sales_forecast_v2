# MI EV 사실 문장 — 최종본 (2026-11)

생성: 2026-11-26T01:28:15 · `python -m ledger refine-run` 자동 생성(원장 → 사실 문장 → LLM 재정제·근거 판독 → 검증·신뢰 등급).
수요예측 에이전트 입력용 최종 결과입니다. 작업 기록(비교표·제외 문장)은 `out/refine/2026-11/{PGM}/review/` 에 있습니다.

## 파일
| 파일 | 문장 | A | B | C | confirmed |
|---|---|---|---|---|---|
| MI_SENTENCES_2026-11_NE-PE_EU_REFINED-V1_001.jsonl | 186 | 82 | 87 | 17 | 134 |
| MI_SENTENCES_2026-11_NE-PE_KR_REFINED-V1_001.jsonl | 199 | 163 | 27 | 9 | 103 |
| MI_SENTENCES_2026-11_MV-ME_EU_REFINED-V1_001.jsonl | 176 | 82 | 69 | 25 | 110 |
| MI_SENTENCES_2026-11_MV-ME_KR_REFINED-V1_001.jsonl | 180 | 144 | 26 | 10 | 65 |
| MI_SENTENCES_2026-11_MV-ME_US_USNA_REFINED-V1_001.jsonl | 644 | 498 | 132 | 14 | 484 |
| MI_SENTENCES_2026-11_BEV-M_EU_REFINED-V1_001.jsonl | 128 | 49 | 63 | 16 | 96 |
| **합계** | **1513** | 1018 | 404 | 91 | 992 |

`.jsonl` = 에이전트용(한 줄 한 문장), `.md` = 사람이 읽는 판(문장마다 메타·근거·원문 줄).

## jsonl 필드
| 필드 | 뜻 |
|---|---|
| pgm, market | 대표 PGM, 권역(KR/EU/NA) |
| category, category_name | 1 보조금·세제 / 2 OEM 인센티브 / 3 경쟁차 가격 / 4 충전 / 5 EV 시장 심리·수요 / 6 EV 배터리 / 7 기타 |
| origin | official_data(정부·제조사 공식 값) / report(리포트 원문 문단을 LLM 이 다시 읽어 정리) |
| target, direction | 대상(차종·EV 시장 공통·EV 배터리 등), 대상 차종 판매에 UP/DOWN/NEUTRAL |
| text | 자기완결 문장(주어·시점·값 포함) |
| as_of | 문장이 말하는 사실의 기준 시점(발표일 아님) |
| effective | 영향 기간 {from, to, basis} |
| source | {org, title, date(원문 발표일), page, url} |
| evidence | {link(직접 근거/같은 원문 문단), obs_ids(원장 관측 ID 리스트), quote(원문 인용), chunk_id(DuckDB 문단, 리포트 문장만)[, factor_ids·doc_ids(현재 DuckDB factors·documents 키, 리포트 문장만)][, snapshot(보조금 스냅숏 = 문장 수치·인용의 기준)]} |
| confirmed | 원장 검수 확정(CONFIRMED) + 직접 근거일 때 true |
| trust | {level, tier, status, sources} — 아래 신뢰 등급 |

ID 연결: 문장 `obs_ids` → 원장 관측 → DuckDB 는 `evidence.factor_ids`(또는 DuckDB 표 `ledger_obs_factor`, 원장 `obs_factor_map.jsonl`)로 잇는다.
원장 관측 안 evidence.ref 의 factor_id 는 처음 기록 당시 추출 순번이라, 재추출 뒤에는 DuckDB 의 다른 행을 가리킬 수 있으므로 조인 키로 쓰지 않는다.

## 신뢰 등급 (사람 승인 없이 쓰는 기준)
| 등급 | 조건 | 수요예측 사용 |
|---|---|---|
| A | 출처 T1(정부·공식)·T2(제조사 공식·주요 기관) + (원장 확정 또는 직접 근거). 공식 스냅숏 포함 | 과거·현재 모두 |
| B | 출처 T3(리서치)·T4(언론·증권사) + 직접 근거 + (원장 확정 또는 출처 2개 이상) | 과거·현재(신뢰도 표시) |
| C | 같은 원문 문단의 다른 사실(직접 근거 아님) | 현재 맥락 참고만, 과거 학습·백테스트 제외 |
| 제외 | T5·단일 T4 미확정·철회 등 | 최종 파일에 없음 |

## 이번 실행
- 모드: session · LLM 호출 0회(새 항목 0개), 캐시 재사용 2200개, 토큰 입력 0 / 출력 0
