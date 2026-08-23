#!/usr/bin/env python3
"""Table 7, the 2025, 2030 and terminal-year rows.

For each cell, solves the annual welfare cost on the base and built grids, takes the value of
the build-out as the difference, and reads the Seoul-Jeonnam spread from the base grid, at a
per-corridor loss of 0.0 and of 0.005 per 100 km.

Out: results/loss_table7_levels.json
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
    ('2038 low', 2038, 'low'),
    ('2038 central', 2038, 'central'),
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
    print('\nValidation — 2038 central current-grid W, compare the main sweep:',
          f"{results[(0.0, '2038 central')]['w_cur_bkrw']:,.1f} B KRW")
    import json
    with open(os.path.join(m.RESULTS.__str__(), 'loss_table7_levels.json'), 'w') as f:
        json.dump({f'{k[0]}|{k[1]}': v for k, v in results.items()}, f, indent=2)
    print('saved results/loss_table7_levels.json')


if __name__ == '__main__':
    main()
