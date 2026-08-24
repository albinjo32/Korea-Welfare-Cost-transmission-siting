# Data provenance and terms

`LICENSE` covers the code in `analysis/`. This file covers the data.

## Redistributed here

Three Korea Power Exchange series obtained through the national open data portal, data.go.kr.

| Files | Dataset | data.go.kr ID | Declared terms |
|---|---|---|---|
| `raw/regional_solar_*.csv` | 한국전력거래소_지역별 시간별 태양광 발전량 정보 | [15103243](https://www.data.go.kr/data/15103243/openapi.do) | 이용허락범위 제한 없음 |
| `raw/power_trading_*.csv` | 한국전력거래소_전력거래실적 | [15099766](https://www.data.go.kr/data/15099766/openapi.do) | 이용허락범위 제한 없음 |

Retrieved between 2026-02-26 and 2026-05-16.

> Source: Korea Power Exchange (한국전력거래소), via the Public Data Portal (data.go.kr).

## Derived from public documents

| Files | Origin |
|---|---|
| `data/bple_11th_official*.csv` | 제11차 전력수급기본계획, 산업통상자원부 공고 제2025-238호. Figures transcribed from the published plan. |
| Model constants in `analysis/approach_b_pypsa_counterfactual.py` | Transcribed from the sources named in their `[FACT-*]` and `[SOURCED]` comment tags. |
| `data/forecast/*.yaml` | Data-centre and fab project inventories compiled from trade press and company disclosures. Used for spatial allocation only. |
| `analysis/regional_analysis_2024.csv` | Derived from KEPCO regional series. |

## Deliberately not redistributed

**KEPCO Big Data Centre monthly series** (`contract_type_YYYYMM`), which supplies the monthly
national demand check in `verify_provenance.py`. These come from bigdata.kepco.co.kr, a KEPCO
portal that is separate from data.go.kr and requires a per-API subscription.

**PyPSA-KR base network** (Kwak et al., 2025). Third-party and openly available in its own
repository, so it is referenced rather than copied.
