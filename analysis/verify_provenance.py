#!/usr/bin/env python3
"""
verify_provenance.py — Machine-checked data provenance for Approach B.

Re-extracts every headline model constant in approach_b_pypsa_counterfactual.py
directly from its raw source file and compares. Emits a PASS/WARN/FAIL line per
input and writes a machine-readable ledger to results/provenance_check.csv.

Run:  python analysis/verify_provenance.py
Exit code 0 if no FAIL, 1 otherwise. WARN (tolerance breach, not fatal) is logged.

Covers:
  1. Carrier installed-capacity totals  (raw/power_trading_2024*.csv, pcap field)
  2. Monthly national demand 2024 & 2023 (raw/kepco_monthly/contract_type_YYYYMM.csv)
  3. Provincial demand / generation shares (analysis/regional_analysis_2024.csv)
  4. Hourly regional solar coverage       (raw/regional_solar_2024*.csv)
  5. OSM generator inventory coverage      (PyPSA-KR-main/.../all_clean_generators.csv)
     -> documents why OSM alone cannot source the provincial capacity splits.

This script is READ-ONLY over the repo; it writes only results/provenance_check.csv.
"""
import csv
import calendar
import glob
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _p(*a):
    return os.path.join(ROOT, *a)


# ---- Model constants under test (mirrored from approach_b_pypsa_counterfactual.py) ----
# Annual-mean basis (2024 time-weighted mean pcap) — adopted 2026-07-02 for a consistent
# capacity basis across carriers (was a mix of intra-year snapshots). Nuclear 31,650 is
# corroborated by 2024 peak generation of 28,105 MW (a hard physical floor on installed MW).
MODEL = {
    "solar_mw": 8933,       # TOTAL_SOLAR_MW
    "nuclear_mw": 31650,    # nuclear split total (pcap, constant all year)
    "coal_mw": 42708,       # coal split total (bituminous + anthracite), annual-mean
    "lng_mw": 48474,        # LNG split total, annual-mean
}
MODEL_MONTHLY_2024 = {
    1: 66707, 2: 67095, 3: 60979, 4: 59404, 5: 55377, 6: 59466,
    7: 63301, 8: 70457, 9: 69977, 10: 59261, 11: 58237, 12: 61045,
}
MODEL_MONTHLY_2023 = {
    1: 60873, 2: 63532, 3: 59230, 4: 58715, 5: 57386, 6: 59701,
    7: 57069, 8: 59166, 9: 62857, 10: 56116, 11: 59592, 12: 62118,
}
# Monthly nuclear availability factor (model MONTHLY_NUCLEAR_AVAIL): multi-year 2022-2025 mean CF.
MODEL_NUCLEAR_AVAIL = {
    1: 0.83, 2: 0.81, 3: 0.79, 4: 0.75, 5: 0.79, 6: 0.77,
    7: 0.80, 8: 0.80, 9: 0.79, 10: 0.77, 11: 0.79, 12: 0.83,
}
MODEL_DEMAND_SHARE = {  # L36-43, as fractions
    "서울": 0.092, "경기": 0.261, "인천": 0.047, "강원": 0.030, "충북": 0.050,
    "충남": 0.091, "대전": 0.018, "세종": 0.008, "전북": 0.039, "전남": 0.061,
    "광주": 0.017, "경북": 0.080, "경남": 0.067, "대구": 0.030, "부산": 0.040,
    "울산": 0.058, "제주": 0.011,
}

# KPX fuel labels tracked individually (coal = bituminous + anthracite, summed AFTER
# each is averaged over time — they are two separate hourly series, not one).
FUEL_LABELS = {"태양광", "원자력", "유연탄", "무연탄", "LNG"}

WARN_TOL = 0.01   # 1% -> exact-reproduction expectation
FAIL_TOL = 0.10   # 10% -> hard failure

rows_out = []


