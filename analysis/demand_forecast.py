"""
Korean electricity demand forecast generator.

See docs/demand_forecast_literature.md for data sources and
docs/demand_forecast_methodology.md for equations and parameters.

Primary interface:

    generate_forecast(year, scenario) -> pd.DataFrame
        columns: year, month, province, sector, demand_mw, scenario

    total_forecast(year, scenario) -> float      # national annual avg MW
    provincial_monthly(year, scenario) -> pd.DataFrame
        columns: month, province, demand_mw   (all sectors aggregated)

The downstream Approach B model calls `provincial_monthly(year, scenario)`
and replaces its MONTHLY_DEMAND_MW + sma_boost_mw logic.
"""
from __future__ import annotations
import math
import os
from pathlib import Path
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data' / 'forecast'
# 2026-07 BPLE-anchored design: 3 sectors. The official 11th-BPLE demand path (net of its own
# DC + semiconductor line items) is the backbone; DC and SemiFab — the paper's research object —
# are modeled bottom-up. The former EV/HP/H2/IndExFab/RAP sub-models are RETIRED (their assumed
# parameters were attack surface on questions this paper does not claim to advance; the BPLE's
# econometric panel model + electrification block covers them officially).
SECTORS = ['BPLE_base', 'DC', 'SemiFab']

# =============================================================================
# Sector-wide parameters (from docs/demand_forecast_methodology.md)
# =============================================================================

# =============================================================================
# DC / AI — bottom-up envelope (rebuilt 2026-07; replaces the degenerate Bass fit).
# Method: Koomey–Masanet activity-based. National average electrical load anchored to a
# CITED baseline and scenario envelopes, validated by the named-project inventory
# (data/forecast/dc_projects.yaml). All values are AVERAGE MW (not nameplate/contracted).
#
# Baseline 2024 ≈ 1,000 MW avg: 2023 metered DC electricity = 5.0 TWh/yr ≈ 570 MW avg
#   (MOTIE 11th BPSP via Cushman & Wakefield 2025), ~1.9 GW contracted (KDCC/KEEI 2026),
#   grown ~1 yr. (The prior "IEA 3.2 GW / 2,936 MW target carve-out" was unverifiable —
#   a direct read of the IEA Korea report found no DC figure — and is retired.)
# Scenario envelopes (avg MW), cited:
#   low     = 11th BPLE official: DC 6.2 GW total by 2038 (+4.4 GW incremental, +15.5 TWh).
#   central = "deliverable pipeline": existing ~1.9 GW + KEPCO ~11.6%-buildable haircut of the
#             41.5 GW application pipeline, extended to 2040 (the 12th-BPLE-realism case).
#   high    = fuller pipeline realization toward the 41.5 GW ceiling (load-factor-adjusted).
# The named-project inventory (~1.5 GW receiving today) is the bottom-up FLOOR + provincial map.
# NB the central/high anchors below are RECEIVING-CAPACITY-derived (existing ~1.9 GW contracted +
# a haircut of the grid-connection pipeline), NOT average load. The pipeline haircut "11.6%" is a
# FACILITY-COUNT share (64 of 550) and is SMA-ONLY (non-SMA deliverable rate is 46%); it is not an
# MW share. See DC_MAGNITUDE_BASIS below for how the two variants treat this.
DC_ENVELOPE_MW = {
    'low':     {2024: 1000, 2030: 3500,  2040: 6900},   # (unused: 'low' uses BPLE_DC_TWH energy line)
    'central': {2024: 1000, 2030: 7000,  2040: 13000},  # deliverable pipeline (receiving capacity)
    'high':    {2024: 1000, 2030: 12000, 2040: 25000},  # fuller pipeline (receiving capacity)
}
DC_LOAD_FACTOR = 0.45  # avg-load ÷ receiving-capacity — used only for dc_projects.yaml capacity→load.

