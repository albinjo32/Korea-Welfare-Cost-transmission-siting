"""Cumulative and discounted welfare cost of the spatial mismatch, 2025-2038.

Answers the review comment asking for a cumulative figure alongside the annual flows.
The dispatch model solves independent snapshot years (2030, 2035, 2038) plus a 2025
realized anchor, so a cumulative total requires an explicit interpolation rule. That
rule is stated here rather than buried, because it is an assumption and not a result:

    annual cost is linear between adjacent solved years, and 2025 is the anchor.

No re-solve is needed. This reads the canonical annual rollup only.

Sources for the constants below are tagged in the established convention. Every one is
a published figure, not an assumption.

Run:  python analysis/cumulative_welfare.py
Out:  results/cumulative_welfare.json
"""

import json
from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parent.parent
RESULTS = PROJECT / 'results'

# --- sourced constants -------------------------------------------------------------

# Real social discount rate for public investment appraisal in Korea. Lowered from 5.5%
# by the Ministry of Economy and Finance in August 2017 and applied in the preliminary
# feasibility study guidelines since. The reduced 3.5% long-horizon rate applies only
# beyond 30 years, and this horizon is 16 years, so the flat rate is correct here.
# [SOURCED — 예비타당성조사 운용지침 / 수행 총괄지침, 기획재정부, 2017-09]
DISCOUNT_RATE = 0.045

# Annual average market exchange rate, 2025. The manuscript's existing USD figures are
# already on this basis, they simply never state it.
# [FACT-WEB — FRED series AEXKOUS, annual average 1,421.40 KRW/USD for 2025]
KRW_PER_USD = 1421.40

# Korea nominal GDP, 2024, in 億 KRW. 2,549.1 trillion KRW = 25,491,000 億.
# The mismatch cost is a future flow and this is a present denominator, so any figure
# derived from it must name the denominator year.
# [FACT-WEB — Bank of Korea, National Accounts, 2024 nominal GDP 2,549.1 trillion KRW]
GDP_2024_UKWON = 2_549_100.0 * 10.0

# 2038 is the 11th Plan horizon and the model's terminal year. See the capacity-path note in
# approach_b_pypsa_counterfactual.py for why there is no 2040 node.
BASE_YEAR = 2025
END_YEAR = 2038
MODE_LABEL = f'forecast_2030_{END_YEAR}'
CANONICAL_NAME = f'scenario_matrix_{MODE_LABEL}_annual.csv'


def resolve_annual(results_dir):
    """The canonical rollup, preferring a live run over the shipped reference copy."""
    for base in (results_dir, results_dir / 'reference'):
        p = base / CANONICAL_NAME
        if p.exists():
            return p
    raise SystemExit(
        f'No annual rollup found. Looked for {CANONICAL_NAME} in {results_dir} and '
        f'{results_dir / "reference"}.\n'
        'Produce one with:  python analysis/approach_b_pypsa_counterfactual.py '
        f'--mode {MODE_LABEL} --fresh')

# Column carrying the paper's welfare metric, in 億원 per year.
METRIC = 'welfare_syscost_ukwon'


def _load_anchor():
    """2025 realized welfare cost, the start of the interpolation.

    Falls back to the shipped reference copy for the same reason as the rollup above.
    """
    name = 'scenario_matrix_realized_2025_annual.csv'
    for base in (RESULTS, RESULTS / 'reference'):
        p = base / name
        if p.exists():
            return float(pd.read_csv(p)[METRIC].iloc[0])
    raise SystemExit(
        f'No realized anchor found. Looked for {name} in {RESULTS} and {RESULTS / "reference"}.\n'
        'Produce one with:  python analysis/approach_b_pypsa_counterfactual.py '
        '--mode realized_2025 --fresh')


def _annual_path(points, anchor):
    """Linear interpolation of annual cost over BASE_YEAR..END_YEAR.

    points: {solved_year: cost}. The anchor supplies BASE_YEAR. Years beyond the last
    solved year are not extrapolated, because the last solved year is END_YEAR.
    """
    knots = dict(points)
    knots[BASE_YEAR] = anchor
    years = sorted(knots)
    out = {}
    for y in range(BASE_YEAR, END_YEAR + 1):
        if y in knots:
            out[y] = knots[y]
            continue
        lo = max(k for k in years if k < y)
        hi = min(k for k in years if k > y)
        w = (y - lo) / (hi - lo)
        out[y] = knots[lo] + (knots[hi] - knots[lo]) * w
    return out


