"""
Approach B: PyPSA Counterfactual Dispatch (Corrected)
=====================================================
17-node provincial model. All values sourced and tagged.

"""

import os
import pypsa
import pandas as pd
import numpy as np
from pathlib import Path
import calendar
import warnings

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
# [FACT-KEPCO] Provincial demand shares: 2022-2025 mean of KEPCO metro-level annual sales.

DEMAND_SHARE = {
    '서울시': 0.0909, '경기도': 0.2596, '인천시': 0.0473,
    '강원도': 0.0314, '충청북도': 0.0517, '충청남도': 0.0911,
    '대전시': 0.0184, '세종시': 0.0071,
    '전라북도': 0.0395, '전라남도': 0.0618, '광주시': 0.0168,
    '경상북도': 0.0794, '경상남도': 0.0664, '대구시': 0.0300,
    '부산시': 0.0397, '울산시': 0.0578, '제주도': 0.0112,
}

# [FACT-API] Market-visible solar capacity, 태양광 time-weighted mean pcap, from power_trading.
SOLAR_MARKET_MW_BY_YEAR = {2022: 6373, 2023: 7861, 2024: 8933, 2025: 9874}
TOTAL_SOLAR_MW = SOLAR_MARKET_MW_BY_YEAR[2024]  # legacy default (2024); year-aware paths use the dict

# [FACT-SOLAR] Provincial solar shares: 2022-2025 mean of regional_solar generation.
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

