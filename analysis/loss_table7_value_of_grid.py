#!/usr/bin/env python3
"""Table 7, the value-of-build-out column at the terminal year.

Computed as C(base) - C(built) on the constrained solves, with no frictionless benchmark. The
benchmark is grid-independent only when the model is lossless, so under losses the two must be
differenced directly rather than through the welfare levels. At a per-corridor loss of 0.0 and
of 0.005 per 100 km.

Out: results/loss_table7_value_of_grid.json
"""
import sys, os, json
os.environ['EPRG_FRESH'] = '1'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approach_b_pypsa_counterfactual as m
m.SKIP_CACHE = True

TERMINAL_YEAR = 2038
CELLS = [(f'{TERMINAL_YEAR} low', TERMINAL_YEAR, 'low'),
         (f'{TERMINAL_YEAR} central', TERMINAL_YEAR, 'central')]
MONTHS = [mo for mo in range(1, 13) if m._solar_month_available(mo, year=2025)]


def constrained_cost(year, scen, grid, month):
    solar = m.load_solar_profiles(f'typical{month:02d}')
    demand = m.build_demand_profiles_from_forecast(
        solar.index, year, scen, month, dc_boost_mw=0,
        dc_allocation=m.DC_ALLOCATION_SCENARIOS['as_announced'],
        dc_realloc_override=m.DC_ALLOCATION_SCENARIOS['as_announced'],
        fab_realloc_override=m.FAB_ALLOCATION_SCENARIOS['sma_cluster'])
    nuc = m.MONTHLY_NUCLEAR_AVAIL.get(month, sum(m.MONTHLY_NUCLEAR_AVAIL.values()) / 12)
    cap_year = min(m.CAPACITY_PATH_MW['nuclear'].keys(), key=lambda y: abs(y - year))
    n = m.build_network(solar, demand, transmission_scale=1.0, grid_mode=grid,
                        voll=m.VOLL_CENTRAL, nuclear_avail=nuc, year=cap_year)
    if m.solve_network(n, f'{year}_{scen}_{grid}_m{month}') != 'ok':
        return None, None
    r = m.extract_results(n, f'{year}_{scen}_{grid}_m{month}')
    spread = (r['lmp_avg']['서울시'] - r['lmp_avg']['전라남도']) if not r['lmps'].empty else float('nan')
    return r['total_cost'], spread


def annual_C(year, scen, grid):
    tot, spreads = 0.0, []
    for mo in MONTHS:
        c, s = constrained_cost(year, scen, grid, mo)
        if c is None:
            continue
        tot += c / 1e5   # 億
        if s == s:
            spreads.append(s)
    return tot, (sum(spreads) / len(spreads) if spreads else float('nan'))


def main():
    res = {}
    for loss in (0.0, 0.005):
        m.LINK_LOSS_PER_100KM = loss
        for label, year, scen in CELLS:
            Cc, sc = annual_C(year, scen, 'current')
            Cf, _ = annual_C(year, scen, 'fast')
            v = (Cc - Cf) / 10.0   # 億 -> B KRW
            res[f'{loss}|{label}'] = dict(v_grid_bkrw=v, spread=sc)
            print(f">>> {label} loss={loss}: V_grid(C_cur-C_fast)={v:,.1f} B KRW  spread={sc:.1f}",
                  flush=True)
    with open(os.path.join(str(m.RESULTS), 'loss_table7_value_of_grid.json'), 'w') as f:
        json.dump(res, f, indent=2)
    print('saved results/loss_table7_value_of_grid.json')


if __name__ == '__main__':
    main()