def _npv(path, rate, base=BASE_YEAR):
    return sum(v / (1.0 + rate) ** (y - base) for y, v in path.items())


def main():
    src = resolve_annual(RESULTS)
    df = pd.read_csv(src)
    anchor = _load_anchor()

    out = {
        'source': str(src.relative_to(PROJECT)),
        'metric': METRIC,
        'unit': '億 KRW (1e8 KRW) per year unless stated',
        'interpolation': 'linear in annual cost between solved years; 2025 realized is the anchor',
        'end_year': END_YEAR,
        'anchor_2025_ukwon': anchor,
        'discount_rate': DISCOUNT_RATE,
        'discount_base_year': BASE_YEAR,
        'krw_per_usd': KRW_PER_USD,
        'gdp_denominator_year': 2024,
        'cases': {},
    }

    for demand in ['low', 'central', 'high']:
        sub = df[df.demand_mode == demand]
        paths = {}
        for grid in ['current', 'fast']:
            pts = {int(r.forecast_year): float(getattr(r, METRIC))
                   for r in sub[sub.grid == grid].itertuples()}
            if not pts:
                continue
            paths[grid] = _annual_path(pts, anchor)

        if 'current' not in paths or 'fast' not in paths:
            continue

        nb, hv = paths['current'], paths['fast']
        avoided = {y: nb[y] - hv[y] for y in nb}

        case = {
            'annual_path_no_build_ukwon': {str(k): round(v, 1) for k, v in nb.items()},
            'annual_path_hvdc_built_ukwon': {str(k): round(v, 1) for k, v in hv.items()},
            'cumulative_undiscounted': {
                'no_build_ukwon': sum(nb.values()),
                'hvdc_built_ukwon': sum(hv.values()),
                'avoided_ukwon': sum(avoided.values()),
            },
            'present_value_2025': {
                'no_build_ukwon': _npv(nb, DISCOUNT_RATE),
                'hvdc_built_ukwon': _npv(hv, DISCOUNT_RATE),
                'avoided_ukwon': _npv(avoided, DISCOUNT_RATE),
            },
        }
        # convenience conversions on the headline quantities
        for block in ('cumulative_undiscounted', 'present_value_2025'):
            b = case[block]
            b['no_build_T_KRW'] = b['no_build_ukwon'] / 1e4
            b['avoided_T_KRW'] = b['avoided_ukwon'] / 1e4
            b['avoided_B_USD'] = b['avoided_ukwon'] * 1e8 / KRW_PER_USD / 1e9
        out['cases'][demand] = case

    # terminal-year context for the magnitude sentences
    cen = df[(df.demand_mode == 'central') & (df.forecast_year == END_YEAR)]
    nb_end = float(cen[cen.grid == 'current'][METRIC].iloc[0])
    out[f'context_{END_YEAR}_central'] = {
        'annual_ukwon': nb_end,
        'annual_T_KRW': nb_end / 1e4,
        'annual_B_USD': nb_end * 1e8 / KRW_PER_USD / 1e9,
        'share_of_2024_GDP_pct': 100.0 * nb_end / GDP_2024_UKWON,
    }

    dest = RESULTS / 'cumulative_welfare.json'
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding='utf-8')

    # --- report ---
    print(f'interpolation: {out["interpolation"]}')
    print(f'2025 anchor: {anchor:,.1f} 億/yr   discount rate: {DISCOUNT_RATE:.1%} real, base {BASE_YEAR}')
    print()
    hdr = f'{"demand":8s} {"cumulative no-build":>21s} {"cumulative avoided":>20s} {"PV no-build":>14s} {"PV avoided":>14s}'
    print(hdr)
    print('-' * len(hdr))
    for demand, case in out['cases'].items():
        c, p = case['cumulative_undiscounted'], case['present_value_2025']
        print(f'{demand:8s} {c["no_build_T_KRW"]:18,.1f} T {c["avoided_T_KRW"]:17,.1f} T '
              f'{p["no_build_T_KRW"]:11,.1f} T {p["avoided_T_KRW"]:11,.1f} T')
    print()
    ctx = out[f'context_{END_YEAR}_central']
    print(f'{END_YEAR} central annual: {ctx["annual_T_KRW"]:,.2f} T KRW = USD {ctx["annual_B_USD"]:,.2f} B '
          f'= {ctx["share_of_2024_GDP_pct"]:.3f}% of 2024 GDP')
    print(f'\nwrote {dest.relative_to(PROJECT)}')


if __name__ == '__main__':
    main()
