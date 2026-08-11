#!/usr/bin/env python3
"""Corrected Table 7: loss sensitivity of the baseline-free quantities.
Re-runs the loss sweep on the CURRENT (post-Seoul-fix, 8760h, LF50) model.
For each cell, computes annual welfare W (億) on current and fast grids, the value of
the HVDC build-out V_grid = W(current) - W(fast), and the SMA-south (Seoul-Jeonnam)
spread on the current grid, at loss = 0.0 and 0.005 per 100 km.
Validation anchor: 2040 central, current, lossless W should be ~6,823.5 B KRW.
"""
import sys, os
os.environ['EPRG_FRESH'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approach_b_pypsa_counterfactual as m
m.SKIP_CACHE = True

CELLS = [
    ('2025 base', 2025, 'realized'),
    ('2030 low', 2030, 'low'),
    ('2030 central', 2030, 'central'),
    ('2040 low', 2040, 'low'),
    ('2040 central', 2040, 'central'),
]
MONTHS = [mo for mo in range(1, 13) if m._solar_month_available(mo, year=2025)]


def cfg_for(year, scen, grid, month):
    if scen == 'realized':
        return {
            'name': f'lt7_r{year}_m{month:02d}_{grid}', 'period': f'month{year}{month:02d}',
            'demand_mw': m.MONTHLY_DEMAND_MW_BY_YEAR[year][month], 'dc_boost_mw': 0,
            'dc_allocation_name': 'none', 'sma_boost': 0, 'grid': grid, 'month': month,
            'demand_mode': 'realized', 'year': year,
        }
    return {
        'name': f'lt7_fc{year}_{scen}_{grid}_m{month:02d}', 'period': f'typical{month:02d}',
        'forecast_year': year, 'forecast_scenario': scen, 'grid': grid, 'month': month,
        'demand_mode': scen, 'dc_allocation_name': 'as_announced',
        'dc_realloc_name': 'as_announced', 'fab_realloc_name': 'sma_cluster',
        'demand_mw': 0, 'dc_boost_mw': 0, 'sma_boost': 0, 'use_forecast': True,
    }


def annual(year, scen, grid):
    """Return (W_annual_億, spread_avg_won_per_kWh) summed/averaged over months."""
    w, spreads = 0.0, []
    for mo in MONTHS:
        run = m.run_scenario(cfg_for(year, scen, grid, mo))
        if run is None:
            continue
        r_c, r_u = run['r_c'], run['r_u']
        w += (r_c['total_cost'] - r_u['total_cost']) / 1e5   # 億
        if not r_c['lmps'].empty:
            spreads.append(r_c['lmp_avg']['서울시'] - r_c['lmp_avg']['전라남도'])
    return w, (sum(spreads) / len(spreads) if spreads else float('nan'))


def main():
    results = {}
    for loss in (0.0, 0.005):
        m.LINK_LOSS_PER_100KM = loss
        for label, year, scen in CELLS:
            wc, sc = annual(year, scen, 'current')
            wf, sf = annual(year, scen, 'fast')
            results[(loss, label)] = dict(v_grid_bkrw=(wc - wf) / 10.0, spread=sc,
                                          w_cur_bkrw=wc / 10.0, w_fast_bkrw=wf / 10.0)
            print(f">>> PROGRESS loss={loss} {label}: V_grid={ (wc-wf)/10.0:,.1f} B KRW  "
                  f"spread={sc:.1f}  W_cur={wc/10.0:,.1f}", flush=True)
    print('\n\n' + '=' * 78)
    print('CORRECTED TABLE 7 — loss sensitivity of the baseline-free quantities')
    print('=' * 78)
    hdr = f"{'Scenario':<14} | {'V_HVDC lossless':>15} {'w/ losses':>10} | {'spread LL':>9} {'w/ loss':>8}"
    print(hdr); print('-' * len(hdr))
    for label, *_ in CELLS:
        a = results[(0.0, label)]; b = results[(0.005, label)]
        print(f"{label:<14} | {a['v_grid_bkrw']:>15,.1f} {b['v_grid_bkrw']:>10,.1f} | "
              f"{a['spread']:>9.1f} {b['spread']:>8.1f}")
    print('\nValidation — 2040 central current-grid W (should be ~6,823.5 B KRW):',
          f"{results[(0.0, '2040 central')]['w_cur_bkrw']:,.1f} B KRW")
    import json
    with open(os.path.join(m.RESULTS.__str__(), 'loss_sweep_table7_corrected.json'), 'w') as f:
        json.dump({f'{k[0]}|{k[1]}': v for k, v in results.items()}, f, indent=2)
    print('saved results/loss_sweep_table7_corrected.json')


if __name__ == '__main__':
    main()