# [SOURCED-BASENET] Inter-provincial corridors from the 803-line PyPSA-KR base network. Buses
# assigned by point-in-polygon against GADM ADM_1; 765 kV 3500, 345 kV 700, 154 kV 180 MW/circuit.
TRANSMISSION_LINKS = [
    ('충청남도', '충청북도', 21700, 37),
    ('경기도', '충청남도', 12800, 44),  # incl +3000 Bukdangjin–Godeok HVDC [FACT-WEB]
    ('강원도', '경기도', 11200, 85),
    ('강원도', '경상북도', 9800, 50),
    ('경상북도', '울산시', 7000, 24),
    ('경기도', '서울시', 11320, 11),   # 7,000 bulk 345kV + 4,320 metro 154kV feed (derive_transmission.py, LOAD_SINK_NODES)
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
# About 16 GW of still-to-build West Coast, East Coast and capital-area corridors. Bukdangjin-Godeok
# was completed in 2024 and is already in TRANSMISSION_LINKS, so it is not counted again.
FAST_GRID_CORRIDORS = [
    ('강원도', '경기도',   4000, 85,  'upgrade', 2031, '동해안#1–신가평 East Coast'),
    ('경기도', '서울시',   2000, 11,  'upgrade', 2031, '신부평/양주 BtB SMA-internal'),
    ('전라북도', '경기도', 2000, 190, 'new',     2031, '새만금–서화성 West Coast'),
    ('전라북도', '인천시', 2000, 210, 'new',     2036, '새만금–영흥 West Coast'),
    ('전라남도', '충청남도', 2000, 170, 'new',   2036, '신해남–당진 West Coast'),
    ('전라남도', '인천시', 2000, 300, 'new',     2038, '신해남–서인천 West Coast'),
    ('경상북도', '경기도', 2000, 210, 'new',     2038, '동해안#2–동서울 East Coast'),
]  # total 16 GW toward the SMA

GRID_SCHEME = os.environ.get('EPRG_GRID_SCHEME', 'plan')
GRID_DELIVERY = float(os.environ.get('EPRG_DELIVERY', '1.0'))

def _fast_corridor_active(commission_year, model_year, scheme):
    """Whether a fast-grid corridor is in service in model_year under a phasing scheme."""
    if scheme == 'by2030':
        eff = 2030
    elif scheme == 'by2038':
        eff = 2038
    else:  # 'plan'
        eff = commission_year
    return model_year >= eff

# [ESTIMATE] May avg demand = 88% of 63,700 MW annual avg (legacy; kept for cherry-pick mode)
NATIONAL_AVG_DEMAND_MW = 56000
# [FACT-KEPCO] Monthly avg demand (MW), derived from raw/kepco_monthly/contract_type_YYYYNN.csv:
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
MONTHLY_DEMAND_MW_2025 = {
    1: 65587, 2: 70037, 3: 60694, 4: 59885,
    5: 55401, 6: 59730, 7: 65624, 8: 70052,
    9: 70227, 10: 56620, 11: 58438, 12: 60955,
}
MONTHLY_DEMAND_MW_BY_YEAR = {2025: MONTHLY_DEMAND_MW_2025,
                            2024: MONTHLY_DEMAND_MW, 2023: MONTHLY_DEMAND_MW_2023}
VOLL_CENTRAL = 4283.0   # won/kWh — reliability-standard-implied system VoLL (LOLE 0.3 days/yr,
# [SOURCED] Central VoLL 4,283 won/kWh: Her & Jin (2026) Energy Strategy Reviews 63:102061,
# 3.28 USD/kWh at their 2023 rate of 1,305.66 KRW/USD.
SMP_AVG = 128.88    # won/kWh — KPX 2024 mainland SMP weighted average

LINK_LOSS_PER_100KM = float(os.environ.get('EPRG_LINK_LOSS', '0.0'))
# Daily demand profile in forecast years. Default: data centres and fabs draw a flat load and the
# stylised daily profile applies to the backbone only. With EPRG_COMMON_PROFILE=1 every sector
# follows the profile (the behaviour of versions up to 1.0.1).
COMMON_PROFILE = os.environ.get('EPRG_COMMON_PROFILE', '') == '1'

# [FACT-KPX] Monthly nuclear availability: 2022-2025 mean of mean mgo / mean pcap, power_trading.
MONTHLY_NUCLEAR_AVAIL = {
    1: 0.83, 2: 0.81, 3: 0.79, 4: 0.75, 5: 0.79, 6: 0.77,
    7: 0.80, 8: 0.80, 9: 0.79, 10: 0.77, 11: 0.79, 12: 0.83,
}
COAL_AVAILABILITY = 0.85
COAL_PHASEOUT = os.environ.get('EPRG_COAL_PHASEOUT', '') == '1'


def _plan_gw(variable, year):
    """One capacity figure from the plan transcription, in MW."""
    import csv
    with open(PROJECT / 'data' / 'bple_11th_official.csv', encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            if (r['variable_en'].strip() == variable and r['unit'].strip() == 'GW'
                    and int(float(r['year'])) == year and r['official_value_FILL'].strip()):
                return round(float(r['official_value_FILL']) * 1000)
    raise SystemExit(f'no plan capacity for {variable!r} in {year}')


PLAN_YEARS = (2030, 2035, 2038)
_P = {c: {y: _plan_gw(v, y) for y in PLAN_YEARS}
      for c, v in (('nuclear', 'Nuclear capacity'), ('coal', 'Coal capacity'),
                   ('lng', 'LNG capacity'), ('solar', 'Solar capacity'), ('wind', 'Wind capacity'))}
_ACTUAL_2025 = {'nuclear': 31650, 'coal': 44186, 'lng': 51176, 'solar': 9874, 'wind': 2269}
_BASE_2024 = {'nuclear': 26100, 'coal': 39200, 'lng': 48474, 'solar': 28150, 'wind': 1900}
CAPACITY_PATH_MW = {
    c: {2024: _BASE_2024[c], 2025: _ACTUAL_2025[c], **_P[c]} for c in _P
}
if COAL_PHASEOUT:
    CAPACITY_PATH_MW['coal'][2035] = _P['coal'][2030] // 2
    CAPACITY_PATH_MW['coal'][2038] = 0

WIND_SHARE = {
    '전라남도': 0.32, '전라북도': 0.24, '강원도': 0.14, '경상북도': 0.10,
    '충청남도': 0.08, '경상남도': 0.07, '제주도': 0.05,
}
WIND_CF = 0.35   # flat availability factor (offshore-weighted) — first-order proxy; see methods §6.

SOLAR_FORECAST_BASIS = os.environ.get('EPRG_SOLAR_BASIS', 'constant_btm')  # or 'constant_ratio'
_SOLAR_BTM_MW = 28150 - 8933   # 19,217 MW behind-the-meter, 2024
_SOLAR_MV_RATIO_2024 = 8933 / 28150  # 0.3173

def solar_pnom_mw(year):
    nameplate = CAPACITY_PATH_MW['solar'][year]
    if year in (2024, 2025):
        return nameplate
    if SOLAR_FORECAST_BASIS == 'constant_ratio':
        return _SOLAR_MV_RATIO_2024 * nameplate
    return max(nameplate - _SOLAR_BTM_MW, 0)   # constant_btm (default)


def _scale_locations(base_locations, target_total):
    if target_total <= 0:
        return {}
    s = sum(base_locations.values())
    return {p: mw * target_total / s for p, mw in base_locations.items()}

INFEASIBLE_SCENARIOS = []

SKIP_CACHE = os.environ.get('EPRG_FRESH', '') == '1'


def _solar_monthly_files(year):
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
    typ = pd.concat(profs).groupby(level=['day', 'hour']).mean()
    _DAYS = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}
    full_idx = pd.MultiIndex.from_product([range(1, _DAYS[month] + 1), range(24)],
                                          names=['day', 'hour'])
    typ = typ.reindex(full_idx)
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
    if sma_boost_mw is not None and sma_boost_mw > 0:
        dc_boost_mw = dc_boost_mw + sma_boost_mw
        dc_allocation = DC_ALLOCATION_SCENARIOS['legacy_gyeonggi_flat']
    if dc_allocation is None:
        dc_allocation = DC_ALLOCATION_SCENARIOS['as_announced']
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
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from demand_forecast import provincial_monthly, generate_forecast, DC_PROVINCIAL_SHARE

    forecast = provincial_monthly(year, scenario)
    forecast_month = forecast[forecast['month'] == month].set_index('province')['demand_mw']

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

    backbone_month = None
    if not COMMON_PROFILE:
        fc = generate_forecast(year, scenario)
        fc = fc[(fc['month'] == month) & (fc['sector'] == 'BPLE_base')]
        backbone_month = fc.set_index('province')['demand_mw']

    demand = pd.DataFrame(index=snapshots)
    for p in PROVINCES:
        base_mw = forecast_month.get(p, 0.0)
        if backbone_month is None:
            demand[p] = base_mw * diurnal
        else:
            shaped = min(backbone_month.get(p, 0.0), base_mw)   # backbone follows the daily profile
            demand[p] = shaped * diurnal + (base_mw - shaped)    # data centres and fabs stay flat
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


def _add_corridor(n, name, bus0, bus1, p_nom, length_km):
    """Add one inter-provincial corridor.

    Lossless (the default): a single bidirectional link. With losses: two one-way links, each
    carrying the loss. A single bidirectional PyPSA link with efficiency < 1 loses energy when
    power flows bus0 -> bus1 but creates it when power flows bus1 -> bus0 (bus0 receives x while
    bus1 gives up only efficiency * x), which makes a lossy network cheaper than a lossless one.
    """
    if not LINK_LOSS_PER_100KM:
        n.add("Link", name, bus0=bus0, bus1=bus1, p_nom=p_nom, p_min_pu=-1,
              marginal_cost=0.0, efficiency=1.0, length=length_km)
        return
    eff = 1.0 - (length_km / 100 * LINK_LOSS_PER_100KM)
    n.add("Link", name, bus0=bus0, bus1=bus1, p_nom=p_nom, p_min_pu=0.0,
          marginal_cost=0.0, efficiency=eff, length=length_km)
    n.add("Link", f"{name}_REV", bus0=bus1, bus1=bus0, p_nom=p_nom, p_min_pu=0.0,
          marginal_cost=0.0, efficiency=eff, length=length_km)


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

    # Solar [FACT-API + FACT-SOLAR]. Market-visible p_nom; forecast years via solar_pnom_mw().
    solar_total = solar_pnom_mw(year)
    for p in PROVINCES:
        cap = solar_total * SOLAR_SHARE.get(p, 0.001)
        n.add("Generator", f"solar_{p}", bus=p, carrier="solar",
              p_nom=cap, marginal_cost=0, p_max_pu=solar_profiles[p])

    # Nuclear 31,650 MW [FACT-KPX pcap]; provincial split from IAEA PRIS and WNA reactor lists.
    nuclear_locations = {
        '경상북도': 15727,
        '전라남도': 7368,
        '울산시': 6024,
        '부산시': 2531,
    }
    assert abs(sum(nuclear_locations.values()) - 31650) <= 2, "nuclear split must reconcile to KPX total"
    # Seasonal availability [FACT-KPX]: p_max_pu = observed monthly nuclear CF (refueling outages).
    nuc_min = min(0.50, nuclear_avail * 0.9)
    nuclear_locations = _scale_locations(nuclear_locations, CAPACITY_PATH_MW['nuclear'][year])
    for prov, cap in nuclear_locations.items():
        n.add("Generator", f"nuclear_{prov}", bus=prov, carrier="nuclear",
              p_nom=cap, p_max_pu=nuclear_avail, p_min_pu=nuc_min, marginal_cost=6.38)  # [SOURCED] KPX 연료비단가 2022–2025 mean (won/kWh)

    # Coal 42,708 MW, 2024 time-weighted mean pcap [FACT-KPX]; sites from Global Energy Monitor.
    coal_locations = {
        '충청남도': 19945,
        '경상남도': 9007,
        '강원도': 7430,
        '인천시': 5580,
        '전라남도': 746,
    }
    assert abs(sum(coal_locations.values()) - 42708) <= 3, "coal split must reconcile to KPX total"
    coal_locations = _scale_locations(coal_locations, CAPACITY_PATH_MW['coal'][year])  # 22.2 GW committed at 2038
    for prov, cap in coal_locations.items():
        n.add("Generator", f"coal_{prov}", bus=prov, carrier="coal",
              p_nom=cap, p_max_pu=coal_avail, p_min_pu=min(0.20, coal_avail * 0.9),
              marginal_cost=90.3)  # [SOURCED] KPX 연료비단가 2022–2025 mean, 유연탄 (won/kWh)

    # LNG 48,474 MW, 2024 time-weighted mean pcap [FACT-KPX]; sites from Global Energy Monitor.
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

    upgrades = {}
    if grid_mode == 'fast':
        for f, t, mw, length_km, kind, cyear, label in FAST_GRID_CORRIDORS:
            if kind == 'upgrade' and _fast_corridor_active(cyear, year, grid_scheme):
                upgrades[(f, t)] = mw * grid_delivery

    # Transmission [SOURCED-BASENET + FACT-WEB]
    for from_p, to_p, cap_mw, length_km in TRANSMISSION_LINKS:
        upgrade = upgrades.get((from_p, to_p), 0) or upgrades.get((to_p, from_p), 0)
        _add_corridor(n, f"{from_p}-{to_p}", from_p, to_p,
                      (cap_mw + upgrade) * transmission_scale, length_km)

    if grid_mode == 'fast':
        for from_p, to_p, mw, length_km, kind, cyear, label in FAST_GRID_CORRIDORS:
            if kind != 'new' or not _fast_corridor_active(cyear, year, grid_scheme):
                continue
            _add_corridor(n, f"{from_p}-{to_p}_NEW", from_p, to_p,
                          mw * grid_delivery * transmission_scale, length_km)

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


DC_ALLOCATION_SCENARIOS = {
    'as_announced': {
        '경기도': 0.628, '인천시': 0.120, '서울시': 0.112,   # SMA 0.86, within-SMA 73/14/13 (MOTIE 2023)
        '세종시': 0.081, '울산시': 0.038, '경상북도': 0.021,   # non-SMA 0.14 (named projects)
    },
    'policy_dispersed': {
        '경기도': 0.30, '인천시': 0.15, '서울시': 0.05,   # SMA = 0.50
        '충청남도': 0.10, '강원도': 0.08, '경상북도': 0.08,
        '울산시': 0.06, '전라남도': 0.06, '전라북도': 0.05,
        '부산시': 0.04, '세종시': 0.03,
    },
    'renewable_following': {
        '전라남도': 0.30, '전라북도': 0.22, '충청남도': 0.16,
        '강원도': 0.12, '경상북도': 0.10, '경상남도': 0.06,
        '제주도': 0.04,
    },
    'legacy_gyeonggi_flat': {'경기도': 1.0},
}

DC_STOCK_2024_MW = 1000
DC_STOCK_SHARE = {
    '서울시': 0.317, '세종시': 0.257, '경기도': 0.228, '인천시': 0.160, '부산시': 0.038,
}
FAB_STOCK_2024_MW = 4000
FAB_STOCK_SHARE = {'경기도': 0.92, '충청북도': 0.08}

FAB_ALLOCATION_SCENARIOS = {
    'sma_cluster': {'경기도': 0.92, '충청북도': 0.08},
    'plan_2026_south': {
        '경기도': 0.35, '전라남도': 0.25, '광주시': 0.10, '충청남도': 0.20, '충청북도': 0.10,
    },
}


def _resite_sector(forecast_month, full, month, sector, stock_mw, stock_share, override_share):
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
    scenarios = []
    fc_years = [int(y) for y in os.environ.get('EPRG_FORECAST_YEARS', '2030,2035,2038').split(',')]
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
                        'dc_realloc_name': 'as_announced',
                        'fab_realloc_name': 'sma_cluster',
                        'demand_mw': 0,
                        'dc_boost_mw': 0,
                        'sma_boost': 0,
                        'use_forecast': True,
                    })
    return scenarios