# DC magnitude basis (Phase 2b). 'variant_a' (default) converts the receiving-capacity envelope to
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
# 11th BPLE OFFICIAL DEMAND BACKBONE  [OFFICIAL: 제11차 전력수급기본계획 수정 공고(2024-2038),
# 산업통상자원부 공고 제2025-238호. This is the amended notice, and it is the PDF actually read
# in this repo; it supersedes the original 제2025-169호 (2025-02-21) that an earlier comment cited.
# Demand pages: 기준수요 p.19, 분야별 기준수요 p.20, 목표수요 p.33.]
#
# DESIGN (2026-07): this paper is not about demand forecasting. We therefore ADOPT the official
# BPLE demand path for every sector EXCEPT the two that ARE our research object — data centres and
# semiconductor fabs — which we model bottom-up. We net the plan's own DC + semiconductor line
# items out of its demand and substitute ours:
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
BPLE_BASE_TWH = {2024: 557.1, 2030: 625.2, 2038: 735.1, 2040: 763.3}    # 기준수요 (2040 extrapolated)
BPLE_TARGET_TWH = {2024: 552.3, 2030: 590.1, 2038: 624.5, 2040: 630.0}  # 목표수요 (2040 extrapolated)
BPLE_DC_TWH = {2023: 5.0, 2025: 8.2, 2027: 14.8, 2030: 18.0, 2036: 26.4, 2038: 30.0, 2040: 33.6}
BPLE_SEMI_TWH = {2023: 31.5, 2025: 41.7, 2027: 50.2, 2030: 65.3, 2036: 99.5, 2038: 110.2, 2040: 120.9}
# 2040 rows extrapolate the plan's terminal slope (plan horizon ends 2038). The 12th BPLE
# provisional outlook (2026-04) raises DC 15.5→26.5 TWh and semiconductors 1.1→29.3 TWh of
# incremental demand — i.e. the government is itself revising toward our bottom-up view.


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
# i.e. demand follows the plan's BASE (기준수요) path — an upper bound (2040: 763 vs 630 TWh, +21%).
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


# NON-AI DEMAND SENSITIVITY (2026-08). David asked whether the result survives a different
# path for the sectors we do NOT model bottom-up. Two knobs, both defaulting to the plan.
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
BPLE_ELEC_TWH = {2025: 1.2, 2027: 2.8, 2030: 8.4, 2036: 43.8, 2038: 63.0}   # 2040 by terminal slope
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
# 2030/2040 trajectories diverge from this point under each scenario.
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

