"""Provincial electricity demand paths for Korea, 2024 to 2038.

Demand follows the 11th Basic Plan for every sector except data centres and
semiconductor fabs, which are built from named projects and metered baselines.

Interface:

    generate_forecast(year, scenario) -> DataFrame
        year, month, province, sector, demand_mw, scenario
    total_forecast(year, scenario) -> float
        national annual average MW
    provincial_monthly(year, scenario) -> DataFrame
        month, province, demand_mw, summed over sectors

The dispatch model calls provincial_monthly.
"""
from __future__ import annotations
import math
import os
from pathlib import Path
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data' / 'forecast'
SECTORS = ['BPLE_base', 'DC', 'SemiFab']

# DC average MW. Baseline: 5.0 TWh/yr metered 2023 [MOTIE 11th Basic Plan], ~1.9 GW contracted
# [KDCC/KEEI 2026]. low = 11th Plan; central and high from the 41.5 GW KEPCO pipeline.
DC_ENVELOPE_MW = {
    'low':     {2024: 1000, 2030: 3500,  2038: 6220},   # (unused: 'low' uses BPLE_DC_TWH energy line)
    'central': {2024: 1000, 2030: 7000,  2038: 11800},  # deliverable pipeline (receiving capacity)
    'high':    {2024: 1000, 2030: 12000, 2038: 22400},  # fuller pipeline (receiving capacity)
}
DC_LOAD_FACTOR = 0.45  # avg-load ÷ receiving-capacity — used only for dc_projects.yaml capacity→load.

DC_MAGNITUDE_BASIS = os.environ.get('EPRG_DC_BASIS', 'variant_a')
# Average load / contracted capacity. 0.50 is the capacity utilisation rate that Shehabi et al. (2024)
# use for the same conversion; 0.30 (Korean record) and 0.80 are tested as bounds.
DC_LOAD_FACTOR_KR = float(os.environ.get('EPRG_DC_LF', '0.50'))

PLAN_CSV = ROOT / 'data' / 'bple_11th_official.csv'


