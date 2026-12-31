# Transmission, Siting, and the Welfare Cost of AI-Era Electricity Demand in Korea

Replication code and data for the paper's dispatch model. Running it reproduces the welfare
costs, the value of the announced transmission build-out, and the siting and sensitivity results
reported in Tables 5 through 8.

Data terms are set out in [`DATA_LICENSE.md`](DATA_LICENSE.md).
The code is released under the MIT licence, see `LICENSE`.

---

## What this reproduces

The model is a provincial transport representation of the Korean power system (17 nodes) built on
PyPSA. For each scenario it solves dispatch twice — once with inter-provincial transfer limits
enforced, once with them removed — and takes the difference as the welfare cost of spatial
mismatch. Comparing a no-build grid against the announced HVDC build-out gives the value of
transmission; comparing siting scenarios gives the value of location.

## Relationship to PyPSA-KR

This model is not a fork of PyPSA-KR and does not run on top of it. It is built directly on
[PyPSA](https://pypsa.org), the open-source library, and constructs its own 17-node provincial
network from constants defined in `analysis/approach_b_pypsa_counterfactual.py`. No file from
PyPSA-KR is redistributed here, and none is needed to reproduce any number in the paper.

What the model does take from PyPSA-KR (Kwak et al., 2025) is one set of derived figures: the
capacities of the 27 inter-provincial corridors in the `TRANSMISSION_LINKS` literal. These were
obtained by aggregating the 803 lines of the PyPSA-KR base network up to the provincial level,
assigning each line endpoint to a province by point-in-polygon against GADM boundaries, converting
OSM cable counts to three-phase circuits, and multiplying by standard Korean per-circuit thermal
ratings. Provincial demand, generation, and solar shares come from KPX and KEPCO, not from
PyPSA-KR.

`analysis/derive_transmission.py` is that aggregation. It is a provenance script rather than part
of the runtime path, so nothing in `## Running` above depends on it, but running it lets a reader
check the corridor constants against their source instead of taking them on trust. It needs two
third-party inputs that this package does not redistribute:

| Input | Source | Licence |
|---|---|---|
| `all_lines_build_network.csv` | [PyPSA-KR](https://github.com/RogerKwak/PyPSA-KR), `data/base_network/` | MIT |
| `gadm41_KOR.gpkg` | [GADM 4.1](https://gadm.org/download_country.html), Korea, level 1 | Free for academic use |

Point the script at them and it prints a paste-ready literal to compare against the one in the
model:

```bash
EPRG_BASENET=/path/to/PyPSA-KR/data/base_network/all_lines_build_network.csv \
EPRG_GADM=/path/to/gadm41_KOR.gpkg \
python analysis/derive_transmission.py
```

Without those two files the script exits with a message saying where to get them. The output it
should produce is shipped at `results/reference/transmission_corridors_derived.csv`, so the
constants can be checked against a reference copy even by a reader who downloads nothing.

PyPSA-KR is MIT licensed, which permits reuse, modification, and redistribution with the copyright
notice retained. We cite it below because it is the source of a model input, not because the
licence compels it.

## Setup

The environment is pinned. With conda:

```bash
conda env create -f environment.yml
conda activate pypsa-kr
```

Python 3.11.14, PyPSA 1.0.7, solver HiGHS 1.12.0 (via `highspy`). `requirements.txt` is the
equivalent `pip freeze` if you prefer a virtualenv.

## Running

From the repository root:

```bash
# 2025 realized basis — the calibration anchor (12 months x 2 grid states)
python analysis/approach_b_pypsa_counterfactual.py --mode realized_2025 --fresh

# Forecast matrix — Table 5 (2030/2035/2038 x 3 demand x 2 grid x 12 months)
python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh

# Siting scenarios — Table 6
python analysis/approach_b_pypsa_counterfactual.py --mode siting --fresh

# Loss sensitivity — Table 7 (build-out, siting and spread, without and with losses)
python analysis/loss_table7.py

# Cumulative and discounted cost, 2025-2038. Reads the annual rollup, no re-solve.
python analysis/cumulative_welfare.py

# The full sensitivity table. Reads the suffixed result files, no re-solve.
python analysis/sensitivity_table.py

# Re-derive the model's constants from the raw KPX data and compare.
python analysis/verify_provenance.py
```

`verify_provenance.py` reports **0 FAIL, 1 WARN, 24 MISSING** on a clean checkout. The WARN is an
upstream gap in the April 2024 solar series. The MISSING checks need the KEPCO series this package
does not redistribute, see [`DATA_LICENSE.md`](DATA_LICENSE.md); no number in Tables 5 to 8 depends
on them.

Check 5 of the verifier compares the OSM generator inventory against KPX totals, and reads the same
PyPSA-KR tree that `derive_transmission.py` does. On a clean checkout it reports the file as absent
and is skipped. It is a diagnostic showing why the provincial generation split is taken from KPX
rather than from OSM, and no reported number depends on it.

Output lands in `results/`. `--fresh` ignores any on-disk cache and re-solves everything.

Run the realized mode first. The forecast reads its 2025 anchor from
`results/scenario_matrix_realized_2025_annual.csv`; without it the run still succeeds but omits
three percent-change columns, giving 11 columns where the reference has 14.

Scenario variants are selected by environment variable, for example:

```bash
EPRG_DC_LF=0.3   python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh
EPRG_DELIVERY=0.75 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh
```

Available knobs, with their defaults:

| Variable | Default | Effect | Defined in |
|---|---|---|---|
| `EPRG_DC_LF` | `0.50` | Data-centre load factor, converting contracted capacity to average load | `demand_forecast.py` |
| `EPRG_SOLAR_BASIS` | `constant_btm` | Solar nameplate-to-market-visible basis; `constant_ratio` is the alternative | `approach_b...py` |
| `EPRG_GRID_SCHEME` | `plan` | Transmission commissioning schedule; `by2030` accelerates it and `by2038` delays it to the plan horizon | `approach_b...py` |
| `EPRG_DELIVERY` | `1.0` | Share of the announced build-out actually delivered (`0.75`, `0.5`) | `approach_b...py` |
| `EPRG_FORECAST_YEARS` | `2030,2035,2038` | Forecast years to solve | `approach_b...py` |
| `EPRG_COAL_PHASEOUT` | unset | Set to `1` for the full coal phase-out sensitivity | `approach_b...py` |
| `EPRG_NO_DSM` | unset | Set to `1` to assume the plan's demand-side management does not deliver | `demand_forecast.py` |
| `EPRG_DC_BASIS` | `variant_a` | Data-centre magnitude definition | `demand_forecast.py` |
| `EPRG_LINK_LOSS` | `0.0` | Per-corridor ohmic loss per 100 km, applied in both flow directions; Table 7 uses `0.005` | `approach_b...py` |
| `EPRG_COMMON_PROFILE` | unset | Set to `1` to apply the stylised daily profile to every sector, including data centres and fabs (the behaviour up to 1.0.1) | `approach_b...py` |
| `EPRG_FRESH` | unset | Set to `1` for the same effect as `--fresh` | `approach_b...py` |

## Changes in version 1.1.0

Data centres and fabs now draw a flat load within each month, and the stylised daily profile (a
sine curve peaking at 10:00 at 1.33 times the monthly mean) applies to the remaining demand only.
Up to 1.0.1 the profile applied to every sector. Every forecast output is regenerated; the 2025
realised run has no sector split and is unchanged. The headline 2038 central welfare cost is now
5,472.2 B KRW (4,933.5 before), and no load is shed in any scenario on the plan path.

`EPRG_COMMON_PROFILE=1` restores the common profile as a sensitivity
(`scenario_matrix_forecast_2030_2038_common_y2038_annual.csv`, and a row in
`sensitivity_table.csv`). Four sensitivities that were three-year sweeps are now solved for 2038
only, like the others, and carry the `_y2038` suffix: `ratio`, `lf30`, `del75` and `del50`. Table 8
now reports the VoLL band for two stress cases under high demand; their files are
`voll_sensitivity_forecast_2030_2038_coal0_y2038.csv` and `..._nodsm_y2038.csv`.

## Changes in version 1.0.1

Corridor losses now apply in both flow directions. In 1.0.0 each corridor was a single
bidirectional PyPSA link with `efficiency < 1`, which loses energy in one direction and creates it
in the other, so the runs with losses were too cheap and the frictionless solve with losses was
cheaper than the lossless one. With losses switched on, each corridor is now two one-way links
(`_add_corridor` in `analysis/approach_b_pypsa_counterfactual.py`). Lossless runs, and therefore
Tables 5, 6 and 8 and every sensitivity other than losses, are unchanged.

Three reference outputs changed: `loss_table7.json`,
`scenario_matrix_forecast_2030_2038_loss0p005_y2038_annual.csv` and `sensitivity_table.csv`.
`analysis/loss_table7.py` now also solves the 2038 central case under renewable-following siting,
so that Table 7 reports the value of siting with losses, and it stores the constrained and
frictionless costs behind each figure.

## What is in this repository

```
analysis/    the dispatch model, the demand model, the three Table 7 scripts, the
             cumulative-cost and sensitivity-table builders, the provenance verifier,
             and derive_transmission.py, which sources the corridor constants
data/        the demand baseline, the two project inventories, and the 11th Plan figures
raw/         KPX snapshot. regional_solar_* is read when producing results,
             power_trading_* only by verify_provenance.py
results/reference/   published outputs to compare against
```

## Data sources and licensing

| Input | Source | Notes |
|---|---|---|
| Hourly regional solar generation, 2022-2025 | Korea Power Exchange (KPX), via data.go.kr, dataset 15103243 | Retrieved 2026-02-26 to 2026-05-16. Redistributed under 이용허락범위 제한 없음, see `DATA_LICENSE.md`. |
| Power trading results, 2022-2025 | Korea Power Exchange (KPX), via data.go.kr, dataset 15099766 | Same terms. Read only by `verify_provenance.py`. |
| Demand and supply trajectories | 11th Basic Plan for Long-term Electricity Supply and Demand (MOTIE, 2025) | Official public document |
| Provincial demand shares | KEPCO Big Data Centre, via data.go.kr | Transcribed into model constants |
| Base network topology | PyPSA-KR (Kwak et al., 2025) | Third-party, not redistributed here. Aggregated to 27 provincial corridors by `derive_transmission.py`, see [Relationship to PyPSA-KR](#relationship-to-pypsa-kr) |
| Data-centre and fab inventories | Trade press and company disclosures | `data/forecast/dc_projects.yaml`, `semi_fab_projects.yaml`; used for spatial allocation only |

## Citation

If you use this code, please cite the paper:

> Jo, Manseok, and David Reiner. 2026. “Transmission, Siting, and the Welfare Cost of AI-Era
> Electricity Demand in Korea.” Working paper.

and the underlying network model:

> Kwak, Kyuil, Woojin Son, YeHa Yang, and JongRoul Woo. 2025. “PyPSA-Korea: An Open-Source Energy
> System Model for Planning Korea's Sustainable Energy Transition.” *Energy Reports*.

This replication package is archived at <https://doi.org/10.5281/zenodo.25851225>.

Model built with [PyPSA](https://pypsa.org). We thank KPX EPSIS and the KEPCO Big Data Centre for
the open-data APIs provided through data.go.kr.
