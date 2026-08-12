# The Welfare Cost of Korea's Spatial Electricity Mismatch — replication package

Replication code and data for the paper's dispatch model. Running it reproduces the welfare
costs, the value of the announced transmission build-out, and the siting and sensitivity results
reported in Tables 5 through 8.

---

> ### ⚠ CHECK BEFORE PUBLISHING
>
> This repository is prepared but **not yet cleared for public release**. Two things must be
> settled first:
>
> 1. **Data redistribution.** `raw/` contains a snapshot of KPX regional solar generation obtained
>    through the Korean national open-data portal (data.go.kr). Confirm that the dataset's licence
>    permits redistribution before making this repository public. If it does not, delete `raw/`
>    and ship a fetch script instead.
> 2. **Code licence.** `LICENSE` currently contains the MIT licence as a placeholder. Confirm or
>    change it.
>
> Delete this block once both are resolved.

---

## What this reproduces

The model is a provincial transport representation of the Korean power system (17 nodes) built on
PyPSA. For each scenario it solves dispatch twice — once with inter-provincial transfer limits
enforced, once with them removed — and takes the difference as the welfare cost of spatial
mismatch. Comparing a no-build grid against the announced HVDC build-out gives the value of
transmission; comparing siting scenarios gives the value of location.

## Setup

The environment is pinned. With conda:

```bash
conda env create -f environment.yml
conda activate pypsa-kr
```

Python 3.11.14, PyPSA 1.0.7, solver HiGHS 1.12.0 (via `highspy`). `requirements.txt` is the
equivalent `pip freeze` if you prefer a virtualenv.

No API key and no network access are required. Every input needed at run time is in this
repository.

## Running

From the repository root:

```bash
# 2025 realized basis — the calibration anchor (12 months x 2 grid states)
python analysis/approach_b_pypsa_counterfactual.py --mode realized_2025 --fresh

# Forecast matrix — Tables 5 and 8 (2030/2035/2040 x 3 demand x 2 grid x 12 months)
python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2040 --fresh

# Siting scenarios — Table 6
python analysis/approach_b_pypsa_counterfactual.py --mode siting --fresh

# Loss sensitivity — Table 7
python analysis/loss_sweep_table7.py
python analysis/loss_2035.py          # the 2035 row
python analysis/loss_vgrid_fix.py     # value-of-grid column
```

Output lands in `results/`. `--fresh` ignores any on-disk cache and re-solves everything.

**Run the realized mode first.** The forecast run measures growth against the 2025 anchor by
reading `results/scenario_matrix_realized_2025_annual.csv`. If that file is absent the run still
succeeds, but it silently omits three percent-change columns
(`welfare_total_ukwon_chg_pct`, `lmp_spread_avg_chg_pct`, `load_shed_diff_mwh_chg_pct`), and your
output will have 13 columns where the reference has 16. The welfare numbers themselves are
unaffected.

Measured on a laptop-class machine: the realized run (12 scenarios) takes a few minutes, and the
forecast sweep (216 scenarios, two solves each) takes about **35 minutes**, roughly 10 seconds per
scenario. The siting sweep is smaller. The scripts print solver output continuously but no overall
progress counter, so a long stretch of solver logs is normal rather than a sign of a hang.

Scenario variants are selected by environment variable, for example:

```bash
EPRG_DC_LF=0.3   python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2040 --fresh
EPRG_DELIVERY=0.75 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2040 --fresh
```

Available knobs, with their defaults:

| Variable | Default | Effect | Defined in |
|---|---|---|---|
| `EPRG_DC_LF` | `0.50` | Data-centre load factor, converting contracted capacity to average load | `demand_forecast.py` |
| `EPRG_SOLAR_BASIS` | `constant_btm` | Solar nameplate-to-market-visible basis; `constant_ratio` is the alternative | `approach_b...py` |
| `EPRG_GRID_SCHEME` | `plan` | Transmission commissioning schedule; `by2030` is the acceleration sensitivity | `approach_b...py` |
| `EPRG_DELIVERY` | `1.0` | Share of the announced build-out actually delivered (`0.75`, `0.5`) | `approach_b...py` |
| `EPRG_FORECAST_YEARS` | `2030,2035,2040` | Forecast years to solve | `approach_b...py` |
| `EPRG_COAL_PHASEOUT` | unset | Set to `1` for the full 2040 coal phase-out sensitivity | `approach_b...py` |
| `EPRG_NO_DSM` | unset | Set to `1` to assume the plan's demand-side management does not deliver | `demand_forecast.py` |
| `EPRG_DC_BASIS` | `variant_a` | Data-centre magnitude definition | `demand_forecast.py` |
| `EPRG_LINK_LOSS` | `0.0` | Per-corridor ohmic loss per 100 km; Table 7 uses `0.005` | `approach_b...py` |
| `EPRG_FRESH` | unset | Set to `1` for the same effect as `--fresh` | `approach_b...py` |

