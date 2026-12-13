"""Seçilen bölgenin GNSS koordinatını sahada doğrulama.

Görev yükü seçilen bölgenin koordinatını (decisions.csv: latitude, longitude) verir. Sahada o
bölgenin ortasına gidilir ve referans nokta ölçülür (telefon GNSS'i ya da el GPS'i, birkaç
ölçümün ortalaması). Aradaki mesafe raporlanır.

Kabul ölçütü (öneri): hata <= bölge yarı genişliği (3 m) + iki GNSS'in belirsizliği.
SAM-M10Q ~2.5 m CEP, telefon ~3-5 m -> varsayılan tolerans 3 + 5 = 8 m.
"""
import csv
import math

from navigation.gnss.nmea import distance_m, offset_m

ZONE_HALF_M = 3.0
DEFAULT_TOL_M = 8.0


def check(lat, lon, ref_lat, ref_lon, tol_m=DEFAULT_TOL_M):
    """Tek nokta: {error_m, east_m, north_m, ok}. east/north = referansa göre ölçülen hata yönü."""
    err = distance_m(lat, lon, ref_lat, ref_lon)
    east, north = offset_m(ref_lat, ref_lon, lat, lon)
    return {"error_m": err, "east_m": east, "north_m": north, "ok": err <= tol_m}


def read_reference(path):
    """Referans ölçüm CSV'si: zone, latitude, longitude (bir bölge için birden çok satır olabilir;
    ortalaması alınır). {zone: (lat, lon, n)}"""
    acc = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            z = (r.get("zone") or "").strip().upper()
            try:
                lat, lon = float(r["latitude"]), float(r["longitude"])
            except (KeyError, TypeError, ValueError):
                continue
            s = acc.setdefault(z, [0.0, 0.0, 0])
            s[0] += lat
            s[1] += lon
            s[2] += 1
    return {z: (s[0] / s[2], s[1] / s[2], s[2]) for z, s in acc.items() if s[2]}


def check_decisions(decisions_csv, reference, tol_m=DEFAULT_TOL_M):
    """decisions.csv'deki koordinatlı her kararı, aynı bölgenin referansıyla karşılaştırır."""
    out = []
    with open(decisions_csv, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            z = r.get("zone") or ""
            if not z or not r.get("latitude") or z not in reference:
                continue
            ref = reference[z]
            c = check(float(r["latitude"]), float(r["longitude"]), ref[0], ref[1], tol_m)
            c.update({"t": float(r["t"]) if r.get("t") else None, "zone": z,
                      "source": r.get("coordinate_source") or ""})
            out.append(c)
    return out


def summarize(results):
    if not results:
        return {"n": 0}
    errs = sorted(r["error_m"] for r in results)
    n = len(errs)
    return {"n": n, "mean_m": sum(errs) / n, "median_m": errs[n // 2],
            "p95_m": errs[min(n - 1, math.ceil(0.95 * n) - 1)], "max_m": errs[-1],
            "ok_rate": sum(r["ok"] for r in results) / n}


def format_report(results, tol_m=DEFAULT_TOL_M):
    s = summarize(results)
    if not s["n"]:
        return "Koordinatlı karar ya da eşleşen referans yok."
    lines = ["SAHA TESTİ - KOORDİNAT DOĞRULAMA", f"Tolerans: {tol_m:.1f} m", ""]
    last = results[-1]
    lines.append(f"Son karar: bölge {last['zone']}, hata {last['error_m']:.1f} m "
                 f"(doğu {last['east_m']:+.1f}, kuzey {last['north_m']:+.1f}) "
                 f"-> {'TAMAM' if last['ok'] else 'TOLERANS DIŞI'}")
    lines.append(f"Tüm kararlar ({s['n']}): ortalama {s['mean_m']:.1f} m, medyan {s['median_m']:.1f} m, "
                 f"%95 {s['p95_m']:.1f} m, en kötü {s['max_m']:.1f} m, tolerans içinde %{s['ok_rate'] * 100:.0f}")
    if any(r["source"] == "payload" for r in results):
        lines.append("Not: bazı kararlarda bölge ofseti yoktu, görev yükü konumu kullanıldı.")
    return "\n".join(lines)
