# Knowledge — 온톨로지 지도

> 자동 생성 파일이다. `scripts/build_persona_knowledge.py`가 `data/ontology/map.yaml`(노드·edge·action)과 보고서 근거에서 만든다. 직접 고치지 말고 map.yaml을 고친 뒤 다시 실행한다.

- 지도 map-1 · 노드 32개 · edge 38개 · action 12개
- 근거: 보고서 452건의 인과 chain 2777건 (한국 증권사·미국 데이터 기관)

## 쓰는 법

- 2차 지식은 이 지도의 edge로만 만든다. 원인을 말할 때는 edge id(예: `V_FUEL>C_EVSHARE`)를 인용한다.
- 차종 판매 = 시장 신차 수요(C_MARKET) × EV 비중(C_EVSHARE) × EV 안 점유율(C_SHARE), 공급(C_SUPPLY)이 상한, 판매일(V_DAYS)로 보정한다.
- **효과 edge**만 크기를 판매에 전달한다. **귀속 edge**는 변수 변화가 어디서 왔는지 설명할 뿐 크기를 더하지 않는다(이중 계산 방지).
- 각 edge의 근거 chain은 주로 현대차·기아 보고서에서 왔지만 edge 자체는 모든 자동차 판매에 적용되는 일반 관계다. 다른 차종에는 edge의 노출 조건으로 적용한다.
- 개별 chain 원문: `data/evidence/report_reasoning/causal_chains.csv` (chain id에서 마지막 `-번호`를 뺀 것이 문서 id).

## 노드

| ID | 종류 | 이름 | 데이터 | 등급 |
|---|---|---|---|---|
| E_WAR | 사건 E | 전쟁·분쟁 | events.yaml type conflict |  |
| E_EVPOL | 사건 E | EV 지원 변경 (보조금·세액공제 신설·축소·자격 변화) | events.yaml type policy_change |  |
| E_EVPOL_END | 사건 E | EV 지원 종료 예고 | events.yaml type policy_end |  |
| E_TARIFF | 사건 E | 관세 | events.yaml type tariff |  |
| E_DISRUPT | 사건 E | 생산 차질 (파업·화재·부품·물류) | events.yaml type supply_disruption |  |
| E_RIVAL_LAUNCH | 사건 E | 같은 세그먼트 경쟁 신차 출시 | 판매 데이터의 첫 판매월 |  |
| E_OWN_LAUNCH | 사건 E | 이 차종 출시·생산지 전환 | 판매 데이터의 첫 판매월, production.csv |  |
| E_FLEET | 사건 E | 플릿·B2B 공급 계약 (로보택시·렌터카·법인) | MI·뉴스 사실 중 이 차종의 플릿 공급 | 시장 정보 사실(MI) |
| E_OWN_PROD | 사건 E | 이 차종 생산 개시·증산·감산·중단 | MI·뉴스 사실 중 이 차종의 생산 | 시장 정보 사실(MI) |
| E_OWN_PLAN | 사건 E | 이 차종 판매 전략·가격·리콜·신형 계획 | MI·뉴스 사실 중 이 차종의 나머지 계획 | 시장 정보 사실(MI) |
| V_FUEL | 변수 V | 연료 가격 | 미국 FRED 휘발유 소매가 · 유로권 HICP 연료 | 공식 통계 |
| V_ELEC | 변수 V | 전기요금 | 미국 CPI 전기 · 유로권 HICP 전기 | 공식 통계 |
| V_EVSUP | 변수 V | EV 구매 지원 규모 | ev_support.csv — 미국 max(30D, 45W) USD · 유럽 독일·프랑스·영국 보조금 × 나라 BEV 비중 EUR (MI 사실에서 생성, scripts/build_ev_support.py) | 공식 통계 |
| V_ELIG | 변수 V | 이 차종의 지원 자격·금액 | ev_support.csv — 미국 차종별 30D, 유럽 영국 ECG Band·프랑스 ADEME 목록 (MI 사실) | 공식 통계 |
| V_CHARGE | 변수 V | 충전 인프라 | MI 사실 분류 4 | 시장 정보 사실(MI) |
| V_SENT | 변수 V | 소비자 심리 | 미국 미시간대 · EU27 소비자신뢰 (Eurostat) | 공식 통계 |
| V_CPI | 변수 V | 물가 상승률 | 미국 CPI · 유로권 HICP | 공식 통계 |
| V_UNEMP | 변수 V | 실업률 | 미국 BLS (FRED) · EU27 (Eurostat) | 공식 통계 |
| V_RATE | 변수 V | 자동차 금리 | 미국 60개월 신차 대출 금리 · ECB 예금금리 | 공식 통계 |
| V_VPRICE | 변수 V | 신차 가격 | 미국 CPI 신차 · 유로권 HICP 신차 | 공식 통계 |
| V_INV | 변수 V | 재고일수 | synthetic_supply.csv (합성) | 합성 데이터 |
| V_INCENT | 변수 V | 인센티브 | synthetic_supply.csv (합성) + MI 사실 분류 2 | 합성 데이터 |
| V_BACKORDER | 변수 V | 백오더 | synthetic_supply.csv (합성) | 합성 데이터 |
| V_RIVAL_PRICE | 변수 V | 경쟁차 가격·할인 | MI 사실 분류 3 | 시장 정보 사실(MI) |
| V_DAYS | 변수 V | 판매일 | selling_days.csv (달력) | 공식 통계 |
| V_SEASON | 변수 V | 계절 (달별 판매 수준) | 지역 BEV 등록의 달별 계절 지수(전후 12개월 이동평균 대비, 정책 구간 제외, 최근 8년 중앙값) + selling_days.csv | 공식 통계 |
| V_AGE | 변수 V | 출시 후 경과 | 판매 데이터 첫 판매월, production.csv 생산지 전환 | 공식 통계 |
| C_MARKET | 구성요소 C | 시장 신차 수요 | Ember 전체 등록 전년 대비 |  |
| C_EVSHARE | 구성요소 C | EV 비중 | Ember BEV ÷ 전체 등록 전년 대비 |  |
| C_SHARE | 구성요소 C | EV 안 이 차종 점유율 | 차종 판매 ÷ 지역 BEV 등록, 세그먼트 점유율 |  |
| C_SUPPLY | 구성요소 C | 공급 가능량 | 공급 차질 사건·재고 (직접 관측 없음) |  |
| T | 대상 T | 차종 판매 | targets.csv (차종 × 시장 26개) |  |

## Edge

### 효과 (크기가 판매에 전달됨)

#### `V_FUEL>C_EVSHARE` 연료 가격 → EV 비중 (+, 시차 1개월)

연료 가격이 오르면 내연기관차 연료비 부담이 커져 EV 비중이 늘고, 내리면 EV의 연료비 이점이 줄어 EV 비중이 준다. EV 판매에 가장 큰 변수다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 연료 가격이 5년 평균 ±0.5σ 밖
- 반증 조건: 연료 가격이 크게 오른 뒤 3개월 동안 BEV 비중이 오르지 않으면 영향이 작다.
- 근거 chain 6건 · 2022-08-26 ~ 2026-04-24

- `648721-3` 2026-04-24 유진투자증권: 고유가에 따른 수요 증가로 HEV 판매 성장세가 지속된다.  
  > 고유가 영향으로 HEV 수요 증가에 따른 판매 성장세 지속.
- `648298-3` 2026-04-13 유진투자증권: 고유가가 장기화되면 신차 수요가 위축될 전망이다.  
  > 고유가가 장기화될 시, 제조원가 상승/신차 수요 위축 등 단기 실적 영향이 불가피 하기 때문.
- `t1-43fd5aef9d07-1` 2026-03-31 J.D. Power / GlobalData: 견조한 수요와 유가 충격 완화에 힘입어 2026년 미국 신차 판매 전망이 1,630만 대로 유지된다.  
  > The outlook, which maintains the 2026 forecast JD Power presented earlier this year, projects 16.3 million total new-vehicle sales.

#### `V_ELEC>C_EVSHARE` 전기요금 → EV 비중 (−, 시차 1개월)

전기요금이 오르면 EV 충전 비용이 늘어 EV의 주행비 이점이 줄어든다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 전기요금이 5년 평균 ±0.5σ 밖
- 반증 조건: 전기요금이 크게 올라도 BEV 비중이 줄지 않으면 영향이 작다.

#### `V_EVSUP>C_EVSHARE` EV 구매 지원 규모 → EV 비중 (+)