def record(name, source, model_val, raw_val, basis, note="", tol=None):
    """tol overrides the default tolerance band. Use it where the claim is exactness: a check
    that tolerates more error than the claim allows will pass while the claim is false."""
    if raw_val is None:
        status = "MISSING"
        pct = None
    else:
        if raw_val == 0:
            # A zero expected value has no percentage scale. Treating it as a 0% difference made
            # every check that expects zero pass regardless of the model value, which is how a
            # vacuous check hides. Compare exactly instead.
            pct = 0.0 if model_val == 0 else float("inf")
            status = "PASS" if model_val == 0 else "FAIL"
        else:
            pct = (model_val - raw_val) / raw_val
            a = abs(pct)
            if tol is not None:
                status = "PASS" if a <= tol else "FAIL"
            else:
                status = "PASS" if a <= WARN_TOL else ("WARN" if a <= FAIL_TOL else "FAIL")
    rows_out.append({
        "input": name, "source_file": source, "basis": basis,
        "model_value": model_val, "raw_value": raw_val,
        "pct_diff": None if pct is None else round(pct * 100, 2),
        "status": status, "note": note,
    })
    pshow = "   n/a " if pct is None else ("    inf" if pct == float("inf") else f"{pct*100:+6.2f}%")
    print(f"  [{status:7s}] {name:28s} model={model_val:<10} raw={raw_val}  Δ={pshow}  {note}")
    return status


# ---------- 1. Carrier capacity totals (annual-mean pcap over 2024 hourly rows) ----------
def check_capacity():
    print("\n1. Carrier installed-capacity totals  (basis: 2024 hourly-mean pcap)")
    tot = defaultdict(float)
    cnt = defaultdict(int)
    files = sorted(glob.glob(_p("raw", "power_trading_2024*.csv")))
    if not files:
        record("solar_mw", "raw/power_trading_2024*.csv", MODEL["solar_mw"], None, "annual-mean", "no raw files")
        return
    for f in files:
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                fuel = r.get("fuel", "")
                if fuel not in FUEL_LABELS:
                    continue
                try:
                    tot[fuel] += float(r["pcap"]); cnt[fuel] += 1
                except (ValueError, KeyError):
                    pass
    src = "raw/power_trading_2024*.csv (pcap)"

    def mean(label):
        return tot[label] / cnt[label] if cnt[label] else None

    solar = mean("태양광")
    nuclear = mean("원자력")
    coal = (mean("유연탄") or 0) + (mean("무연탄") or 0)  # bituminous + anthracite
    lng = mean("LNG")
    record("solar_mw", src, MODEL["solar_mw"], round(solar) if solar else None, "annual-mean")
    record("nuclear_mw", src, MODEL["nuclear_mw"], round(nuclear) if nuclear else None, "annual-mean (constant)")
    record("coal_mw", src, MODEL["coal_mw"], round(coal) if coal else None,
           "annual-mean (bit+anth)", "annual-mean basis; provincial split from GEM")
    record("lng_mw", src, MODEL["lng_mw"], round(lng) if lng else None,
           "annual-mean", "annual-mean basis; provincial split from GEM")


