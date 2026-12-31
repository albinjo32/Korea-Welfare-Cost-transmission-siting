#!/usr/bin/env python3
"""Table 7. Loss sensitivity of the value of the build-out, the value of siting and the
Seoul-Jeonnam spread.

Each cell is solved without losses and with a corridor loss of 0.5 % per 100 km. Losses apply in
both flow directions (see _add_corridor in approach_b_pypsa_counterfactual.py).

Out: results/loss_table7.json. Per cell and loss level:
  c_cur_bkrw, c_fast_bkrw    constrained system cost on the base grid and the built grid
  c0_cur_bkrw, c0_fast_bkrw  cost of the frictionless solve of the same network
  v_grid_bkrw                value of the build-out, c_cur - c_fast
  w_cur_bkrw, w_fast_bkrw    welfare cost against the frictionless solve at the same loss level
  spread                     Seoul-Jeonnam price spread on the base grid
and, at the top level, 'summary_2038_central' with the two figures quoted in Section 6: the welfare
cost with losses measured against the lossless benchmark, and the value of siting at both loss levels.
"""
import sys, os, json
os.environ['EPRG_FRESH'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approach_b_pypsa_counterfactual as m
m.SKIP_CACHE = True

# (label, year, demand, data-centre siting, grids). No new corridor is in service before 2031, so
# the built grid is identical to the base grid in 2025 and 2030 and is not solved a second time.
CELLS = [
    ('2025 base',    2025, 'realized', 'as_announced', ('current',)),
    ('2030 low',     2030, 'low',      'as_announced', ('current',)),
    ('2030 central', 2030, 'central',  'as_announced', ('current',)),
    ('2035 low',     2035, 'low',      'as_announced', ('current', 'fast')),
    ('2035 central', 2035, 'central',  'as_announced', ('current', 'fast')),
    ('2038 low',     2038, 'low',      'as_announced', ('current', 'fast')),
    ('2038 central', 2038, 'central',  'as_announced', ('current', 'fast')),
    ('2038 central siting', 2038, 'central', 'renewable_following', ('current',)),
]
TABLE_ROWS = [c[0] for c in CELLS if c[0] != '2038 central siting']
LOSSES = (0.0, 0.005)
MONTHS = [mo for mo in range(1, 13) if m._solar_month_available(mo, year=2025)]


def cfg_for(year, scen, dc, grid, month):
    if scen == 'realized':
        return {
            'name': f'lt7_r{year}_m{month:02d}_{grid}', 'period': f'month{year}{month:02d}',
            'demand_mw': m.MONTHLY_DEMAND_MW_BY_YEAR[year][month], 'dc_boost_mw': 0,
            'dc_allocation_name': 'none', 'sma_boost': 0, 'grid': grid, 'month': month,
            'demand_mode': 'realized', 'year': year,
        }
    return {
        'name': f'lt7_fc{year}_{scen}_{dc}_{grid}_m{month:02d}', 'period': f'typical{month:02d}',
        'forecast_year': year, 'forecast_scenario': scen, 'grid': grid, 'month': month,
        'demand_mode': scen, 'dc_allocation_name': dc,
        'dc_realloc_name': dc, 'fab_realloc_name': 'sma_cluster',
        'demand_mw': 0, 'dc_boost_mw': 0, 'sma_boost': 0, 'use_forecast': True,
    }


def annual(year, scen, dc, grid):
    """Annual constrained cost, frictionless cost (both in B KRW) and mean spread."""
    c_tot, c0_tot, spreads = 0.0, 0.0, []
    for mo in MONTHS:
        run = m.run_scenario(cfg_for(year, scen, dc, grid, mo))
        if run is None:
            continue
        r_c, r_u = run['r_c'], run['r_u']
        c_tot += r_c['total_cost'] / 1e6
        c0_tot += r_u['total_cost'] / 1e6
        if not r_c['lmps'].empty:
            spreads.append(r_c['lmp_avg']['서울시'] - r_c['lmp_avg']['전라남도'])
    return c_tot, c0_tot, (sum(spreads) / len(spreads) if spreads else float('nan'))


def main():
    res = {}
    for loss in LOSSES:
        m.LINK_LOSS_PER_100KM = loss
        for label, year, scen, dc, grids in CELLS:
            cc, c0c, sc = annual(year, scen, dc, 'current')
            cf, c0f = annual(year, scen, dc, 'fast')[:2] if 'fast' in grids else (cc, c0c)
            res[f'{loss}|{label}'] = dict(
                v_grid_bkrw=cc - cf, spread=sc, w_cur_bkrw=cc - c0c, w_fast_bkrw=cf - c0f,
                c_cur_bkrw=cc, c_fast_bkrw=cf, c0_cur_bkrw=c0c, c0_fast_bkrw=c0f)
            print(f">>> loss={loss} {label}: V_grid={cc - cf:,.1f} B KRW  "
                  f"spread={sc:.1f}  W_base={cc - c0c:,.1f}", flush=True)

    a, b = res['0.0|2038 central'], res['0.005|2038 central']
    sa, sb = res['0.0|2038 central siting'], res['0.005|2038 central siting']
    res['summary_2038_central'] = dict(
        w_lossless_bkrw=a['w_cur_bkrw'],
        w_losses_vs_lossless_benchmark_bkrw=b['c_cur_bkrw'] - a['c0_cur_bkrw'],
        v_site_lossless_bkrw=a['c_cur_bkrw'] - sa['c_cur_bkrw'],
        v_site_losses_bkrw=b['c_cur_bkrw'] - sb['c_cur_bkrw'],
        spread_siting_lossless=sa['spread'], spread_siting_losses=sb['spread'])

    hdr = f"{'Scenario':<14} | {'V_HVDC lossless':>15} {'w/ losses':>10} | {'spread':>9} {'w/ loss':>8}"
    print('\n' + hdr); print('-' * len(hdr))
    for label in TABLE_ROWS:
        a, b = res[f'0.0|{label}'], res[f'0.005|{label}']
        print(f"{label:<14} | {a['v_grid_bkrw']:>15,.1f} {b['v_grid_bkrw']:>10,.1f} | "
              f"{a['spread']:>9.1f} {b['spread']:>8.1f}")
    s = res['summary_2038_central']
    print(f"{'2038 siting':<14} | {s['v_site_lossless_bkrw']:>15,.1f} {s['v_site_losses_bkrw']:>10,.1f} | "
          f"{s['spread_siting_lossless']:>9.1f} {s['spread_siting_losses']:>8.1f}")
    print(f"2038 central welfare cost: {s['w_lossless_bkrw']:,.1f} lossless, "
          f"{s['w_losses_vs_lossless_benchmark_bkrw']:,.1f} with losses against the lossless benchmark")

    with open(os.path.join(str(m.RESULTS), 'loss_table7.json'), 'w') as f:
        json.dump(res, f, indent=2)
    print('\nsaved results/loss_table7.json')


if __name__ == '__main__':
    main()
