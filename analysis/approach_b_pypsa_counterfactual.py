"""
Approach B: PyPSA Counterfactual Dispatch (Corrected)
=====================================================
17-node provincial model. All values sourced and tagged.

Corrections applied:
  - Province boundaries expanded (Busan includes Gijang/Gori area)
  - Nuclear allocation matches OSM plant locations
  - Transmission corridors from PyPSA-KR topology (no Unknown-bus inflation)
  - Jeju HVDC from web-confirmed 900 MW
  - Bukdangjin-Godeok HVDC +3000 MW added to Chungnam-Gyeonggi
"""

import os
import pypsa
import pandas as pd
import numpy as np
from pathlib import Path
import calendar
import warnings
# Suppress the noisy PyPSA/pandas FutureWarnings only — NOT solver status. Genuine
# non-optimal solves are caught explicitly in run_scenario and recorded in
# INFEASIBLE_SCENARIOS, never silently dropped.
warnings.filterwarnings('ignore', category=FutureWarning)
warnings.filterwarnings('ignore', category=DeprecationWarning)

PROJECT = Path(__file__).resolve().parent.parent
RAW = PROJECT / 'raw'
RESULTS = PROJECT / 'results'
RESULTS.mkdir(exist_ok=True)

# [FACT-EPSIS] from regional_analysis_2024.csv
GEN_SHARE = {
    '서울시': 0.010, '경기도': 0.149, '인천시': 0.083,
    '강원도': 0.044, '충청북도': 0.007, '충청남도': 0.174,
    '대전시': 0.001, '세종시': 0.009,
    '전라북도': 0.027, '전라남도': 0.120, '광주시': 0.002,
    '경상북도': 0.168, '경상남도': 0.077, '대구시': 0.005,
    '부산시': 0.062, '울산시': 0.055, '제주도': 0.008,
}
# [FACT-KEPCO] Provincial demand shares = 2022–2025 mean of KEPCO metro-level annual
# sales (contract_type powerUsage), all four years complete (17 metros × 12 months, gaps
# re-pulled from source 2026-07-20; no imputation). A multi-year normal (not a single year)
# per the levels-vs-shapes split: shares carry weather/economic noise and propagate into the
# 2030/2040 forecast, so they are de-noised over the recent window. Old-admin metro names
# (전라북도→전북특별자치도, 강원도→강원특별자치도) folded together. Reproduces the earlier
# EPSIS-2024 single-year shares to <0.3 pp, cross-validating the source.
DEMAND_SHARE = {
    '서울시': 0.0909, '경기도': 0.2596, '인천시': 0.0473,
    '강원도': 0.0314, '충청북도': 0.0517, '충청남도': 0.0911,
    '대전시': 0.0184, '세종시': 0.0071,
    '전라북도': 0.0395, '전라남도': 0.0618, '광주시': 0.0168,
    '경상북도': 0.0794, '경상남도': 0.0664, '대구시': 0.0300,
    '부산시': 0.0397, '울산시': 0.0578, '제주도': 0.0112,
}

# [FACT-API] Solar market-visible installed capacity (태양광 time-weighted mean pcap) per
# calendar year, from raw/power_trading_YYYY*.csv. This is the KPX market-participating fleet
# (grid-injected), NOT plan nameplate — the correct basis for normalising the observed solar
# generation profile into a per-unit capacity factor. Used both to normalise p_max_pu and, for
# the realized run, as the solar p_nom, so the realized year reproduces observed solar exactly.
SOLAR_MARKET_MW_BY_YEAR = {2022: 6373, 2023: 7861, 2024: 8933, 2025: 9874}
TOTAL_SOLAR_MW = SOLAR_MARKET_MW_BY_YEAR[2024]  # legacy default (2024); year-aware paths use the dict

# [FACT-SOLAR] Provincial solar shares = 2022–2025 mean of regional solar generation
# (regional_solar amgo). Multi-year normal per the levels-vs-shapes split. For the realized
# run this share cancels (same share in normalisation and p_nom); it distributes forecast-year
# solar. Jeju's share fell (0.052→0.029) as mainland solar grew — the 4-year mean captures that.
SOLAR_SHARE = {
    '전라남도': 0.3381, '충청남도': 0.1426, '전라북도': 0.1084,
    '경상북도': 0.0985, '강원도': 0.0785, '경상남도': 0.0652,
    '경기도': 0.0436, '충청북도': 0.0433, '제주도': 0.0291,
    '부산시': 0.0149, '대구시': 0.0090, '광주시': 0.0081,
    '인천시': 0.0066, '울산시': 0.0064, '세종시': 0.0037,
    '서울시': 0.0021, '대전시': 0.0018,
}

PROVINCE_COORDS = {
    '서울시': (126.98, 37.57), '경기도': (127.02, 37.27),
    '인천시': (126.71, 37.46), '강원도': (128.21, 37.75),
    '충청북도': (127.77, 36.80), '충청남도': (126.80, 36.52),
    '대전시': (127.38, 36.35), '세종시': (127.00, 36.48),
    '전라북도': (127.11, 35.82), '전라남도': (126.72, 34.87),
    '광주시': (126.85, 35.16), '경상북도': (128.73, 36.25),
    '경상남도': (128.24, 35.24), '대구시': (128.60, 35.87),
    '부산시': (129.08, 35.18), '울산시': (129.31, 35.54),
    '제주도': (126.53, 33.36),
}
PROVINCES = list(PROVINCE_COORDS.keys())

# [SOURCED-BASENET] Inter-provincial corridors re-derived from the 803-line PyPSA-KR
# base network by analysis/derive_transmission.py (2026-07-02). Method: each bus assigned
# to a province by point-in-polygon vs GADM ADM_1; capacity = Σ n_circuits × per-circuit
# rating (765=3500, 345=700, 154=180 MW), OSM cable-count → circuits via round(cables/3).
# BULK-TRANSFER basis: only the 765/345 kV backbone counts as inter-regional transfer
# capacity (154 kV is local sub-transmission; summing it overstates NTC), PLUS a 154 kV
# connectivity floor so embedded metros (Daejeon, Daegu) are not stranded. Jeju is HVDC-
# only (island); Bukdangjin–Godeok HVDC folded into Gyeonggi–Chungnam [FACT-WEB].
# Derived from the full multi-voltage network rather than hand-picked, so inland provinces
# carry their real transfer capability.
TRANSMISSION_LINKS = [
    ('충청남도', '충청북도', 21700, 37),
    ('경기도', '충청남도', 12800, 44),  # incl +3000 Bukdangjin–Godeok HVDC [FACT-WEB]
    ('강원도', '경기도', 11200, 85),
    ('강원도', '경상북도', 9800, 50),
    ('경상북도', '울산시', 7000, 24),
    ('경기도', '서울시', 11320, 11),   # 7,000 bulk 345kV + 4,320 metro 154kV feed (see derive_transmission METRO_LOAD_POCKETS)
    ('경상남도', '경상북도', 7000, 47),
    ('경상남도', '부산시', 6300, 20),
    ('부산시', '울산시', 5600, 42),
    ('강원도', '충청북도', 5600, 68),
    ('경상북도', '대구시', 4320, 9),
    ('경상남도', '전라남도', 4200, 22),
    ('전라남도', '전라북도', 3500, 79),
    ('광주시', '전라남도', 2800, 59),
    ('경상북도', '충청북도', 2800, 84),
    ('경기도', '인천시', 2100, 17),   # bulk 345kV only — Incheon is a net exporter (gen/load 3.8), not a load sink
    ('전라북도', '충청북도', 2100, 74),
    ('대전시', '충청북도', 1440, 17),
    ('전라북도', '충청남도', 1400, 78),
    ('광주시', '전라북도', 1400, 73),
    ('경상남도', '전라북도', 1400, 79),
    ('전라남도', '제주도', 900, 100),  # Jeju HVDC only (island) [FACT-WEB]
    ('경기도', '충청북도', 700, 17),
    ('세종시', '충청북도', 700, 15),
    ('대전시', '세종시', 540, 8),
    ('경상남도', '대구시', 360, 15),
    ('대전시', '충청남도', 180, 7),
]

# [SOURCED — 제11차 장기 송변전설비계획 (11th Long-term Transmission Plan, 2025), HVDC 신규·지속사업 목록]
# The plan's HVDC "energy highways" carry southern/eastern generation to the Seoul metropolitan area.
# Bukdangjin-Godeok (±500 kV, 3 GW) was completed in 2024 and is already part of the current
# Gyeonggi-Chungnam corridor in TRANSMISSION_LINKS, so it is not counted again here. The built
# grid is the roughly 16 GW of still-to-build West Coast, East Coast and capital-area corridors.
#
# Each corridor carries a commission year, so what is in service depends on the horizon. The plan
# gives only
# PROGRAMME-level phasing (2031/2036/2038); per-corridor years below are a representative assignment
# within that envelope (first West Coast segment 2031 per the plan), documented as an assumption.
# Type 'upgrade' = added MW on an existing corridor; 'new' = a province-pair not in the base topology.
# (from, to, mw, length_km, type, commission_year, label)
FAST_GRID_CORRIDORS = [
    ('강원도', '경기도',   4000, 85,  'upgrade', 2031, '동해안#1–신가평 East Coast'),
    ('경기도', '서울시',   2000, 11,  'upgrade', 2031, '신부평/양주 BtB SMA-internal'),
    ('전라북도', '경기도', 2000, 190, 'new',     2031, '새만금–서화성 West Coast'),
    ('전라북도', '인천시', 2000, 210, 'new',     2036, '새만금–영흥 West Coast'),
    ('전라남도', '충청남도', 2000, 170, 'new',   2036, '신해남–당진 West Coast'),
    ('전라남도', '인천시', 2000, 300, 'new',     2038, '신해남–서인천 West Coast'),
    ('경상북도', '경기도', 2000, 210, 'new',     2038, '동해안#2–동서울 East Coast'),
]  # total 16 GW toward the SMA

# Grid build-out phasing and delivery fraction. Compared in the paper:
#   'plan'   : each corridor energises at its own commission year (2031/36/38).
#   'by2030' : the whole programme complete by 2030, the acceleration case.
#   'by2040' : the whole programme complete by 2040, which equals 'plan' at the 2030 and 2040 nodes.
# EPRG_DELIVERY scales announced capacity of not-yet-in-service corridors (100/75/50% delivery risk).
GRID_SCHEME = os.environ.get('EPRG_GRID_SCHEME', 'plan')
GRID_DELIVERY = float(os.environ.get('EPRG_DELIVERY', '1.0'))

def _fast_corridor_active(commission_year, model_year, scheme):
    """Whether a fast-grid corridor is in service in model_year under a phasing scheme."""
    if scheme == 'by2030':
        eff = 2030
    elif scheme == 'by2040':
        eff = 2040
    else:  # 'plan'
        eff = commission_year
    return model_year >= eff

# [ESTIMATE] May avg demand = 88% of 63,700 MW annual avg (legacy; kept for cherry-pick mode)
NATIONAL_AVG_DEMAND_MW = 56000
# [FACT-KEPCO] Monthly avg demand (MW), derived from raw/kepco_monthly/contract_type_YYYYNN.csv:
#   MWh_per_month / hours_per_month = avg MW. 2024 annual avg = 62,593 MW (matches 558 TWh).
MONTHLY_DEMAND_MW = {
    1: 66707, 2: 67095, 3: 60979, 4: 59404,
    5: 55377, 6: 59466, 7: 63301, 8: 70457,
    9: 69977, 10: 59261, 11: 58237, 12: 61045,
}
# [FACT-KEPCO] 2023 derivation, same method. Annual avg = 59,696 MW (~5% lower than 2024).
MONTHLY_DEMAND_MW_2023 = {
    1: 60873, 2: 63532, 3: 59230, 4: 58715,
    5: 57386, 6: 59701, 7: 57069, 8: 59166,
    9: 62857, 10: 56116, 11: 59592, 12: 62118,
}
# [FACT-KEPCO] 2025 derivation, same method. Annual avg = 62,771 MW. All 12 months complete
# (17 metros; the four originally-incomplete months 02/03/07/11 re-pulled from source
# 2026-07-20, no imputation). This is the realized BASIS year for the paper.
MONTHLY_DEMAND_MW_2025 = {
    1: 65587, 2: 70037, 3: 60694, 4: 59885,
    5: 55401, 6: 59730, 7: 65624, 8: 70052,
    9: 70227, 10: 56620, 11: 58438, 12: 60955,
}
MONTHLY_DEMAND_MW_BY_YEAR = {2025: MONTHLY_DEMAND_MW_2025,
                            2024: MONTHLY_DEMAND_MW, 2023: MONTHLY_DEMAND_MW_2023}
