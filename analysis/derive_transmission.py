#!/usr/bin/env python3
"""
derive_transmission.py — Derive the model's inter-provincial transmission corridors
from the 803-line PyPSA-KR base network (Kwak et al., 2025).

This is a provenance script, not part of the runtime path. The dispatch model reads its
corridors from the TRANSMISSION_LINKS literal in approach_b_pypsa_counterfactual.py;
this script is what produced that literal, and re-running it lets a reader check the
constants against their source instead of taking them on trust.

Two inputs are third-party and are NOT redistributed in this package:

  1. PyPSA-KR base network, data/base_network/all_lines_build_network.csv
     https://github.com/RogerKwak/PyPSA-KR (MIT licence)
  2. GADM 4.1 Korea administrative boundaries, gadm41_KOR.gpkg
     https://gadm.org/download_country.html (free for academic use)

Point the script at them with EPRG_BASENET and EPRG_GADM, or place them at the default
paths below.

Method:
  1. Assign each base-network bus endpoint to one of 17 provinces by point-in-polygon
     against GADM ADM_1 boundaries, with nearest-province fallback for offshore and
     coastal points that miss every polygon.
  2. For each line, if its two endpoints are in different provinces it is an
     inter-provincial corridor segment.
  3. Convert the OSM `circuits` field (which counts CABLES: 3 cables = 1 three-phase
     circuit) to electrical circuits: n_circuits = max(1, round(circuits / 3)).
  4. Corridor capacity = Σ over its segments of n_circuits × per-circuit thermal rating,
     with standard Korean continuous ratings: 765 kV = 3,500 MW, 345 kV = 700 MW,
     154 kV = 180 MW per circuit (odd voltages bucketed to the nearest standard).
  5. Confirmed HVDC links (Jeju 900 MW, Bukdangjin–Godeok 3,000 MW Chungnam→Gyeonggi)
     are added on top — they are DC and not in the AC line set.

Output: results/transmission_corridors_derived.csv and a printed TRANSMISSION_LINKS
literal. Compare it against the literal in approach_b_pypsa_counterfactual.py.

READ-ONLY over the repository except for the one output CSV.
"""
import csv
import os
import sys
import math
import geopandas as gpd
from shapely.geometry import Point

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BN = os.environ.get("EPRG_BASENET") or os.path.join(
    ROOT, "PyPSA-KR-main", "PyPSA-KR-main", "data", "base_network",
    "all_lines_build_network.csv")
GADM = os.environ.get("EPRG_GADM") or os.path.join(ROOT, "data", "gadm", "gadm41_KOR.gpkg")

# GADM ADM_1 English name -> model Korean label
GADM_TO_KR = {
    "Busan": "부산시", "Chungcheongbuk-do": "충청북도", "Chungcheongnam-do": "충청남도",
    "Daegu": "대구시", "Daejeon": "대전시", "Gangwon-do": "강원도", "Gwangju": "광주시",
    "Gyeonggi-do": "경기도", "Gyeongsangbuk-do": "경상북도", "Gyeongsangnam-do": "경상남도",
    "Incheon": "인천시", "Jeju": "제주도", "Jeollabuk-do": "전라북도", "Jeollanam-do": "전라남도",
    "Sejong": "세종시", "Seoul": "서울시", "Ulsan": "울산시",
}

# Minimum voltage counted as inter-provincial BULK transfer capacity. 154 kV is local
# sub-transmission serving distribution, not bulk inter-regional transfer; including it
# overstates transfer capability (and summing every thermal rating already ignores N-1
# security, which further caps real NTC). Bulk transfer in Korea is the 765/345 kV
# backbone, so the default threshold is 345 kV. Set EPRG_MIN_KV to override (e.g. 0 to
# include all lines, 765000 for backbone-only) for the sensitivity reported in the paper.
MIN_VOLTAGE_V = int(os.environ.get("EPRG_MIN_KV", "345000"))


# per-circuit continuous thermal rating (MW) by nominal voltage (V)
def rating(voltage):
    v = int(float(voltage))
    if v >= 700000:      # 765 kV
        return 3500
    if v >= 300000:      # 345 / 354 kV
        return 700
    if v >= 200000:      # 250 kV (rare) — bucket near 345
        return 700
    if v >= 170000:      # 180 kV (rare)
        return 300
    return 180           # 154 / 145 kV


def n_circuits(circuits_field):
    try:
        c = float(circuits_field)
    except (ValueError, TypeError):
        return 1
    # OSM `circuits` here counts cables; 3 cables = 1 three-phase circuit.
    return max(1, round(c / 3.0))


def load_provinces():
    g = gpd.read_file(GADM, layer="ADM_ADM_1")[["NAME_1", "geometry"]]
    g["kr"] = g["NAME_1"].map(GADM_TO_KR)
    assert g["kr"].notna().all(), "unmapped GADM province"
    return g.to_crs(4326)


def assign_province(lon, lat, provinces, sindex, centroids):
    """Point-in-polygon with nearest-centroid fallback."""
    pt = Point(lon, lat)
    for idx in sindex.query(pt, predicate="intersects"):
        return provinces.iloc[idx]["kr"]
    # fallback: nearest province centroid
    best, bestd = None, 1e18
    for kr, (clon, clat) in centroids.items():
        d = (clon - lon) ** 2 + (clat - lat) ** 2
        if d < bestd:
            best, bestd = kr, d
    return best


