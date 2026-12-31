# Reference outputs — what each file is and how to regenerate it

Every file here was produced by the code in `analysis/`. Run the command in the third column from
the repository root; output lands in `results/`, and you compare it against the file here.

All runs use the default parameters unless the command sets an environment variable.

Every file carries the name its own run produced. Nothing here is relabelled by hand. The model
appends a suffix naming whichever knob is set away from its default, so a sensitivity run can never
overwrite the headline, and the scripts that assemble the tables build the filenames from that same
suffix. `...` below stands for `scenario_matrix_forecast_2030_2038`.

2038 is the horizon of the 11th Basic Plan and the model's terminal year. Runs that solve the
terminal year alone set `EPRG_FORECAST_YEARS=2038` and pick up a `_y2038` suffix.

## Headline

| File | Backs | Command |
|---|---|---|
| `scenario_matrix_realized_2025_annual.csv` | 2025 calibration anchor (Section 3.3) | `--mode realized_2025 --fresh` |
| `scenario_matrix_realized_2025_monthly.csv` | monthly appendix, realized | same run |
| `..._annual.csv` | **Table 5** — welfare cost and value of the build-out | `--mode forecast_2030_2038 --fresh` |
| `..._monthly.csv` | monthly appendix, forecast | same run |
| `scenario_matrix_siting_annual.csv` | **Table 6** — welfare cost under new-load siting | `--mode siting --fresh` |
| `scenario_matrix_siting_monthly.csv` | monthly detail for the siting runs | same run |

## Table 7 — loss sensitivity

| File | Backs | Command |
|---|---|---|
| `loss_table7.json` | **Table 7** — every row, at both loss levels, including the value of siting; `summary_2038_central` holds the two figures quoted in Section 6 | `python analysis/loss_table7.py` |

## Table 8 and the VoLL band

| File | Backs | Command |
|---|---|---|
| `voll_sensitivity_forecast_2030_2038.csv` | VoLL band on the plan path (nothing is shed, so the band is flat) | written automatically by the forecast run |
| `voll_sensitivity_forecast_2030_2038_coal0_y2038.csv` | **Table 8** — VoLL band, coal phase-out, 2038 high demand | written by the `EPRG_COAL_PHASEOUT=1` run below |
| `voll_sensitivity_forecast_2030_2038_nodsm_y2038.csv` | **Table 8** — VoLL band, demand management not delivered, 2038 high demand | written by the `EPRG_NO_DSM=1` run below |
| `voll_sensitivity_realized_2025.csv` | VoLL band, realized year | written automatically by the realized run |
| `voll_sensitivity_siting.csv` | VoLL band, siting runs | written automatically by the siting run |

The welfare cost is VoLL-independent wherever nothing is shed, which is every case on the plan path.
The band therefore matters only in the stress cases.

## Section 6 and Appendix D sensitivities

Each is a forecast run with one parameter changed. Set the variable, run the forecast mode, then
compare against the file named here.

| Reference file | Scenario | Command prefix |
|---|---|---|
| `..._lf30_y2038_annual.csv` | DC load factor 0.30 (low) | `EPRG_DC_LF=0.3 EPRG_FORECAST_YEARS=2038` |
| `..._del75_y2038_annual.csv` | 75 % of the build-out delivered | `EPRG_DELIVERY=0.75 EPRG_FORECAST_YEARS=2038` |
| `..._del50_y2038_annual.csv` | 50 % of the build-out delivered | `EPRG_DELIVERY=0.5 EPRG_FORECAST_YEARS=2038` |
| `..._by2030_annual.csv` | accelerated build, all corridors by 2030 | `EPRG_GRID_SCHEME=by2030` |
| `..._ratio_y2038_annual.csv` | solar on the constant-ratio basis | `EPRG_SOLAR_BASIS=constant_ratio EPRG_FORECAST_YEARS=2038` |
| `..._lf80_y2038_annual.csv` | DC load factor 0.80 (high) | `EPRG_DC_LF=0.8 EPRG_FORECAST_YEARS=2038` |
| `..._coal0_y2038_annual.csv` | full coal phase-out | `EPRG_COAL_PHASEOUT=1 EPRG_FORECAST_YEARS=2038` |
| `..._nodsm_y2038_annual.csv` | plan's demand-side management does not deliver | `EPRG_NO_DSM=1 EPRG_FORECAST_YEARS=2038` |
| `..._loss0p005_y2038_annual.csv` | corridor losses of 0.5 % per 100 km, in both flow directions | `EPRG_LINK_LOSS=0.005 EPRG_FORECAST_YEARS=2038` |
| `..._common_y2038_annual.csv` | stylised daily profile applied to every sector | `EPRG_COMMON_PROFILE=1 EPRG_FORECAST_YEARS=2038` |
| `..._elec0_y2038_annual.csv` | no electrification | `EPRG_ELEC_SCALE=0.0 EPRG_FORECAST_YEARS=2038` |
| `..._elec200_y2038_annual.csv` | double electrification | `EPRG_ELEC_SCALE=2.0 EPRG_FORECAST_YEARS=2038` |
| `..._bb95_y2038_annual.csv` | non-AI backbone −5 % | `EPRG_BACKBONE_SCALE=0.95 EPRG_FORECAST_YEARS=2038` |
| `..._bb105_y2038_annual.csv` | non-AI backbone +5 % | `EPRG_BACKBONE_SCALE=1.05 EPRG_FORECAST_YEARS=2038` |

`EPRG_LINK_LOSS` is a fraction, not a percentage: the 0.5 %-per-100 km case is `0.005`.

Example:

```bash
EPRG_DELIVERY=0.75 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh
```

A full three-year sweep takes about 33 minutes; a terminal-year-only sweep about a third of that.
**Run them one at a time.** Two concurrent sweeps on a machine with less than about 8 GB thrash:
measured throughput fell from 6.7 scenarios per minute solo to 2.3 each when two ran together, so
the pair took longer than running them in sequence.

`analysis/sensitivity_table.py` assembles the whole appendix table from these files without
re-solving anything. It looks in `results/` first and falls back to this directory, so it produces
the complete table on a fresh checkout with nothing run.

## Derived outputs, no solving

Both are assembled from the files above and re-solve nothing.

| File | Backs | Command |
|---|---|---|
| `cumulative_welfare.json` | §5.1 cumulative and present-value figures | `python analysis/cumulative_welfare.py` |
| `sensitivity_table.csv` | **Appendix D**, Table D1 | `python analysis/sensitivity_table.py` |

`sensitivity_table.py` reports any missing input as pending rather than dropping the row, so a
partial run cannot be mistaken for a complete table.

## Provenance, not a result

| File | Backs | Command |
|---|---|---|
| `transmission_corridors_derived.csv` | the `TRANSMISSION_LINKS` literal in `approach_b_pypsa_counterfactual.py` | `python analysis/derive_transmission.py` |

This one is different from everything above. It is not an output of the model, it is an input to
it: the 27 inter-provincial corridors aggregated from the PyPSA-KR base network. The dispatch model
does not read this file. It reads the `TRANSMISSION_LINKS` literal, which this file is the source
of. Regenerating it needs two third-party inputs that this package does not redistribute, so the
copy here lets a reader check the constants without downloading anything. See the README section
on the base network.

## A note on the no-build rows

The no-build (`grid == current`) rows are identical across every delivery scenario, because how
much of the build-out is delivered cannot change a world in which none of it is built. That
identity is a useful self-check: if `..._del75_y2038_annual.csv` and `..._del50_y2038_annual.csv` disagree on
any `current` row, something has gone wrong.