# Units convention: all currency-per-energy values in this model are in won/kWh.
# Generator marginal_cost (10/40/80 above), VOLL, SMP, and the LMPs PyPSA returns
# are all in won/kWh. The welfare expression at line ~606 multiplies a load-shed
# (in MWh) by 1000 to convert to kWh before applying VOLL. CSV/print columns are
# named *_won_kwh accordingly.
VOLL_CENTRAL = 4283.0   # won/kWh — reliability-standard-implied system VoLL (LOLE 0.3 days/yr,
                        # CCGT cost of new entry): Her & Jin (2026) Energy Strategy Reviews 63:102061,
                        # 3.28 USD/kWh × 1305.66 KRW/USD. The empirical sectoral values (manufacturing
                        # 385, commercial 2,080 won/kWh) are shown by that paper to understate the
                        # social cost of outages in a high-reliability system, so the reliability value
                        # is adopted as the headline; industrial/commercial bounds enter the sensitivity.
SMP_AVG = 128.88    # won/kWh — KPX 2024 mainland SMP weighted average

# Inter-zonal transmission loss, fraction per 100 km of line length. DEFAULT 0.0
# (lossless links) — the mainstream convention for zonal/transport welfare models and
# PyPSA's documented default for transport/linear mode (losses are an opt-in piecewise
# approximation). A transport model carries no impedance/voltage, so any loss figure is a
# bolt-on heuristic; keeping links lossless keeps the LP clean and makes the welfare cost a
# LOWER BOUND (losses are spatially correlated with the Jeonnam→SMA mismatch we price, so
# including them would only raise the estimate). Set to e.g. 0.005 (0.5%/100 km) for the
# loss-sensitivity robustness check (cf. Neumann, Hagenmeyer & Brown 2022, Applied Energy).
LINK_LOSS_PER_100KM = float(os.environ.get('EPRG_LINK_LOSS', '0.0'))

# [FACT-KPX] Monthly nuclear AVAILABILITY FACTOR = multi-year (2022–2025) mean of (mean mgo /
# mean pcap) from power_trading. Nuclear is a must-run price-taker never economically curtailed,
# so its capacity factor ≡ availability (Schlachtberger et al. 2016 note CF≠availability in general,
# but the identity holds for must-run baseload). The consistent April dip (0.75) is planned
# refueling scheduled into the low-demand shoulder (EIA; IAEA PRIS Energy Availability Factor
# convention). A 4-year mean de-noises the single-year 2024 outlier (which dipped to 0.69 in Mar).
# Applied as monthly nuclear p_max_pu; the model previously assumed unrealistic ~100% availability.
# Verified in verify_provenance.py against the 2022–2025 raw data.
MONTHLY_NUCLEAR_AVAIL = {
    1: 0.83, 2: 0.81, 3: 0.79, 4: 0.75, 5: 0.79, 6: 0.77,
    7: 0.80, 8: 0.80, 9: 0.79, 10: 0.77, 11: 0.79, 12: 0.83,
}
# Coal planned-outage availability derate. Coal's observed monthly CF (0.29–0.59) is ECONOMIC
# dispatch (mid-merit), NOT an availability limit, so we do NOT cap coal at its CF. Instead we apply
# a standard thermal planned-outage derate and let the LP reproduce the observed seasonality.
COAL_AVAILABILITY = 0.85