def preflight():
    """Both inputs are third-party and not shipped with this package."""
    missing = []
    if not os.path.exists(BN):
        missing.append(
            f"  PyPSA-KR base network not found at:\n    {BN}\n"
            "  Clone https://github.com/RogerKwak/PyPSA-KR (MIT) and either place it at\n"
            "  that path or set EPRG_BASENET to data/base_network/all_lines_build_network.csv")
    if not os.path.exists(GADM):
        missing.append(
            f"  GADM Korea boundaries not found at:\n    {GADM}\n"
            "  Download gadm41_KOR.gpkg from https://gadm.org/download_country.html and\n"
            "  either place it at that path or set EPRG_GADM to it")
    if missing:
        sys.stderr.write(
            "derive_transmission.py needs two third-party inputs that this package does\n"
            "not redistribute. See DATA_LICENSE.md.\n\n" + "\n\n".join(missing) + "\n")
        raise SystemExit(1)


def main():
    preflight()
    provinces = load_provinces()
    sindex = provinces.sindex
    centroids = {r["kr"]: (r.geometry.centroid.x, r.geometry.centroid.y)
                 for _, r in provinces.iterrows()}

    # First pass: read every inter-provincial segment, tagged by whether it is bulk
    # (>= MIN_VOLTAGE_V) or sub-threshold (154 kV). Bulk corridors define transfer
    # capacity; sub-threshold ones are held in reserve as a CONNECTIVITY FLOOR for
    # embedded metros (Daejeon, Daegu, ...) that the backbone would otherwise strand.
    segments = []   # (key, mw, len_km, is_bulk)
    n_lines = n_cross = 0
    with open(BN, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            n_lines += 1
            try:
                p0 = assign_province(float(r["bus0_lon"]), float(r["bus0_lat"]),
                                     provinces, sindex, centroids)
                p1 = assign_province(float(r["bus1_lon"]), float(r["bus1_lat"]),
                                     provinces, sindex, centroids)
                v = int(float(r["voltage"]))
            except (ValueError, KeyError):
                continue
            if p0 == p1 or p0 is None or p1 is None:
                continue
            # Jeju is an island: mainland ties are HVDC only (added below), never AC.
            if "제주도" in (p0, p1):
                continue
            n_cross += 1
            mw = n_circuits(r["circuits"]) * rating(r["voltage"])
            try:
                ln = float(r["length"]) / 1000.0   # base-network length is METERS -> km
            except (ValueError, TypeError):
                ln = 0.0
            segments.append((tuple(sorted([p0, p1])), mw, ln, v >= MIN_VOLTAGE_V))

    corridor_mw, corridor_len, corridor_seg = {}, {}, {}

    def add(key, mw, ln):
        corridor_mw[key] = corridor_mw.get(key, 0) + mw
        corridor_len[key] = corridor_len.get(key, 0.0) + ln
        corridor_seg[key] = corridor_seg.get(key, 0) + 1

    # Bulk corridors.
    for key, mw, ln, is_bulk in segments:
        if is_bulk:
            add(key, mw, ln)
    # Connectivity floor: any province with no bulk corridor gets its sub-threshold ties.
    connected = {p for k in corridor_mw for p in k}
    for key, mw, ln, is_bulk in segments:
        if not is_bulk and (key[0] not in connected or key[1] not in connected):
            add(key, mw, ln)

    # Pure load-sink nodes. A province whose local generation is negligible against its load
    # (generation-to-peak ratio well below 1) imports through every one of its ties, so its
    # transfer limit is the sum of ALL its cross-boundary circuits at every voltage, not just the
    # bulk backbone. This is not the meshed inter-regional 154 kV that the bulk basis rightly
    # excludes elsewhere (where it partly cancels and adds no net transfer); for a sink, all flow
    # is unidirectional import. Seoul is the only such node in Korea (about 1 GW of generation
    # against an 8.5 GW peak, ratio 0.13). Counting its 154 kV feed raises Gyeonggi-Seoul from
    # 7,000 to 11,320 MW and reproduces the observed uncongested 2025 outturn, where Seoul does
    # not shed. Incheon (ratio 3.8, a net exporter) and every generating region stay bulk-only.
    LOAD_SINK_NODES = {"서울시"}
    for key, mw, ln, is_bulk in segments:
        if not is_bulk and (key[0] in LOAD_SINK_NODES or key[1] in LOAD_SINK_NODES):
            add(key, mw, ln)

    # Confirmed HVDC on top (DC, not in AC line set) [FACT-WEB]
    HVDC = {("경기도", "충청남도"): 3000, ("전라남도", "제주도"): 900}
    for k, mw in HVDC.items():
        key = tuple(sorted(k))
        corridor_mw[key] = corridor_mw.get(key, 0) + mw
        corridor_seg[key] = corridor_seg.get(key, 0) + 1
        corridor_len.setdefault(key, 100.0)

    rows = []
    for key in sorted(corridor_mw, key=lambda k: -corridor_mw[k]):
        segs = corridor_seg[key]
        avg_len = corridor_len[key] / segs if segs else 50.0
        rows.append((key[0], key[1], round(corridor_mw[key]), round(avg_len, 1), segs))

    out = os.path.join(ROOT, "results", "transmission_corridors_derived.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["prov_a", "prov_b", "capacity_mw", "avg_length_km", "n_segments"])
        w.writerows(rows)

    print(f"Scanned {n_lines} lines, {n_cross} inter-provincial segments -> "
          f"{len(rows)} corridors")
    print(f"Written {out}\n")
    print("Derived TRANSMISSION_LINKS (paste-ready):")
    print("TRANSMISSION_LINKS = [")
    for a, b, mw, ln, _ in rows:
        print(f"    ('{a}', '{b}', {mw}, {int(round(ln))}),")
    print("]")


if __name__ == "__main__":
    main()
