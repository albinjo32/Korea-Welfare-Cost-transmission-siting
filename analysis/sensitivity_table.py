"""Assemble the full sensitivity table for the appendix, from the labelled result files.

Every sensitivity run writes its own suffixed filename, so this reads them rather than
re-solving. A file that is absent is reported as pending rather than silently skipped,
because a quietly missing row reads as "we did not test that" when in fact we did.

Filenames are built from the same suffix the model's scenario_tag() emits, so a run and the
row that reports it cannot drift apart. Nothing here is hand-relabelled.

Run:  python analysis/sensitivity_table.py
Out:  results/sensitivity_table.csv and a markdown table on stdout
"""

from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parent.parent
RESULTS = PROJECT / 'results'
METRIC = 'welfare_syscost_ukwon'

# 2038 is the 11th Plan horizon and the model's terminal year. See the capacity-path note in
# approach_b_pypsa_counterfactual.py for why there is no 2040 node.
TERMINAL_YEAR = 2038
MODE_LABEL = f'forecast_2030_{TERMINAL_YEAR}'


def _annual(tag=''):
    """Annual rollup filename for a run whose scenario_tag() returned `tag`."""
    return f'scenario_matrix_{MODE_LABEL}{tag}_annual.csv'


# Runs that solve the terminal year only carry the year suffix scenario_tag() adds.
_Y = f'_y{TERMINAL_YEAR}'

# label -> (scenario_tag suffix, what the run changes). Order is the order of the appendix table.
CASES = [
    ('Reference, plan path',             '',                    'none'),
    ('Solar basis, constant ratio',      '_ratio',               'supply'),
    ('Coal fully phased out',            '_coal0' + _Y,          'supply'),
    ('Demand management under-delivers', '_nodsm' + _Y,          'demand, all sectors'),
    ('No electrification',               '_elec0' + _Y,          'demand, non-AI'),
    ('Double electrification',           '_elec200' + _Y,        'demand, non-AI'),
    ('Backbone -5%',                     '_bb95' + _Y,           'demand, non-AI'),
    ('Backbone +5%',                     '_bb105' + _Y,          'demand, non-AI'),
    ('Data-centre load factor 0.30',     '_lf30',                'demand, AI'),
    ('Data-centre load factor 0.80',     '_lf80' + _Y,           'demand, AI'),
    # Losses: the HVDC relief column is deliberately suppressed. In the loss run both the
    # constrained and the built-grid welfare are measured against a LOSSLESS benchmark, and the
    # HVDC corridors themselves incur losses the benchmark does not, so the naive difference of
    # the two levels is not the value of the grid. The value of the grid under losses is computed
    # on a consistent basis by loss_table7_value_of_grid.py and reported in Table 7 from there.
    ('Network losses 0.5% per 100 km',   '_loss0p005' + _Y,      'metric convention'),
    ('HVDC delivered at 75%',            '_del75',               'grid'),
    ('HVDC delivered at 50%',            '_del50',               'grid'),
    ('HVDC accelerated to 2030',         '_by2030',              'grid'),
]

LOSS_TAG = '_loss0p005' + _Y
# EPRG_LINK_LOSS is a FRACTION, so the 0.5%-per-100km case is 0.005 and tags as loss0p005.


def _find(tag):
    """The annual rollup for a tag, preferring a live run over the shipped reference copy."""
    name = _annual(tag)
    for base in (RESULTS, RESULTS / 'reference'):
        p = base / name
        if p.exists():
            return p
    return None


def resolve_reference():
    p = _find('')
    if p is None:
        raise SystemExit(
            f'No annual rollup found. Looked for {_annual()} in {RESULTS} and '
            f'{RESULTS / "reference"}.\nProduce one with:  python '
            f'analysis/approach_b_pypsa_counterfactual.py --mode {MODE_LABEL} --fresh')
    return p


def _pick(path, demand='central', grid='current', year=TERMINAL_YEAR):
    """One row from a result file, tolerating single-year files that carry no year column."""
    df = pd.read_csv(path)
    m = (df.demand_mode == demand) & (df.grid == grid)
    if 'forecast_year' in df.columns:
        m &= (df.forecast_year == year)
    sub = df[m]
    return sub.iloc[0] if len(sub) else None


def main():
    ref_path = resolve_reference()
    base = float(_pick(ref_path)[METRIC]) / 10.0
    level_col = f'welfare_{TERMINAL_YEAR}_central_bkrw'
    rows, pending = [], []

    for label, tag, kind in CASES:
        p = _find(tag)
        r = _pick(p) if p is not None else None
        if r is None:
            pending.append((label, _annual(tag)))
            continue
        rb = _pick(p, grid='fast')
        v = float(r[METRIC]) / 10.0
        if tag == LOSS_TAG:
            relief = float('nan')      # see the note on the losses case above
        else:
            relief = (1 - float(rb[METRIC]) / float(r[METRIC])) * 100 if rb is not None else float('nan')
        rows.append({
            'sensitivity': label,
            'varies': kind,
            level_col: round(v, 1),
            'change_pct': round(100 * (v / base - 1), 1),
            'spread_krw_per_kwh': round(float(r['lmp_spread_avg']), 1),
            'shed_gwh': round(float(r['load_shed_diff_mwh']) / 1000, 1),
            'hvdc_relief_pct': round(relief, 1),
            'source_file': p.name,
        })

    out = pd.DataFrame(rows)
    out.to_csv(RESULTS / 'sensitivity_table.csv', index=False)

    w = max(len(r['sensitivity']) for r in rows)
    print(f'| {"Sensitivity":{w}} | Varies | {TERMINAL_YEAR} central (B KRW) | Change | Spread '
          f'| Shed (GWh) | HVDC relief |')
    print(f'|{"-" * (w + 2)}|---|---|---|---|---|---|')
    for r in rows:
        chg = '-' if r['sensitivity'].startswith('Reference') else f"{r['change_pct']:+.1f}%"
        print(f"| {r['sensitivity']:{w}} | {r['varies']} | {r[level_col]:,.1f} | {chg} "
              f"| {r['spread_krw_per_kwh']:.1f} | {r['shed_gwh']:,.1f} | "
              + ('n/a |' if pd.isna(r['hvdc_relief_pct']) else f"{r['hvdc_relief_pct']:.1f}% |"))

    if pending:
        print('\nPENDING, not yet on disk:')
        for label, fname in pending:
            print(f'  {label}  ->  {fname}')
    print(f'\nwrote {(RESULTS / "sensitivity_table.csv").relative_to(PROJECT)}')


if __name__ == '__main__':
    main()