# Generation-capacity expansion path (national nameplate MW, grid-connected/market basis) from the
# 11th BPLE (제11차 전력수급기본계획, MOTIE, finalized Feb 2025; horizon 2038). 2024 = verified KPX
# base. 2030 = interpolated toward the 2038 endpoint (BPLE publishes 2030 shares + renewables only).
# 2040 = EXTRAPOLATION (plan ends 2038): nuclear/LNG held flat 2038→2040 (no new pipeline units),
# renewables extended on trend, and COAL → 0 per Korea's PPCA/COP30 coal-phase-out-by-2040 pledge.
# The 12th BPLE (2026–2040, due late 2026) will supply a real 2040 endpoint. Sources: MOTIE release
# (korea.kr 2025-02-21), KEEI/KESIS summary, Enerdata, Kim&Chang. Solar scaled by BPLE total-solar
# ratio (27→55.7→77.2 GW); model carries grid-connected solar only (demand is metered, net of BTM).
# Coal by 2040: BASELINE holds the plan's 2038 level (22.2 GW); the coal-phase-out is a LABELED
# SCENARIO (EPRG_COAL_PHASEOUT=1 → 0 GW), not the default (per user, 2026-07).
COAL_PHASEOUT_2040 = os.environ.get('EPRG_COAL_PHASEOUT', '') == '1'
# [SOURCED — data/bple_11th_official.csv, filled from 제11차 전력수급기본계획 수정 공고(2024-2038),
#  산업통상자원부 공고 제2025-238호. Nameplate GW; page refs in the CSV. 2024 = plan/actual base year,
#  2030/2038 = plan, 2040 = 2-year extrapolation of the plan's 2030→2038 slope (renewables) with
#  thermal held at the 2038 level. Solar is now the PLAN NAMEPLATE (grid-injected), replacing the
#  earlier KPX-market-visible figure that under-counted distribution-connected PV ~3x.]
# 2025 = realized BASIS: KPX 2025 time-weighted mean pcap (ACTUALS, not plan). This resolves the
# prior incoherence where the 2024 column carried PLAN nuclear (26.1) and coal (39.2) rather than
# the actual installed fleet — the "realized" run was dispatching ~9 GW less firm capacity than
# existed. Solar 2025 = market-visible 9,874 (grid-injected), paired with the market-visible
# profile normalisation so the realized run reproduces observed 2025 solar. Forecast 2030/2040
# solar remains PLAN NAMEPLATE pending the Phase-2 nameplate→market-visible scaling.
# 2035 = linear midpoint of the 2030 and 2040 plan nodes (the model's own between-node convention),
# added so the forecast can report 2030/2035/2040 — 2035 is where the plan-schedule HVDC build-out
# (first corridors 2031) first delivers partial relief.
def _plan_gw(variable, year):
    """One capacity figure from the plan transcription, in MW."""
    import csv
    with open(PROJECT / 'data' / 'bple_11th_official.csv', encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            if (r['variable_en'].strip() == variable and r['unit'].strip() == 'GW'
                    and int(float(r['year'])) == year and r['official_value_FILL'].strip()):
                return round(float(r['official_value_FILL']) * 1000)
    raise SystemExit(f'no plan capacity for {variable!r} in {year}')


# 2030 and 2038 come from the plan transcription. 2025 is the KPX actual fleet, 2035 the midpoint
# of the 2030 and 2040 nodes, and 2040 extends the plan: thermal held at its 2038 level, renewables
# carried two years further on the plan's own 2030 to 2038 slope.
_P = {c: {y: _plan_gw(v, y) for y in (2030, 2038)}
      for c, v in (('nuclear', 'Nuclear capacity'), ('coal', 'Coal capacity'),
                   ('lng', 'LNG capacity'), ('solar', 'Solar capacity'), ('wind', 'Wind capacity'))}


def _extend_to_2040(carrier):
    """The plan ends at 2038. Thermal is held at its 2038 level; renewables continue on the
    plan's own 2030 to 2038 slope, rounded to the nearest 100 MW."""
    a, b = _P[carrier][2030], _P[carrier][2038]
    if carrier in ('nuclear', 'coal', 'lng'):
        return b
    return round((b + (b - a) / 8 * 2) / 100) * 100


# 2025 is the KPX actual fleet, not the plan. 2030 and 2038 are the plan. 2040 extends it, and
# 2035 is the midpoint of the 2030 and 2040 nodes, the model's convention between plan nodes.
_C2040 = {c: _extend_to_2040(c) for c in _P}
_C2040['coal'] = 0 if COAL_PHASEOUT_2040 else _C2040['coal']
_ACTUAL_2025 = {'nuclear': 31650, 'coal': 44186, 'lng': 51176, 'solar': 9874, 'wind': 2269}
_BASE_2024 = {'nuclear': 26100, 'coal': 39200, 'lng': 48474, 'solar': 28150, 'wind': 1900}
CAPACITY_PATH_MW = {
    c: {2025: _ACTUAL_2025[c], 2024: _BASE_2024[c], 2030: _P[c][2030],
        2035: (_P[c][2030] + _C2040[c]) // 2, 2040: _C2040[c]}
    for c in _P
}

# Offshore/onshore wind siting shares [BPLE: 14.3 GW offshore by 2030 on SW/S coast; east onshore].
WIND_SHARE = {
    '전라남도': 0.32, '전라북도': 0.24, '강원도': 0.14, '경상북도': 0.10,
    '충청남도': 0.08, '경상남도': 0.07, '제주도': 0.05,
}
WIND_CF = 0.35   # flat availability factor (offshore-weighted) — first-order proxy; see methods §6.


# Forecast-year solar is carried on a MARKET-VISIBLE (grid-injected) basis, not plan nameplate,
# because model demand is metered net of behind-the-meter (BTM) PV. Pairing plan nameplate p_nom
# (55.7/82.6 GW) with a market-visible profile was the 3.15×→9.3× inflation bug. Two defensible
# conversions of the plan nameplate to a market-visible equivalent, reported as a band:
#   constant_btm (headline): hold the absolute BTM stock fixed at its 2024 level (28.15−8.93 =
#       19.2 GW); all incremental plan solar is utility-scale/market-participating.
#   constant_ratio (low bound): hold the 2024 market-visible/nameplate ratio (8933/28150 = 0.317).
SOLAR_FORECAST_BASIS = os.environ.get('EPRG_SOLAR_BASIS', 'constant_btm')  # or 'constant_ratio'
_SOLAR_BTM_MW = 28150 - 8933   # 19,217 MW behind-the-meter, 2024
_SOLAR_MV_RATIO_2024 = 8933 / 28150  # 0.3173

def solar_pnom_mw(year):
    """Market-visible solar capacity (p_nom) for a model year. Realized years (2024/2025) use the
    value already in CAPACITY_PATH_MW (2025 is market-visible 9,874; 2024 kept at legacy nameplate
    for the phase-0 regression). Forecast years convert plan nameplate → market-visible equivalent."""
    nameplate = CAPACITY_PATH_MW['solar'][year]
    if year in (2024, 2025):
        return nameplate
    if SOLAR_FORECAST_BASIS == 'constant_ratio':
        return _SOLAR_MV_RATIO_2024 * nameplate
    return max(nameplate - _SOLAR_BTM_MW, 0)   # constant_btm (default)


def _scale_locations(base_locations, target_total):
    """Scale a provincial capacity dict proportionally to a new national total (0 → empty)."""
    if target_total <= 0:
        return {}
    s = sum(base_locations.values())
    return {p: mw * target_total / s for p, mw in base_locations.items()}

# Scenarios whose constrained solve did not return 'ok' (infeasible / numerical warning).
# Populated by run_scenario; reported by the driver so excluded months are never silent.
INFEASIBLE_SCENARIOS = []

# When True, ignore on-disk scenario caches and re-solve every scenario. Set via the
# `--fresh` CLI flag or the EPRG_FRESH=1 env var. Model-semantics changes (e.g. the
# load-shed VoLL fix) invalidate old caches, so a fresh run is required after them.
SKIP_CACHE = os.environ.get('EPRG_FRESH', '') == '1'


def _solar_monthly_files(year):
    """Return {NN: [Path]} mapping month → source CSVs for given calendar year.

    2024 reads from a mix of single-month + quarterly files (existing layout).
    2023 reads from clean per-month files (backfilled 2026-05-08..13).
    """
    if year == 2024:
        return {
            '01': [RAW / 'regional_solar_20240101_20240131.csv'],
            '02': [RAW / 'regional_solar_20240201_20240229.csv'],
            '03': [RAW / 'regional_solar_20240301_20240331.csv'],
            '04': [RAW / 'regional_solar_20240401_20240630.csv'],
            '05': [RAW / 'regional_solar_20240401_20240630.csv'],
            '06': [RAW / 'regional_solar_20240601_20240630.csv'],
            '07': [RAW / 'regional_solar_20240701_20240731.csv'],
            '08': [RAW / 'regional_solar_20240801_20240831.csv'],
            '09': [RAW / 'regional_solar_20240901_20240930.csv'],
            '10': [RAW / 'regional_solar_20241001_20241031.csv'],
            '11': [RAW / 'regional_solar_20241101_20241130.csv'],
            '12': [RAW / 'regional_solar_20241201_20241231.csv'],
        }
    if year in (2022, 2023, 2025):
        return {f'{m:02d}': [RAW / f'regional_solar_{year}{m:02d}01_{year}{m:02d}{calendar.monthrange(year, m)[1]:02d}.csv']
                for m in range(1, 13)}
    raise ValueError(f"No solar file map for year {year}")


def load_solar_profiles(period='may2024'):
    """Load solar profiles for a named period.

    Supported periods:
      'may2024', 'aug2024' — legacy single-month snapshots
      'monthYYYYMM' for YYYY in {2023, 2024}, MM in 01..12 — any month
    """
    if period.startswith('typical'):   # 'typicalMM' — 2022–2025 typical-year (forecast)
        return build_typical_solar_profile(int(period[7:9]))
    if period.startswith('month') and len(period) == 11:
        year = int(period[5:9])
        mm = period[9:11]
        files = _solar_monthly_files(year)[mm]
        month_filter = f'{year}{mm}'
    elif period == 'aug2024':
        year = 2024
        files = _solar_monthly_files(2024)['08']
        month_filter = '202408'
    else:  # may2024 default
        year = 2024
        files = _solar_monthly_files(2024)['05']
        month_filter = '202405'
    files = [f for f in files if f.exists()]
    if not files:
        raise FileNotFoundError(f"No solar file for period={period}")
    dfs = [pd.read_csv(f) for f in files]
    solar = pd.concat(dfs, ignore_index=True)
    solar['hour'] = solar['tradeNo'].astype(int)
    solar['date'] = solar['tradeYmd'].astype(str)
    solar['gen_mwh'] = pd.to_numeric(solar['amgo'], errors='coerce').fillna(0)
    solar = solar[solar['date'].str.startswith(month_filter)]
    solar['datetime'] = pd.to_datetime(solar['date'], format='%Y%m%d') +                         pd.to_timedelta(solar['hour'] - 1, unit='h')
    profile = solar.pivot_table(index='datetime', columns='regionNm',
                                 values='gen_mwh', aggfunc='sum').fillna(0)
    for p in PROVINCES:
        if p not in profile.columns:
            profile[p] = 0.0
    profile = profile[PROVINCES].sort_index()
    # Normalise observed generation to a per-unit capacity factor using the MARKET-VISIBLE
    # installed capacity of the profile's own year (not plan nameplate). Paired with a
    # market-visible p_nom this reproduces observed generation; paired with a larger p_nom
    # (forecast nameplate) it scales the same shape up. Same SOLAR_SHARE in numerator here and
    # in p_nom, so for the realized year the share cancels and observed output is recovered.
    market_mw = SOLAR_MARKET_MW_BY_YEAR.get(year, TOTAL_SOLAR_MW)
    for p in PROVINCES:
        cap = market_mw * SOLAR_SHARE.get(p, 0.001)
        if cap > 0:
            profile[p] = (profile[p] / cap).clip(0, 1)
    print(f"Solar: {profile.shape[0]} hours, {profile.index.min()} to {profile.index.max()} "
          f"(CF basis: {market_mw:,} MW market-visible, {year})")
    return profile


_TYPICAL_SOLAR_CACHE = {}

def build_typical_solar_profile(month, years=(2022, 2023, 2024, 2025)):
    """2022–2025 typical-year solar CF profile for a calendar month (per day-of-month × hour mean).

    Used for FORECAST years only (realized years use their own actual-weather profile). Each year's
    month is loaded via load_solar_profiles (already CF-normalised on that year's market-visible
    capacity), aligned by (day, hour), and averaged across years — de-noising single-year weather in
    the 2030/2040 results. Rebuilt on the 2025 calendar for a canonical snapshot index.
    """
    ck = (month, years)
    if ck in _TYPICAL_SOLAR_CACHE:
        return _TYPICAL_SOLAR_CACHE[ck]
    profs = []
    for y in years:
        try:
            p = load_solar_profiles(f'month{y}{month:02d}')
        except (FileNotFoundError, KeyError, ValueError):
            continue
        p = p.copy()
        p.index = pd.MultiIndex.from_arrays([p.index.day, p.index.hour], names=['day', 'hour'])
        profs.append(p)
    if not profs:
        raise FileNotFoundError(f"No solar years available for typical month {month:02d}")
    # Union over years (not intersection): average whatever years have each (day, hour), so a data
    # gap in one year (e.g. 2024 March covers only 12 days) no longer truncates the typical month.
    # Then reindex to the FULL 2025-calendar month so the model solves every hour of the year and the
    # annual welfare is a true full-year sum rather than a partial-coverage understatement.
    typ = pd.concat(profs).groupby(level=['day', 'hour']).mean()
    _DAYS = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
    full_idx = pd.MultiIndex.from_product([range(1, _DAYS[month] + 1), range(24)],
                                          names=['day', 'hour'])
    typ = typ.reindex(full_idx)
    # Any (day, hour) that no year covered: fill from that hour's monthly climatology, then zero
    # (a fully-missing hour is deep night, where the capacity factor is ~0 anyway).
    typ = typ.groupby(level='hour').transform(lambda s: s.fillna(s.mean())).fillna(0.0)
    canon = 2025
    idx = pd.DatetimeIndex([pd.Timestamp(canon, month, int(d), int(h)) for d, h in typ.index])
    out = pd.DataFrame(typ.values, index=idx, columns=profs[0].columns)[PROVINCES].sort_index()
    print(f"Solar TYPICAL month {month:02d}: {out.shape[0]} h (full-month), {len(profs)} yrs averaged "
          f"({','.join(str(y) for y in years)})")
    _TYPICAL_SOLAR_CACHE[ck] = out
    return out


def build_demand_profiles(snapshots, demand_level_mw=NATIONAL_AVG_DEMAND_MW,
                          dc_boost_mw=0, dc_allocation=None, sma_boost_mw=None):
    """Demand profile builder for cherry_pick / full_year / dc_allocation modes.

    dc_boost_mw: additional flat baseline load from incremental data-center +
        semiconductor-fab build-out, on top of the realized national demand.
        Applied as flat 24/7 — DCs run at near-constant utilization.
    dc_allocation: dict {province: share}, shares summing to 1.0. Distributes
        dc_boost_mw across provinces. Defaults to DC_ALLOCATION_SCENARIOS['as_announced']
        when None — the MOTIE 2024 DC registry shares (48% Gyeonggi BAU).
    sma_boost_mw: DEPRECATED legacy alias for the old +15 GW flat-to-Gyeonggi
        knob. If set, it is folded into dc_boost_mw with capital-heavy allocation.
        Retained so existing cherry-pick configs keep working.
    """
    if sma_boost_mw is not None and sma_boost_mw > 0:
        dc_boost_mw = dc_boost_mw + sma_boost_mw
        dc_allocation = DC_ALLOCATION_SCENARIOS['legacy_gyeonggi_flat']
    if dc_allocation is None:
        dc_allocation = DC_ALLOCATION_SCENARIOS['as_announced']
    # Renormalize shares so the total boost is exactly dc_boost_mw, regardless
    # of small rounding in the dict literals (e.g. MOTIE shares sum to 1.012).
    _total_share = sum(dc_allocation.values()) or 1.0

    hours = snapshots.hour.values
    diurnal = 0.7 + 0.3 * np.sin(np.pi * (hours - 4) / 12)
    diurnal = np.clip(diurnal, 0.6, 1.15)
    diurnal = diurnal / diurnal.mean()
    demand = pd.DataFrame(index=snapshots)
    for p in PROVINCES:
        demand[p] = demand_level_mw * DEMAND_SHARE.get(p, 0.01) * diurnal
    if dc_boost_mw > 0:
        for p, share in dc_allocation.items():
            if p in demand.columns:
                demand[p] = demand[p] + dc_boost_mw * (share / _total_share)
    print(f"Demand: {demand.shape[0]} hours, {demand_level_mw:,} MW base"
          + (f" + {dc_boost_mw:,} MW DC boost" if dc_boost_mw else ""))
    return demand


def build_demand_profiles_from_forecast(snapshots, year, scenario, month,
                                         dc_boost_mw=0, dc_allocation=None,
                                         dc_realloc_override=None, fab_realloc_override=None):
    """Build hourly demand from the evidence-based forecast (demand_forecast.py).

    For each province, uses forecast's (month, province, demand_mw) value as
    the flat-average level and applies the same diurnal shape used in
    build_demand_profiles. The forecast already bakes in sector-level growth
    (DC, fab, EV, HP, H2, industrial, residential).

    Optional dc_realloc_override (dict {province:share}): re-allocate the
    forecast's DC sector spatially using these shares instead of the default
    DC_PROVINCIAL_SHARE. Total DC is preserved (shares are renormalised).
    Used for the Option A locational-signals analysis (2026-06-23): same
    total demand, two siting strategies (no +10 GW boost).

    Optional dc_boost_mw: additional flat baseline DC load on top of the forecast
    baseline, distributed across provinces by `dc_allocation` (dict {province:share}).
    Used by the locational-signals matrix (build_scenarios_dc_allocation) to test
    whether welfare responds to where incremental DCs are sited.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from demand_forecast import provincial_monthly, generate_forecast, DC_PROVINCIAL_SHARE

    forecast = provincial_monthly(year, scenario)
    forecast_month = forecast[forecast['month'] == month].set_index('province')['demand_mw']

    # New-loads-only re-siting: hold the existing 2024 stock at its actual geography,
    # re-site only the post-2024 increment. Applies independently to DC and (optionally) fabs.
    if dc_realloc_override is not None or fab_realloc_override is not None:
        full = generate_forecast(year, scenario)
        if dc_realloc_override is not None:
            forecast_month, dc_tot, dc_inc = _resite_sector(
                forecast_month, full, month, 'DC',
                DC_STOCK_2024_MW, DC_STOCK_SHARE, dc_realloc_override)
            print(f"  DC re-sited (new-only): total {dc_tot:,.0f} MW = stock "
                  f"{min(DC_STOCK_2024_MW, dc_tot):,.0f} (fixed) + increment {dc_inc:,.0f} (moved).")
        if fab_realloc_override is not None:
            forecast_month, fab_tot, fab_inc = _resite_sector(
                forecast_month, full, month, 'SemiFab',
                FAB_STOCK_2024_MW, FAB_STOCK_SHARE, fab_realloc_override)
            print(f"  Fab re-sited (new-only): total {fab_tot:,.0f} MW = stock "
                  f"{min(FAB_STOCK_2024_MW, fab_tot):,.0f} (fixed) + increment {fab_inc:,.0f} (moved).")

    hours = snapshots.hour.values
    diurnal = 0.7 + 0.3 * np.sin(np.pi * (hours - 4) / 12)
    diurnal = np.clip(diurnal, 0.6, 1.15)
    diurnal = diurnal / diurnal.mean()

    demand = pd.DataFrame(index=snapshots)
    for p in PROVINCES:
        base_mw = forecast_month.get(p, 0.0)
        demand[p] = base_mw * diurnal
    if dc_boost_mw > 0 and dc_allocation is not None:
        _total_share = sum(dc_allocation.values()) or 1.0
        for p, share in dc_allocation.items():
            if p in demand.columns:
                demand[p] = demand[p] + dc_boost_mw * (share / _total_share)
    total_national = forecast_month.sum() + dc_boost_mw
    print(f"Demand [{year} {scenario} month {month}]: "
          f"{demand.shape[0]} hours, {total_national:,.0f} MW national avg"
          + (f" (incl +{dc_boost_mw:,} DC boost)" if dc_boost_mw else ""))
    return demand


def build_network(solar_profiles, demand_profiles, transmission_scale=1.0, grid_mode='current',
                  voll=VOLL_CENTRAL, nuclear_avail=1.0, coal_avail=COAL_AVAILABILITY, year=2024,
                  grid_scheme=None, grid_delivery=None):
    if grid_scheme is None:
        grid_scheme = GRID_SCHEME
    if grid_delivery is None:
        grid_delivery = GRID_DELIVERY
    n = pypsa.Network()
    n.set_snapshots(solar_profiles.index)

    for p in PROVINCES:
        lon, lat = PROVINCE_COORDS[p]
        n.add("Bus", p, x=lon, y=lat, carrier="AC")
    for p in PROVINCES:
        n.add("Load", f"load_{p}", bus=p, p_set=demand_profiles[p])

    # Solar [FACT-API + FACT-SOLAR]. Market-visible p_nom (grid-injected); forecast nameplate is
    # converted to a market-visible equivalent so p_nom and the CF profile share one basis.
    solar_total = solar_pnom_mw(year)
    for p in PROVINCES:
        cap = solar_total * SOLAR_SHARE.get(p, 0.001)
        n.add("Generator", f"solar_{p}", bus=p, carrier="solar",
              p_nom=cap, marginal_cost=0, p_max_pu=solar_profiles[p])

    # Nuclear. TOTAL = 31,650 MW [FACT-KPX pcap]; corroborated by 2024 peak generation of
    # 28,105 MW (physically impossible from the WNA net sum of 24,969 MW — so 31,650 gross is
    # the correct capacity input). PROVINCIAL SPLIT [SOURCED]: per-reactor net MW from the
    # World Nuclear Association / IAEA-PRIS reactor database, mapped to admin province, then
    # scaled to the 31,650 KPX total. This corrects the old estimate that wrongly placed all
    # Gori+Shin-Kori in Busan — Shin-Kori/Saeul units are administratively in Ulju-gun (Ulsan).
    #   경상북도 = Hanul 1-6 + Shin-Hanul 1-2 + Wolsong 2-4 + Shin-Wolsong 1-2 (12,407 MW net)
    #   전라남도 = Hanbit 1-6 (5,813)   울산시 = Shin-Kori 1-2 + Saeul 1-2 (4,752)
    #   부산시  = Kori 3-4 (1,997).  Kori-1/2, Wolsong-1 excluded (permanently shut).
    nuclear_locations = {
        '경상북도': 15727,
        '전라남도': 7368,
        '울산시': 6024,
        '부산시': 2531,
    }
    assert abs(sum(nuclear_locations.values()) - 31650) <= 2, "nuclear split must reconcile to KPX total"
    # Seasonal availability [FACT-KPX]: p_max_pu = observed monthly nuclear CF (refueling outages).
    # Must-run floor is the technical minimum, kept below availability (0.5 of available capacity).
    nuc_min = min(0.50, nuclear_avail * 0.9)
    nuclear_locations = _scale_locations(nuclear_locations, CAPACITY_PATH_MW['nuclear'][year])
    for prov, cap in nuclear_locations.items():
        n.add("Generator", f"nuclear_{prov}", bus=prov, carrier="nuclear",
              p_nom=cap, p_max_pu=nuclear_avail, p_min_pu=nuc_min, marginal_cost=6.38)  # [SOURCED] KPX 연료비단가 2022–2025 mean (won/kWh)

    # Coal. TOTAL = 42,708 MW = 2024 time-weighted mean pcap [FACT-KPX] (was 40,690, an
    # early-year snapshot; annual-mean basis 2026-07-02). PROVINCIAL SPLIT [SOURCED]: Global
    # Energy Monitor coal-plant tracker operating units by province (Dangjin/Taean/Boryeong→
    # Chungnam; Hadong/Samcheonpo→Gyeongnam; Samcheok Green+Blue/Donghae/Bukpyeong→Gangwon;
    # Yeongheung→Incheon; Yeosu→Jeonnam), scaled to the KPX total. Old estimate's phantom
    # Gyeongbuk/Chungbuk coal removed (no operating coal units there in the GEM inventory).
    coal_locations = {
        '충청남도': 19945,
        '경상남도': 9007,
        '강원도': 7430,
        '인천시': 5580,
        '전라남도': 746,
    }
    assert abs(sum(coal_locations.values()) - 42708) <= 3, "coal split must reconcile to KPX total"
    # Coal availability = planned-outage derate (0.85); observed seasonal output is left to the LP
    # (coal is mid-merit, economically dispatched). Must-run floor 0.20 of nameplate [ESTIMATE].
    coal_locations = _scale_locations(coal_locations, CAPACITY_PATH_MW['coal'][year])  # →0 by 2040
    for prov, cap in coal_locations.items():
        n.add("Generator", f"coal_{prov}", bus=prov, carrier="coal",
              p_nom=cap, p_max_pu=coal_avail, p_min_pu=min(0.20, coal_avail * 0.9),
              marginal_cost=90.3)  # [SOURCED] KPX 연료비단가 2022–2025 mean, 유연탄 (won/kWh)

    # LNG. TOTAL = 48,474 MW = 2024 time-weighted mean pcap [FACT-KPX] (was 46,303, an
    # early-year snapshot; annual-mean basis 2026-07-02). PROVINCIAL SPLIT [SOURCED]: Global
    # Energy Monitor gas-plant tracker operating units by province (Pyeongtaek/Hwaseong/Pocheon/
    # Paju→Gyeonggi; Incheon cluster→Incheon; Gwangyang/Yulchon→Jeonnam; Ulsan/Busan clusters),
    # scaled to the KPX total. GEM bottom-up sum (43.5 GW) is ~10% below KPX; residual is
    # sub-threshold distributed/industrial cogen — folded proportionally into the scaling.
    lng_locations = {
        '경기도': 16650, '인천시': 9665,
        '충청남도': 4682, '울산시': 4425,
        '전라남도': 3801, '부산시': 2004,
        '세종시': 1291, '경상남도': 1127,
        '전라북도': 1046, '서울시': 891,
        '경상북도': 848, '대구시': 763,
        '충청북도': 716, '제주도': 434,
        '광주시': 131,
    }
    assert abs(sum(lng_locations.values()) - 48474) <= 3, "lng split must reconcile to KPX total"
    lng_locations = _scale_locations(lng_locations, CAPACITY_PATH_MW['lng'][year])
    for prov, cap in lng_locations.items():
        n.add("Generator", f"lng_{prov}", bus=prov, carrier="lng",
              p_nom=cap, p_min_pu=0.0, marginal_cost=162.5)  # [SOURCED] KPX 연료비단가 2022–2025 mean (won/kWh)

    # Wind [11th BPLE]: new offshore/onshore build-out (0 in 2024 → 18.3 GW 2030 → ~44 GW 2040).
    # Sited on the SW/S coast (offshore) + east coast per BPLE. Modeled with a flat availability
    # factor (WIND_CF=0.35) as a first-order proxy — no Korean hourly wind profile is in the repo
    # (disclosed simplification; a real anti-solar-correlated profile is a future upgrade). Cheap
    # renewable (marginal_cost 0, curtailable).
    wind_total = CAPACITY_PATH_MW['wind'][year]
    if wind_total > 0:
        for prov, share in WIND_SHARE.items():
            n.add("Generator", f"wind_{prov}", bus=prov, carrier="wind",
                  p_nom=wind_total * share, marginal_cost=0, p_max_pu=WIND_CF)

    # Other ~10 GW [ESTIMATE]
    for p in PROVINCES:
        cap = 10000 * GEN_SHARE.get(p, 0.01) / sum(GEN_SHARE.values())
        if cap > 20:
            n.add("Generator", f"other_{p}", bus=p, carrier="other",
                  p_nom=cap, p_min_pu=0.0, marginal_cost=110)  # [ESTIMATE] mixed residual (byproduct/oil/misc), mid-merit below LNG; not a sourced fuel cost

    # Fast-grid upgrades to EXISTING corridors, gated by commission year × scheme × delivery.
    upgrades = {}
    if grid_mode == 'fast':
        for f, t, mw, length_km, kind, cyear, label in FAST_GRID_CORRIDORS:
            if kind == 'upgrade' and _fast_corridor_active(cyear, year, grid_scheme):
                upgrades[(f, t)] = mw * grid_delivery

    # Transmission [SOURCED-BASENET + FACT-WEB]
    for from_p, to_p, cap_mw, length_km in TRANSMISSION_LINKS:
        upgrade = upgrades.get((from_p, to_p), 0) or upgrades.get((to_p, from_p), 0)
        eff = 1.0 - (length_km / 100 * LINK_LOSS_PER_100KM)
        n.add("Link", f"{from_p}-{to_p}", bus0=from_p, bus1=to_p,
              p_nom=(cap_mw + upgrade) * transmission_scale, p_min_pu=-1,
              marginal_cost=0.0, efficiency=eff, length=length_km)

    # Fast-grid only: NEW HVDC corridors, gated by commission year × scheme × delivery.
    if grid_mode == 'fast':
        for from_p, to_p, mw, length_km, kind, cyear, label in FAST_GRID_CORRIDORS:
            if kind != 'new' or not _fast_corridor_active(cyear, year, grid_scheme):
                continue
            eff = 1.0 - (length_km / 100 * LINK_LOSS_PER_100KM)
            n.add("Link", f"{from_p}-{to_p}_NEW", bus0=from_p, bus1=to_p,
                  p_nom=mw * grid_delivery * transmission_scale, p_min_pu=-1,
                  marginal_cost=0.0, efficiency=eff, length=length_km)

    # Load shedding. The shed generator's marginal_cost IS the Value of Lost Load:
    # dispatching it means declining to serve load, so its price must equal the same
    # VoLL used to value the shed energy in welfare (default VOLL_CENTRAL = 4283 won/kWh (reliability-implied)).
    # This unifies the model's dispatch-side scarcity price with the valuation-side VoLL
    # (previously an inconsistent, arbitrary 500 won/kWh) and makes the LMP ceiling
    # economically meaningful: no bus price can exceed the VoLL, because load worth less
    # than VoLL is shed rather than served at a higher price.
    for p in PROVINCES:
        n.add("Generator", f"loadshed_{p}", bus=p, carrier="load_shedding",
              p_nom=50000, marginal_cost=voll)

    print(f"Network: {len(n.buses)} buses, {len(n.generators)} gens, "
          f"{len(n.links)} links, {len(n.snapshots)} snapshots")
    return n


def solve_network(n, label=""):
    print(f"\nSolving {label}...")
    status, cond = n.optimize(solver_name='highs',
                               solver_options={'threads': 4, 'time_limit': 300})
    obj = n.objective if n.objective is not None else float('nan')
    print(f"  {status}, {cond}, cost={obj:,.0f}")
    return status


def extract_results(n, label=""):
    results = {}
    solar_gens = n.generators[n.generators.carrier == 'solar']
    solar_dispatch = n.generators_t.p[solar_gens.index]
    solar_available = n.generators_t.p_max_pu[solar_gens.index] * solar_gens.p_nom
    solar_curtailed = (solar_available - solar_dispatch).clip(lower=0)

    results['solar_curtailment_total_mwh'] = solar_curtailed.sum().sum()
    results['solar_generation_total_mwh'] = solar_dispatch.sum().sum()
    results['solar_available_total_mwh'] = solar_available.sum().sum()
    results['curtailment_rate'] = results['solar_curtailment_total_mwh'] / max(results['solar_available_total_mwh'], 1)
    results['solar_curtailment_by_province'] = solar_curtailed.sum()

    lmps = n.buses_t.marginal_price if not n.buses_t.marginal_price.empty else pd.DataFrame()
    results['lmps'] = lmps
    if not lmps.empty:
        results['lmp_avg'] = lmps.mean()

    loadshed = n.generators[n.generators.carrier == 'load_shedding']
    results['load_shedding_mwh'] = n.generators_t.p[loadshed.index].sum().sum()
    results['total_cost'] = n.objective if n.objective else 0

    jn = '전라남도'
    s = '서울시'
    print(f"\n--- {label} ---")
    print(f"  Solar: {results['solar_available_total_mwh']:,.0f} avail, "
          f"{results['solar_generation_total_mwh']:,.0f} gen, "
          f"{results['solar_curtailment_total_mwh']:,.0f} curtailed ({results['curtailment_rate']:.1%})")
    print(f"  Load shedding: {results['load_shedding_mwh']:,.0f} MWh")
    if not lmps.empty:
        avg = results['lmp_avg']
        print(f"  LMP: Seoul={avg[s]:.1f}, Jeonnam={avg[jn]:.1f}, spread={avg[s]-avg[jn]:.1f}")
        print(f"  LMP range: {avg.min():.1f} to {avg.max():.1f}")

    curt_nz = results['solar_curtailment_by_province']
    curt_nz = curt_nz[curt_nz > 0].sort_values(ascending=False)
    if len(curt_nz) > 0:
        print(f"  Curtailment by province:")
        for gen, mwh in curt_nz.items():
            print(f"    {gen.replace('solar_', ''):12s}: {mwh:>8,.0f} MWh")
    return results


# Full-year scenario matrix configuration.
# Demand per month uses [FACT-KEPCO] MONTHLY_DEMAND_MW (actual 2024/2023 values).
# Fast grid upgrades from 10th Basic Plan: +12.5 GW SMA-bound capacity (see FAST_GRID_*).
# Kept as fallback: legacy May/Aug cherry-pick, accessible via `--mode cherry_pick`.
#
# DC_ALLOCATION_SCENARIOS: spatial distribution of incremental DC + semiconductor-fab
# load. Each dict maps province → share of dc_boost_mw. Shares sum to 1.0.
# Sourced from analysis/demand_forecast.py:91 (DC_PROVINCIAL_SHARE — MOTIE 2024 registry).
DC_ALLOCATION_SCENARIOS = {
    # THREE SITING STRATEGIES, SAME TOTAL DC (2026-07 redesign). Used with --mode dc_realloc, which
    # re-sites the forecast's embedded DC and preserves the national total — so the comparison is a
    # pure LOCATION experiment (no demand-magnitude confound; the old +10 GW-boost variants conflated
    # the two, which is what made the poster's figure ambiguous).
    #
    # (1) WHAT IS HAPPENING. The announced pipeline geography: 86% SMA, per the MOTIE/KEPCO
    # grid-connection-application aggregate over all 637 facilities (35,596 of 41,467 MW). Within-SMA
    # split is MOTIE 2023's OWN figures — Gyeonggi 25,833 / Incheon 4,978 / Seoul 4,785 MW of 35,596
    # = 73/14/13% (the same document as the 86% total, so internally consistent). Corrects a prior
    # 62/32/6 split that over-weighted Incheon (32% vs actual 14%) and under-weighted Seoul.
    # Non-SMA pattern (Sejong/Ulsan/Gyeongbuk) from the named, web-verified projects (Naver Sejong,
    # AWS-SK Ulsan, Samsung SDS Gumi). Mirrors DC_PROVINCIAL_SHARE.
    'as_announced': {
        '경기도': 0.628, '인천시': 0.120, '서울시': 0.112,   # SMA 0.86, within-SMA 73/14/13 (MOTIE 2023)
        '세종시': 0.081, '울산시': 0.038, '경상북도': 0.021,   # non-SMA 0.14 (named projects)
    },
    # (2) WHAT POLICY SAYS IT WANTS. Dispersal under the Distributed Energy Act (분산에너지 활성화
    # 특별법, in force 2024-06) — the 11th BPLE's stated instrument for relieving SMA concentration
    # of large loads (grid-impact assessment for new large loads, regionally-differentiated tariffs).
    # The Act sets no numeric target, so this is a transparent scenario construct: SMA capped at 50%,
    # remainder to provinces with generation/grid headroom.
    'policy_dispersed': {
        '경기도': 0.30, '인천시': 0.15, '서울시': 0.05,   # SMA = 0.50
        '충청남도': 0.10, '강원도': 0.08, '경상북도': 0.08,
        '울산시': 0.06, '전라남도': 0.06, '전라북도': 0.05,
        '부산시': 0.04, '세종시': 0.03,
    },
    # (3) WELFARE-OPTIMAL COUNTERFACTUAL. Site DC alongside the 11th BPLE's own renewable build-out
    # (~70 GW of new solar+wind on the south/south-west coast). The welfare spread between
    # `as_announced` and this is the VALUE OF LOCATIONAL SIGNALS.
    'renewable_following': {
        '전라남도': 0.30, '전라북도': 0.22, '충청남도': 0.16,
        '강원도': 0.12, '경상북도': 0.10, '경상남도': 0.06,
        '제주도': 0.04,
    },
    # Legacy mode: emulates the old DEMAND_MODES['highDem'] = +15 GW flat to Gyeonggi.
    # Kept for backward compatibility with cherry_pick configs and the YoY 2023/2024
    # baseline runs. Not used in the new headline matrix.
    'legacy_gyeonggi_flat': {'경기도': 1.0},
}

# --- New-loads-only siting. Existing stock is held at its ACTUAL geography; only the
# post-2024 INCREMENT is re-sited across scenarios (you cannot relocate a building that exists). ---
# DC existing stock (~1 GW, 2024) — actual operating-facility geography from dc_projects.yaml
# (web-verified projects; operating/partial/expanding status). Naver Gak Sejong makes Sejong large.
DC_STOCK_2024_MW = 1000
DC_STOCK_SHARE = {
    '서울시': 0.317, '세종시': 0.257, '경기도': 0.228, '인천시': 0.160, '부산시': 0.038,
}
# Fab existing stock (~4 GW, 2024) — existing fab geography from semi_fab_projects.yaml
# (Samsung Pyeongtaek/Hwaseong + SK Icheon in Gyeonggi; SK Cheongju in Chungbuk).
FAB_STOCK_2024_MW = 4000
FAB_STOCK_SHARE = {'경기도': 0.92, '충청북도': 0.08}

# Fab increment siting. Two states only — fabs rest on PROVISIONAL 2026 announcements,
# so this is an illustrative EXTREME case, not a robust gradient.
FAB_ALLOCATION_SCENARIOS = {
    # Baseline: the pre-2026 pipeline — new fabs stay in the Yongin/Pyeongtaek cluster (+ SK Cheongju).
    'sma_cluster': {'경기도': 0.92, '충청북도': 0.08},
    # Extreme: the June–July 2026 national plan — committed Yongin/Pyeongtaek retained (0.35), plus
    # the four Honam/Gwangju memory fabs (전남 0.25 / 광주 0.10) and Chungcheong HBM (충남 0.20 / 충북 0.10).
    # PROVISIONAL: sites/scale not finalised; ignores that committed Yongin cannot physically relocate.
    'plan_2026_south': {
        '경기도': 0.35, '전라남도': 0.25, '광주시': 0.10, '충청남도': 0.20, '충청북도': 0.10,
    },
}


def _resite_sector(forecast_month, full, month, sector, stock_mw, stock_share, override_share):
    """New-loads-only re-siting: hold the ~stock_mw existing stock at stock_share (fixed geography),
    re-site only the increment (sector_total − stock_mw) on override_share. Preserves the national
    sector total; returns an updated per-province demand Series."""
    sub = full[(full['month'] == month) & (full['sector'] == sector)]
    old_per_p = sub.set_index('province')['demand_mw']
    total = old_per_p.sum()
    increment = max(0.0, total - stock_mw)
    stock = min(stock_mw, total)
    st = sum(stock_share.values()) or 1.0
    ov = sum(override_share.values()) or 1.0
    new = {}
    for p in forecast_month.index:
        old_p = old_per_p.get(p, 0.0)
        new_p = stock * stock_share.get(p, 0.0) / st + increment * override_share.get(p, 0.0) / ov
        new[p] = forecast_month[p] - old_p + new_p
    return pd.Series(new), total, increment

GRID_MODES = ['current', 'fast']


def _solar_month_available(month, year=2024):
    """Verify the source file actually contains rows for (year, month).

    For 2024, the quarterly file (regional_solar_20240401_20240630.csv) only covers
    Apr 2 - May 31; June reads from a separate fetched file. This check loads the
    file once and greps for YYYYMM."""
    files = _solar_monthly_files(year)[f'{month:02d}']
    f = files[0]
    if not f.exists() or f.stat().st_size < 50_000:
        return False
    yyyymm = f'{year}{month:02d}'
    try:
        df = pd.read_csv(f, usecols=['tradeYmd'], dtype={'tradeYmd': str})
        return (df['tradeYmd'].str.startswith(yyyymm)).any()
    except Exception:
        return False


def build_scenarios_fullforecast():
    """Sweep year × forecast-scenario × grid × month using evidence-based forecast.

    2024 is REMOVED from this loop — see build_scenarios_2024_realized() for the
    2024 row, which uses realized KEPCO demand rather than three forecast scenarios.
    Colleague comment (3) — 2026-06-15: '2024 must be realized basis'.

    Excludes months without solar data availability (June, Nov, Dec per 2026-04-23 state).
    """
    scenarios = []
    fc_years = [int(y) for y in os.environ.get('EPRG_FORECAST_YEARS', '2030,2035,2040').split(',')]
    for year in fc_years:
        for scenario in ['low', 'central', 'high']:
            for grid in ['current', 'fast']:
                for month in range(1, 13):
                    if not _solar_month_available(month, year=2025):  # typical uses 2022–2025; gate on complete 2025
                        continue
                    scenarios.append({
                        'name': f'fc_{year}_{scenario}_{grid}_m{month:02d}',
                        'period': f'typical{month:02d}',
                        'forecast_year': year,
                        'forecast_scenario': scenario,
                        'grid': grid,
                        'month': month,
                        'demand_mode': scenario,
                        'dc_allocation_name': 'as_announced',
                        # New-loads-only placement (business-as-usual): existing DC/fab stock stays at
                        # its actual operating geography, only the post-2024 increment follows the
                        # announced pipeline. This is the SAME placement as the siting experiment's
                        # as-announced baseline, so the welfare table and the siting table share one
                        # baseline (they differed while the forecast placed the whole stock on the
                        # aggregate pipeline share).
                        'dc_realloc_name': 'as_announced',
                        'fab_realloc_name': 'sma_cluster',
                        'demand_mw': 0,
                        'dc_boost_mw': 0,
                        'sma_boost': 0,
                        'use_forecast': True,
                    })
    return scenarios


def build_scenarios_realized(year=2025, grids=('current',)):
    """Realized-basis matrix for a calendar year: actual KEPCO monthly demand.

    2025 is the paper's realized BASIS year (levels — capacity, demand — anchored to 2025 actuals;
    shapes/ratios, incl. cyclic fuel costs, de-noised over 2022–2025). The realized run uses the
    year's own solar profile (actual weather) and its market-visible solar capacity, so it
    reproduces the observed outturn. No DC boost (realized demand already contains DC + fab load).

    CURRENT GRID ONLY by default: the realized point is a single calibrated anchor, not a scenario.
    A 'fast grid' counterfactual on a near-uncongested realized year is not meaningful (it would
    report "HVDC removes ~100%" of a ~0 cost) — the value of transmission is evaluated only in the
    forecast scenarios, where congestion is material. The 2024 regression alias overrides `grids`
    to reproduce the phase-0 two-row baseline.

    12 months × 1 grid = 12 runs.
    """
    scenarios = []
    demand_dict = MONTHLY_DEMAND_MW_BY_YEAR[year]
    for month in range(1, 13):
        if not _solar_month_available(month, year=year):
            print(f"[build_scenarios] Skipping {year}-{month:02d}: solar data missing")
            continue
        for grid in grids:
            scenarios.append({
                'name': f'r{year}_m{month:02d}_realized_{grid}',
                'period': f'month{year}{month:02d}',
                'demand_mw': demand_dict[month],
                'dc_boost_mw': 0,
                'dc_allocation_name': 'none',
                'sma_boost': 0,
                'grid': grid,
                'month': month,
                'demand_mode': 'realized',
                'year': year,
            })
    return scenarios


# Back-compat alias (the 2024 realized run is retained for the phase0 regression gate,
# which compared a two-row current+fast baseline, so it keeps both grid modes).
def build_scenarios_2024_realized():
    return build_scenarios_realized(2024, grids=('current', 'fast'))


# Default DC boost magnitude for the locational-signals comparison.
# 10 GW (vs old +15 GW legacy) — large enough that LMP spread shifts meaningfully
# across allocation scenarios, conservative enough to stay within plausible
# 2030-horizon DC + Fab growth (50 TWh ÷ 8760 h ≈ 5.7 GW central; high case → ~10 GW).
DC_BOOST_DEFAULT_MW = 10000


def build_scenarios_dc_allocation(year=2030, scenario='central',
                                  dc_boost_mw=DC_BOOST_DEFAULT_MW):
    """Locational-signals matrix: same total DC boost, distributed three ways.

    Colleague comment (5): 'For locational signals, we can set some interesting
    scenarios for DC allocation.' This sweep places +`dc_boost_mw` of incremental
    DC load on top of the forecast-year baseline, using each of the three
    DC_ALLOCATION_SCENARIOS (motie_bau, capital_heavy, solar_following).

    3 allocations × 2 grids × 12 months = 72 runs → 6 annualized rows.
    """
    scenarios = []
    # 2026-06-22: motie_bau dropped from active scenarios — the underlying
    # provincial shares were a hand-curated transcription of an external
    # MOTIE briefing, not derivable from any sourced data file. Headline now
    # uses capital_heavy (stress) vs solar_following (counterfactual).
    allocations = ['capital_heavy', 'solar_following']
    for allocation in allocations:
        for grid in GRID_MODES:
            for month in range(1, 13):
                if not _solar_month_available(month, year=2024):
                    continue
                scenarios.append({
                    'name': f'dc_{year}_{scenario}_{allocation}_{grid}_m{month:02d}',
                    'period': f'month2024{month:02d}',
                    'forecast_year': year,
                    'forecast_scenario': scenario,
                    'grid': grid,
                    'month': month,
                    'demand_mode': scenario,
                    'dc_allocation_name': allocation,
                    'dc_boost_mw': dc_boost_mw,
                    'demand_mw': 0,
                    'sma_boost': 0,
                    'use_forecast': True,
                })
    return scenarios


def build_scenarios_dc_realloc(years=(2030, 2040), scenario='central',
                                allocations=('as_announced', 'policy_dispersed',
                                             'renewable_following')):
    """LOCATIONAL-SIGNALS EXPERIMENT (2026-07 redesign): hold the DC total FIXED at the (year,
    scenario) forecast level and re-site it three ways. Pure location experiment — no demand-
    magnitude confound (the earlier +10 GW-boost variants mixed the two).

      as_announced        — the announced pipeline geography (86% SMA, MOTIE/KEPCO aggregate)
      policy_dispersed    — dispersal under the Distributed Energy Act (SMA capped at 50%)
      renewable_following — sited alongside the BPLE's own southern renewable build-out

    welfare(as_announced) − welfare(renewable_following) = THE VALUE OF LOCATIONAL SIGNALS.

    Naming: dc2_<year>_<scenario>_<allocation>_<grid>_m<MM>.
    """
    from approach_b_pypsa_counterfactual import DC_ALLOCATION_SCENARIOS
    scenarios = []
    for year in years:
        for allocation in allocations:
            for grid in GRID_MODES:
                for month in range(1, 13):
                    if not _solar_month_available(month, year=2024):
                        continue
                    cfg = {
                        'name': f'dc2_{year}_{scenario}_{allocation}_{grid}_m{month:02d}',
                        'period': f'month2024{month:02d}',
                        'forecast_year': year,
                        'forecast_scenario': scenario,
                        'grid': grid,
                        'month': month,
                        'demand_mode': scenario,
                        'dc_allocation_name': allocation,
                        'dc_boost_mw': 0,
                        'demand_mw': 0,
                        'sma_boost': 0,
                        'use_forecast': True,
                    }
                    # as_announced IS the forecast's default DC siting (DC_PROVINCIAL_SHARE), so it
                    # needs no override; the other two re-site the same total via dc_realloc_name.
                    if allocation != 'as_announced':
                        cfg['dc_realloc_name'] = allocation
                    scenarios.append(cfg)
    return scenarios


def build_scenarios_siting(years=(2035, 2040), scenario='central'):
    """Phase 2d — combined AI-load siting experiment (new-loads-only), no-build (current) grid.

    Existing DC + fab STOCK is held at its actual geography; only the post-2024 INCREMENT is
    re-sited. Five (DC-siting × fab-siting) combinations per year, all vs the 'as-is' baseline
    (DC as_announced, fab sma_cluster):
      - DC MAIN (robust): DC {as_announced, policy_dispersed, renewable_following} × fab sma_cluster
      - FAB EXTREME (illustrative, provisional 2026 plan): DC as_announced × fab plan_2026_south
      - COMBINED MAXIMAL: DC renewable_following × fab plan_2026_south
    Value of DC siting = W(as_announced,sma) − W(renewable,sma).
    Value of fab siting = W(as_announced,sma) − W(as_announced,plan_2026).
    Naming: site_<year>_<dcalloc>_<faballoc>_m<MM>.
    """
    combos = [
        ('as_announced', 'sma_cluster'),        # as-is baseline
        ('policy_dispersed', 'sma_cluster'),     # DC policy
        ('renewable_following', 'sma_cluster'),  # DC welfare-optimal
        ('as_announced', 'plan_2026_south'),     # fab extreme
        ('renewable_following', 'plan_2026_south'),  # combined maximal
    ]
    scenarios = []
    for year in years:
        for dc_alloc, fab_alloc in combos:
            for month in range(1, 13):
                if not _solar_month_available(month, year=2025):
                    continue
                scenarios.append({
                    'name': f'site_{year}_{dc_alloc}_{fab_alloc}_m{month:02d}',
                    'period': f'typical{month:02d}',
                    'forecast_year': year,
                    'forecast_scenario': scenario,
                    'grid': 'current',          # no-build grid: siting as an ALTERNATIVE to transmission
                    'month': month,
                    'demand_mode': scenario,
                    'dc_allocation_name': dc_alloc,
                    'dc_realloc_name': dc_alloc,     # always set → applies the new-loads-only split
                    'fab_realloc_name': fab_alloc,
                    'dc_boost_mw': 0, 'demand_mw': 0, 'sma_boost': 0,
                    'use_forecast': True,
                })
    return scenarios


def build_scenarios_fullyear(year=2024):
    """Build the 12mo × 2 demand × 2 grid empirical matrix for `year`.

    LEGACY mode — kept for YoY 2023 vs 2024 backward compatibility. Uses the
    old base/highDem demand axis with the legacy_gyeonggi_flat allocation. New
    headline runs should use build_scenarios_2024_realized() +
    build_scenarios_dc_allocation() instead.

    Scenario names are year-prefixed (`y2023_m05_base_current`) so cache files for
    different years coexist in results/.
    """
    LEGACY_DEMAND_MODES = {
        'base':    {'dc_boost_mw': 0,     'dc_allocation_name': 'none'},
        'highDem': {'dc_boost_mw': 15000, 'dc_allocation_name': 'legacy_gyeonggi_flat'},
    }
    demand_dict = MONTHLY_DEMAND_MW_BY_YEAR[year]
    scenarios = []
    for month in range(1, 13):
        if not _solar_month_available(month, year=year):
            print(f"[build_scenarios] Skipping {year}-{month:02d}: solar data missing or incomplete")
            continue
        demand_mw = demand_dict[month]
        for dname, dcfg in LEGACY_DEMAND_MODES.items():
            for grid in GRID_MODES:
                scenarios.append({
                    'name': f'y{year}_m{month:02d}_{dname}_{grid}',
                    'period': f'month{year}{month:02d}',
                    'demand_mw': demand_mw,
                    'dc_boost_mw': dcfg['dc_boost_mw'],
                    'dc_allocation_name': dcfg['dc_allocation_name'],
                    'sma_boost': dcfg['dc_boost_mw'],  # legacy alias
                    'grid': grid,
                    'month': month,
                    'demand_mode': dname,
                    'year': year,
                })
    return scenarios


def _cherry(name, period, demand_mw, dc_boost_mw, grid, month, demand_mode):
    return {'name': name, 'period': period, 'demand_mw': demand_mw,
            'dc_boost_mw': dc_boost_mw,
            'dc_allocation_name': 'legacy_gyeonggi_flat' if dc_boost_mw else 'none',
            'sma_boost': dc_boost_mw, 'grid': grid, 'month': month,
            'demand_mode': demand_mode}

SCENARIOS_CHERRY_PICK = [
    _cherry('may_base_cur',     'may2024', 56000, 0,     'current', 5, 'base'),
    _cherry('may_highDem_cur',  'may2024', 56000, 15000, 'current', 5, 'highDem'),
    _cherry('aug_base_cur',     'aug2024', 72000, 0,     'current', 8, 'base'),
    _cherry('aug_highDem_cur',  'aug2024', 72000, 15000, 'current', 8, 'highDem'),
    _cherry('may_base_fast',    'may2024', 56000, 0,     'fast',    5, 'base'),
    _cherry('may_highDem_fast', 'may2024', 56000, 15000, 'fast',    5, 'highDem'),
    _cherry('aug_base_fast',    'aug2024', 72000, 0,     'fast',    8, 'base'),
    _cherry('aug_highDem_fast', 'aug2024', 72000, 15000, 'fast',    8, 'highDem'),
]


def _load_saved_scenario(cfg):
    """Rebuild a results dict from saved LMP + per-scenario caches if present."""
    name = cfg['name']
    tag = scenario_tag()
    lmp_c = RESULTS / f'lmps_constrained_{name}{tag}.csv'
    lmp_u = RESULTS / f'lmps_unconstrained_{name}{tag}.csv'
    cache = RESULTS / f'scenario_cache_{name}{tag}.csv'
    if not (lmp_c.exists() and lmp_u.exists() and cache.exists()):
        return None
    try:
        cdf = pd.read_csv(cache).iloc[0]
        lmps_c = pd.read_csv(lmp_c, index_col=0, parse_dates=True)
        lmps_u = pd.read_csv(lmp_u, index_col=0, parse_dates=True)
        r_c = {
            'solar_curtailment_total_mwh': cdf['solar_curt_c'],
            'solar_generation_total_mwh': cdf['solar_gen_c'],
            'solar_available_total_mwh': cdf['solar_avail'],
            'curtailment_rate': cdf['solar_curt_c'] / max(cdf['solar_avail'], 1),
            'solar_curtailment_by_province': pd.Series(dtype=float),
            'lmps': lmps_c, 'lmp_avg': lmps_c.mean(),
            'load_shedding_mwh': cdf['load_shed_c'],
            'total_cost': cdf['cost_c'],
        }
        r_u = {
            'solar_curtailment_total_mwh': cdf['solar_curt_u'],
            'solar_generation_total_mwh': cdf['solar_gen_u'],
            'solar_available_total_mwh': cdf['solar_avail'],
            'curtailment_rate': cdf['solar_curt_u'] / max(cdf['solar_avail'], 1),
            'solar_curtailment_by_province': pd.Series(dtype=float),
            'lmps': lmps_u, 'lmp_avg': lmps_u.mean(),
            'load_shedding_mwh': cdf['load_shed_u'],
            'total_cost': cdf['cost_u'],
        }
        return {'cfg': cfg, 'r_c': r_c, 'r_u': r_u}
    except Exception as e:
        print(f"[resume] Failed to load cache for {name}: {e}")
        return None


def _save_scenario_cache(cfg, r_c, r_u):
    name = cfg['name']
    pd.DataFrame([{
        'solar_avail': r_c['solar_available_total_mwh'],
        'solar_curt_c': r_c['solar_curtailment_total_mwh'],
        'solar_gen_c': r_c['solar_generation_total_mwh'],
        'load_shed_c': r_c['load_shedding_mwh'],
        'cost_c': r_c['total_cost'],
        'solar_curt_u': r_u['solar_curtailment_total_mwh'],
        'solar_gen_u': r_u['solar_generation_total_mwh'],
        'load_shed_u': r_u['load_shedding_mwh'],
        'cost_u': r_u['total_cost'],
    }]).to_csv(RESULTS / f'scenario_cache_{name}{scenario_tag()}.csv', index=False)


def run_scenario(cfg):
    """Run a single constrained+unconstrained pair for one scenario config."""
    name = cfg['name']
    if not SKIP_CACHE:
        cached = _load_saved_scenario(cfg)
        if cached is not None:
            print(f"[resume] Using cached results for {name}")
            return cached

    grid_mode = cfg.get('grid', 'current')
    dc_boost = cfg.get('dc_boost_mw', cfg.get('sma_boost', 0))
    alloc_name = cfg.get('dc_allocation_name', 'as_announced' if dc_boost else 'none')
    dc_allocation = DC_ALLOCATION_SCENARIOS.get(alloc_name) if alloc_name != 'none' else None
    print(f"\n{'#'*70}\n# Scenario: {name}")
    if cfg.get('use_forecast'):
        print(f"# period={cfg['period']} year={cfg['forecast_year']}"
              f" scenario={cfg['forecast_scenario']} grid={grid_mode}"
              + (f" DC boost={dc_boost:,} MW alloc={alloc_name}" if dc_boost else ""))
    else:
        print(f"# period={cfg['period']} demand={cfg['demand_mw']:,} MW"
              f" DC boost={dc_boost:,} MW alloc={alloc_name} grid={grid_mode}")
    print('#'*70)

    solar = load_solar_profiles(cfg['period'])
    if cfg.get('use_forecast'):
        # New-loads-only re-siting overrides (DC and/or fab), no demand-level change.
        realloc_name = cfg.get('dc_realloc_name')
        realloc_dict = (DC_ALLOCATION_SCENARIOS.get(realloc_name)
                        if realloc_name else None)
        fab_realloc_name = cfg.get('fab_realloc_name')
        fab_realloc_dict = (FAB_ALLOCATION_SCENARIOS.get(fab_realloc_name)
                            if fab_realloc_name else None)
        demand = build_demand_profiles_from_forecast(
            solar.index,
            cfg['forecast_year'],
            cfg['forecast_scenario'],
            cfg['month'],
            dc_boost_mw=dc_boost,
            dc_allocation=dc_allocation,
            dc_realloc_override=realloc_dict,
            fab_realloc_override=fab_realloc_dict,
        )
    else:
        demand = build_demand_profiles(
            solar.index, cfg['demand_mw'],
            dc_boost_mw=dc_boost, dc_allocation=dc_allocation,
        )

    voll = cfg.get('voll', VOLL_CENTRAL)
    # Seasonal nuclear availability from observed monthly CF (refueling). Falls back to the
    # annual mean when a scenario has no month (e.g. legacy cherry-pick). Same value is applied
    # to constrained and copperplate so it cancels in the counterfactual except via availability.
    nuc_avail = MONTHLY_NUCLEAR_AVAIL.get(cfg.get('month'),
                                          sum(MONTHLY_NUCLEAR_AVAIL.values()) / 12)
    # Generation-capacity year: forecast scenarios follow the BPLE expansion path; realized
    # scenarios use their own calendar year (2025 basis / 2024 regression). Snap to the nearest
    # path node (2024/2025/2030/2040).
    cap_year = cfg.get('forecast_year') if cfg.get('use_forecast') else cfg.get('year', 2024)
    cap_year = min(CAPACITY_PATH_MW['nuclear'].keys(), key=lambda y: abs(y - cap_year))
    n_c = build_network(solar, demand, transmission_scale=1.0, grid_mode=grid_mode, voll=voll,
                        nuclear_avail=nuc_avail, year=cap_year)
    status_c = solve_network(n_c, f"{name} constrained")
    if status_c != 'ok':
        # Do NOT silently drop: an infeasible/warning month excluded from the annual
        # sum understates welfare. Record it explicitly so summaries can report the gap.
        print(f"NON-OPTIMAL ({status_c}) for {name} — recorded, excluded from annual sum")
        INFEASIBLE_SCENARIOS.append({'name': name, 'status': status_c,
                                     'grid': grid_mode, 'period': cfg.get('period')})
        return None
    r_c = extract_results(n_c, f"{name} constrained")

    n_u = build_network(solar, demand, transmission_scale=100.0, grid_mode=grid_mode, voll=voll,
                        nuclear_avail=nuc_avail, year=cap_year)
    solve_network(n_u, f"{name} unconstrained")
    r_u = extract_results(n_u, f"{name} unconstrained")

    if not r_c['lmps'].empty:
        # Same no-overwrite rule as save_summaries: a sensitivity run must not
        # silently replace the canonical nodal prices. A default run gets no
        # suffix, so the headline filenames are unchanged.
        tag = scenario_tag()
        r_c['lmps'].to_csv(RESULTS / f'lmps_constrained_{name}{tag}.csv')
        r_u['lmps'].to_csv(RESULTS / f'lmps_unconstrained_{name}{tag}.csv')
    _save_scenario_cache(cfg, r_c, r_u)

    return {'cfg': cfg, 'r_c': r_c, 'r_u': r_u}


def summarize_matrix(runs):
    """Print and save the 4-scenario comparison table."""
    print(f"\n\n{'='*90}")
    print("4-SCENARIO MATRIX SUMMARY")
    print(f"{'='*90}")

    rows = []
    for run in runs:
        if run is None:
            continue
        cfg = run['cfg']
        r_c, r_u = run['r_c'], run['r_u']
        curt_diff_mwh = r_c['solar_curtailment_total_mwh'] - r_u['solar_curtailment_total_mwh']
        ls_diff_mwh = r_c['load_shedding_mwh'] - r_u['load_shedding_mwh']
        lmp_seoul_c = r_c['lmp_avg']['서울시'] if not r_c['lmps'].empty else float('nan')
        lmp_jn_c = r_c['lmp_avg']['전라남도'] if not r_c['lmps'].empty else float('nan')
        lmp_spread = lmp_seoul_c - lmp_jn_c
        # Value at this scenario's VoLL (defaults to VOLL_CENTRAL). Dispatch-side shed price
        # and valuation-side VoLL are the same number, so the model is internally consistent.
        row_voll = cfg.get('voll', VOLL_CENTRAL)
        welfare_curt_ukwon = curt_diff_mwh * 1000 * row_voll / 1e8
        welfare_ls_ukwon = ls_diff_mwh * 1000 * row_voll / 1e8

        # ---- Dispatch-cost (cost-of-constraint) welfare decomposition ----
        # The LP objective is the total system dispatch cost = Σ marginal_cost × dispatch
        # (fuel for nuclear/coal/LNG/other PLUS the load-shed generator at VoLL). Its
        # constrained−unconstrained difference is the standard nodal "cost of transmission
        # congestion" (Schweppe/Hogan): it is what the Seoul–Jeonnam LMP spread integrates
        # to. Objective units are won/kWh × MWh = 1e3 won, so ÷1e5 → 億.
        # syscost_total = redispatch (expensive local gen vs cheap imports) + unserved (VoLL×shed).
        # Unlike VoLL×unserved alone, this is smooth and nonzero even when nothing is shed.
        welfare_syscost_ukwon = (r_c['total_cost'] - r_u['total_cost']) / 1e5
        welfare_unserved_ukwon = welfare_ls_ukwon
        welfare_redispatch_ukwon = welfare_syscost_ukwon - welfare_unserved_ukwon

        rows.append({
            'scenario': cfg['name'],
            'period': cfg['period'],
            'month': cfg.get('month', 0),
            'forecast_year': cfg.get('forecast_year', 2024),
            'forecast_scenario': cfg.get('forecast_scenario', 'n/a'),
            'demand_mode': cfg.get('demand_mode', 'base'),
            'demand_mw': cfg.get('demand_mw', 0),
            'dc_boost_mw': cfg.get('dc_boost_mw', cfg.get('sma_boost', 0)),
            'dc_allocation_name': cfg.get('dc_allocation_name', 'none'),
            'fab_allocation_name': cfg.get('fab_realloc_name', 'none'),
            'sma_boost_mw': cfg.get('sma_boost', 0),
            'grid': cfg.get('grid', 'current'),
            'solar_avail_mwh': r_c['solar_available_total_mwh'],
            'solar_curt_constrained_mwh': r_c['solar_curtailment_total_mwh'],
            'solar_curt_unconstrained_mwh': r_u['solar_curtailment_total_mwh'],
            'solar_curt_diff_mwh': curt_diff_mwh,
            'load_shed_constrained_mwh': r_c['load_shedding_mwh'],
            'load_shed_unconstrained_mwh': r_u['load_shedding_mwh'],
            'load_shed_diff_mwh': ls_diff_mwh,
            'lmp_seoul_won_kwh': lmp_seoul_c,
            'lmp_jeonnam_won_kwh': lmp_jn_c,
            'lmp_spread_won_kwh': lmp_spread,
            'welfare_curtailment_ukwon': welfare_curt_ukwon,
            'welfare_loadshed_ukwon': welfare_ls_ukwon,
            'welfare_total_ukwon': welfare_curt_ukwon + welfare_ls_ukwon,
            # New dispatch-cost (cost-of-constraint) metric + decomposition:
            'welfare_redispatch_ukwon': welfare_redispatch_ukwon,
            'welfare_unserved_ukwon': welfare_unserved_ukwon,
            'welfare_syscost_ukwon': welfare_syscost_ukwon,
        })

    df = pd.DataFrame(rows)
    return df


def _add_pct_change_cols(df, baseline_row, cols):
    """Add `<col>_chg_pct` columns to df, measured vs baseline_row[col].

    Colleague comment (6): show percentage change for demand and welfare cost.
    baseline_row is a Series — usually the 2024 realized/current row.
    """
    for col in cols:
        base = baseline_row.get(col)
        if base is None or base == 0:
            df[f'{col}_chg_pct'] = float('nan')
        else:
            df[f'{col}_chg_pct'] = (df[col] - base) / base * 100
    return df


# The VoLL band, built entirely from Her & Jin (2026) Energy Strategy Reviews 63:102061, using the
# industrial and commercial production-function values and the reliability-standard-implied system
# value. Their own 2023 rate of 1305.66 KRW/USD converts their published figures back to won:
#   2246 won/kWh — manufacturing production-function (1.72 USD/kWh)          [lower bound]
#   4283         — reliability-standard-implied system VoLL (3.28 USD/kWh)   [central / headline]
#   5875         — commercial & public production-function (4.50 USD/kWh)    [upper bound]
# The manufacturing contingent-valuation figure (385 won/kWh) is noted in the text as the naive survey
# value the source itself flags as an underestimate, but is NOT used as a bound (a 385→4283 span is a
# method clash, not a sensitivity).
VOLL_SENSITIVITY_BANDS = {
    'mfg_pf_low':        2246.0,
    'reliability_mid':   4283.0,
    'commercial_pf_high': 5875.0,
}


def _add_voll_sensitivity(annual, mode_label):
    """Emit voll_sensitivity_<mode_label>.csv: welfare under each VoLL band.

    Welfare scales linearly with VoLL (it's just `Δ MWh × 1000 × VoLL / 1e8`),
    so we can rescale the headline column rather than re-solve.
    """
    rows = []
    for band_name, voll in VOLL_SENSITIVITY_BANDS.items():
        scale = voll / VOLL_CENTRAL
        keep = [c for c in ['demand_mode', 'grid', 'forecast_year', 'forecast_scenario',
                            'dc_allocation_name'] if c in annual.columns]
        sub = annual[keep].copy()
        sub['voll_band'] = band_name
        sub['voll_won_kwh'] = voll
        # CORRECT rescaling of the syscost metric. Only the UNSERVED component scales with VoLL;
        # REDISPATCH is a fuel cost and is VoLL-invariant. (The earlier code scaled the whole
        # welfare figure, which double-counted VoLL into the fuel term — material at 2040-low,
        # where redispatch is 87% of syscost.)
        # No re-solve is needed: load-shedding here is physically determined (a province sheds when
        # it cannot import enough) and there is NO generator priced between LNG (80 won/kWh) and the
        # VoLL, so the shed QUANTITY is invariant to the VoLL — only its valuation moves.
        sub['welfare_redispatch_ukwon'] = annual['welfare_redispatch_ukwon']
        sub['welfare_unserved_ukwon'] = annual['welfare_unserved_ukwon'] * scale
        sub['welfare_syscost_ukwon'] = (annual['welfare_redispatch_ukwon']
                                        + annual['welfare_unserved_ukwon'] * scale)
        rows.append(sub)
    out = pd.concat(rows, ignore_index=True)
    voll_path = RESULTS / f'voll_sensitivity_{mode_label}{scenario_tag()}.csv'
    out.to_csv(voll_path, index=False)
    print(f"Saved VoLL sensitivity -> {voll_path}")
    return out


def scenario_tag():
    """Suffix encoding any sensitivity knob set away from its default.

    A run with every default returns '' so the headline keeps its canonical
    filename. Any sensitivity run gets its own suffix, so a run can never
    silently overwrite the output of a differently-configured one. This has
    twice replaced the plan-schedule headline with a delivery-sensitivity
    result that carried the same filename.
    """
    parts = []
    if GRID_SCHEME != 'plan':
        parts.append(GRID_SCHEME)
    if GRID_DELIVERY != 1.0:
        parts.append(f'del{int(round(GRID_DELIVERY * 100))}')
    if SOLAR_FORECAST_BASIS != 'constant_btm':
        parts.append('ratio')
    dc_lf = os.environ.get('EPRG_DC_LF')
    if dc_lf is not None and float(dc_lf) != 0.50:
        parts.append(f'lf{int(round(float(dc_lf) * 100))}')
    if COAL_PHASEOUT_2040:
        parts.append('coal0')
    if os.environ.get('EPRG_NO_DSM', '') == '1':
        parts.append('nodsm')
    elec = os.environ.get('EPRG_ELEC_SCALE')
    if elec is not None and float(elec) != 1.0:
        parts.append(f'elec{int(round(float(elec) * 100))}')
    bbs = os.environ.get('EPRG_BACKBONE_SCALE')
    if bbs is not None and float(bbs) != 1.0:
        parts.append(f'bb{int(round(float(bbs) * 100))}')
    if LINK_LOSS_PER_100KM:
        parts.append(f'loss{LINK_LOSS_PER_100KM:g}'.replace('.', 'p'))
    yrs = os.environ.get('EPRG_FORECAST_YEARS')
    if yrs and yrs != '2030,2035,2040':
        parts.append('y' + yrs.replace(',', '-'))
    return ('_' + '_'.join(parts)) if parts else ''


def save_summaries(df_monthly, mode_label='monthly', baseline_path=None):
    """Save per-scenario rows and aggregate to annual by (demand_mode, grid).

    Output paths: `scenario_matrix_{mode_label}_{monthly,annual}.csv`. mode_label
    encodes the year for full_year runs (e.g. `fullyear_2023`) so runs across
    years don't overwrite each other.

    baseline_path: optional CSV path of an annual rollup whose `current`-grid
    `realized`/`base` row is used as the anchor for percentage-change columns.
    Defaults to scenario_matrix_realized_2024_annual.csv when it exists.
    """
    extra_grouper = []
    if df_monthly['dc_allocation_name'].nunique() > 1:
        extra_grouper.append('dc_allocation_name')
    if 'fab_allocation_name' in df_monthly.columns and df_monthly['fab_allocation_name'].nunique() > 1:
        extra_grouper.append('fab_allocation_name')
    if 'forecast_year' in df_monthly.columns and df_monthly['forecast_year'].nunique() > 1:
        extra_grouper.append('forecast_year')

    tag = scenario_tag()
    monthly_path = RESULTS / f'scenario_matrix_{mode_label}{tag}_monthly.csv'
    df_monthly.to_csv(monthly_path, index=False)
    print(f"\nSaved per-scenario rows -> {monthly_path}")

    # Console: per-scenario table
    print(f"\n{'Scenario':28s} {'SolarCurt':>10} {'LoadShed':>12} {'LMP_Seoul':>10} "
          f"{'LMP_JN':>8} {'Spread':>8} {'Welfare(억원)':>14}")
    print('-' * 102)
    for _, r in df_monthly.iterrows():
        print(f"{r['scenario']:28s} "
              f"{r['solar_curt_diff_mwh']:>10,.0f} "
              f"{r['load_shed_diff_mwh']:>12,.0f} "
              f"{r['lmp_seoul_won_kwh']:>10.1f} "
              f"{r['lmp_jeonnam_won_kwh']:>8.1f} "
              f"{r['lmp_spread_won_kwh']:>8.1f} "
              f"{r['welfare_total_ukwon']:>14,.2f}")

    # Annual aggregation (partial if some months missing)
    months_covered = df_monthly['month'].nunique()
    if months_covered >= 2:
        print(f"\n[Aggregation] {months_covered}/12 months covered")
        group_keys = ['demand_mode', 'grid'] + extra_grouper
        annual = df_monthly.groupby(group_keys).agg(
            solar_curt_diff_mwh=('solar_curt_diff_mwh', 'sum'),
            load_shed_diff_mwh=('load_shed_diff_mwh', 'sum'),
            welfare_curtailment_ukwon=('welfare_curtailment_ukwon', 'sum'),
            welfare_loadshed_ukwon=('welfare_loadshed_ukwon', 'sum'),
            welfare_total_ukwon=('welfare_total_ukwon', 'sum'),
            welfare_redispatch_ukwon=('welfare_redispatch_ukwon', 'sum'),
            welfare_unserved_ukwon=('welfare_unserved_ukwon', 'sum'),
            welfare_syscost_ukwon=('welfare_syscost_ukwon', 'sum'),
            lmp_seoul_avg=('lmp_seoul_won_kwh', 'mean'),
            lmp_jeonnam_avg=('lmp_jeonnam_won_kwh', 'mean'),
            lmp_spread_avg=('lmp_spread_won_kwh', 'mean'),
        ).reset_index()

        # Add pct-change columns vs the realized BASIS (2025). Forecast growth is measured
        # against the calibrated 2025 anchor.
        if baseline_path is None:
            baseline_path = RESULTS / 'scenario_matrix_realized_2025_annual.csv'
        if Path(baseline_path).exists():
            try:
                base_df = pd.read_csv(baseline_path)
                # Anchor: current-grid realized row. If absent, use first row.
                cand = base_df[base_df['grid'] == 'current']
                anchor = cand.iloc[0] if len(cand) else base_df.iloc[0]
                annual = _add_pct_change_cols(
                    annual, anchor,
                    ['welfare_total_ukwon', 'lmp_spread_avg', 'load_shed_diff_mwh'],
                )
            except Exception as e:
                print(f"[save_summaries] Could not load baseline {baseline_path}: {e}")

        annual_path = RESULTS / f'scenario_matrix_{mode_label}{tag}_annual.csv'
        annual.to_csv(annual_path, index=False)

        # VoLL sensitivity, applied after the solve
        _add_voll_sensitivity(annual, mode_label)

        print(f"\n{'='*102}")
        print(f"ANNUAL ROLLUP ({mode_label}) — welfare summed across 12 months")
        print('='*102)
        hdr_extra = ''.join(f"{c:16s} " for c in extra_grouper)
        print(f"{'Demand':10s} {'Grid':8s} {hdr_extra}"
              f"{'CurtDiff':>10} {'LoadShedDiff':>14} "
              f"{'LMPspread':>10} {'Welfare(억원/yr)':>18} {'Welf%':>8}")
        print('-' * 102)
        for _, r in annual.iterrows():
            ex = ''.join(f"{str(r[c]):16s} " for c in extra_grouper)
            pct = r.get('welfare_total_ukwon_chg_pct', float('nan'))
            pct_str = f"{pct:>7.1f}%" if pct == pct else '     n/a'  # nan check
            print(f"{r['demand_mode']:10s} {r['grid']:8s} {ex}"
                  f"{r['solar_curt_diff_mwh']:>10,.0f} "
                  f"{r['load_shed_diff_mwh']:>14,.0f} "
                  f"{r['lmp_spread_avg']:>10.1f} "
                  f"{r['welfare_total_ukwon']:>18,.2f} {pct_str}")
        print(f"\nSaved annual rollup -> {annual_path}")


def main():
    import sys
    global SKIP_CACHE
    if '--fresh' in sys.argv:
        SKIP_CACHE = True
        print("[--fresh] Ignoring on-disk caches; re-solving every scenario.")
    mode = 'realized_2024'  # default: 2024 realized basis (post colleague comments)
    if '--mode' in sys.argv:
        i = sys.argv.index('--mode')
        mode = sys.argv[i + 1] if i + 1 < len(sys.argv) else 'realized_2024'
    year = 2024
    if '--year' in sys.argv:
        i = sys.argv.index('--year')
        year = int(sys.argv[i + 1]) if i + 1 < len(sys.argv) else 2024

    if mode == 'cherry_pick':
        print("=" * 70)
        print("APPROACH B: 8-Scenario Cherry-Pick (May/Aug x Base/+15GW x Current/Fast)")
        print("=" * 70)
        scenarios = SCENARIOS_CHERRY_PICK
        mode_label = 'cherry_pick'
    elif mode == 'full_year':
        print("=" * 70)
        print(f"APPROACH B: Full-Year {year} Matrix (LEGACY base/highDem x current/fast)")
        print("=" * 70)
        scenarios = build_scenarios_fullyear(year=year)
        mode_label = f'fullyear_{year}'
    elif mode == 'realized_2025':
        print("=" * 70)
        print("APPROACH B: 2025 Realized BASIS (12 months x 2 grid, NO scenarios)")
        print("Levels (capacity/demand/fuel cost) = 2025 KPX/KEPCO actuals; nuclear & coal")
        print("now the actual installed fleet, not plan. Shapes/ratios = 2022-2025 normals.")
        print("=" * 70)
        scenarios = build_scenarios_realized(2025)
        mode_label = 'realized_2025'
    elif mode == 'realized_2024':
        print("=" * 70)
        print("APPROACH B: 2024 Realized Basis (12 months x 2 grid, NO scenarios)")
        print("Retained for the phase0 regression gate; 2025 is the paper's basis.")
        print("=" * 70)
        scenarios = build_scenarios_2024_realized()
        mode_label = 'realized_2024'
    elif mode == 'siting':
        print("=" * 70)
        print("APPROACH B: Phase 2d combined AI-load SITING (new-loads-only, no-build grid)")
        print("DC main (3 scenarios) + fab extreme (2026 plan) + combined maximal; 2035/2040 central.")
        print("=" * 70)
        scenarios = build_scenarios_siting()
        mode_label = 'siting'
    elif mode == 'forecast_2030_2040':
        print("=" * 70)
        print("APPROACH B: Forecast Matrix 2030/2040 (2 yr x 3 scen x 2 grid x 12 mo)")
        print("Uses evidence-based forecast from analysis/demand_forecast.py")
        print("2024 is reported separately via --mode realized_2024.")
        print("=" * 70)
        scenarios = build_scenarios_fullforecast()
        mode_label = 'forecast_2030_2040'
    elif mode == 'dc_allocation':
        print("=" * 70)
        print(f"APPROACH B: DC Allocation Sweep ({DC_BOOST_DEFAULT_MW:,} MW boost)")
        print("3 allocations (as_announced, policy_dispersed, renewable_following) x 2 grid x 12 mo")
        print("Tests locational signal value — colleague comment (5).")
        print("=" * 70)
        scenarios = build_scenarios_dc_allocation()
        mode_label = 'dc_allocation'
    elif mode == 'dc_realloc':
        print("=" * 70)
        print("APPROACH B: DC Re-allocation (Option A, 2026-06-24) — no +10 GW boost")
        print("2 years (2030, 2040) x 2 allocations x 2 grids x 12 months")
        print("capital_heavy = current forecast (default DC shares); solar_following")
        print("= same total demand with DC re-allocated to high-PV provinces.")
        print("=" * 70)
        scenarios = build_scenarios_dc_realloc()
        mode_label = 'dc_realloc'
    elif mode == 'full_forecast':
        # Back-compat: previous default. Emits 2030/2040 only post-rewrite.
        print("=" * 70)
        print("APPROACH B: Full-Forecast Matrix (2030/2040 x 3 scen x 2 grid x 12 mo)")
        print("=" * 70)
        scenarios = build_scenarios_fullforecast()
        mode_label = 'fullforecast'
    else:
        raise ValueError(f"Unknown --mode: {mode}")

    print(f"[main] {len(scenarios)} scenario configs to run")
    runs = [run_scenario(cfg) for cfg in scenarios]
    df = summarize_matrix(runs)
    save_summaries(df, mode_label=mode_label)


if __name__ == "__main__":
    main()