def _plan_table(variable, unit):
    """{year: value} for one published series, from the plan transcription."""
    import csv
    out = {}
    with open(PLAN_CSV, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            if r['variable_en'].strip() != variable or r['unit'].strip() != unit:
                continue
            v = r['official_value_FILL'].strip()
            if v:
                out[int(float(r['year']))] = float(v)
    if not out:
        raise SystemExit(f'no rows for {variable!r} ({unit}) in {PLAN_CSV}')
    return out


# [OFFICIAL: 제11차 전력수급기본계획 수정 공고(2024-2038), 산업통상자원부 공고 제2025-238호.
#  기준수요 p.19, 분야별 기준수요 p.20, 목표수요 p.33. TWh/yr.]
#     Demand(y,s) = [BPLE_target(y) - BPLE_DC(y) - BPLE_semi(y)] + our_DC(y,s) + our_fab(y,s)
BPLE_BASE_TWH = _plan_table('Base electricity demand', 'TWh')
BPLE_TARGET_TWH = _plan_table('Target electricity demand', 'TWh')
BPLE_DC_TWH = _plan_table('Data center demand', 'TWh')
BPLE_SEMI_TWH = _plan_table('Semiconductor / advanced-industry demand', 'TWh')


def _interp_twh(table, year):
    yrs = sorted(table)
    if year <= yrs[0]:
        return table[yrs[0]]
    if year >= yrs[-1]:
        y0, y1 = yrs[-2], yrs[-1]
        slope = (table[y1] - table[y0]) / (y1 - y0)
        return table[y1] + slope * (year - y1)
    for y0, y1 in zip(yrs, yrs[1:]):
        if y0 <= year <= y1:
            return table[y0] + (table[y1] - table[y0]) * (year - y0) / (y1 - y0)
    return table[yrs[-1]]


def _twh_to_mw(twh):
    return twh * 1e6 / 8760.0

BPLE_DSM_DELIVERED = os.environ.get('EPRG_NO_DSM', '') != '1'


def bple_dsm_rate(year):
    if not BPLE_DSM_DELIVERED:
        return 0.0   # DSM under-delivery sensitivity: demand follows the BASE path
    base = _interp_twh(BPLE_BASE_TWH, year)
    target = _interp_twh(BPLE_TARGET_TWH, year)
    return (base - target) / base if base else 0.0

BPLE_ELEC_TWH = {2025: 1.2, 2027: 2.8, 2030: 8.4, 2036: 43.8, 2038: 63.0}   # p.20 전기화, as published
ELEC_SCALE = float(os.environ.get('EPRG_ELEC_SCALE', '1.0'))
BACKBONE_SCALE = float(os.environ.get('EPRG_BACKBONE_SCALE', '1.0'))


def bple_backbone_mw(year):
    base = _interp_twh(BPLE_BASE_TWH, year)
    residual_base = base - _interp_twh(BPLE_DC_TWH, year) - _interp_twh(BPLE_SEMI_TWH, year)
    if ELEC_SCALE != 1.0:
        residual_base += (ELEC_SCALE - 1.0) * _interp_twh(BPLE_ELEC_TWH, year)
    residual_base *= BACKBONE_SCALE
    return _twh_to_mw(residual_base * (1 - bple_dsm_rate(year)))

# [FACT-KEPCO] 2025 observed actuals, contract_type + industry_type, all 17 metros.
ANCHOR_2025 = {
    'DC':       1000,   # Superseded by DC_ENVELOPE_MW (bottom-up). Dedicated-DC avg load ≈ 1 GW
    'SemiFab':  4000,   # Flat at 2024 baseline; no new fab online in 2025 (P4 starts 2026)
    'IndExFab': 28750,  # 26,811 + ~1,950 MW embedded enterprise IT reattributed from DC (see above)
    'RAP':      25676,  # Residential 9,975 + commercial 15,700; 2024 was 26,287 → -2.3%
    'EV':       350,    # Estimate; KEPCO doesn't separate but EV growth continued in 2025
    'HP':       50,     # Trace adoption; not yet visible in KEPCO
    'H2':       0,      # No projects online before 2028
    'TOTAL':    59837,  # Sum; KEPCO contract_type 2025 reference is 61,790 MW (gap ≈ T&D losses)
}
USE_2025_ANCHOR = True  # Toggle: when True, scenarios diverge from 2025 actual; when False, from 2024.

USE_V3_PARAMS = True
DC_PARAMS_V3 = {
    'low':     {'p': 0.005, 'q': 0.20, 'M_mw_avg': 18_000, 't0': 2018},   # close to observed extrapolation
    'central': {'p': 0.008, 'q': 0.35, 'M_mw_avg': 30_000, 't0': 2020},   # half of v2 M = aggressive but not full pipeline
    'high':    {'p': 0.012, 'q': 0.50, 'M_mw_avg': 60_000, 't0': 2022},   # near v2 high = full MOTIE registry
}

# As-announced DC siting: 86% SMA, MOTIE/KEPCO application aggregate, 35,596 of 41,467 MW.
DC_PROVINCIAL_SHARE = {
    '경기도': 0.628, '인천시': 0.120, '서울시': 0.112,   # SMA 0.86, within-SMA 73/14/13 (MOTIE 2023)
    '세종시': 0.081, '울산시': 0.038, '경상북도': 0.021,  # non-SMA 0.14 (named projects)
}

# Fab average MW from the plan's 첨단산업 line, 65.3/110.2 TWh; central adds the 12th Plan +28.2.
FAB_ENVELOPE_MW = {
    'low':     {2024: 4000, 2030: 7454,  2038: 12580},  # = 11th BPLE official, 110.2 TWh
    'central': {2024: 4000, 2030: 8700,  2038: 15799},  # 11th BPLE + 12th provisional revision
    'high':    {2024: 4000, 2030: 10000, 2038: 19600},  # fuller announced pipeline
}
SEMIFAB_SCALE = {'low': 0.70, 'central': 1.00, 'high': 1.30}  # retained for the spatial ramp only
SEMIFAB_BASELINE_2024 = 3995


def bass_diffusion(t: float, p: float, q: float, M: float, t0: float) -> float:
    if t <= t0:
        return 0.0
    exp_term = math.exp(-(p + q) * (t - t0))
    return M * (1 - exp_term) / (1 + (q / p) * exp_term)


def logistic(t: float, alpha: float, t_half: float, ceiling: float = 1.0) -> float:
    return ceiling / (1 + math.exp(-alpha * (t - t_half)))


def national_dc(year, scenario):
    if scenario == 'low':
        return _twh_to_mw(_interp_twh(BPLE_DC_TWH, year))
    load = _interp_twh(DC_ENVELOPE_MW[scenario], year)   # receiving-capacity envelope
    if DC_MAGNITUDE_BASIS == 'variant_a':
        base = DC_ENVELOPE_MW[scenario][2024]
        load = base + (load - base) * DC_LOAD_FACTOR_KR
    return load


def national_semifab(year, scenario):
    if scenario == 'low':
        return _twh_to_mw(_interp_twh(BPLE_SEMI_TWH, year))
    return _interp_twh(FAB_ENVELOPE_MW[scenario], year)


def _load_baseline():
    return pd.read_csv(DATA / 'sector_baseline_2024.csv')


def _allocate_by_shape(national_mw, province_share, monthly_shape=None):
    rows = []
    for month in range(1, 13):
        month_factor = monthly_shape[month] if monthly_shape else 1.0
        for province, share in province_share.items():
            rows.append({
                'month': month,
                'province': province,
                'demand_mw': national_mw * share * month_factor,
            })
    return pd.DataFrame(rows)


def _scale_baseline_sector(baseline_df, sector, new_national_mw):

    base = baseline_df[baseline_df['sector'] == sector].copy()
    if len(base) == 0:
        return pd.DataFrame(columns=['month', 'province', 'demand_mw'])
    monthly_national = base.groupby('month')['baseline_mw'].sum()
    current_annual_avg = monthly_national.mean()
    if current_annual_avg == 0:
        return pd.DataFrame(columns=['month', 'province', 'demand_mw'])
    scale = new_national_mw / current_annual_avg
    out = base[['month', 'province', 'baseline_mw']].copy()
    out['demand_mw'] = out['baseline_mw'] * scale
    return out[['month', 'province', 'demand_mw']]


def _semifab_spatial_by_year(year, scenario):
    scale = SEMIFAB_SCALE[scenario]
    prov_totals = {'경기도': 0, '충청북도': 0, '충청남도': 0, '경상북도': 0}
    BASELINE_SHARE = {'경기도': 0.78, '충청북도': 0.18, '충청남도': 0.03, '경상북도': 0.01}
    for p, s in BASELINE_SHARE.items():
        prov_totals[p] = prov_totals.get(p, 0) + SEMIFAB_BASELINE_2024 * scale * s
    with (DATA / 'semi_fab_projects.yaml').open() as f:
        projects = yaml.safe_load(f)['projects']
    for proj in projects:
        if year >= proj['online_year']:
            prov_totals[proj['province']] = prov_totals.get(proj['province'], 0) + proj['mw_avg'] * scale
    rows = []
    for month in range(1, 13):
        for p, mw in prov_totals.items():
            rows.append({'month': month, 'province': p, 'demand_mw': mw})
    return pd.DataFrame(rows)


def generate_forecast(year: int, scenario: str = 'central', dc_share_override=None) -> pd.DataFrame:
    assert scenario in {'low', 'central', 'high'}, f"Unknown scenario: {scenario}"
    baseline = _load_baseline()

    frames = []

    other = baseline[~baseline['sector'].isin(['DC', 'SemiFab'])]
    other_agg = other.groupby(['month', 'province'], as_index=False)['baseline_mw'].sum()
    cur_avg = other_agg.groupby('month')['baseline_mw'].sum().mean()
    df_base = other_agg[['month', 'province']].copy()
    df_base['demand_mw'] = other_agg['baseline_mw'] * (bple_backbone_mw(year) / cur_avg)
    df_base['sector'] = 'BPLE_base'
    frames.append(df_base)

    dsm = 1.0 - bple_dsm_rate(year)

    dc_national = national_dc(year, scenario) * dsm
    df_dc = _allocate_by_shape(dc_national, dc_share_override or DC_PROVINCIAL_SHARE)
    df_dc['sector'] = 'DC'
    frames.append(df_dc)

    fab_national = national_semifab(year, scenario) * dsm
    if scenario == 'low':
        df_semifab = _scale_baseline_sector(baseline, 'SemiFab', fab_national)
    else:
        df_semifab = _semifab_spatial_by_year(year, scenario)
        cur = df_semifab.groupby('month')['demand_mw'].sum().mean()
        if cur:
            df_semifab['demand_mw'] *= fab_national / cur
    df_semifab['sector'] = 'SemiFab'
    frames.append(df_semifab)

    out = pd.concat(frames, ignore_index=True)
    out['year'] = year
    out['scenario'] = scenario
    return out[['year', 'month', 'province', 'sector', 'demand_mw', 'scenario']]


def provincial_monthly(year: int, scenario: str = 'central') -> pd.DataFrame:
    df = generate_forecast(year, scenario)
    agg = df.groupby(['month', 'province'])['demand_mw'].sum().reset_index()
    return agg


def total_forecast(year: int, scenario: str = 'central') -> dict:
    df = generate_forecast(year, scenario)
    nat_monthly = df.groupby(['month', 'sector'])['demand_mw'].sum().reset_index()
    annual_by_sector = nat_monthly.groupby('sector')['demand_mw'].mean()
    total_mw = annual_by_sector.sum()
    return {
        'avg_mw': total_mw,
        'twh_per_yr': total_mw * 8760 / 1e6,
        'by_sector': annual_by_sector.to_dict(),
    }
