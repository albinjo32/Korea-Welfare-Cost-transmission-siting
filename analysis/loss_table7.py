#!/usr/bin/env python3
"""Table 7. Loss sensitivity of the value of the build-out and the Seoul-Jeonnam spread.

Out: results/loss_table7.json
"""
import sys, os, json
os.environ['EPRG_FRESH'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approach_b_pypsa_counterfactual as m
m.SKIP_CACHE = True

CELLS = [
    ('2025 base',    2025, 'realized'),
    ('2030 low',     2030, 'low'),
    ('2030 central', 2030, 'central'),
    ('2035 low',     2035, 'low'),
    ('2035 central', 2035, 'central'),
    ('2038 low',     2038, 'low'),
    ('2038 central', 2038, 'central'),
]
LOSSES = (0.0, 0.005)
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
    c_tot, w_tot, spreads = 0.0, 0.0, []
    for mo in MONTHS:
        run = m.run_scenario(cfg_for(year, scen, grid, mo))
        if run is None:
            continue
        r_c, r_u = run['r_c'], run['r_u']
        c_tot += r_c['total_cost'] / 1e5
        w_tot += (r_c['total_cost'] - r_u['total_cost']) / 1e5
        if not r_c['lmps'].empty:
            spreads.append(r_c['lmp_avg']['서울시'] - r_c['lmp_avg']['전라남도'])
    return c_tot, w_tot, (sum(spreads) / len(spreads) if spreads else float('nan'))


def main():
    res = {}
    for loss in LOSSES:
        m.LINK_LOSS_PER_100KM = loss
        for label, year, scen in CELLS:
            cc, wc, sc = annual(year, scen, 'current')
            cf, wf, _ = annual(year, scen, 'fast')
            res[f'{loss}|{label}'] = dict(v_grid_bkrw=(cc - cf) / 10.0, spread=sc,
                                          w_cur_bkrw=wc / 10.0, w_fast_bkrw=wf / 10.0)
            print(f">>> loss={loss} {label}: V_grid={(cc - cf) / 10.0:,.1f} B KRW  "
                  f"spread={sc:.1f}  W_base={wc / 10.0:,.1f}", flush=True)

    hdr = f"{'Scenario':<14} | {'V_HVDC lossless':>15} {'w/ losses':>10} | {'spread':>9} {'w/ loss':>8}"
    print('\n' + hdr); print('-' * len(hdr))
    for label, *_ in CELLS:
        a, b = res[f'0.0|{label}'], res[f'0.005|{label}']
        print(f"{label:<14} | {a['v_grid_bkrw']:>15,.1f} {b['v_grid_bkrw']:>10,.1f} | "
              f"{a['spread']:>9.1f} {b['spread']:>8.1f}")

    with open(os.path.join(str(m.RESULTS), 'loss_table7.json'), 'w') as f:
        json.dump(res, f, indent=2)
    print('\nsaved results/loss_table7.json')


if __name__ == '__main__':
    main()