def build_scenarios_realized(year=2025, grids=('current',)):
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


def build_scenarios_2024_realized():
    return build_scenarios_realized(2024, grids=('current', 'fast'))


DC_BOOST_DEFAULT_MW = 10000


def build_scenarios_dc_allocation(year=2030, scenario='central',
                                  dc_boost_mw=DC_BOOST_DEFAULT_MW):
    scenarios = []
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


def build_scenarios_dc_realloc(years=(2030, 2038), scenario='central',
                                allocations=('as_announced', 'policy_dispersed',
                                             'renewable_following')):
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
                    if allocation != 'as_announced':
                        cfg['dc_realloc_name'] = allocation
                    scenarios.append(cfg)
    return scenarios


def build_scenarios_siting(years=(2035, 2038), scenario='central'):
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
    nuc_avail = MONTHLY_NUCLEAR_AVAIL.get(cfg.get('month'),
                                          sum(MONTHLY_NUCLEAR_AVAIL.values()) / 12)
    cap_year = cfg.get('forecast_year') if cfg.get('use_forecast') else cfg.get('year', 2024)
    cap_year = min(CAPACITY_PATH_MW['nuclear'].keys(), key=lambda y: abs(y - cap_year))
    n_c = build_network(solar, demand, transmission_scale=1.0, grid_mode=grid_mode, voll=voll,
                        nuclear_avail=nuc_avail, year=cap_year)
    status_c = solve_network(n_c, f"{name} constrained")
    if status_c != 'ok':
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
        tag = scenario_tag()
        r_c['lmps'].to_csv(RESULTS / f'lmps_constrained_{name}{tag}.csv')
        r_u['lmps'].to_csv(RESULTS / f'lmps_unconstrained_{name}{tag}.csv')
    _save_scenario_cache(cfg, r_c, r_u)

    return {'cfg': cfg, 'r_c': r_c, 'r_u': r_u}


