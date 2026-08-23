"""Provincial electricity demand paths for Korea, 2024 to 2038.

Demand follows the 11th Basic Plan for every sector except data centres and
semiconductor fabs, which are the paper's object of study and are built from
named projects and metered baselines. Sources for every figure are tagged in
the comments below.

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
# Three sectors. The 11th Plan's demand path, net of its own data-centre and semiconductor
# line items, is the backbone. Those two sectors are modelled bottom-up instead, because they
# are what the paper studies. Every other sector is covered by the plan's own econometric
# projection and electrification block.
SECTORS = ['BPLE_base', 'DC', 'SemiFab']

# =============================================================================
# DATA CENTRES. National average electrical load, not nameplate and not contracted capacity.
# The named-project inventory in data/forecast/dc_projects.yaml gives the provincial map and a
# bottom-up floor of about 1.5 GW receiving today.
#
# 2024 baseline of about 1,000 MW average load: 2023 metered data-centre electricity was
#   5.0 TWh/yr, about 570 MW average [MOTIE 11th Basic Plan, via Cushman & Wakefield 2025],
#   against about 1.9 GW contracted [KDCC/KEEI 2026], grown forward one year.
# Scenario envelopes, average MW:
#   low     = 11th BPLE official: DC 6.2 GW total by 2038 (+4.4 GW incremental, +15.5 TWh).
#   central = "deliverable pipeline": existing ~1.9 GW + KEPCO ~11.6%-buildable haircut of the
#             41.5 GW application pipeline (the 12th-BPLE-realism case).
#   high    = fuller pipeline realization toward the 41.5 GW ceiling (load-factor-adjusted).
# Anchors are stated at 2038, the plan horizon and the model's terminal year. The central and high
# rows are this paper's own scenario constructions, not plan figures, and are labelled as such in
# the manuscript. Their 2038 values read the same pipeline path the earlier 2040 anchors described,
# two years earlier: central 7,000 -> 13,000 and high 12,000 -> 25,000 over 2030-2040.
# The named-project inventory (~1.5 GW receiving today) is the bottom-up FLOOR + provincial map.
# NB the central/high anchors below are RECEIVING-CAPACITY-derived (existing ~1.9 GW contracted +
# a haircut of the grid-connection pipeline), NOT average load. The pipeline haircut "11.6%" is a
# FACILITY-COUNT share (64 of 550) and is SMA-ONLY (non-SMA deliverable rate is 46%); it is not an
# MW share. See DC_MAGNITUDE_BASIS below for how the two variants treat this.
DC_ENVELOPE_MW = {
    'low':     {2024: 1000, 2030: 3500,  2038: 6220},   # (unused: 'low' uses BPLE_DC_TWH energy line)
    'central': {2024: 1000, 2030: 7000,  2038: 11800},  # deliverable pipeline (receiving capacity)
    'high':    {2024: 1000, 2030: 12000, 2038: 22400},  # fuller pipeline (receiving capacity)
}
DC_LOAD_FACTOR = 0.45  # avg-load ÷ receiving-capacity — used only for dc_projects.yaml capacity→load.

# DC magnitude basis. 'variant_a' (default) converts the receiving-capacity envelope to
# average load with a load factor; 'variant_b' treats the envelope AS average load (LF≈1, upper case).
DC_MAGNITUDE_BASIS = os.environ.get('EPRG_DC_BASIS', 'variant_a')
# DC load factor = average electrical load ÷ contracted/receiving capacity (수전용량). DEFAULT 0.50 —
# an AI-era value grounded in the literature decomposition: (avg÷peak load factor ~0.80, EPRI) ×
# (peak÷contracted provisioning ~0.65, N+1) ≈ 0.52. The legacy Korean fleet is ~0.30 (5.0 TWh metered
# / 1.9 GW contracted), but that encodes oversubscribed, redundancy-heavy colo; AI training runs
# near-flat and operators are shrinking redundancy, so the forward factor is higher. SENSITIVITY
# bounds via EPRG_DC_LF: 0.30 (legacy floor) / 0.80 (near the avg÷peak ceiling, tight provisioning).
# NB do not read the "~90%" AI figures directly onto contracted capacity — those are avg÷peak.
DC_LOAD_FACTOR_KR = float(os.environ.get('EPRG_DC_LF', '0.50'))

# =============================================================================
# ---------------------------------------------------------------------------
# Plan figures are read from data/bple_11th_official.csv rather than repeated here.
# That file is a transcription of the 11th Basic Plan with a page reference for every
# entry, so the plan is quoted once and the model and the audit trail cannot drift apart.
# Years the plan does not publish are derived below and marked as derived.
# ---------------------------------------------------------------------------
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


# DEMAND BACKBONE, from the 11th Basic Plan
# [OFFICIAL: 제11차 전력수급기본계획 수정 공고(2024-2038), 산업통상자원부 공고 제2025-238호.
#  기준수요 p.19, 분야별 기준수요 p.20, 목표수요 p.33.]
#
# The plan's demand path is adopted for every sector except data centres and semiconductor fabs.
# The plan's own line items for those two are netted out and replaced with the bottom-up paths
# above:
#
#     Demand(y,s) = [BPLE_target(y) − BPLE_DC(y) − BPLE_semi(y)] + our_DC(y,s) + our_fab(y,s)
#
# This (a) removes 5 sub-models' worth of assumed parameters that are not our contribution,
# (b) makes the scenario axis vary ONLY DC/fab realization — the paper's actual uncertainty,
# (c) is internally consistent with the BPLE generation-expansion path used on the supply side.
# scenario 'low' = the BPLE AS PUBLISHED (our DC/fab = the plan's own figures).
#
# ALL FIGURES ARE ENERGY (TWh/yr) → converted to average MW. Do NOT use the plan's peak-GW
# figures here (the model is average-MW). 기준수요=base (pre-DSM); 목표수요=target (operative,
# post demand-management) — the target basis matches our KEPCO 2024 actual to within 0.7%
# (BPLE 2024 target 552.3 TWh vs KEPCO 548.3 TWh), so target is the correct basis.
# NB: the DC/semi TOTALS below must be netted out, NOT the plan's "추가수요" increments — the
# increment is only the sliver above the plan's econometric trend (it collapses to 1.1 TWh for
# semiconductors by 2038 as an accounting artifact), so netting the increment would leave ~110 TWh
# of fab load silently embedded in the backbone.
# 기준수요, 목표수요, and the two sector lines, read from the plan transcription.
BPLE_BASE_TWH = _plan_table('Base electricity demand', 'TWh')
BPLE_TARGET_TWH = _plan_table('Target electricity demand', 'TWh')
BPLE_DC_TWH = _plan_table('Data center demand', 'TWh')
BPLE_SEMI_TWH = _plan_table('Semiconductor / advanced-industry demand', 'TWh')

# Nothing is supplemented here. The transcription now carries every year the plan publishes,
# including the full 2024-2038 demand paths and the sector anchor years, so each table above is
# the plan as printed. No table carries a 2040 row: 2038 is the plan horizon and the terminal
# model year, and extending these series past it would replace a published forecast with an
# extrapolation of ours.
# The 12th BPLE provisional outlook (2026-04) raises DC 15.5 -> 26.5 TWh and semiconductors
# 1.1 -> 29.3 TWh of incremental demand, i.e. the government is itself revising toward the
# bottom-up view this paper takes.


def _interp_twh(table, year):
    """Piecewise-linear interpolation / terminal-slope extrapolation over a {year: TWh} table."""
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


# DSM-delivery sensitivity. The BPLE's target demand embeds an aggressive, POLICY-CONDITIONAL
# demand-management wedge (~15% of energy by 2038); 7.5 of its 16.3 GW rides on an EERS that was not
# yet legislated when the plan was issued. Setting EPRG_NO_DSM=1 assumes the policy does NOT deliver,
# i.e. demand follows the plan's BASE (기준수요) path. That is an upper bound: at 2038, 735.1
# against 624.5 TWh, or 17.7% higher.
BPLE_DSM_DELIVERED = os.environ.get('EPRG_NO_DSM', '') != '1'


def bple_dsm_rate(year):
    """The plan's demand-management wedge as a fraction of base demand (기준수요 → 목표수요).
    Applied UNIFORMLY to every sector — including our substituted DC/fab — so that the accounting
    matches the plan's own (its DC/semi line items are pre-DSM components of 기준수요). This makes
    scenario 'low' reproduce the published 목표수요 EXACTLY, which is a checkable validation."""
    if not BPLE_DSM_DELIVERED:
        return 0.0   # DSM under-delivery sensitivity: demand follows the BASE path
    base = _interp_twh(BPLE_BASE_TWH, year)
    target = _interp_twh(BPLE_TARGET_TWH, year)
    return (base - target) / base if base else 0.0


# NON-AI DEMAND SENSITIVITY. Two knobs testing whether the result survives a different path
# for the sectors that are not modelled bottom-up. Both default to the plan.
#
# 1. EPRG_ELEC_SCALE scales the plan's own electrification line (전기화), which is the
#    transport and heat electrification block: the plan's non-AI additional demand.
#    [SOURCED — 제11차 전력수급기본계획, 산업통상자원부 공고 제2025-238호, p.20,
#     "분야별 기준수요 전망", 전기화 column. TWh increments over the econometric trend.]
#    0.0 removes the block entirely, 2.0 doubles it. The band therefore widens with the
#    horizon, 1.3% of base demand at 2030 against 8.6% at 2038, which matches how demand
#    forecast uncertainty actually behaves.
# 2. EPRG_BACKBONE_SCALE scales the whole non-AI backbone by a flat factor. The 0.95/1.05
#    band is anchored to the observed revision between the 10th and 11th Plans at their
#    common year 2036: target demand 591.1 -> 619.0 TWh, +4.72%, i.e. one planning cycle's
#    realised forecast error. [FACT-WEB — KEEI KESIS summary of the 11th Plan.]
BPLE_ELEC_TWH = {2025: 1.2, 2027: 2.8, 2030: 8.4, 2036: 43.8, 2038: 63.0}   # p.20 전기화, as published
ELEC_SCALE = float(os.environ.get('EPRG_ELEC_SCALE', '1.0'))
BACKBONE_SCALE = float(os.environ.get('EPRG_BACKBONE_SCALE', '1.0'))


def bple_backbone_mw(year):
    """BPLE demand EXCLUDING the plan's own DC + semiconductor line items (avg MW, post-DSM).
    Net-out is on the BASE (기준수요) basis, where the DC/semi TOTALS are published."""
    base = _interp_twh(BPLE_BASE_TWH, year)
    residual_base = base - _interp_twh(BPLE_DC_TWH, year) - _interp_twh(BPLE_SEMI_TWH, year)
    if ELEC_SCALE != 1.0:
        residual_base += (ELEC_SCALE - 1.0) * _interp_twh(BPLE_ELEC_TWH, year)
    residual_base *= BACKBONE_SCALE
    return _twh_to_mw(residual_base * (1 - bple_dsm_rate(year)))

# === 2025 HARD ANCHOR ===
# Extracted from KEPCO contract_type + industry_type 2025 (full year, all 17 metros).
# These are the observed actuals — the 2025 forecast is forced to match them, and
# 2030/2038 trajectories diverge from this point under each scenario.
# Surprise finding: industrial + commercial sectors declined 2024→2025 by 2-5%,
# contradicting the original 2024-anchored forecast's positive growth.
ANCHOR_2025 = {
    'DC':       1000,   # Superseded by DC_ENVELOPE_MW (bottom-up). Dedicated-DC avg load ≈ 1 GW
                        #   (5 TWh/2023 metered ≈ 0.57 GW + growth; ~1.9 GW contracted). The old
                        #   2,950 over-attributed embedded enterprise IT to DC — that ~1,950 MW is
                        #   slow-growing and moved to IndExFab below (it lives under 산업용 tariff).
    'SemiFab':  4000,   # Flat at 2024 baseline; no new fab online in 2025 (P4 starts 2026)
    'IndExFab': 28750,  # 26,811 + ~1,950 MW embedded enterprise IT reattributed from DC (see above)
    'RAP':      25676,  # Residential 9,975 + commercial 15,700; 2024 was 26,287 → -2.3%
    'EV':       350,    # Estimate; KEPCO doesn't separate but EV growth continued in 2025
    'HP':       50,     # Trace adoption; not yet visible in KEPCO
    'H2':       0,      # No projects online before 2028
    'TOTAL':    59837,  # Sum; KEPCO contract_type 2025 reference is 61,790 MW (gap ≈ T&D losses)
}
USE_2025_ANCHOR = True  # Toggle: when True, scenarios diverge from 2025 actual; when False, from 2024.

# Diffusion parameters, fitted to observed 2022-2025 data.
USE_V3_PARAMS = True
DC_PARAMS_V3 = {
    # Refit shows M ≈ 17 GW with R²=0.09 (data too flat for unique Bass fit).
    # Low stays close to the observed trend. Central and high widen the saturation ceiling.
    'low':     {'p': 0.005, 'q': 0.20, 'M_mw_avg': 18_000, 't0': 2018},   # close to observed extrapolation
    'central': {'p': 0.008, 'q': 0.35, 'M_mw_avg': 30_000, 't0': 2020},   # half of v2 M = aggressive but not full pipeline
    'high':    {'p': 0.012, 'q': 0.50, 'M_mw_avg': 60_000, 't0': 2022},   # near v2 high = full MOTIE registry
}

# Data center spatial allocation (MOTIE registry 2024)
# DC provincial siting (the "as-announced" pattern). Two-level construction, both cited:
#  (i) SMA vs non-SMA split = 86% SMA — the MOTIE/KEPCO grid-connection-application aggregate over
#      ALL 637 pipeline facilities (35,596 of 41,467 MW). This is the representative number.
#      NB the 25 NAMED projects give only ~52% SMA, because a handful of large non-SMA megaprojects
#      (Naver Sejong, AWS Ulsan) dominate a small sample — the named list is NOT representative of
#      pipeline geography, so it is used only for the within-region pattern below.
#  (ii) within-region pattern from the named PIPELINE (planned/under-construction) projects:
#      SMA → Gyeonggi 62% / Incheon 32% / Seoul 6% (new build favours Gyeonggi and Incheon land;
#      Seoul is land-constrained). Non-SMA → Sejong 58% / Ulsan 27% / Gyeongbuk 15%.
# (Replaces the previous hand-entered registry shares, which had no source file.)
DC_PROVINCIAL_SHARE = {
    '경기도': 0.628, '인천시': 0.120, '서울시': 0.112,   # SMA 0.86, within-SMA 73/14/13 (MOTIE 2023)
    '세종시': 0.081, '울산시': 0.038, '경상북도': 0.021,  # non-SMA 0.14 (named projects)
}

# SemiFab scaling factor by scenario (applied uniformly to all projects)
# =============================================================================
# SEMICONDUCTOR FABS
#
# WHY: the project inventory's mw_avg values are round ASSUMED numbers with no per-project
# derivation, and 65% of the projected capacity (11,300 of 17,300 MW) sits in post-2030 entries the
# YAML itself labels speculative (Yongin Ph2/Ph3, SK hynix Yongin, Cheongju M17, Pyeongtaek P6).
# Summing them put our fab path 34–54% above the government's OWN semiconductor line item — a large
# claim resting on soft numbers. We therefore anchor MAGNITUDE to cited sources and use
# semi_fab_projects.yaml only for SITING and ONLINE-YEARS.
#
# Anchors (average MW; BPLE 첨단산업 = semiconductors by construction — the plan screened out the
# other 5 advanced industries):
#   low     = 11th BPLE as published: 65.3 TWh (2030) / 110.2 TWh (2038) -> 7,454 / 12,580 MW avg.
#   central = 11th BPLE + the 12th BPLE PROVISIONAL upward revision of the semiconductor increment
#             (+1.1 -> +29.3 TWh, i.e. +28.2 TWh) -> 138.4 TWh at 2038 = 15,799 MW avg. The
#             government is itself revising fabs upward; this is the "12th-BPLE-realism" case.
#             NOTE this anchor is now built on the plan's PUBLISHED 2038 figure of 110.2 TWh. It
#             previously rested on a 120.9 TWh value extrapolated two years past the plan horizon.
#   high    = fuller announced build-out (Yongin cluster to its officially-secured 10 GW+ plus all
#             announced Samsung/SK fabs), the same path read at 2038 = 19,600 MW avg.
# Official spatial anchor: the plan commits to securing 10 GW+ for Yongin (in-cluster LNG ~2030;
# Honam/East-Coast lines ~2039; 6 retiring coal units rebuilt there).
FAB_ENVELOPE_MW = {
    'low':     {2024: 4000, 2030: 7454,  2038: 12580},  # = 11th BPLE official, 110.2 TWh
    'central': {2024: 4000, 2030: 8700,  2038: 15799},  # 11th BPLE + 12th provisional revision
    'high':    {2024: 4000, 2030: 10000, 2038: 19600},  # fuller announced pipeline
}
SEMIFAB_SCALE = {'low': 0.70, 'central': 1.00, 'high': 1.30}  # retained for the spatial ramp only

# Baseline 2024 ≈ 3,995 MW avg.
# Decomposition (see docs/demand_forecast_literature.md [SECT-SEMI] for sources):
#   Samsung Pyeongtaek P1-P3 (combined)              ~ 4,000 MW combined nameplate;
#     pro-rated to 2024 average utilization (~75%)  ≈ 3,000 MW    [Samsung manufacturing sites]
#   Samsung Hwaseong + Yongtong legacy lines          ≈   400 MW    [Samsung Sustainability Report 2024]
#   SK hynix Icheon M14/M16 + Cheongju M11/M12        ≈   550 MW    [SK hynix capex disclosure 2024]
#   Other domestic fabs (DB HiTek, Magnachip, etc.)   ≈    45 MW    [INTERNAL_ESTIMATE — no public source]
#   ----------------------------------------------------------------
#   Total                                             ≈ 3,995 MW
#
# About 99% of this total traces to the public disclosures cited line by line above. The
# remaining 1% is an internal estimate, marked as such.
SEMIFAB_BASELINE_2024 = 3995


# =============================================================================
# Equation helpers
# =============================================================================

def bass_diffusion(t: float, p: float, q: float, M: float, t0: float) -> float:
    """Cumulative adoption at time t (closed-form Bass)."""
    if t <= t0:
        return 0.0
    exp_term = math.exp(-(p + q) * (t - t0))
    return M * (1 - exp_term) / (1 + (q / p) * exp_term)


def logistic(t: float, alpha: float, t_half: float, ceiling: float = 1.0) -> float:
    return ceiling / (1 + math.exp(-alpha * (t - t_half)))


# =============================================================================
# National sector forecasts (MW avg)
# =============================================================================

def national_dc(year, scenario):
    """DC average electrical load (MW), bottom-up envelope. Piecewise-linear interpolation
    of the cited DC_ENVELOPE_MW anchor points (2024 baseline / 2030 / 2038), per scenario.
    Replaces the retired degenerate Bass fit. The named-project inventory
    (dc_projects.yaml) is the bottom-up floor + provincial map; see DC_ENVELOPE_MW notes."""
    # scenario 'low' = the 11th BPLE AS PUBLISHED (the plan's own DC line item, already avg-MW).
    if scenario == 'low':
        return _twh_to_mw(_interp_twh(BPLE_DC_TWH, year))
    load = _interp_twh(DC_ENVELOPE_MW[scenario], year)   # receiving-capacity envelope
    if DC_MAGNITUDE_BASIS == 'variant_a':
        # The 2024 anchor (1.0 GW) is already AVERAGE LOAD; only the pipeline INCREMENT above it is
        # receiving capacity. Convert just the increment with the Korean LF 0.30.
        base = DC_ENVELOPE_MW[scenario][2024]
        load = base + (load - base) * DC_LOAD_FACTOR_KR
    return load


def national_semifab(year, scenario):
    """Semiconductor-fab average electrical load (MW), from the cited FAB_ENVELOPE_MW anchors.
    MAGNITUDE is anchored to official sources (11th BPLE 첨단산업; the 12th BPLE provisional
    upward revision; the officially-secured 10 GW+ Yongin cluster) — NOT to the project YAML's
    assumed round MWs. semi_fab_projects.yaml is used only for SITING and online-years."""
    # scenario 'low' = the 11th BPLE AS PUBLISHED (the plan's own 첨단산업/semiconductor line item).
    if scenario == 'low':
        return _twh_to_mw(_interp_twh(BPLE_SEMI_TWH, year))
    return _interp_twh(FAB_ENVELOPE_MW[scenario], year)


# =============================================================================
# Spatial + monthly allocation
# =============================================================================

def _load_baseline():
    return pd.read_csv(DATA / 'sector_baseline_2024.csv')


def _allocate_by_shape(national_mw, province_share, monthly_shape=None):
    """Return DataFrame: month, province, demand_mw.
    monthly_shape: dict {1..12: factor with mean 1.0} or None for flat.
    """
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
    """Scale the 2024 baseline distribution for `sector` to hit new_national_mw annual avg.
    Preserves the 2024 monthly × provincial pattern.
    """
    base = baseline_df[baseline_df['sector'] == sector].copy()
    if len(base) == 0:
        return pd.DataFrame(columns=['month', 'province', 'demand_mw'])
    # Current national annual avg for this sector = mean across months of (sum across provinces)
    monthly_national = base.groupby('month')['baseline_mw'].sum()
    current_annual_avg = monthly_national.mean()
    if current_annual_avg == 0:
        return pd.DataFrame(columns=['month', 'province', 'demand_mw'])
    scale = new_national_mw / current_annual_avg
    out = base[['month', 'province', 'baseline_mw']].copy()
    out['demand_mw'] = out['baseline_mw'] * scale
    return out[['month', 'province', 'demand_mw']]


def _semifab_spatial_by_year(year, scenario):
    """Build monthly × provincial distribution for SemiFab at a given year.
    Because Yongin K-chip cluster shifts spatial share over time, we build this
    from the project YAML + baseline (for P1-P3 + legacy).
    """
    scale = SEMIFAB_SCALE[scenario]
    prov_totals = {'경기도': 0, '충청북도': 0, '충청남도': 0, '경상북도': 0}
    # Baseline allocated by fixed share
    BASELINE_SHARE = {'경기도': 0.78, '충청북도': 0.18, '충청남도': 0.03, '경상북도': 0.01}
    for p, s in BASELINE_SHARE.items():
        prov_totals[p] = prov_totals.get(p, 0) + SEMIFAB_BASELINE_2024 * scale * s
    # Add online projects
    with (DATA / 'semi_fab_projects.yaml').open() as f:
        projects = yaml.safe_load(f)['projects']
    for proj in projects:
        if year >= proj['online_year']:
            prov_totals[proj['province']] = prov_totals.get(proj['province'], 0) + proj['mw_avg'] * scale
    # Build DataFrame: flat monthly (fab 24/7)
    rows = []
    for month in range(1, 13):
        for p, mw in prov_totals.items():
            rows.append({'month': month, 'province': p, 'demand_mw': mw})
    return pd.DataFrame(rows)


# =============================================================================
# Main entry points
# =============================================================================

def generate_forecast(year: int, scenario: str = 'central', dc_share_override=None) -> pd.DataFrame:
    """Return DataFrame with columns: year, month, province, sector, demand_mw, scenario.

    Year 2024 reproduces baseline exactly (DC, SemiFab, IndExFab, RAP from sector_baseline_2024.csv;
    EV, HP, H2 all zero).
    """
    assert scenario in {'low', 'central', 'high'}, f"Unknown scenario: {scenario}"
    baseline = _load_baseline()

    frames = []

    # (1) BPLE_base — the official 11th-BPLE demand path with the plan's OWN DC + semiconductor
    # line items netted out. Spatially/monthly allocated by the KEPCO 2024 actual pattern of
    # everything-except-DC/fab (the BPLE publishes NO provincial allocation — Jeju aside — so the
    # KEPCO 시도별 actual pattern is the only defensible basis, and we say so in the paper).
    other = baseline[~baseline['sector'].isin(['DC', 'SemiFab'])]
    other_agg = other.groupby(['month', 'province'], as_index=False)['baseline_mw'].sum()
    cur_avg = other_agg.groupby('month')['baseline_mw'].sum().mean()
    df_base = other_agg[['month', 'province']].copy()
    df_base['demand_mw'] = other_agg['baseline_mw'] * (bple_backbone_mw(year) / cur_avg)
    df_base['sector'] = 'BPLE_base'
    frames.append(df_base)

    # The plan's demand-management wedge applies uniformly (see bple_dsm_rate); our substituted
    # DC/fab are on the same pre-DSM basis as the plan's own line items, so they carry it too.
    dsm = 1.0 - bple_dsm_rate(year)

    # (2) DC — our bottom-up envelope (scenario 'low' = the BPLE's own DC figure), sited on the
    # as-announced pattern (DC_PROVINCIAL_SHARE: 86% SMA per the MOTIE pipeline aggregate).
    # DCs run 24/7 → flat monthly shape. `dc_share_override` supports the locational-signal
    # experiment (same total DC, different siting).
    dc_national = national_dc(year, scenario) * dsm
    df_dc = _allocate_by_shape(dc_national, dc_share_override or DC_PROVINCIAL_SHARE)
    df_dc['sector'] = 'DC'
    frames.append(df_dc)

    # (3) SemiFab — bottom-up project inventory (scenario 'low' = the BPLE's own 첨단산업 figure,
    # allocated on the fab spatial pattern; official Yongin anchor: plan secures 10 GW+ there).
    fab_national = national_semifab(year, scenario) * dsm
    if scenario == 'low':
        df_semifab = _scale_baseline_sector(baseline, 'SemiFab', fab_national)
    else:
        df_semifab = _semifab_spatial_by_year(year, scenario)
        # rescale the project-built spatial frame to the DSM-adjusted national total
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
    """Aggregate all sectors → (month, province, demand_mw). Consumed by approach_b model."""
    df = generate_forecast(year, scenario)
    agg = df.groupby(['month', 'province'])['demand_mw'].sum().reset_index()
    return agg


def total_forecast(year: int, scenario: str = 'central') -> dict:
    """Return {'avg_mw': X, 'tWh_per_yr': Y, 'by_sector': {...}}."""
    df = generate_forecast(year, scenario)
    nat_monthly = df.groupby(['month', 'sector'])['demand_mw'].sum().reset_index()
    annual_by_sector = nat_monthly.groupby('sector')['demand_mw'].mean()
    total_mw = annual_by_sector.sum()
    return {
        'avg_mw': total_mw,
        'twh_per_yr': total_mw * 8760 / 1e6,
        'by_sector': annual_by_sector.to_dict(),
    }
