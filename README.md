# Transmission, Siting, and the Welfare Cost of AI-Era Electricity Demand in Korea

*Replication package.*

Replication code and data for the paper's dispatch model. Running it reproduces the welfare
costs, the value of the announced transmission build-out, and the siting and sensitivity results
reported in Tables 5 through 8.

---

> ### Reproduces with no API key and no network access
>
> Every input the code reads is in this repository. The Korea Power Exchange series were pulled
> once through the national open data portal and are shipped here as a verbatim snapshot, so a
> referee never needs a key, a subscription, or a working connection. This was checked rather than
> assumed: a traced run of the calibration anchor opened **15 files, all inside this repository,
> and made zero network calls**.
>
> Data terms are set out in [`DATA_LICENSE.md`](DATA_LICENSE.md). The two redistributed datasets
> each declare 이용허락범위 제한 없음 on their data.go.kr page, which permits redistribution.
> The code is released under the MIT licence, see `LICENSE`.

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

# Forecast matrix — Tables 5 and 8 (2030/2035/2038 x 3 demand x 2 grid x 12 months)
python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh

# Siting scenarios — Table 6
python analysis/approach_b_pypsa_counterfactual.py --mode siting --fresh

# Loss sensitivity — Table 7
python analysis/loss_table7_levels.py           # 2025, 2030 and 2038 rows
python analysis/loss_table7_2035.py             # 2035 rows
python analysis/loss_table7_value_of_grid.py    # value-of-build-out column at 2038

# Cumulative and discounted cost, 2025-2038. Reads the annual rollup, no re-solve.
python analysis/cumulative_welfare.py

# The full sensitivity table. Reads the suffixed result files, no re-solve.
python analysis/sensitivity_table.py
```

The non-AI demand sensitivity is driven by two environment variables, both defaulting to 1.0 so a
plain run is unaffected. `EPRG_ELEC_SCALE` scales the 11th Plan's own electrification line and
`EPRG_BACKBONE_SCALE` scales the whole non-AI backbone. Each non-default run writes its own
suffixed filenames, so a sensitivity can never overwrite the headline:

```bash
EPRG_ELEC_SCALE=0.0 python analysis/approach_b_pypsa_counterfactual.py --mode forecast_2030_2038 --fresh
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
| `EPRG_LINK_LOSS` | `0.0` | Per-corridor ohmic loss per 100 km; Table 7 uses `0.005` | `approach_b...py` |
| `EPRG_FRESH` | unset | Set to `1` for the same effect as `--fresh` | `approach_b...py` |

The headline results use every default above. Table 7 is produced by the loss scripts rather than
by setting `EPRG_LINK_LOSS` by hand, since it sweeps both loss levels and reports the difference.

## Checking your run

`results/reference/` holds the published outputs. Compare your run against them — the model is
deterministic, so a correct environment reproduces these to within solver tolerance.
**`results/reference/MANIFEST.md` maps every reference file to the table it backs and the exact
command that regenerates it**, including each Section 6 sensitivity.

Headline values, 2038 central demand:

| Quantity | Expected |
|---|---|
| Welfare cost, no-build grid | 49,334.7 億/yr  (4,933.5 B KRW) |
| Welfare cost, HVDC built | 3,253.5 億/yr  (325.3 B KRW) |
| Share of cost removed by HVDC | 93 % |

2038 is the horizon of the 11th Basic Plan and the model's terminal year. The plan publishes its
demand path and its committed generation fleet, its 확정설비, year by year to 2038, so no input to
this model is extrapolated beyond it. `data/bple_11th_official.csv` carries every published figure
the model reads, with its page reference.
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
analysis/    the dispatch model, the demand model, the three Table 7 scripts, the
             cumulative-cost and sensitivity-table builders, and the provenance verifier
data/        the demand baseline, the two project inventories, and the 11th Plan figures
raw/         KPX snapshot. regional_solar_* is read when producing results,
             power_trading_* only by verify_provenance.py