# ---------- 2. Monthly national demand (recompute from contract_type) ----------
def _monthly_avg_mw(year, month):
    f = _p("raw", "kepco_monthly", f"contract_type_{year}{month:02d}.csv")
    if not os.path.exists(f):
        return None
    tot_kwh = 0.0
    with open(f, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            try:
                tot_kwh += float(r["powerUsage"])
            except (ValueError, KeyError):
                pass
    hrs = calendar.monthrange(year, month)[1] * 24
    return tot_kwh / hrs / 1000.0  # kWh -> avg MW


def check_demand(year, model_map):
    print(f"\n2. Monthly national demand {year}  (basis: sum(powerUsage)/hours)")
    for m in range(1, 13):
        raw = _monthly_avg_mw(year, m)
        record(f"demand_{year}_M{m:02d}", f"contract_type_{year}{m:02d}.csv",
               model_map[m], round(raw) if raw else None, "kWh/hours")


# ---------- 3. Provincial demand shares ----------
def check_shares():
    print("\n3. Provincial demand shares  (basis: regional_analysis_2024.csv dem_share)")
    f = _p("analysis", "regional_analysis_2024.csv")
    if not os.path.exists(f):
        print("  regional_analysis_2024.csv missing")
        return
    with open(f, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            reg = r["region"]
            if reg not in MODEL_DEMAND_SHARE:
                continue
            raw = float(r["dem_share"]) / 100.0
            record(f"dem_share_{reg}", "regional_analysis_2024.csv",
                   MODEL_DEMAND_SHARE[reg], round(raw, 3), "dem_share/100")


# ---------- 3b. Monthly nuclear capacity factor (seasonal availability) ----------
def check_nuclear_cf():
    print("\n3b. Monthly nuclear availability (multi-year 2022-2025 mean CF; mean mgo / mean pcap)")
    # per-year monthly CF, then average across years — matches MONTHLY_NUCLEAR_AVAIL construction.
    ygen = defaultdict(lambda: defaultdict(float)); ycap = defaultdict(lambda: defaultdict(float))
    for f in sorted(glob.glob(_p("raw", "power_trading_20*.csv"))):
        d = os.path.basename(f).split("_")[2]
        yr, mm = d[:4], d[4:6]
        if yr not in ("2022", "2023", "2024", "2025"):
            continue
        with open(f, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r.get("fuel") != "원자력":
                    continue
                try:
                    ygen[yr][mm] += float(r["mgo"]); ycap[yr][mm] += float(r["pcap"])
                except (ValueError, KeyError):
                    pass
    for m in range(1, 13):
        mm = f"{m:02d}"
        cfs = [ygen[y][mm] / ycap[y][mm] for y in ("2022", "2023", "2024", "2025")
               if ycap[y].get(mm)]
        raw = round(sum(cfs) / len(cfs), 2) if cfs else None
        record(f"nuclear_avail_M{mm}", "power_trading_2022-2025", MODEL_NUCLEAR_AVAIL[m], raw,
               "4yr mean CF")


# ---------- 4. Solar profile coverage ----------
def check_solar_coverage():
    print("\n4. Hourly regional solar coverage")
    for year in (2023, 2024):
        files = sorted(glob.glob(_p("raw", f"regional_solar_{year}*.csv")))
        months = set()
        for f in files:
            base = os.path.basename(f)
            # regional_solar_YYYYMMDD_YYYYMMDD.csv
            try:
                months.add(base.split("_")[2][4:6])
            except IndexError:
                pass
        cov = len(months)
        status = "PASS" if cov >= 12 else "WARN"
        print(f"  [{status:7s}] regional_solar {year}: {cov}/12 months, {len(files)} files")
        rows_out.append({"input": f"solar_coverage_{year}", "source_file": f"raw/regional_solar_{year}*.csv",
                         "basis": "month files", "model_value": 12, "raw_value": cov,
                         "pct_diff": None, "status": status, "note": ""})


# ---------- 5. OSM inventory coverage (justify why it can't source splits) ----------
def check_osm():
    print("\n5. OSM generator inventory vs KPX totals  (why OSM cannot source provincial splits)")
    f = _p("PyPSA-KR-main", "PyPSA-KR-main", "data", "osm", "clean", "all_clean_generators.csv")
    if not os.path.exists(f):
        print("  OSM file missing")
        return
    mw = defaultdict(float)
    with open(f, encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            try:
                mw[r["tags.generator:source"]] += float(r["power_output_MW"])
            except (ValueError, KeyError):
                pass
    pairs = [("nuclear", "nuclear", MODEL["nuclear_mw"]),
             ("coal", "coal", MODEL["coal_mw"]),
             ("gas", "lng", MODEL["lng_mw"])]
    for osm_src, _, kpx in pairs:
        osm_mw = mw.get(osm_src, 0.0)
        cov = osm_mw / kpx if kpx else 0
        status = "PASS" if cov >= 0.95 else "WARN"
        note = "OSM too partial -> use authoritative plant list (KHNP/KPS registry)" if cov < 0.95 else ""
        print(f"  [{status:7s}] OSM {osm_src:8s} {osm_mw:8.0f} MW = {cov*100:4.0f}% of KPX {kpx}  {note}")
        rows_out.append({"input": f"osm_cover_{osm_src}", "source_file": "all_clean_generators.csv",
                         "basis": "sum power_output_MW", "model_value": kpx, "raw_value": round(osm_mw),
                         "pct_diff": round((cov-1)*100, 1), "status": status, "note": note})


# ---------- 7. Plan figures: model constants against the transcription ----------
def check_plan():
    """The 11th Basic Plan enters the model through data/bple_11th_official.csv, which carries a
    page reference for every entry.

    What each check here can and cannot catch is worth being plain about. The capacity and demand
    rows compare the model against that file, and the model now reads that file, so they cannot
    catch an error in the file itself: they catch a constant that has been re-hardcoded and left to
    drift. The horizon rows assert that nothing was invented past 2038. The low_equals_plan rows
    are the strong ones,
    because the two sides are computed independently: the left runs the whole demand pipeline,
    netting the plan's own sector lines out and the model's paths back in and applying the
    demand-management wedge, while the right is a plain read of the published figure. Breaking any
    step of that arithmetic makes them fail.

    The checks that test the model against something genuinely external are the earlier sections,
    which read the raw KPX files."""
    print("\n7. Plan figures vs data/bple_11th_official.csv")
    sys.path.insert(0, _p("analysis"))
    import approach_b_pypsa_counterfactual as ab
    import demand_forecast as df
    src = "data/bple_11th_official.csv"

    # Capacity anchors, GW in the file, MW in the model. Every forecast year the model solves is a
    # year the plan publishes on the committed basis, so all three are checked with no exceptions
    # and no derivation rules. There is nothing left to interpolate or extend.
    for carrier, var in (("nuclear", "Nuclear capacity"), ("coal", "Coal capacity"),
                         ("lng", "LNG capacity"), ("solar", "Solar capacity"),
                         ("wind", "Wind capacity")):
        for year in ab.PLAN_YEARS:
            record(f"cap_{carrier}_{year}", src, ab.CAPACITY_PATH_MW[carrier][year],
                   ab._plan_gw(var, year), "plan committed nameplate MW", tol=1e-9)

    # The model must carry no capacity node beyond the plan horizon. Stated as the latest year
    # present rather than as a count, so the expected value is non-zero and the check has scale.
    horizon = max(ab.PLAN_YEARS)
    for carrier in ab.CAPACITY_PATH_MW:
        record(f"cap_{carrier}_latest_year", "horizon rule", max(ab.CAPACITY_PATH_MW[carrier]),
               horizon, f"no capacity node past {horizon}", tol=1e-9)

    # The paper's claim that the low scenario is the plan as published. This is the strong check:
    # the two sides are computed independently. The left runs the whole demand pipeline, netting
    # the plan's own sector lines out and the model's paths back in and applying the
    # demand-management wedge, while the right is a plain read of the published figure. Breaking
    # any step of that arithmetic makes it fail. It is now testable at all three solved years,
    # because the plan publishes its demand path year by year rather than only at endpoints.
    plan_target = df._plan_table("Target electricity demand", "TWh")
    for year in ab.PLAN_YEARS:
        low = df.total_forecast(year, "low")["twh_per_yr"]
        record(f"low_equals_plan_{year}", src, round(low, 1), plan_target[year],
               "low scenario reproduces 목표수요", tol=1e-9)

    # Demand series, every published year.
    for label, table, var in (("target", df.BPLE_TARGET_TWH, "Target electricity demand"),
                              ("base", df.BPLE_BASE_TWH, "Base electricity demand"),
                              ("dc", df.BPLE_DC_TWH, "Data center demand"),
                              ("semi", df.BPLE_SEMI_TWH, "Semiconductor / advanced-industry demand")):
        plan = df._plan_table(var, "TWh")
        for year, value in sorted(plan.items()):
            record(f"demand_{label}_{year}", src, table[year], value, "plan TWh", tol=1e-9)
        # and nothing invented past the horizon
        record(f"demand_{label}_latest_year", "horizon rule", max(table), max(ab.PLAN_YEARS),
               f"no {label} demand row past {max(ab.PLAN_YEARS)}", tol=1e-9)


def main():
    print("=" * 78)
    print("PROVENANCE VERIFICATION — Approach B model constants vs raw source files")
    print("=" * 78)
    check_capacity()
    check_demand(2024, MODEL_MONTHLY_2024)
    check_demand(2023, MODEL_MONTHLY_2023)
    check_shares()
    check_nuclear_cf()
    check_solar_coverage()
    check_osm()
    check_plan()

    out = _p("results", "provenance_check.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["input", "source_file", "basis", "model_value",
                                           "raw_value", "pct_diff", "status", "note"])
        w.writeheader()
        w.writerows(rows_out)

    n_fail = sum(1 for r in rows_out if r["status"] == "FAIL")
    n_warn = sum(1 for r in rows_out if r["status"] == "WARN")
    n_miss = sum(1 for r in rows_out if r["status"] == "MISSING")
    print("\n" + "=" * 78)
    print(f"SUMMARY: {len(rows_out)} checks — {n_fail} FAIL, {n_warn} WARN, {n_miss} MISSING")
    print(f"Ledger written to {os.path.relpath(out, ROOT)}")
    print("=" * 78)
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
