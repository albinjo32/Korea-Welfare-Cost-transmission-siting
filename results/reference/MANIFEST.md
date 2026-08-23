# Reference outputs — what each file is and how to regenerate it

Every file here was produced by the code in `analysis/`. Run the command in the third column
from the repository root; output lands in `results/`, and you compare it against the file here.

All runs use the default parameters unless the command sets an environment variable.

## Headline

| File | Backs | Command |
|---|---|---|
| `scenario_matrix_realized_2025_annual.csv` | 2025 calibration anchor (Section 3.3) | `--mode realized_2025 --fresh` |
| `scenario_matrix_realized_2025_monthly.csv` | monthly appendix, realized | same run |
| `scenario_matrix_forecast_2030_2040_annual.csv` | **Table 5** — welfare cost and value of the build-out | `--mode forecast_2030_2040 --fresh` |
| `scenario_matrix_forecast_2030_2040_monthly.csv` | monthly appendix, forecast | same run |
| `grid_PLAN_LF50.csv` | identical to the forecast annual file above; the name records the scenario (plan schedule, DC load factor 0.50) | same run |
| `grid_PLAN_monthly_LF50.csv` | identical to the forecast monthly file above | same run |
| `scenario_matrix_siting_annual_LF50.csv` | **Table 6** — welfare cost under new-load siting | `--mode siting --fresh` |
| `scenario_matrix_siting_monthly.csv` | monthly detail for the siting runs | same run |

## Table 7 — loss sensitivity

| File | Backs | Command |
|---|---|---|
| `loss_table7_levels.json` | Table 7, rows 2025/2030/2040 | `python analysis/loss_table7_levels.py` |
| `loss_table7_2035.json` | Table 7, the 2035 rows | `python analysis/loss_table7_2035.py` |
| `loss_table7_value_of_grid.json` | Table 7, value-of-build-out column at 2040 | `python analysis/loss_table7_value_of_grid.py` |

## Table 8 and the VoLL band

| File | Backs | Command |
|---|---|---|
| `voll_sensitivity_forecast_2030_2040.csv` | **Table 8** — VoLL band at 2040 high demand | written automatically by the forecast run |
| `voll_sensitivity_realized_2025.csv` | VoLL band, realized year | written automatically by the realized run |
| `voll_sensitivity_siting.csv` | VoLL band, siting runs | written automatically by the siting run |

The welfare cost is VoLL-independent wherever nothing is shed, which is every central-demand case.
The band therefore matters only under high demand and in the stress cases.

## Section 6 sensitivities

Each is a forecast run with one parameter changed. Set the variable, run the forecast mode, then
compare against the file named here. Files ending `_2040` were run with
`EPRG_FORECAST_YEARS=2040` and contain that year only.

| Reference file | Scenario | Command prefix | Your run writes |
|---|---|---|---|
| `grid_PLAN_LF30.csv` | DC load factor 0.30 (low) | `EPRG_DC_LF=0.3` | `..._lf30_annual.csv` |
| `grid_PLAN_LF80_2040.csv` | DC load factor 0.80 (high) | `EPRG_DC_LF=0.8 EPRG_FORECAST_YEARS=2040` | `..._lf80_y2040_annual.csv` |
| `grid_DEL75_LF50.csv` | 75 % of the build-out delivered | `EPRG_DELIVERY=0.75` | `..._del75_annual.csv` |
| `grid_DEL50_LF50.csv` | 50 % of the build-out delivered | `EPRG_DELIVERY=0.5` | `..._del50_annual.csv` |
| `grid_BY2030_LF50.csv` | accelerated build (all corridors by 2030) | `EPRG_GRID_SCHEME=by2030` | `..._by2030_annual.csv` |
| `grid_RATIO_LF50.csv` | solar on the constant-ratio basis | `EPRG_SOLAR_BASIS=constant_ratio` | `..._ratio_annual.csv` |
| `grid_COAL0_LF50_2040.csv` | full coal phase-out at 2040 | `EPRG_COAL_PHASEOUT=1 EPRG_FORECAST_YEARS=2040` | `..._coal0_y2040_annual.csv` |
| `grid_NODSM_LF50_2040.csv` | plan's demand-side management does not deliver | `EPRG_NO_DSM=1 EPRG_FORECAST_YEARS=2040` | `..._nodsm_y2040_annual.csv` |
| `grid_LOSS_LF50_2040.csv` | corridor losses of 0.5 % per 100 km | `EPRG_LINK_LOSS=0.005 EPRG_FORECAST_YEARS=2040` | `..._loss0p005_y2040_annual.csv` |


Each sensitivity writes its own file: the model appends a suffix naming whichever knob is set
away from its default, so a sensitivity run can never overwrite the headline. `...` above stands
for `scenario_matrix_forecast_2030_2040`. A run with all defaults gets no suffix and keeps the
canonical name.

Example:

```bash
EPRG_DELIVERY=0.75 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2040 --fresh
```

## A note on the no-build rows

The no-build (`grid == current`) rows are identical across every delivery scenario, because how
much of the build-out is delivered cannot change a world in which none of it is built. That
identity is a useful self-check: if `grid_DEL75_LF50.csv` and `grid_DEL50_LF50.csv` disagree on
any `current` row, something has gone wrong.


## Non-AI demand sensitivity (added 2026-08)

| File | Backs | Regenerate with |
|---|---|---|
| `scenario_matrix_forecast_2030_2040_elec0_annual.csv` | Appendix D, "No electrification" | `EPRG_ELEC_SCALE=0.0 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2040 --fresh` |
| `scenario_matrix_forecast_2030_2040_elec200_annual.csv` | Appendix D, "Double electrification" | `EPRG_ELEC_SCALE=2.0 ...` |
| `scenario_matrix_forecast_2030_2040_bb95_annual.csv` | Appendix D, "Backbone −5%" | `EPRG_BACKBONE_SCALE=0.95 ...` |
| `scenario_matrix_forecast_2030_2040_bb105_annual.csv` | Appendix D, "Backbone +5%" | `EPRG_BACKBONE_SCALE=1.05 ...` |

Each takes about 33 minutes. **Run them one at a time.** Two concurrent sweeps on a machine with
less than about 8 GB thrash: measured throughput fell from 6.7 scenarios per minute solo to 2.3
each when two ran together, so the pair took longer than running them in sequence.

`analysis/sensitivity_table.py` assembles the whole appendix table from these files without
re-solving anything. It looks in `results/` first and falls back to this directory, so it produces
the complete table on a fresh checkout with nothing run.

## A note on the two names for the annual rollup

A default forecast run writes `scenario_matrix_forecast_2030_2040_annual.csv`. The authors' working
copy relabels that same file to `grid_PLAN_LF50.csv`, recording the scenario in the name. The two
are the same content. `cumulative_welfare.py` and `sensitivity_table.py` accept either, and fall
back to this reference directory when neither is present.