def summarize_matrix(runs):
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
        row_voll = cfg.get('voll', VOLL_CENTRAL)
        # Curtailed renewable output is not valued at VoLL; the LP objective already carries the
        # avoided fuel of whatever displaces it.
        welfare_ls_ukwon = ls_diff_mwh * 1000 * row_voll / 1e8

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
            'welfare_redispatch_ukwon': welfare_redispatch_ukwon,
            'welfare_unserved_ukwon': welfare_unserved_ukwon,
            'welfare_syscost_ukwon': welfare_syscost_ukwon,
        })

    df = pd.DataFrame(rows)
    return df


def _add_pct_change_cols(df, baseline_row, cols):
    for col in cols:
        base = baseline_row.get(col)
        if base is None or base == 0:
            df[f'{col}_chg_pct'] = float('nan')
        else:
            df[f'{col}_chg_pct'] = (df[col] - base) / base * 100
    return df

VOLL_SENSITIVITY_BANDS = {
    'mfg_pf_low':        2246.0,
    'reliability_mid':   4283.0,
    'commercial_pf_high': 5875.0,
}


def _add_voll_sensitivity(annual, mode_label):
    rows = []
    for band_name, voll in VOLL_SENSITIVITY_BANDS.items():
        scale = voll / VOLL_CENTRAL
        keep = [c for c in ['demand_mode', 'grid', 'forecast_year', 'forecast_scenario',
                            'dc_allocation_name'] if c in annual.columns]
        sub = annual[keep].copy()
        sub['voll_band'] = band_name
        sub['voll_won_kwh'] = voll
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
    if COAL_PHASEOUT:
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
    if COMMON_PROFILE:
        parts.append('common')
    yrs = os.environ.get('EPRG_FORECAST_YEARS')
    if yrs and yrs != '2030,2035,2038':
        parts.append('y' + yrs.replace(',', '-'))
    return ('_' + '_'.join(parts)) if parts else ''