EV 보조금·세액공제가 확대되면 EV 비중이 높아지고, 줄거나 끝나면 EV 비중이 줄어든다(선구매·공백의 일시 효과는 E_EVPOL_END>C_EVSHARE).

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성 + 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 지원 규모의 12개월 변화가 평상 범위 밖이거나, 향후 12개월에 작용하는 보조금·세제 사실이 있음
- 노출 조건: BEV, 정책 대상 생산국·가격대 (events.yaml scope)
- 반증 조건: 자격 변화 후에도 리스·인센티브로 판매가 유지되면 영향이 작다.
- 시장 정보(MI) 분류: 1
- 흡수한 보고서 패턴: 구매지원 축소 충격, 정책 불확실성발 EV 관망, 규제완화발 파워트레인 재편, 친환경차 구매지원 확대, 환경규제발 전동화 확대, 충전 인프라발 친환경차 확산, 리스·플릿 우회 확대, 정책혜택 상실분 판촉 보전
- 근거 chain 151건 · 2021-01-21 ~ 2026-09-28

- `648721-1` 2026-04-24 유진투자증권: 수요 감소와 IRA 세액공제 폐지로 인센티브 비용이 전년 대비 3천억원 증가했다.  
  > 2)수요 감소와 IRA 세액공제 폐지로 인센티브 비용 전년비 3천억원 증가
- `t1-412e7226d950-6` 2026-03-26 J.D. Power / GlobalData: 연방 EV 세액공제 폐지는 가격을 높여 미국 EV 수요와 판매 비중을 낮추는 역풍으로 작용한다.  
  > Electric vehicles (EV) are expected to account for 6.9% of sales, down 1.9 percentage points, while Plug-in hybrid vehicles (PHEV) are on pace to make up 1.4…
- `t1-412e7226d950-10` 2026-03-26 J.D. Power / GlobalData: 연방 EV 세액공제 만료 전 선구매가 2025년 늦여름 EV 판매를 일시적으로 높인 뒤 가을 판매를 억눌렀다.  
  > The second was the EV pull-ahead ahead of the Sept. 30 expiration of federal EV tax credits, which temporarily inflated EV demand in late summer before shift…

#### `V_ELIG>C_SHARE` 이 차종의 지원 자격·금액 → EV 안 이 차종 점유율 (+)

이 차종이 경쟁차보다 지원을 더 받으면(또는 자격을 잃으면) 그 차이만큼 EV 안 점유율이 오르거나 내린다.

- 계산: relative_support
- 발동 조건: 경쟁차 대비 지원액 차이가 12개월 전과 달라졌거나, 앞으로 달라질 예정
- 노출 조건: 생산지·가격·배터리 요건 (미국 30D 북미 조립, 영국 ECG £37,000 상한·지속가능성 기준, 프랑스 환경점수)
- 반증 조건: 자격이 바뀐 뒤 6개월 동안 이 차종의 점유율이 움직이지 않으면 영향이 작다.
- 시장 정보(MI) 분류: 1
- 흡수한 보고서 패턴: 구매지원 축소 충격, 정책 불확실성발 EV 관망, 규제완화발 파워트레인 재편, 리스·플릿 우회 확대, 정책혜택 상실분 판촉 보전
- 근거 chain 81건 · 2021-11-25 ~ 2026-09-28

- `t1-43aa7a99b7ac-6` 2024-01-26 J.D. Power / GlobalData: 배터리 관련 IRA 자격 규정 변경으로 2024년 초 EV 소매 비중이 하락했다.  
  > Furthermore, the credit is disallowed if any of a vehicle's battery components were manufactured or assembled by a Foreign Entity of Concern. The result is t…
- `t1-43aa7a99b7ac-7` 2024-01-26 J.D. Power / GlobalData: 세액공제 자격 공백을 메우기 위해 EV 인센티브가 확대될 전망이다.  
  > In the interim, we expect to see more incentives and leasing to bridge the gap.
- `t1-43aa7a99b7ac-8` 2024-01-26 J.D. Power / GlobalData: 세액공제 자격 공백을 메우기 위해 EV 리스 비중이 확대될 전망이다.  
  > In the interim, we expect to see more incentives and leasing to bridge the gap.

#### `E_EVPOL_END>C_EVSHARE` EV 지원 종료 예고 → EV 비중 (+)

보조금·세액공제 종료가 예고되면 종료 전에는 선수요로 EV 비중이 늘고, 종료 후에는 수요 공백과 높은 기저로 줄어든다.

- 계산: 정책 일정 구간과 예측 기간의 겹침 × 과거 같은 구간의 실측 변화
- 발동 조건: 종료 전후 구간(events.yaml windows)이 예측 기간과 겹침
- 반증 조건: 예고된 종료 전 3개월 판매가 기준선을 넘지 않으면 선수요 가정이 틀렸다.
- 흡수한 보고서 패턴: 정책 종료 전 선구매, 선구매 후 수요 공백, 금리상승 우려발 선구매
- 근거 chain 87건 · 2021-11-25 ~ 2026-03-26

- `t1-23a25d30b013-2` 2026-03-26 Edmunds: 2025년 3월의 관세 대비 선구매가 높은 비교 기준을 형성해 2026년 1분기 판매의 전년 대비 감소 폭을 키웠다.  
  > Comparisons are also tougher given the strength of March 2025 new-vehicle sales, which benefited from some shoppers pulling purchases forward in anticipation…
- `t1-412e7226d950-1` 2026-03-26 J.D. Power / GlobalData: 미국 3월 전체 신차 판매의 전년 대비 감소는 2025년 3월 관세 우려에 따른 선구매로 비교 기준이 비정상적으로 높았기 때문이다.  
  > However, comparison to March of last year presents a far less positive picture, with total sales down 11.4%, and retail sales down 13.3%.
- `t1-412e7226d950-2` 2026-03-26 J.D. Power / GlobalData: 미국 3월 소매 신차 판매는 전년의 관세 선구매로 높아진 비교 기준 때문에 전년 대비 감소할 전망이다.  
  > New-vehicle retail sales for March 2026 are projected to reach 1,120,601, a 13.3% decrease from March 2025 and a 14.3% increase from February 2026.

#### `V_CHARGE>C_EVSHARE` 충전 인프라 → EV 비중 (+)

충전 인프라와 충전 지원이 늘면 EV 구매 장벽이 낮아져 EV 비중이 늘어난다.

- 계산: 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 향후 12개월에 작용하는 충전 사실이 있음
- 반증 조건: 충전 지원이 바뀐 지역의 EV 판매 흐름이 다른 지역과 다르지 않으면 영향이 작다.
- 시장 정보(MI) 분류: 4
- 흡수한 보고서 패턴: 친환경차 구매지원 확대, 환경규제발 전동화 확대, 충전 인프라발 친환경차 확산
- 근거 chain 47건 · 2021-01-21 ~ 2026-07-08

- `t1-4fb0b38b20ab-6` 2023-11-22 J.D. Power / GlobalData: 충전 인프라와 대중시장용 EV의 가용성·가격 적정성이 EV 채택 속도를 좌우한다.  
  > Critical issues affecting the pace of adoption continue to revolve around public charging infrastructure availability; reliability; and availability and affo…
- `t1-ffae60c3f545-7` 2022-12-21 J.D. Power / GlobalData: 높은 가격과 공공 충전 부족이 EV 채택을 억제한다.  
  > Right now, price and lack of public charging are the top two barriers to EV adoption.