results/reference/   published outputs to compare against
```

Everything here is used. A traced run of the forecast opens 47 files in `raw/`,
`data/forecast/sector_baseline_2024.csv` and `data/forecast/semi_fab_projects.yaml`, and nothing
else. `data/bple_11th_official.csv` and `data/forecast/dc_projects.yaml` are not read at run time
and are included as the provenance behind the plan figures and the siting shares, both of which
enter the model as documented constants.

The model's calibration — installed capacity by carrier and province, provincial demand and
generation shares, fuel costs, and the 23 inter-provincial transfer corridors — is held as
documented constants in `analysis/approach_b_pypsa_counterfactual.py`. Each carries a source tag
in a comment (`[FACT-KPX]`, `[FACT-KEPCO]`, `[FACT-WEB]`, `[SOURCED]`) naming the file or document
it was derived from.

## Checking the model's constants against source

The model's calibration is held as documented constants rather than read from files, so
`analysis/verify_provenance.py` re-derives them from the raw KPX data and compares:

    python analysis/verify_provenance.py

It writes `results/provenance_check.csv` and prints a PASS, WARN or FAIL line per constant. On a
clean checkout it reports **0 FAIL, 1 WARN, 24 MISSING** over 59 checks.

- The single WARN is the April 2024 regional solar gap, which is absent upstream rather than a
  fetch failure, and is documented in the model source.
- The 24 MISSING are the monthly national demand checks and the OpenStreetMap inventory check.
  They need data this package does not redistribute, for the reasons in `DATA_LICENSE.md`. Note
  that the demand constants those checks target feed only the legacy `full_year` year-on-year
  mode. No number in Tables 5 through 8 depends on them.

## What is deliberately not here

- **Figure scripts.** They need the GADM Korea boundary file, a 29 MB third-party download.
  Figures are not required to reproduce any number.
- **KEPCO Big Data Centre monthly series and the PyPSA-KR base network.** See `DATA_LICENSE.md`.
- **`gen_by_source`.** Its licence would allow redistribution, but nothing here reads it.
- **The manuscript.**

## Environment notes

`environment.yml` and `requirements.txt` are a full capture of the environment the results were
produced in, so they pin more than this code imports. The shipped scripts need only `pypsa`,
`pandas`, `numpy`, `pyyaml`, and `highspy`; packages such as `geopandas`, `matplotlib`,
`gurobipy`, and the cloud-storage clients are inherited from the wider working environment and
are not used here. They are left in place so the environment is reproducible exactly rather than
approximately. `gurobipy` in particular is **not** required — the solver is HiGHS, which is free
and installs with `highspy`.


## Data sources and licensing

| Input | Source | Notes |
|---|---|---|
| Hourly regional solar generation, 2022-2025 | Korea Power Exchange (KPX), via data.go.kr, dataset 15103243 | Retrieved 2026-02-26 to 2026-05-16. Redistributed under 이용허락범위 제한 없음, see `DATA_LICENSE.md`. |
| Power trading results, 2022-2025 | Korea Power Exchange (KPX), via data.go.kr, dataset 15099766 | Same terms. Read only by `verify_provenance.py`. |
| Demand and supply trajectories | 11th Basic Plan for Long-term Electricity Supply and Demand (MOTIE, 2025) | Official public document |
| Provincial demand shares | KEPCO Big Data Centre, via data.go.kr | Transcribed into model constants |
| Base network topology | PyPSA-KR (Kwak et al., 2025) | Third-party; not redistributed here |
| Data-centre and fab inventories | Trade press and company disclosures | `data/forecast/dc_projects.yaml`, `semi_fab_projects.yaml`; used for spatial allocation only |

## Citation

If you use this code, please cite the paper:

> Jo, Manseok, and David Reiner. 2026. “Transmission, Siting, and the Welfare Cost of AI-Era
> Electricity Demand in Korea.” Working paper.

and the underlying network model:

> Kwak, Kyuil, Woojin Son, YeHa Yang, and JongRoul Woo. 2025. “PyPSA-Korea: An Open-Source Energy
> System Model for Planning Korea's Sustainable Energy Transition.” *Energy Reports*.

Update the first entry when the paper is placed. If this repository is archived to Zenodo, add the
DOI here and in the paper's data availability statement so the two point at each other.

Model built with [PyPSA](https://pypsa.org). We thank KPX EPSIS and the KEPCO Big Data Centre for
the open-data APIs provided through data.go.kr.