def save_summaries(df_monthly, mode_label='monthly', baseline_path=None):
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
              f"{r['welfare_syscost_ukwon']:>14,.2f}")

    months_covered = df_monthly['month'].nunique()
    if months_covered >= 2:
        print(f"\n[Aggregation] {months_covered}/12 months covered")
        group_keys = ['demand_mode', 'grid'] + extra_grouper
        annual = df_monthly.groupby(group_keys).agg(
            solar_curt_diff_mwh=('solar_curt_diff_mwh', 'sum'),
            load_shed_diff_mwh=('load_shed_diff_mwh', 'sum'),
            welfare_redispatch_ukwon=('welfare_redispatch_ukwon', 'sum'),
            welfare_unserved_ukwon=('welfare_unserved_ukwon', 'sum'),
            welfare_syscost_ukwon=('welfare_syscost_ukwon', 'sum'),
            lmp_seoul_avg=('lmp_seoul_won_kwh', 'mean'),
            lmp_jeonnam_avg=('lmp_jeonnam_won_kwh', 'mean'),
            lmp_spread_avg=('lmp_spread_won_kwh', 'mean'),
        ).reset_index()

        if baseline_path is None:
            baseline_path = RESULTS / 'scenario_matrix_realized_2025_annual.csv'
        if Path(baseline_path).exists():
            try:
                base_df = pd.read_csv(baseline_path)
                cand = base_df[base_df['grid'] == 'current']
                anchor = cand.iloc[0] if len(cand) else base_df.iloc[0]
                annual = _add_pct_change_cols(
                    annual, anchor,
                    ['welfare_syscost_ukwon', 'lmp_spread_avg', 'load_shed_diff_mwh'],
                )
            except Exception as e:
                print(f"[save_summaries] Could not load baseline {baseline_path}: {e}")

        annual_path = RESULTS / f'scenario_matrix_{mode_label}{tag}_annual.csv'
        annual.to_csv(annual_path, index=False)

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
            pct = r.get('welfare_syscost_ukwon_chg_pct', float('nan'))
            pct_str = f"{pct:>7.1f}%" if pct == pct else '     n/a'  # nan check
            print(f"{r['demand_mode']:10s} {r['grid']:8s} {ex}"
                  f"{r['solar_curt_diff_mwh']:>10,.0f} "
                  f"{r['load_shed_diff_mwh']:>14,.0f} "
                  f"{r['lmp_spread_avg']:>10.1f} "
                  f"{r['welfare_syscost_ukwon']:>18,.2f} {pct_str}")
        print(f"\nSaved annual rollup -> {annual_path}")