- `606143-4` 2022-03-04 한화투자증권: 라인업·현지 생산·배터리·충전 역량 강화로 EV 판매 확대를 추진한다.  
  > ①EV 라인업 강화→ `27년 14개 차종 구축(+3개 차종), ②브랜드 가치 제고→ EV6 COTY 수상, ③현지 생산 체제구축, ④배터리→ 기술 고도화, JV∙현지 소싱 강화, ⑤충전→ 충전 인프라 및 제휴 서비스 확대 등을 추진할 계획

#### `V_SENT>C_MARKET` 소비자 심리 → 시장 신차 수요 (+, 시차 1개월)

경기와 소비자 심리가 나빠지면 내구재인 신차 구매를 미뤄 시장 수요가 줄고, 회복되면 미뤄 둔 수요가 돌아온다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 소비자 심리가 5년 평균 ±0.5σ 밖
- 반증 조건: 심리가 크게 나빠졌는데 3개월 동안 신차 등록이 줄지 않으면 영향이 작다.
- 흡수한 보고서 패턴: 수요 둔화의 판매 위축, 경기·심리 악화발 수요 둔화, 금리 인하발 판매 회복, 경기회복·부양발 판매 확대
- 근거 chain 183건 · 2021-01-21 ~ 2026-09-28

- `t1-7c66e4460504-13` 2025-05-22 J.D. Power / GlobalData: 아르헨티나의 경기 회복과 브라질의 유리한 달력 효과로 5월 남미 자동차 판매가 확대될 전망이다.  
  > China and Japan are both expected to see year-over-year growth, while the economic recovery in Argentina and favorable calendar effects in Brazil should enab…
- `t1-0aa48d5fa73d-5` 2024-09-25 Edmunds: 동부 항만 파업 가능성과 대선 결과를 둘러싼 소비심리가 2024년 남은 기간 자동차 판매를 위협할 수 있다.  
  > “But there are a few other uncertainties on the horizon that could also threaten auto sales through the rest of the year, such as potential disruptions from …
- `t1-da8923dbc441-10` 2023-12-14 S&P Global Mobility: 2024년 중국 본토 판매는 이연수요와 소비심리 개선으로 4.2% 증가할 전망이다.  
  > 2024 demand is forecasted at 26.4 million units, up a further 4.2%.

#### `V_CPI>C_MARKET` 물가 상승률 → 시장 신차 수요 (−, 시차 2개월)

물가 상승률이 높으면 실질 구매력이 떨어져 신차 수요가 줄고, 물가가 안정되면 회복을 돕는다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 물가 상승률이 5년 평균 ±0.5σ 밖
- 반증 조건: 물가 상승률이 높아도 신차 등록이 전년 대비 줄지 않으면 영향이 작다.
- 근거 chain 6건 · 2022-08-24 ~ 2025-06-25

- `t1-cf30c7afedce-13` 2025-06-25 J.D. Power / GlobalData: 수입차 시장 개방, 인플레이션 하락과 세금 인하로 2025년 5월 남미 판매가 급증했다.  
  > In South America, the liberalization of the Argentine market to imported vehicles, combined with falling inflation and reduced taxes, caused sales to surge.
- `t1-4ebcf717a3fd-16` 2024-12-19 J.D. Power / GlobalData: 인플레이션 압력 완화 환경에서 2025년 글로벌 경차 판매가 증가할 전망이다.  
  > Light-vehicle sales are projected to increase to 90.8 million units, a 2% increase from 2024.
- `t1-fa2045864015-5` 2022-12-20 S&P Global Mobility: 미국 자동차 판매는 공급망·노동·물류 차질과 인플레이션 및 경제 우려로 부진하다.  
  > "The US auto market is struggling, impacted by supply chain, labor, logistics, inflation, and wider economic concerns," said Chris Hopson, manager, North Ame…

#### `V_UNEMP>C_MARKET` 실업률 → 시장 신차 수요 (−, 시차 1개월)

실업률이 오르면 가계 소득과 신용이 약해져 신차 수요가 줄고, 고용이 개선되면 수요를 떠받친다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 실업률이 5년 평균 ±0.5σ 밖
- 반증 조건: 실업률이 올랐는데 신차 등록이 줄지 않으면 영향이 작다.
- 흡수한 보고서 패턴: 수요 둔화의 판매 위축, 경기·심리 악화발 수요 둔화
- 근거 chain 160건 · 2021-01-21 ~ 2026-09-28

- `t1-412e7226d950-14` 2026-03-26 J.D. Power / GlobalData: 실업률 상승과 부진한 경기 전망이 독일의 2월 판매를 압박했다.  
  > Meanwhile, European countries also saw declines in February, with the key German market impacted by rising unemployment and a sluggish economic outlook.
- `t1-0cc86a371b3c-2` 2022-10-24 S&P Global Mobility: 금리 상승과 예상보다 약한 고용 증가로 향후 자동차 수요가 감소할 전망이다.  
  > Hindered by higher interest rate settings and lower levels of jobs growth than previously anticipated, consumers are expected to retrench - thereby becoming …
- `t1-b4ee5212286f-1` 2026-09-28 S&P Global Mobility: 미국 경량차 판매는 구매력 부담으로 2030년까지 팬데믹 이전의 연간 약 1,700만 대 수준을 회복하지 못할 전망이다.  
  > But right now, the main reason Mobility Global doesn't see the market returning to those previous levels and remaining below its potential is the affordabili…

#### `V_RATE>C_MARKET` 자동차 금리 → 시장 신차 수요 (−, 시차 1개월)

자동차 금리가 오르면 월 납입액이 늘어 구매여력이 약해지고 신차 수요가 준다. 금리가 내리면 수요가 늘어난다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 금리 12개월 변화가 5년 평균 ±0.5σ 밖
- 반증 조건: 금리가 오른 뒤 3개월 동안 신차 등록이 전년 대비 줄지 않으면 영향이 작다.
- 흡수한 보고서 패턴: 금리 상승발 판매 위축, 가격·생활비발 구매여력 악화, 금리 인하발 판매 회복, 경기회복·부양발 판매 확대
- 근거 chain 84건 · 2021-01-21 ~ 2026-09-30

- `t1-f702216f6706-8` 2025-12-26 J.D. Power / GlobalData: 금리 하락, 리스 만기 증가, 생산계획 재조정이 2026년 신차 수요를 높일 전망이다.  
  > Among the positives, anticipation of lower interest rates, an increase in the number of leases maturing, and the recalibration of OEM production schedules to…
- `t1-134c21c7ab6c-7` 2025-10-23 J.D. Power / GlobalData: 금리 하락과 높은 중고차 가격이 신차 수요를 지지한다.  
  > Also, there are some positives for new-vehicle demand. Interest rates have edged lower and used-vehicle prices remain strong, thereby helping consumers with …
- `t1-d1f8fd67eb58-2` 2025-09-26 Edmunds: 연준 금리 인하와 EV 세액공제 종료가 2025년 9월 미국 신차 판매를 끌어올렸다.  
  > Caldwell notes that September sales were given an assist by the recent Fed rate cut, which helped boost the buying mood for consumers, as well as the expirat…

#### `V_VPRICE>C_MARKET` 신차 가격 → 시장 신차 수요 (−, 시차 1개월)

신차 가격이 오르면 구매여력이 약해져 신차 수요가 준다.

- 계산: 변수의 최근 미반영 변화 × 과거 데이터로 추정한 탄력성
- 발동 조건: 신차 가격 상승률이 5년 평균 ±0.5σ 밖
- 반증 조건: 가격이 올랐는데 신차 등록이 줄지 않으면 영향이 작다.
- 흡수한 보고서 패턴: 금리 상승발 판매 위축, 가격·생활비발 구매여력 악화
- 근거 chain 64건 · 2021-11-25 ~ 2026-09-30

- `t1-43fd5aef9d07-2` 2026-03-31 J.D. Power / GlobalData: 신차 구매여력 악화가 차량 판매의 추가 증가를 제한한다.  
  > While demand remains strong, new vehicle affordability is the primary barrier to higher vehicle sales.
- `t1-f702216f6706-1` 2025-12-26 J.D. Power / GlobalData: 관세발 가격 인상 우려로 2025년 3~4월 미국 신차 판매가 17만3천 대 증가했다.  
  > Fears of future tariff-related price hikes caused sales to jump by 173,000 vehicles between March and April, followed by a sales slowdown in subsequent months.
- `t1-f702216f6706-9` 2025-12-26 J.D. Power / GlobalData: 낮은 신차 구매여력과 중고차 가치 하락 압력은 2026년 신차시장에 하방 요인으로 작용한다.  
  > Conversely, new vehicle affordability remains at an all-time low and used vehicle values will be under pressure throughout 2026.

#### `E_TARIFF>C_SHARE` 관세 → EV 안 이 차종 점유율 (−)

관세가 수입 차종의 가격에 반영되면 현지 생산 경쟁차 대비 점유율이 줄고, 시행 직전에는 선구매가 생긴다. 현지 생산 확대·공급 재배치가 대응 변수다.

- 계산: 생산국과 관세 대상 여부 + 정책 일정 구간과 예측 기간의 겹침 × 과거 같은 구간의 실측 변화 + 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 대상이 관세 대상 국가에서 생산돼 수입되거나, 관세·규제 사실이 향후 12개월에 작용
- 노출 조건: production.csv 생산국 ≠ 판매 시장 (미국)
- 반증 조건: 관세 노출 차종의 점유율이 현지 생산 경쟁차 대비 떨어지지 않으면 영향이 작다.
- 시장 정보(MI) 분류: 7
- 흡수한 보고서 패턴: 관세·무역충격발 시장 위축, 관세비용발 인센티브 축소, 관세발 시장수요 위축, 관세 대응 인센티브 축소, 관세 대응 공급 재배치, 관세차등발 점유율 재편, 정책 종료 전 선구매, 선구매 후 수요 공백, 금리상승 우려발 선구매
- 근거 chain 154건 · 2021-11-25 ~ 2026-07-24

- `651034-7` 2026-07-24 iM증권: 리콜에도 트림 변경 유도를 통해 미국 팰리세이드 판매가 35,938대를 기록했다.  
  > 26.03 리콜 사태에 불거졌음에도 불구하고, 트림 변경 유도 등을 통해 26.2Q 미국 펠리세이드 판매량이 35,938대를 기록했다는 점이 인상적.
- `650575-1` 2026-07-08 상상인증권: 리콜과 부품사 화재로 4~5월 국내 거점 생산이 감소했다.  
  > 리콜 및  부품사 화재로 인한 4,5월 국내 거점 생산 대수 감소, 중동전쟁 영향으로 4,5월  아중동 판매대수 감소분이 반영되었다.
- `648273-5` 2026-04-10 SK증권: 불확실성과 관세에 대응해 미국 현지생산 비중을 2030년 67% 이상으로 확대한다.  
  > 미국 관세 대응: 조지아 공장(35 만 대) 및 서배너 메타플랜트 물량 포함 현지 생산 비중을 70~75%까지 확보 가능함.

#### `E_DISRUPT>C_SUPPLY` 생산 차질 (파업·화재·부품·물류) → 공급 가능량 (−)

반도체·핵심부품·물류 부족이나 파업·화재·라인 중단은 해당 생산지 차량의 공급을 줄이고, 정상화가 확인되면 이후 판매가 반등한다.

- 계산: 생산지 차질 구간 × 차질 전후 실적(정상화 반등)
- 발동 조건: 대상의 생산지가 차질 사건 범위에 있음
- 노출 조건: production.csv 생산국·공장
- 반증 조건: 차질 종료 후 2개월 안에 판매가 차질 전 수준의 90%를 회복하지 못하면 반등 가정이 틀렸다.
- 흡수한 보고서 패턴: 부품·공급망 제약, 공급·운영 충격발 생산판매 감소, 돌발 가동·판매 중단, 지정학 충격의 판매 차질, 공급 정상화 효과, 공급 회복의 이연수요 실현, 재고 재축적 증산, 공급차질 후 이연수요 반등
- 근거 chain 545건 · 2021-01-21 ~ 2026-10-16

- `653013-2` 2026-10-16 LS증권: 파업 영향으로 HEV 판매 증가율이 1%에 그쳤다.  
  > 파업 영향으로 HEV 판매 증가율이 1%에 그치면서, HEV 판매 확대에따른 믹스 개선 효과도 시장 기대에 미치지 못했다.
- `653013-4` 2026-10-16 LS증권: 3분기 파업으로 지연된 생산량이 4분기부터 회복될 전망이다.  
  > 4분기부터는 3분기 파업 영향으로 지연된 생산량 회복 및 신차 확대가 본격화되면서, 전분기 대비 매출 및 수익성 개선이 기대된다.
- `651120-8` 2026-07-27 iM증권: 엔진 밸브 부품 업체 화재에 따른 기아의 생산 차질은 그룹사 대비 미미했다.  
  > 무엇보다 엔진 벨브 부품 업체 화재에 따른 생산 차질 영향이 그룹사 대비미미했고, EV 중심의 국내 시장 성장 기록 (국내 도매 판매 +8.6% YoY).

#### `V_INV>C_SUPPLY` 재고일수 → 공급 가능량 (+)

딜러·차종 재고가 부족하면 수요가 강해도 실제 판매가 잠재수요를 밑돌고, 재고가 회복되면 판매가 늘어난다.

- 계산: 재고일수·인센티브·백오더 시계열 (합성 데이터)
- 발동 조건: 재고일수 30일 미만
- 반증 조건: 재고가 회복된 뒤에도 판매가 늘지 않으면 공급이 아니라 수요가 제약이다.
- 흡수한 보고서 패턴: 재고 누적의 할인 확대, 재고 포화에 따른 감산, 수요 약화발 재고 증가, 재고 부족의 판매 제약, 저재고 회전의 판매 방어, 희소 공급의 선택 배분, 소매 우선 플릿 축소
- 근거 chain 161건 · 2021-01-21 ~ 2026-04-10

- `t1-a03ebb31e394-2` 2023-10-25 S&P Global Mobility: 차량 구매력 우려와 경기 둔화 가능성, 심각한 재고 부족이 2023년 남은 기간 미국 자동차 판매를 끌어내릴 전망이다.  
  > Underlying pressure by way of still-notable vehicle affordability concerns, potential economic slowdown and specific instances of severely limited inventory …
- `619712-3` 2023-03-14 유진투자증권: 유럽 판매는 재고 부족과 높은 기저로 소폭 증가에 그쳤다.  
  > 유럽 : 3.9만대(+1%yoy), 재고 여전히 부족한 상황. 높은 기저 영향으로 소폭 상승
- `618283-5` 2023-01-30 하이투자증권: 전기차 재고 부족 해소를 통해 2023년 판매가 정상화될 전망이다.  
  > 작년 하반기 전기차 성장을 제한했던 재고 부족을 해결하기 위한 재고 확충단계에 있으며, 올해부터 판매 정상화를 예상했다.

#### `V_BACKORDER>C_SUPPLY` 백오더 → 공급 가능량 (+)

백오더와 초과수요가 충분할 때 부품 수급·생산·재고가 회복되면 늘어난 생산이 빠르게 판매로 전환된다.

- 계산: 재고일수·인센티브·백오더 시계열 (합성 데이터)
- 발동 조건: 백오더 지수 50 이상이고 재고일수가 회복 중
- 반증 조건: 재고가 회복됐는데 백오더가 판매로 이어지지 않으면 주문 취소가 많았던 것이다.
- 흡수한 보고서 패턴: 견조 수요의 판매 방어, 공급 정상화 효과, 공급 회복의 이연수요 실현, 재고 재축적 증산, 공급차질 후 이연수요 반등
- 근거 chain 416건 · 2021-01-21 ~ 2026-10-16

- `t1-d1f8fd67eb58-3` 2025-09-26 Edmunds: 누적된 대기 수요가 소비자의 시장 복귀와 신차 판매를 뒷받침하고 있다.  
  > “We're seeing more consumers return to the market with aging trade-ins, which is a strong signal that there’s still real pent-up demand.
- `629081-12` 2024-03-20 유진투자증권: 인도 쏘넷 판매는 신차 대기 수요가 누적되면서 부진했다.  
  > 쏘넷 신차 대기 수요가 쌓이면서 판매 부진한 것.
- `626538-6` 2023-12-19 유진투자증권: 견조한 글로벌 신차 수요로 백오더가 47만대 수준에서 유지되고 있다.  
  > 글로벌 신차 수요 여전히 견조하기 때문에 백오더 유지되고 있는 것

#### `V_INCENT>C_SHARE` 인센티브 → EV 안 이 차종 점유율 (+)

인센티브를 늘리면 단기 판매와 점유율을 떠받치고, 줄이면 가격 민감 고객이 이탈한다.

- 계산: 재고일수·인센티브·백오더 시계열 (합성 데이터) + 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 인센티브가 전년 대비 ±15% 이상 변하거나, 인센티브 사실이 향후 12개월에 작용
- 반증 조건: 인센티브가 크게 늘었는데 판매 속도가 그대로면 효과가 작다.
- 시장 정보(MI) 분류: 2
- 흡수한 보고서 패턴: 할인 확대발 판매 개선, 경쟁 심화의 인센티브 확대, 수요 약화의 인센티브 확대, 수요 부진발 인센티브 확대, 경쟁 심화 점유율 하락, EV 판매 확대 인센티브 증가, 초과수요의 재고·할인 축소, 재고 부족의 인센티브 축소, 신차 사이클 인센티브 축소, 공적 보조금의 판촉 대체, 고할인 차종 축소
- 근거 chain 343건 · 2021-01-21 ~ 2026-09-30

- `t1-c03a9dd375f6-5` 2026-09-30 Edmunds: 2026년형 차량의 판매 속도가 양호해 대규모 연말 할인 인센티브를 기대하기 어렵다.  
  > Shoppers holding out for massive year-end blowout sales shouldn't assume they're a given.”
- `651076-5` 2026-07-27 한화투자증권: 북미와 유럽의 수요 둔화가 지속되면서 인센티브가 증가할 가능성이 있다.  
  > 다만, 영업이익 측면에서 여전히 북미/유럽 수요 둔화 지속에 따른 인센티브증가와 경제형EV의 부정적 믹스 효과가 기대 대비 강하지 못할 가능성을고려할 필요성 존재.
- `651089-1` 2026-07-27 메리츠증권: 경쟁 심화로 인센티브 지급액이 확대됐다.  
  > 그러나 경쟁 심화에 따른 인센티브 지급액 (할인) 확대가 수익성 훼손 (매출 성장보다낮은 영업이익 성장률)을 야기 중이다.

#### `C_EVSHARE>C_SHARE` EV 비중 → EV 안 이 차종 점유율 (+)

EV 수요가 늘어도 그 증가분을 경쟁차가 가져가면 이 차종의 점유율은 떨어진다. 시장 EV 수요 증가가 이 차종 판매로 이어지는지는 증가분 중 이 차종이 가져간 몫으로 판단한다.

- 계산: demand_capture
- 발동 조건: 기준 기간(최근 EV 수요 충격 직전 3개월) 대비 최근 3개월의 지역 BEV 판매와 이 차종 판매가 모두 있음
- 노출 조건: 같은 시장의 EV 경쟁차(targets.csv)
- 반증 조건: 이 차종이 EV 증가분에서 자기 점유율만큼 가져가면 경쟁차로의 이탈은 없는 것이다.
- 흡수한 보고서 패턴: 경쟁 심화의 인센티브 확대, 수요 약화의 인센티브 확대, 수요 부진발 인센티브 확대, 경쟁 심화 점유율 하락, EV 판매 확대 인센티브 증가, 개별 신차 판매 효과, 신차 출시의 판매 확대, 라인업 확장 판매 확대, 친환경 신차 라인업 확대, 신차·라인업 판매 효과
- 근거 chain 485건 · 2021-09-29 ~ 2026-10-15

- `652981-2` 2026-10-15 LS증권: 유럽에서 EV3·EV5를 통해 점유율을 확대하고 있다.  
  > 유럽은 EV3·EV5로 점유율을 확대하는 가운데 유럽 내 할인율 하락과 EV 잔존가치회복으로 판매 여건이 개선되고 있다.
- `650993-4` 2026-07-24 유진투자증권: 미국에서 HEV 수요 확대가 현대차의 시장점유율을 방어했다.  
  > 미국 시장 수요 정체되고 있으나 동사는 시장점유율 6.3%(+0.2%p yoy)로 5분기 연속 6%대 유지. HEV 수요 확대가 시장 점유율을 방어.
- `650993-5` 2026-07-24 유진투자증권: 하반기 미국에서 하이브리드 판매 확대로 시장점유율 방어가 지속될 전망이다.  
  > 하반기에도 하이브리드 판매 확대를 기반으로 점유율방어 지속할 전망.

#### `E_RIVAL_LAUNCH>C_SHARE` 같은 세그먼트 경쟁 신차 출시 → EV 안 이 차종 점유율 (−)

같은 세그먼트에 경쟁 신차가 출시되면 그 차가 가져가는 판매만큼 기존 차종의 점유율이 줄어든다.

- 계산: 같은 세그먼트 경쟁 신차의 판매 점유
- 발동 조건: 최근 9개월 안에 같은 세그먼트 경쟁차가 출시됨
- 노출 조건: targets.csv competes_with, 세그먼트
- 반증 조건: 경쟁 신차 출시 후 3개월 동안 이 차종의 세그먼트 점유율이 떨어지지 않으면 잠식이 작다.
- 흡수한 보고서 패턴: 개별 신차 판매 효과, 신차 출시의 판매 확대, 라인업 확장 판매 확대, 친환경 신차 라인업 확대, 신차·라인업 판매 효과
- 근거 chain 687건 · 2021-01-21 ~ 2026-10-16

- `653013-7` 2026-10-16 LS증권: 제네시스 HEV 출시를 통해 내년부터 북미 믹스가 개선될 전망이다.  
  > 또한, 1) HMGMA를 통한 HEV 미국 현지 생산 확대, 2) 제네시스 HEV 모델 순차적 출시를 통해 내년부터 북미를 중심으로 믹스 개선이 본격화될 전망이다.
- `652810-7` 2026-10-08 한화투자증권: GV80·G80 HEV 출시로 국내 판매와 물량·믹스가 개선될 전망이다.  
  > 또한, GV80과 G80 HEV 모델 출시로 내년부터 국내/북미 중심 판매 확대되며 올해 부진했던 물량/믹스 개선에 기여할 것으로 기대.
- `652810-8` 2026-10-08 한화투자증권: GV80·G80 HEV 출시로 북미 판매와 물량·믹스가 개선될 전망이다.  
  > 또한, GV80과 G80 HEV 모델 출시로 내년부터 국내/북미 중심 판매 확대되며 올해 부진했던 물량/믹스 개선에 기여할 것으로 기대.

#### `V_RIVAL_PRICE>C_SHARE` 경쟁차 가격·할인 → EV 안 이 차종 점유율 (−)

경쟁차가 가격을 내리거나 할인을 늘리면 이 차종의 점유율이 줄어든다.

- 계산: 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 향후 12개월에 작용하는 경쟁차 가격·신차 사실이 있음
- 반증 조건: 경쟁차 가격 인하 뒤 이 차종 점유율이 떨어지지 않으면 영향이 작다.
- 시장 정보(MI) 분류: 3
- 흡수한 보고서 패턴: 경쟁 심화의 인센티브 확대, 수요 약화의 인센티브 확대, 수요 부진발 인센티브 확대, 경쟁 심화 점유율 하락, EV 판매 확대 인센티브 증가
- 근거 chain 109건 · 2021-12-16 ~ 2026-07-27

- `651089-2` 2026-07-27 메리츠증권: 가격 경쟁력이 높은 BEV 라인업 출시로 생산 가동률의 견조한 흐름이 이어졌다.  
  > 가격 경쟁력이 뛰어난 BEV 라인업 (EV2~5) 출시를 통해 생산 가동률부터 영업현금흐름까지 단단한 흐름을 이어가고 있는 방어력은 입증됐다.
- `650993-3` 2026-07-24 유진투자증권: 유럽에서 중국산 EV 침투에 따른 가격 경쟁 심화로 인센티브가 증가했다.  
  > 중국산 EV침투로 가격 경쟁 심화된 유럽 시장의 인센티브 증가 영향이 컸고 엔진 부품공급 차질로 생산 감소했을 뿐 아니라 제네시스 등 고가 차종 영향 커 믹스도 악화됨.
- `648261-3` 2026-04-10 iM증권: 국내 EV 전용 공장의 생산 대수와 효율성을 높여 볼륨 모델의 가격 경쟁력을 확보한다.  
  > 먼저 국내 EV 전용 공장인 광명, 화성 EVO Plant에서 생산 대수 확대 및 효율성 증대에 나설 것이며, 이를통해 볼륨 모델 가격 경쟁력을 확보할 계획이다.

#### `V_AGE>C_SHARE` 출시 후 경과 → EV 안 이 차종 점유율 (+)

출시 초기에는 램프업으로 판매가 늘지만 초기 출하 기간이 짧으면 당기 기여는 제한적이고, 6–23개월에는 같은 시장 신차들의 성숙 곡선을 따르며, 오래되면 노후화로 줄어든다.

- 계산: 출시 후 경과 개월 + 같은 시장 신차들의 출시 후 성장 곡선 중앙값
- 발동 조건: 출시 후 24개월 이내(램프업·성숙 곡선)
- 반증 조건: 성숙 곡선 보정 후 3개월 실적이 보정 전 수준을 계속 웃돌면 성장 둔화 가정이 틀렸다.
- 흡수한 보고서 패턴: 계획 전환기의 생산 공백, 초기 램프업·출하 시차, 개별 신차 판매 효과, 신차 출시의 판매 확대, 라인업 확장 판매 확대, 친환경 신차 라인업 확대, 신차·라인업 판매 효과, 연식 전환 구형 재고 소진, 제품 노후화 판매 둔화, 단종에 따른 판매 공백
- 근거 chain 350건 · 2021-10-27 ~ 2026-10-15

- `650993-6` 2026-07-24 유진투자증권: 유럽 도매 판매가 전년 대비 10.9% 감소한 것은 내연기관차 노후화와 중국 전기차의 공격적 진입 때문이다.  
  > 유럽 시장의 수요 개선에도 불구하고 동사의 도매 판매는 전년비 10.9% 감소하는 등 부진. 기존 내연기관차 모델 노후화와 중국전기차의 공격적인 시장 진입이 원인.
- `650806-3` 2026-07-16 iM증권: 펠리세이드 판매 호조와 26.2H 볼륨 모델 신차 효과가 2026년 미국 판매 성장 동력이 될 전망이다.  
  > 26.2Q 펠리세이드미국판매대수는35,938대(+26.5% YoY)를기록. 이는26.2H 출시예정된볼룸모델신차효과와함께올해의성장동인이될것으로전망.
- `648790-1` 2026-04-27 iM증권: 26.2Q 미국·유럽 중심의 신차 효과가 판매 리스크를 최소화할 전망이다.  
  > 기아의 경우 미국, 유럽 등 선진시장을중심으로 하는 신차 효과를 통해 관련 리스크를 최소화할 수 있을 것으로 판단된다.

#### `E_FLEET>T` 플릿·B2B 공급 계약 (로보택시·렌터카·법인) → 차종 판매 (+)

플릿(로보택시·렌터카·법인) 공급 계약은 소매 수요와 별개로 이 차종 판매 대수를 더한다. 계약이 끝나거나 취소되면 그만큼 빠진다.

- 계산: 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 향후 12개월에 시작되는 이 차종의 플릿 공급 사실이 있음
- 노출 조건: 이 차종의 플릿 비중
- 반증 조건: 공급 시작 달 이후 판매가 소매 추세보다 늘지 않으면 물량이 작거나 늦다.
- 시장 정보(MI) 분류: 5
- 근거 chain 52건 · 2021-01-21 ~ 2026-02-19

- `647007-1` 2026-02-19 한화투자증권: 웨이모향 아이오닉5 로보택시의 양산 및 배치가 가시화될 전망이다.  
  > 아이오닉5와 함께 6세대 시스템이 적용될 예정이었던지커의 전기밴 ‘오자이(Ojai)’의 배치가 시작된 만큼 아이오닉5 로보택시의배치 또한 가시화될 것으로 판단.
- `647007-2` 2026-02-19 한화투자증권: HMGMA는 센서 구성이 다양한 로보택시 HW 플랫폼을 다품종 소량생산하기 용이하다.  
  > 로보택시와 같이 자율주행 서비스 사업자에 맞게 센서구성이 다양화된 HW플랫폼에 대한 다품종 소량생산이 용이하고, 경쟁사대비 원가 경쟁력 확보에 있어서도 유리할 것으로 기대.
- `647007-3` 2026-02-19 한화투자증권: 웨이모 로보택시 공급이 본격화되면 현대차의 미국 로보택시 공급 규모가 확대될 전망이다.  
  > 동사의 웨이모向 로보택시 공급이 본격화될 경우, 미국 현지에서 로보택시사업 규모는 유의미하게 확대될 전망.

#### `E_OWN_PROD>C_SUPPLY` 이 차종 생산 개시·증산·감산·중단 → 공급 가능량 (+)

이 차종의 생산 개시·증산은 공급 상한을 올리고, 감산·생산 중단은 판매를 공급 쪽에서 막는다.

- 계산: 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 향후 12개월에 작용하는 이 차종의 생산 변경 사실이 있음
- 노출 조건: 이 차종의 생산지(production.csv)
- 반증 조건: 생산 변경 후 재고·판매가 움직이지 않으면 공급이 병목이 아니었다.
- 시장 정보(MI) 분류: 5
- 근거 chain 463건 · 2021-01-21 ~ 2026-10-16

- `653013-1` 2026-10-16 LS증권: 3분기 생산이 약 5.5만대 차질을 빚었다.  
  > 7~8월에 발생한 파업 영향으로 약 5.5만대 규모의 생산 차질이 발생했다.
- `653013-4` 2026-10-16 LS증권: 3분기 파업으로 지연된 생산량이 4분기부터 회복될 전망이다.  
  > 4분기부터는 3분기 파업 영향으로 지연된 생산량 회복 및 신차 확대가 본격화되면서, 전분기 대비 매출 및 수익성 개선이 기대된다.
- `653013-5` 2026-10-16 LS증권: 아이오닉3 생산을 통해 유럽 판매량이 점차 회복될 전망이다.  
  > 동사는 보급형 전기차 아이오닉3의 튀르키예 생산을 9월부터 시작했으며, 이를 통해 유럽 시장 판매량은 점차 회복될 전망이다.

#### `E_OWN_PLAN>C_SHARE` 이 차종 판매 전략·가격·리콜·신형 계획 → EV 안 이 차종 점유율 (+)

이 차종의 판매 전략·가격·신형·리콜 계획은 EV 안 점유율을 올리거나 내린다.

- 계산: 향후 12개월에 작용하는 MI 사실의 등급 가중 방향 (크기는 (b)에서)
- 발동 조건: 향후 12개월에 작용하는 이 차종의 계획 사실이 있음
- 반증 조건: 계획이 시작된 뒤 3개월 동안 점유율이 그 방향으로 움직이지 않으면 영향이 작다.
- 시장 정보(MI) 분류: 5

#### `V_DAYS>T` 판매일 → 차종 판매 (+)

판매일이 늘거나 줄면 비조정 판매량이 그만큼 움직인다. 일수 차이로 생긴 변화는 수요 변화가 아니다.

- 계산: 예측 월 판매일 vs 전년 같은 달 × 판매일 탄력성
- 발동 조건: 예측 월의 판매일이 전년 같은 달과 3% 넘게 다름
- 반증 조건: 판매일이 적은 달의 일평균 판매가 평소보다 낮으면 일수가 아닌 수요 문제다.
- 흡수한 보고서 패턴: 영업일 증가의 판매 확대, 낮은 기저의 판매 반등, 영업일 감소의 판매 위축, 높은 기저의 성장 둔화
- 근거 chain 91건 · 2021-01-21 ~ 2026-07-27

- `t1-412e7226d950-3` 2026-03-26 J.D. Power / GlobalData: 판매일이 전년보다 하루 적어 비조정 기준 미국 3월 전체 및 소매 판매 감소율이 더 크게 나타난다.  
  > Reporting the same numbers without adjusting for the number of selling days translates to a decrease of 14.8% from March 2025.
- `t1-2d394a740907-1` 2026-01-23 J.D. Power / GlobalData: 미국 1월 총판매는 영업일 조정 기준 감소하지만 비조정 기준으로는 증가한다.  
  > Total new-vehicle sales for January 2026, including retail and non-retail transactions, are projected to reach 1,118,700, a 2.7% decrease year-over-year
- `t1-2d394a740907-2` 2026-01-23 J.D. Power / GlobalData: 미국 1월 소매판매는 영업일 조정 기준 감소하지만 비조정 기준으로는 소폭 증가한다.  
  > New-vehicle retail sales for January 2026 are projected to reach 908,500, a 3.7% decrease from January 2025.

#### `V_SEASON>T` 계절 (달별 판매 수준) → 차종 판매 (+)

판매는 달마다 평소 수준이 다르다(판매일이 적은 달, 연말 효과, 분기말 효과, 비수기). 최근 3개월 평균에서 출발한 예측은 예측 월이 그 3개월보다 평소 얼마나 높거나 낮은지만큼 보정해야 한다.

- 계산: seasonal
- 발동 조건: 지역 BEV 등록 이력으로 12개 달의 계절 지수를 낼 수 있음
- 노출 조건: 3단계 기준 중 최근 실적 수준 몫(가중치)에만 적용 — DLinear 몫은 자기 판매 12개월로 계절을 이미 본다
- 반증 조건: 예측 월의 실적이 계절 지수가 말하는 방향으로 움직이지 않으면 올해의 계절 패턴이 평소와 다르다.
- 흡수한 보고서 패턴: 영업일 증가의 판매 확대, 낮은 기저의 판매 반등, 영업일 감소의 판매 위축, 높은 기저의 성장 둔화
- 근거 chain 118건 · 2021-01-21 ~ 2026-09-30

- `t1-c03a9dd375f6-5` 2026-09-30 Edmunds: 2026년형 차량의 판매 속도가 양호해 대규모 연말 할인 인센티브를 기대하기 어렵다.  
  > Shoppers holding out for massive year-end blowout sales shouldn't assume they're a given.”
- `t1-2d394a740907-3` 2026-01-23 J.D. Power / GlobalData: 1월 미국 판매량은 계절적으로 연중 최저 수준이다.  
  > January is historically the lowest volume sales month of the year and is also historically the least indicative of full-year sales performance.
- `t1-c7011c30dea3-5` 2025-11-20 J.D. Power / GlobalData: 자동차 업체의 할인 전략과 계절적 할인 패턴이 재조정되고 있다.  
  > These factors create some distortions in typical seasonal discount patterns.

### 귀속 (변수 변화의 원인 설명, 크기 없음)

#### `E_WAR>V_FUEL` 전쟁·분쟁 → 연료 가격 (+)

산유국·해상 운송로가 걸린 전쟁·분쟁은 원유 공급 우려로 연료 가격을 끌어올린다.

- 계산: 사건 시작 전 대비 변수 변화
- 발동 조건: 진행 중인 분쟁(종료 후 3개월 이내 포함)
- 반증 조건: 분쟁 시작 후 3개월 동안 연료 가격이 분쟁 전 수준에서 벗어나지 않으면 이 경로는 작다.
- 근거 chain 12건 · 2022-03-16 ~ 2026-07-08

- `650575-2` 2026-07-08 상상인증권: 중동전쟁 영향으로 4~5월 아중동 판매가 감소했다.  
  > 리콜 및  부품사 화재로 인한 4,5월 국내 거점 생산 대수 감소, 중동전쟁 영향으로 4,5월  아중동 판매대수 감소분이 반영되었다.
- `648357-3` 2026-04-13 유진투자증권: 호르무즈 해협 봉쇄로 단기 생산 차질이 발생할 가능성이 있다.  
  > 이란 전쟁으로 인한 호르무즈 해협 봉쇄와 안전공업화재로 인한 엔진밸브 수급 불안으로 단기 생산 차질 발생할 가능성 있음.
- `648357-5` 2026-04-13 유진투자증권: 이란 전쟁이 장기화되면 신차 수요가 감소할 수 있다.  
  > 전쟁 장기화 시, 원가 상승/신차 수요 감소 등 복합적인 위기 나타날 수 있어 유가 안정/호르무즈 해협 봉쇄 해제가 주가 반등의 가장 핵심적인 이슈가 될 것.

#### `E_WAR>V_SENT` 전쟁·분쟁 → 소비자 심리 (−)

전쟁 불확실성과 에너지 가격 상승은 소비자 심리를 낮춘다.

- 계산: 사건 시작 전 대비 변수 변화
- 발동 조건: 진행 중인 분쟁
- 반증 조건: 분쟁 후 소비자 심리가 분쟁 전 수준을 유지하면 이 경로는 작다.
- 근거 chain 1건 · 2026-04-13 ~ 2026-04-13

- `648357-5` 2026-04-13 유진투자증권: 이란 전쟁이 장기화되면 신차 수요가 감소할 수 있다.  
  > 전쟁 장기화 시, 원가 상승/신차 수요 감소 등 복합적인 위기 나타날 수 있어 유가 안정/호르무즈 해협 봉쇄 해제가 주가 반등의 가장 핵심적인 이슈가 될 것.

#### `E_EVPOL>V_EVSUP` EV 지원 변경 (보조금·세액공제 신설·축소·자격 변화) → EV 구매 지원 규모 (+)

EV 보조금·세액공제의 신설·축소·자격 변화가 EV 구매 지원 규모를 바꾼다.

- 계산: 시장의 정책 사건 목록
- 발동 조건: 시장에 정책 변경 사건이 있음
- 시장 정보(MI) 분류: 1
- 흡수한 보고서 패턴: 구매지원 축소 충격, 정책 불확실성발 EV 관망, 규제완화발 파워트레인 재편
- 근거 chain 52건 · 2022-08-24 ~ 2026-09-28

- `t1-b4ee5212286f-3` 2026-09-28 S&P Global Mobility: 미국 규제 완화에 따른 제품계획 재작성으로 BEV 프로그램 취소가 발생했다.  
  > As emissions and fuel economy rules loosened, automakers rewrote product plans almost overnight.
- `648261-7` 2026-04-10 iM증권: EU CO2 규제 완화 기조로 서유럽 HEV 수요와 HEV 판매 비중이 확대될 전망이다.  
  > 이에 기아는 2030년 서유럽 도매판매 75만대, EV 판매 비중 66%, HEV 판매 비중 17%, 시장 점유율 4.8% 등의 가이던스를 제시했다.
- `t1-412e7226d950-13` 2026-03-26 J.D. Power / GlobalData: 전동화차 보조금 접근 제한과 EV·PHEV 과세가 중국 2월 판매를 감소시켰다.  
  > Sales in China decreased around 13.4% year over year in February, as the effects of the government’s move to tighten access to subsidies for electrified vehi…

#### `E_EVPOL>V_ELIG` EV 지원 변경 (보조금·세액공제 신설·축소·자격 변화) → 이 차종의 지원 자격·금액 (+)

정책의 자격 요건(생산지·가격 상한·배터리 요건)이 바뀌면 차종마다 받는 지원액이 달라진다.

- 계산: 시장의 정책 사건 목록
- 발동 조건: 시장에 정책 사건이 있음
- 흡수한 보고서 패턴: 구매지원 축소 충격, 정책 불확실성발 EV 관망, 규제완화발 파워트레인 재편, 리스·플릿 우회 확대, 정책혜택 상실분 판촉 보전
- 근거 chain 78건 · 2022-08-24 ~ 2026-09-28

- `t1-43aa7a99b7ac-6` 2024-01-26 J.D. Power / GlobalData: 배터리 관련 IRA 자격 규정 변경으로 2024년 초 EV 소매 비중이 하락했다.  
  > Furthermore, the credit is disallowed if any of a vehicle's battery components were manufactured or assembled by a Foreign Entity of Concern. The result is t…
- `t1-43aa7a99b7ac-7` 2024-01-26 J.D. Power / GlobalData: 세액공제 자격 공백을 메우기 위해 EV 인센티브가 확대될 전망이다.  
  > In the interim, we expect to see more incentives and leasing to bridge the gap.
- `t1-43aa7a99b7ac-8` 2024-01-26 J.D. Power / GlobalData: 세액공제 자격 공백을 메우기 위해 EV 리스 비중이 확대될 전망이다.  
  > In the interim, we expect to see more incentives and leasing to bridge the gap.

#### `V_CPI>V_RATE` 물가 상승률 → 자동차 금리 (+)

물가가 오르면 금리 인상 압력이 커져 자동차 대출 금리가 오른다.

- 계산: 두 변수의 과거 관계(회귀)
- 발동 조건: 물가 상승률이 평상 범위 밖
- 반증 조건: 물가가 올라도 12개월 동안 금리가 오르지 않으면 이 경로는 약하다.
- 근거 chain 10건 · 2022-10-25 ~ 2024-10-24

- `t1-413f568f46d8-10` 2024-10-24 J.D. Power / GlobalData: 러시아의 예상 금리 인상이 일부 차량 판매를 앞당겼을 가능성이 있다.  
  > Argentina is benefiting from reform set by the new administration and, with expected interest-rate increases in Russia, some sales are likely being pulled fo…
- `t1-77e195144fc2-6` 2023-05-25 J.D. Power / GlobalData: 금리 인상이 대부분 끝났다면 향후 신차 수요가 유지될 수 있다.  
  > If most interest rate increases have already occurred, consumers can anticipate excluding this factor from future monthly payment increases, potentially sust…
- `t1-e8788eeac6d7-6` 2023-03-23 S&P Global Mobility: 추가 금리 인상 우려와 불안정한 경제 상황의 수용이 일부 소비자의 신차 구매를 앞당길 수 있다.  
  > The specter of further hikes in interest rates, and acceptance of current unsettled economic conditions, may be providing impetus for those considering purch…

#### `E_TARIFF>V_VPRICE` 관세 → 신차 가격 (+)

관세가 차량 가격과 부품 원가에 반영되어 신차 가격이 오른다.

- 계산: 사건 시작 전 대비 변수 변화
- 발동 조건: 시장에 관세 사건이 있음
- 반증 조건: 관세 시행 후 6개월 동안 신차 가격 지수가 오르지 않으면 가격 전가가 작다.
- 흡수한 보고서 패턴: 관세·무역충격발 시장 위축, 관세비용발 인센티브 축소, 관세발 시장수요 위축, 관세 대응 인센티브 축소
- 근거 chain 45건 · 2022-03-16 ~ 2026-01-23

- `t1-f702216f6706-1` 2025-12-26 J.D. Power / GlobalData: 관세발 가격 인상 우려로 2025년 3~4월 미국 신차 판매가 17만3천 대 증가했다.  
  > Fears of future tariff-related price hikes caused sales to jump by 173,000 vehicles between March and April, followed by a sales slowdown in subsequent months.
- `t1-cf30c7afedce-4` 2025-06-25 J.D. Power / GlobalData: 관세 비용 압력에 따른 할인 축소로 가격 부담이 큰 소비자들이 구매를 미루면서 미국 판매가 억제된다.  
  > This reflects the cost-pressure tariffs are creating for manufacturers, but it is also causing some shoppers looking for affordable vehicles to remain on the…
- `t1-cf30c7afedce-7` 2025-06-25 J.D. Power / GlobalData: 관세발 가격 인상 우려로 구매가 앞당겨지면서 2025년 3~4월 미국 판매가 약 17만3천 대 늘었다.  
  > In those months, approximately 173,000 extra vehicles were sold as buyers pulled purchases forward in anticipation of future tariff-driven price hikes.

#### `V_INV>V_INCENT` 재고일수 → 인센티브 (+)

생산 정상화로 재고가 쌓이면 인센티브가 다시 늘어난다. 재고가 부족하면 인센티브가 줄어든다.

- 계산: 두 변수의 과거 관계(회귀)
- 발동 조건: 재고일수가 평상 범위 밖
- 반증 조건: 재고가 늘어도 인센티브가 늘지 않으면 이 경로는 약하다.
- 흡수한 보고서 패턴: 초과수요의 재고·할인 축소, 재고 부족의 인센티브 축소, 신차 사이클 인센티브 축소, 공적 보조금의 판촉 대체, 고할인 차종 축소, 재고 누적의 할인 확대, 재고 포화에 따른 감산, 수요 약화발 재고 증가
- 근거 chain 144건 · 2021-04-28 ~ 2026-09-30

- `651011-4` 2026-07-24 유안타증권: 재고 재축적 수요를 활용해 인센티브가 완화될 수 있다.  
  > 3Q26F 부품 수급 이슈 해결하며 2Q26 대비 차량부문 OPM 개선 가능하며, 재고 Restocking 수요 활용하여 인센티브 완화 가능할 것.
- `t1-5a0a34c195b9-2` 2025-03-27 Edmunds: 건강한 재고, 인센티브 회복과 누적 수요가 2025년 1분기 미국 신차 판매 실적을 뒷받침했다.  
  > the quarter’s results were largely driven by the strength of the industry’s underlying fundamentals.
- `t1-413f568f46d8-8` 2024-10-24 J.D. Power / GlobalData: EV의 늦은 연식 전환으로 구형 재고를 처분하기 위한 인센티브 지출이 늘어날 위험이 있다.  
  > A later model-year transition typically brings more incentives to clear out the older model year, which means OEMs risk having to spend more money to move th…

#### `C_MARKET>V_INCENT` 시장 신차 수요 → 인센티브 (−)

시장 수요가 둔화하면 점유율 방어를 위해 인센티브와 판매비용이 늘어난다.

- 계산: 구성요소와 변수의 과거 관계(회귀)
- 발동 조건: 시장 신차 수요가 전년보다 감소
- 반증 조건: 수요가 줄어도 인센티브가 늘지 않으면 이 경로는 약하다.
- 흡수한 보고서 패턴: 경쟁 심화의 인센티브 확대, 수요 약화의 인센티브 확대, 수요 부진발 인센티브 확대, 경쟁 심화 점유율 하락, EV 판매 확대 인센티브 증가
- 근거 chain 88건 · 2021-12-16 ~ 2026-07-27

- `651076-5` 2026-07-27 한화투자증권: 북미와 유럽의 수요 둔화가 지속되면서 인센티브가 증가할 가능성이 있다.  
  > 다만, 영업이익 측면에서 여전히 북미/유럽 수요 둔화 지속에 따른 인센티브증가와 경제형EV의 부정적 믹스 효과가 기대 대비 강하지 못할 가능성을고려할 필요성 존재.
- `651089-1` 2026-07-27 메리츠증권: 경쟁 심화로 인센티브 지급액이 확대됐다.  
  > 그러나 경쟁 심화에 따른 인센티브 지급액 (할인) 확대가 수익성 훼손 (매출 성장보다낮은 영업이익 성장률)을 야기 중이다.
- `650993-3` 2026-07-24 유진투자증권: 유럽에서 중국산 EV 침투에 따른 가격 경쟁 심화로 인센티브가 증가했다.  
  > 중국산 EV침투로 가격 경쟁 심화된 유럽 시장의 인센티브 증가 영향이 컸고 엔진 부품공급 차질로 생산 감소했을 뿐 아니라 제네시스 등 고가 차종 영향 커 믹스도 악화됨.

#### `E_OWN_LAUNCH>V_AGE` 이 차종 출시·생산지 전환 → 출시 후 경과 (+)

출시(또는 새 생산지 가동)가 출시 후 경과 개월의 출발점이다.

- 계산: 첫 판매월과 생산지
- 발동 조건: 항상
- 흡수한 보고서 패턴: 생산능력·현지생산 확충, 정책 대응 현지생산 전환, 친환경차 생산믹스 확대, 관세 대응 현지생산 확대
- 근거 chain 201건 · 2021-04-28 ~ 2026-10-16

- `652810-9` 2026-10-08 한화투자증권: 2027년 북미 HEV 현지 생산이 확대되고 공장 가동률이 상승할 전망이다.  
  > ’27년 HMGMA에서 HEV 신차 생산 투입 예정되어 있어 상대적으로 높은 수요가 지속되는 북미에서의 HEV 현지 생산 확대로 가동률 증가와 관세 부담 완화도 수익성 개선에기여할 것으로 기대.
- `651089-2` 2026-07-27 메리츠증권: 가격 경쟁력이 높은 BEV 라인업 출시로 생산 가동률의 견조한 흐름이 이어졌다.  
  > 가격 경쟁력이 뛰어난 BEV 라인업 (EV2~5) 출시를 통해 생산 가동률부터 영업현금흐름까지 단단한 흐름을 이어가고 있는 방어력은 입증됐다.
- `650626-2` 2026-07-10 유진투자증권: 인도 공장 가동률이 하락해 2Q26 도매 판매 부진에 영향을 미쳤다.  
  > 신차 라인업 공백기에 안전공업 화재로 인한 부품 수급 차질, 인도 모비스 화재로 인한 인도 공장 가동률 하락 등이 복합적으로 영향을 미쳤고

### 합성 (항등식)

#### `C_MARKET>T` 시장 신차 수요 → 차종 판매 (+)

차종 판매는 시장 신차 수요에 비례한다.

- 계산: T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한)

#### `C_EVSHARE>T` EV 비중 → 차종 판매 (+)

차종 판매는 EV 비중에 비례한다.

- 계산: T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한)

#### `C_SHARE>T` EV 안 이 차종 점유율 → 차종 판매 (+)

차종 판매는 EV 안 이 차종 점유율에 비례한다.

- 계산: T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한)

#### `C_SUPPLY>T` 공급 가능량 → 차종 판매 (+)

공급 가능량이 판매의 상한이다.

- 계산: T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한)

## Action (지도 위에서 하는 일, 순서대로)

| action | 하는 일 |
|---|---|
| `observe` | 변수·구성요소 노드의 최신 값, 평상 범위(5년 평균 ±0.5σ) 이탈 또는 전년 대비 기여 ±1% 이상, 최근 실적에 아직 반영되지 않은 변화를 계산. 시장 신차 수요(C_MARKET)의 실제 추세와 거시 edge의 기여를 함께 기록 |
| `estimate` | 측정 가능한 effect edge의 탄력성 (a)를 기준월까지의 데이터로 추정 (전년 대비 회귀, 정책 구간 제외) |
| `attribute` | attribution edge로 변수 변화의 원인을 귀속 (크기는 옮기지 않음: 이중 계산 방지) |
| `propagate` | 발동한 effect edge의 크기를 시차대로 구성요소에 전달하고 경로별 계산 기록을 남김 |
| `capture` | EV 수요 증가분을 이 차종과 경쟁차가 각각 얼마나 가져갔는지 계산 (C_EVSHARE>C_SHARE) |
| `compose` | T = C_MARKET × C_EVSHARE × C_SHARE (C_SUPPLY 상한, V_DAYS·V_SEASON 보정)으로 월별 효과와 구성요소별 기여를 합성 |
| `normalize_base` | 전년 같은 달이 사건 구간이면 전년 대비 비교의 기저 왜곡을 표시 |
| `explain_past` | 과거 변곡점을 같은 edge로 되짚어 어느 경로가 설명하는지 찾음 |
| `check_fit` | 최근 실적의 시장 수요·EV 비중 변화 중 지도의 edge가 설명한 몫과 남은 오차 |
| `attach_evidence` | 보고서 체인·MI 사실을 edge에 배정 (흡수한 메커니즘·옛 규칙의 체인 + 주제어 + MI 분류) |
| `extract_range` | edge별 (b) 애널리스트 수치 추출 (원문 대조 검증) |
| `emit_packet` | 3단계 LLM에 줄 생각의 재료: 발동 경로, 크기, 근거, 상충, 측정 불가, 데이터 등급, 지도 설명력 |

## 3단계 종합 점검 (모든 답에 적용)

1. **DLinear 최근 적합도**: 정책 왜곡 달을 뺀 최근 3개월마다 최종 모델의 적합값과 실적을 비교해 편향(Σ적합값/Σ실적 − 1)을 구한다(1단계는 백테스트 없음). ±15%를 넘고 연속 같은 방향이면 과대/과소 예측으로 판정하고, 최근 3개월에 가장 잘 맞는 비율로 최근 실적 수준 가중을 올린다(최근성 보정). 보정 후 기준이 최신 달 실적과 15% 넘게 다르면 그 차이를 같은 방향의 edge와 종합 판단에서 다루고 답에 밝힌다.
2. **EV 수요 흡수 (`C_EVSHARE>C_SHARE`)**: EV 수요 충격(최근 전쟁·분쟁 시작) 직전 3개월 대비 최근 3개월의 지역 BEV 판매 증가분 중 이 차종과 경쟁차의 몫을 계산한다. 이 차종 몫이 자기 점유율보다 작으면 경쟁차가 수요를 가져간 것이다.
3. **신차 수요 추세 (`C_MARKET`)**: 실제 신차 등록 전년 대비(최근 3개월)와 거시 edge(물가·심리·실업·금리·가격)의 전년 대비 기여를 나란히 본다. 거시 edge는 5년 평균 ±0.5σ를 벗어나거나 전년 대비 기여가 ±1% 이상이면 작동한다.

_보고서 chain 2777건 중 2349건이 edge에 배정됐다. 배정되지 않은 chain은 지도 밖 논리(매출·이익·주가 등)다._
