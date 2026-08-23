"""Assemble the full sensitivity table for the appendix, from the labelled result files.

Every sensitivity run writes its own suffixed filename, so this reads them rather than
re-solving. A file that is absent is reported as pending rather than silently skipped,
because a quietly missing row reads as "we did not test that" when in fact we did.

Reference case is the plan headline, `results/grid_PLAN_LF50.csv`.

Run:  python analysis/sensitivity_table.py
Out:  results/sensitivity_table.csv and a markdown table on stdout
"""

from pathlib import Path

import pandas as pd

PROJECT = Path(__file__).resolve().parent.parent
RESULTS = PROJECT / 'results'
METRIC = 'welfare_syscost_ukwon'


# The canonical annual rollup goes by two names. A default forecast run writes
# `scenario_matrix_forecast_2030_2040_annual.csv`; the working repo relabels that same file to
# `grid_PLAN_LF50.csv` to record the scenario in the name. A fresh checkout of the replication
# package has neither until something is run, so fall back to the shipped reference copies.
CANONICAL_NAMES = ('grid_PLAN_LF50.csv', 'scenario_matrix_forecast_2030_2040_annual.csv')


def resolve_annual(results_dir):
    """First existing canonical rollup, preferring a live run over the shipped reference."""
    for base in (results_dir, results_dir / 'reference'):
        for name in CANONICAL_NAMES:
            p = base / name
            if p.exists():
                return p
    raise SystemExit(
        'No annual rollup found. Looked for ' + ' or '.join(CANONICAL_NAMES) +
        f' in {results_dir} and {results_dir / "reference"}.\n'
        'Produce one with:  python analysis/approach_b_pypsa_counterfactual.py '
        '--mode forecast_2030_2040 --fresh')


# label -> (filename, what the run changes). Order is the order of the appendix table.
CASES = [
    ('Reference, plan path',            None,                                     'none'),
    ('Solar basis, constant ratio',     'grid_RATIO_LF50.csv',                    'supply'),
    ('Coal fully phased out by 2040',   'grid_COAL0_LF50_2040.csv',               'supply'),
    ('Demand management under-delivers','grid_NODSM_LF50_2040.csv',               'demand, all sectors'),
    ('No electrification',              'scenario_matrix_forecast_2030_2040_elec0_annual.csv',   'demand, non-AI'),
    ('Double electrification',          'scenario_matrix_forecast_2030_2040_elec200_annual.csv', 'demand, non-AI'),
    ('Backbone −5%',                    'scenario_matrix_forecast_2030_2040_bb95_annual.csv',    'demand, non-AI'),
    ('Backbone +5%',                    'scenario_matrix_forecast_2030_2040_bb105_annual.csv',   'demand, non-AI'),
    ('Data-centre load factor 0.30',    'grid_PLAN_LF30.csv',                     'demand, AI'),
    ('Data-centre load factor 0.80',    'grid_PLAN_LF80_2040.csv',                'demand, AI'),
    # Losses: the HVDC relief column is deliberately suppressed. In the loss run both the
    # constrained and the built-grid welfare are measured against a LOSSLESS benchmark, and the
    # HVDC corridors themselves incur losses the benchmark does not, so the naive difference of
    # the two levels is 202.1 B KRW and is NOT the value of the grid. Table 7 reports the value of
    # the grid under losses as 6,061.0 B KRW, computed on a consistent basis by loss_table7_value_of_grid.py.
    ('Network losses 0.5% per 100 km',  'grid_LOSS_LF50_2040.csv',                'metric convention'),
    ('HVDC delivered at 75%',           'grid_DEL75_LF50.csv',                    'grid'),
    ('HVDC delivered at 50%',           'grid_DEL50_LF50.csv',                    'grid'),
    ('HVDC accelerated to 2030',        'grid_BY2030_LF50.csv',                   'grid'),
]


def _find(results_dir, fname):
    """A labelled result file, preferring a live run over the shipped reference copy."""
    for base in (results_dir, results_dir / 'reference'):
        p = base / fname
        if p.exists():
            return p
    return None


def _pick(path, demand='central', grid='current', year=2040):
    """One row from a result file, tolerating the 2040-only files that carry no year column."""
    df = pd.read_csv(path)
    m = (df.demand_mode == demand) & (df.grid == grid)
    if 'forecast_year' in df.columns:
        m &= (df.forecast_year == year)
    sub = df[m]
    return sub.iloc[0] if len(sub) else None


def main():
    ref_path = resolve_annual(RESULTS)
    ref = _pick(ref_path)
    base = float(ref[METRIC]) / 10.0
    rows, pending = [], []

    for label, fname, kind in CASES:
        p = ref_path if fname is None else _find(RESULTS, fname)
        if p is None:
            pending.append((label, fname))
            continue
        r = _pick(p)
        if r is None:
            pending.append((label, fname))
            continue
        rb = _pick(p, grid='fast')
        v = float(r[METRIC]) / 10.0
        if fname and 'LOSS' in fname:
            relief = float('nan')      # see the note on the losses case above
        else:
            relief = (1 - float(rb[METRIC]) / float(r[METRIC])) * 100 if rb is not None else float('nan')
        rows.append({
            'sensitivity': label,
            'varies': kind,
            'welfare_2040_central_bkrw': round(v, 1),
            'change_pct': round(100 * (v / base - 1), 1),
            'spread_krw_per_kwh': round(float(r['lmp_spread_avg']), 1),
            'shed_gwh': round(float(r['load_shed_diff_mwh']) / 1000, 1),
            'hvdc_relief_pct': round(relief, 1),
            'source_file': fname or ref_path.name,
        })

    out = pd.DataFrame(rows)
    out.to_csv(RESULTS / 'sensitivity_table.csv', index=False)

    w = max(len(r['sensitivity']) for r in rows)
    print(f'| {"Sensitivity":{w}} | Varies | 2040 central (B KRW) | Change | Spread | Shed (GWh) | HVDC relief |')
    print(f'|{"-" * (w + 2)}|---|---|---|---|---|---|')
    for r in rows:
        chg = '—' if r['sensitivity'].startswith('Reference') else f"{r['change_pct']:+.1f}%"
        print(f"| {r['sensitivity']:{w}} | {r['varies']} | {r['welfare_2040_central_bkrw']:,.1f} | {chg} "
              f"| {r['spread_krw_per_kwh']:.1f} | {r['shed_gwh']:,.1f} | "
              + ('n/a |' if pd.isna(r['hvdc_relief_pct']) else f"{r['hvdc_relief_pct']:.1f}% |"))

    if pending:
        print('\nPENDING, not yet on disk:')
        for label, fname in pending:
            print(f'  {label}  ->  {fname}')
    print(f'\nwrote {(RESULTS / "sensitivity_table.csv").relative_to(PROJECT)}')


if __name__ == '__main__':
    main()