def main():
    import sys
    global SKIP_CACHE
    if '--fresh' in sys.argv:
        SKIP_CACHE = True
        print("[--fresh] Ignoring on-disk caches; re-solving every scenario.")
    mode = 'realized_2025'
    if '--mode' in sys.argv:
        i = sys.argv.index('--mode')
        mode = sys.argv[i + 1] if i + 1 < len(sys.argv) else 'realized_2025'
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
        print("WARNING: dispatches solar at 28,150 MW nameplate while the CF is normalised on\n"
              "         the 8,933 MW market-visible fleet, inflating solar about 3.15x.\n"
              "         Frozen regression gate only; no paper result uses it.")
        print("APPROACH B: 2024 Realized Basis (12 months x 2 grid, NO scenarios)")
        print("Retained for the phase0 regression gate; 2025 is the paper's basis.")
        print("=" * 70)
        scenarios = build_scenarios_2024_realized()
        mode_label = 'realized_2024'
    elif mode == 'siting':
        print("=" * 70)
        print("APPROACH B: Phase 2d combined AI-load SITING (new-loads-only, no-build grid)")
        print("DC main (3 scenarios) + fab extreme (2026 plan) + combined maximal; 2035/2038 central.")
        print("=" * 70)
        scenarios = build_scenarios_siting()
        mode_label = 'siting'
    elif mode in ('forecast_2030_2038', 'forecast_2030_2040'):
        print("=" * 70)
        print("APPROACH B: Forecast Matrix 2030/2035/2038 (3 yr x 3 scen x 2 grid x 12 mo)")
        print("Uses evidence-based forecast from analysis/demand_forecast.py")
        print("2024 is reported separately via --mode realized_2024.")
        print("=" * 70)
        scenarios = build_scenarios_fullforecast()
        mode_label = 'forecast_2030_2038'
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
        print("2 years (2030, 2038) x 2 allocations x 2 grids x 12 months")
        print("capital_heavy = current forecast (default DC shares); solar_following")
        print("= same total demand with DC re-allocated to high-PV provinces.")
        print("=" * 70)
        scenarios = build_scenarios_dc_realloc()
        mode_label = 'dc_realloc'
    elif mode == 'full_forecast':
        print("=" * 70)
        print("APPROACH B: Full-Forecast Matrix (2030/2035/2038 x 3 scen x 2 grid x 12 mo)")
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