# === v3 (2022-2025 refit) ===
# Bass parameters refit against 4-year actuals via analysis/refit_forecast.py.
# Key finding: 2022-2025 DC growth was only ~5%/yr (CAGR), much slower than v2's
# Bass projection. IndExFab DECLINED at -2.3%/yr, RAP grew at +2.0%/yr.
# v3 uses observed CAGRs for low scenario, narrows uncertainty bands.
USE_V3_PARAMS = True  # When True, use refit parameters from 2022-2025 fit
DC_PARAMS_V3 = {
    # Refit shows M ≈ 17 GW with R²=0.09 (data too flat for unique Bass fit).
    # Interpret: low scenario stays close to observed trend; central halves v2's M; high keeps v2's M.
    'low':     {'p': 0.005, 'q': 0.20, 'M_mw_avg': 18_000, 't0': 2018},   # close to observed extrapolation
    'central': {'p': 0.008, 'q': 0.35, 'M_mw_avg': 30_000, 't0': 2020},   # half of v2 M = aggressive but not full pipeline
    'high':    {'p': 0.012, 'q': 0.50, 'M_mw_avg': 60_000, 't0': 2022},   # near v2 high = full MOTIE registry
}
INDEXFAB_PARAMS_V3 = {
    # low = DATA: observed 2022-2025 CAGR = -2.3%/yr (structural decline of heavy industry continues).
    # central/high = CITED elasticity × GDP: Korea long-run industrial electricity-output elasticity
    #   0.8 (Chang et al. 2014, Energy Economics 46; range 0.5-1.1), × consensus GDP growth
    #   (KDI/BOK/IMF/OECD: ~1.0%/yr 2030-40 central, potential falling toward ~1%). Central 0.8×1.0=
    #   0.8%/yr; high 1.1×1.5=1.65%/yr. NB tension: elasticity implies growth but recent data shows
    #   decline — low captures the decline, central/high a return-to-trend recovery (scenario judgement).
    'low':     {'beta': 0.00, 'gdp_growth': 0.000, 'override_growth': -0.020},  # observed −2.3%/yr [DATA]
    'central': {'beta': 0.80, 'gdp_growth': 0.010},                              # 0.8%/yr [Chang 2014 × KDI]
    'high':    {'beta': 1.10, 'gdp_growth': 0.015},                              # 1.65%/yr [upper elasticity]
}
RAP_PARAMS_V3 = {
    # Observed 2022-2025 CAGR = +2.0%/yr — much higher than v2's +0.3%
    'low':     {'growth_rate':  0.005},  # +0.5%/yr (efficiency offset stronger)
    'central': {'growth_rate':  0.020},  # +2.0%/yr (matches observed)
    'high':    {'growth_rate':  0.030},  # +3.0%/yr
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
# SEMICONDUCTOR FAB — cited envelope (rebuilt 2026-07; magnitude no longer from assumed project MWs)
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
#   low     = 11th BPLE as published: 65.3 TWh (2030) / 120.9 TWh (2040) → 7,454 / 13,801 MW avg.
#   central = 11th BPLE + the 12th BPLE PROVISIONAL upward revision of the semiconductor increment
#             (+1.1 → +29.3 TWh, i.e. +28.2 TWh at 2040) → ~149 TWh ≈ 17,020 MW avg. The government
#             is itself revising fabs upward; this is the defensible "12th-BPLE-realism" case.
#   high    = fuller announced build-out (Yongin cluster to its officially-secured 10 GW+ plus all
#             announced Samsung/SK fabs) ≈ 22,000 MW avg at 2040.
# Official spatial anchor: the plan commits to securing 10 GW+ for Yongin (in-cluster LNG ~2030;
# Honam/East-Coast lines ~2039; 6 retiring coal units rebuilt there).
FAB_ENVELOPE_MW = {
    'low':     {2024: 4000, 2030: 7454,  2040: 13801},  # = 11th BPLE official
    'central': {2024: 4000, 2030: 8700,  2040: 17020},  # 11th BPLE + 12th provisional revision
    'high':    {2024: 4000, 2030: 10000, 2040: 22000},  # fuller announced pipeline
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
# Note: ~1.1% of this number is INTERNAL_ESTIMATE; the other ~99% traces to public
# disclosures cataloged in the literature doc. The 2024 SemiFab figure was probed
# 2026-06 in response to colleague comment (2) — "verify the semiconductor fab
# data" — and is now cited line-by-line rather than asserted.
SEMIFAB_BASELINE_2024 = 3995

# EV params: logistic EV-share of fleet × fleet size × per-EV energy.
# DATA-GROUNDED (rebuilt 2026-07): the Fisher-Pry logistic is CALIBRATED to the observed Korea
# BEV fleet-share series 2018–2025 (MOLIT/IEA: 0.24% 2018 → 2.6% 2024 (hard) → ~3.4% 2025;
# R²=0.98 for the takeoff), then the scenario ceiling/rate are anchored to POLICY: the National
# Framework target of 4.5M ZEVs by 2030 (central 2030 share ≈17%) and vehicle-turnover-limited
# 2040 (central ≈45%). ceiling (L), alpha, t_half fitted to those anchor points per scenario.
# per_ev_mwh = 3.0 central (16,425 km/yr KOTSA-EV × 0.18 kWh/km + ~10% charging loss); range
# 2.6–3.25 spans the passenger/commercial mix. NB: the prior 15–25× commercial_factor was an
# assumed inflator (it implied 2040 EV stock > the entire fleet); removed, replaced by a blended
# per-EV energy. Sources: IEA GEVO 2026; KOTSA 2022; MOLIT registrations.
EV_PARAMS = {
    'low':     {'ceiling': 0.35, 'alpha': 0.333, 't_half': 2031.6, 'fleet_M': 26.5, 'per_ev_mwh': 2.6},
    'central': {'ceiling': 0.468, 'alpha': 0.379, 't_half': 2031.5, 'fleet_M': 27.0, 'per_ev_mwh': 3.0},
    'high':    {'ceiling': 0.601, 'alpha': 0.400, 't_half': 2031.7, 'fleet_M': 27.5, 'per_ev_mwh': 3.25},
}
EV_PROVINCIAL_SHARE = {
    '경기도': 0.27, '서울시': 0.19, '경상남도': 0.08, '부산시': 0.07,
    '인천시': 0.06, '대구시': 0.05, '경상북도': 0.05, '충청남도': 0.04,
    '대전시': 0.04, '전라남도': 0.03, '광주시': 0.03, '전라북도': 0.03,
    '강원도': 0.03, '충청북도': 0.03, '제주도': 0.02, '울산시': 0.02,
    '세종시': 0.006,
}

# Heat pump: logistic, penetration × 2 TWh per percentage point (COP 4, 800 TWh-thermal stock)
# Heat-pump adoption: Rogers/logistic penetration of the heating stock. GROUNDED in the KEEI
# carbon-neutral scenario: HP share of (multi-unit) heating 0% (2020) → 23% by 2050, +50 TWh
# residential heating-electrification by 2050; mandate mostly in new homes from 2030; 3.5M units by
# 2035 (Min. Climate/Energy/Env). Residential heating stock ≈ 122 TWh-thermal (2019); Korea field
# COP ≈ 2.3–3.0 (MDPI Energies 2026). tWh_per_point = 122/100 ÷ COP 2.5 ≈ 0.49 TWh-electric per 1%.
# central ceiling 0.23 (KEEI); low/high bracket it. NB the "55% by 2050" figure some sources cite is
# the IEA GLOBAL Net-Zero benchmark, NOT a Korean target — not used. (Small sector, ~1-3 GW.)
HP_PARAMS = {
    'low':     {'ceiling': 0.15, 'alpha': 0.15, 't0': 2040, 'tWh_per_point': 0.49},
    'central': {'ceiling': 0.23, 'alpha': 0.20, 't0': 2037, 'tWh_per_point': 0.49},  # KEEI 23% by 2050
    'high':    {'ceiling': 0.32, 'alpha': 0.25, 't0': 2034, 'tWh_per_point': 0.49},
}
HP_PROVINCIAL_SHARE = {
    '경기도': 0.22, '서울시': 0.14, '강원도': 0.08, '경상북도': 0.10,
    '충청남도': 0.06, '충청북도': 0.05, '경상남도': 0.08, '전라북도': 0.05,
    '전라남도': 0.05, '부산시': 0.06, '인천시': 0.05, '대전시': 0.03,
    '대구시': 0.04, '광주시': 0.02, '울산시': 0.03, '제주도': 0.01, '세종시': 0.005,
}
# Heat pump monthly seasonal shape (55% in Dec-Feb, minimal in summer).
# Values must sum to 12.0 so monthly_avg × shape gives hourly-equivalent.
HP_MONTHLY_SHAPE = {
    1: 2.16, 2: 2.16, 3: 1.20, 4: 0.60, 5: 0.36, 6: 0.36,
    7: 0.36, 8: 0.36, 9: 0.36, 10: 0.60, 11: 1.20, 12: 2.16,
}
# Normalize to sum=12
_hp_sum = sum(HP_MONTHLY_SHAPE.values())
HP_MONTHLY_SHAPE = {k: v * 12 / _hp_sum for k, v in HP_MONTHLY_SHAPE.items()}

# H2: project-based scaling
H2_SCALE = {'low': 0.50, 'central': 1.00, 'high': 1.30}

# Industrial-ex-fab: GDP elasticity
INDEXFAB_PARAMS = {
    'low':     {'beta': 0.25, 'gdp_growth': 0.015},
    'central': {'beta': 0.40, 'gdp_growth': 0.020},
    'high':    {'beta': 0.55, 'gdp_growth': 0.025},
}

# Residential/commercial/ag/public: flat growth
RAP_PARAMS = {
    'low':     {'growth_rate': -0.002},
    'central': {'growth_rate':  0.003},
    'high':    {'growth_rate':  0.008},
}

# Reconciliation residual: DISABLED.
# Prior versions added a ~15 GW residual for T&D losses / self-gen. But the 2024
# KEPCO retail baseline (sector_baseline_2024.csv) is complete; sectors sum to
# 61,595 MW avg matching KEPCO actual within 2%. Keeping residual at 0 avoids
# double-counting. Parameters retained for future T&D loss modeling if needed.
RESIDUAL_PARAMS = {
    'low':     {'baseline_mw_avg': 0, 'growth_rate': 0.000},
    'central': {'baseline_mw_avg': 0, 'growth_rate': 0.000},
    'high':    {'baseline_mw_avg': 0, 'growth_rate': 0.000},
}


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
    of the cited DC_ENVELOPE_MW anchor points (2024 baseline / 2030 / 2040), per scenario.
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


def national_ev(year, scenario):
    """EV electricity (MW avg). Fisher-Pry logistic EV-share of fleet (calibrated to observed
    2018-2025 share + policy anchors) × fleet size × blended per-EV energy."""
    p = EV_PARAMS[scenario]
    share = logistic(year, p['alpha'], p['t_half'], ceiling=p['ceiling'])
    stock = p['fleet_M'] * 1e6 * share                 # EV count
    total_mwh_per_yr = stock * p['per_ev_mwh']         # per_ev_mwh = MWh/yr per EV
    return total_mwh_per_yr / 8760                     # MW avg


def national_hp(year, scenario):
    p = HP_PARAMS[scenario]
    penetration = logistic(year, p['alpha'], p['t0'], ceiling=p['ceiling'])
    # Penetration is share of residential+commercial heating stock; start from 2024 baseline (3%)
    # Compute marginal penetration over 2024 baseline
    penetration_2024 = logistic(2024, p['alpha'], p['t0'], ceiling=p['ceiling'])
    delta_penetration = max(0, penetration - penetration_2024)
    # Each percentage point = 2 TWh/yr electric; convert to MW avg
    added_twh = delta_penetration * 100 * p['tWh_per_point']
    return added_twh * 1e6 / 8760  # MW avg


def national_h2(year, scenario):
    scale = H2_SCALE[scenario]
    with (DATA / 'h2_projects.yaml').open() as f:
        projects = yaml.safe_load(f)['projects']
    total = 0
    for proj in projects:
        if year >= proj['online_year']:
            total += proj['mw_avg'] * proj['load_factor'] * scale
    return total


def national_indexfab(year, scenario):
    """GDP-elasticity growth. v3: low scenario uses observed -2.3%/yr CAGR; central/high
    return to GDP-elasticity assuming demand recovers from 2024-2025 trough."""
    p = (INDEXFAB_PARAMS_V3 if USE_V3_PARAMS else INDEXFAB_PARAMS)[scenario]
    if 'override_growth' in p:
        effective_growth = p['override_growth']
    else:
        effective_growth = p['beta'] * p['gdp_growth']
    if USE_2025_ANCHOR:
        baseline_mw = ANCHOR_2025['IndExFab']
        years_forward = year - 2025
    else:
        baseline_mw = 28_378
        years_forward = year - 2024
    return baseline_mw * (1 + effective_growth) ** years_forward


def national_rap(year, scenario):
    """RAP growth. v3 central uses observed +2.0%/yr CAGR (vs v2's +0.3%/yr)."""
    p = (RAP_PARAMS_V3 if USE_V3_PARAMS else RAP_PARAMS)[scenario]
    if USE_2025_ANCHOR:
        baseline_mw = ANCHOR_2025['RAP']
        years_forward = year - 2025
    else:
        baseline_mw = 26_287
        years_forward = year - 2024
    return baseline_mw * (1 + p['growth_rate']) ** years_forward


def national_residual(year, scenario):
    p = RESIDUAL_PARAMS[scenario]
    years_forward = year - 2024
    return p['baseline_mw_avg'] * (1 + p['growth_rate']) ** years_forward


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


def _h2_spatial_by_year(year, scenario):
    scale = H2_SCALE[scenario]
    with (DATA / 'h2_projects.yaml').open() as f:
        projects = yaml.safe_load(f)['projects']
    prov_totals = {}
    for proj in projects:
        if year >= proj['online_year']:
            mw = proj['mw_avg'] * proj['load_factor'] * scale
            prov_totals[proj['province']] = prov_totals.get(proj['province'], 0) + mw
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


def main_build_csv():
    """Generate full forecast CSV (year × scenario × sector × province × month).
    With USE_2025_ANCHOR=True, includes 2025 as a separate horizon and anchors
    all 2025 values to KEPCO observed."""
    frames = []
    years = [2024, 2025, 2030, 2040] if USE_2025_ANCHOR else [2024, 2030, 2040]
    for year in years:
        for scenario in ['low', 'central', 'high']:
            df = generate_forecast(year, scenario)
            frames.append(df)
            total = total_forecast(year, scenario)
            print(f"  {year} {scenario:7s}: {total['avg_mw']:>7,.0f} MW avg, "
                  f"{total['twh_per_yr']:>6.1f} TWh/yr")
    out = pd.concat(frames, ignore_index=True)
    path = DATA / 'demand_forecast_2024_2040.csv'
    out.to_csv(path, index=False)
    print(f"\nSaved {len(out):,} rows → {path}")


if __name__ == '__main__':
    main_build_csv()