The headline results use every default above. Table 7 is produced by the loss scripts rather than
by setting `EPRG_LINK_LOSS` by hand, since it sweeps both loss levels and reports the difference.

## Checking your run

`results/reference/` holds the published outputs. Compare your run against them — the model is
deterministic, so a correct environment reproduces these to within solver tolerance.
**`results/reference/MANIFEST.md` maps every reference file to the table it backs and the exact
command that regenerates it**, including each Section 6 sensitivity.

Headline values, 2040 central demand, no-build grid:

| Quantity | Expected |
|---|---|
| Welfare cost, no-build grid | 68,234.6 億/yr  (6,823.5 B KRW) |
| Welfare cost, HVDC built | 7,075.4 億/yr  (707.5 B KRW) |
| Share of cost removed by HVDC | 90 % |
| Seoul–Jeonnam price spread | 131.5 won/kWh |
| Load shed | 0 GWh (central demand is served in full) |

And the 2025 calibration anchor:

| Quantity | Expected |
|---|---|
| Welfare cost, 2025 realized | 8.7 億/yr  (0.87 B KRW) |
| Seoul–Jeonnam price spread | 0.0 won/kWh |
| Load shed | 0 GWh |

2025 comes out essentially uncongested, which is what that year actually was. It is a calibration
check, not a result.

A quick numeric diff:

```bash
python - <<'PY'
import pandas as pd
new = pd.read_csv('results/scenario_matrix_realized_2025_annual.csv')
ref = pd.read_csv('results/reference/scenario_matrix_realized_2025_annual.csv')
print((new.select_dtypes('number') - ref.select_dtypes('number')).abs().max())
PY
```

## What is in this repository

```
analysis/    the dispatch model, the demand model, and the loss-sensitivity scripts
data/        demand-forecast inputs, project inventories, 11th Basic Plan figures
raw/         KPX hourly regional solar generation, 2022-2025 (the only raw input read at run time)
results/reference/   published outputs to compare against
```

The model's calibration — installed capacity by carrier and province, provincial demand and
generation shares, fuel costs, and the 23 inter-provincial transfer corridors — is held as
documented constants in `analysis/approach_b_pypsa_counterfactual.py`. Each carries a source tag
in a comment (`[FACT-KPX]`, `[FACT-KEPCO]`, `[FACT-WEB]`, `[SOURCED]`) naming the file or document
it was derived from.

## What is deliberately not here

- **Figure scripts.** They need the GADM Korea boundary file, a 29 MB third-party download.
  Figures are not required to reproduce any number.
- **The provenance verifier.** `verify_provenance.py` re-derives the model's constants from the
  raw KPX and KEPCO source files. Including it would mean shipping about 100 MB more raw data and
  a vendored third-party model tree. Available from the authors on request.
- **The raw provenance data** (`power_trading`, `gen_by_source`, KEPCO monthly series). These were
  used to derive the constants; nothing reads them at run time.
- **The manuscript.**

## Environment notes

`environment.yml` and `requirements.txt` are a full capture of the environment the results were
produced in, so they pin more than this code imports. The shipped scripts need only `pypsa`,
`pandas`, `numpy`, `pyyaml`, and `highspy`; packages such as `geopandas`, `matplotlib`,
`gurobipy`, and the cloud-storage clients are inherited from the wider working environment and
are not used here. They are left in place so the environment is reproducible exactly rather than
approximately. `gurobipy` in particular is **not** required — the solver is HiGHS, which is free
and installs with `highspy`.

Some files under `data/forecast/` are inputs to parts of the demand pipeline not exercised by the
runs documented above (`demand_forecast_2024_2040_v4.csv`, `demand_v4_summary.csv`,
`ksic_crosswalk.csv`, `v3_params.json`, `korea_provinces_17.geojson`,
`sector_baseline_2022_2025.csv`). They are retained so the demand module is complete rather than
trimmed to the minimum call path.

## Data sources and licensing

| Input | Source | Notes |
|---|---|---|
| Hourly regional solar generation, 2022-2025 | Korea Power Exchange (KPX), via data.go.kr | Retrieved 2026-02-26 to 2026-05-16. Redistributed here for replication — see the notice at the top of this file. |
| Demand and supply trajectories | 11th Basic Plan for Long-term Electricity Supply and Demand (MOTIE, 2025) | Official public document |
| Provincial demand shares | KEPCO Big Data Centre, via data.go.kr | Transcribed into model constants |
| Base network topology | PyPSA-KR (Kwak et al., 2025) | Third-party; not redistributed here |
| Data-centre and fab inventories | Trade press and company disclosures | `data/forecast/dc_projects.yaml`, `semi_fab_projects.yaml`; used for spatial allocation only |

## Citation

If you use this code, please cite the paper and the underlying network model:

> Kwak, et al. (2025). PyPSA-KR.

Model built with [PyPSA](https://pypsa.org). We thank KPX EPSIS and the KEPCO Big Data Centre for
the open-data APIs provided through data.go.kr.
