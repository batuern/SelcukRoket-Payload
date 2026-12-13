"""Saha testi araçları: gözlem karşılaştırma ve koordinat doğrulama.
Çalıştırma: python -m pytest tests/test_field_test.py"""
import csv
import os

from navigation.field_test import coords, observations
from navigation.field_test.run import main
from navigation.gnss.nmea import EARTH_R_M

import math

LAT0, LON0 = 38.0247, 32.5069


def shift(lat, lon, east, north):
    return (lat + math.degrees(north / EARTH_R_M),
            lon + math.degrees(east / (EARTH_R_M * math.cos(math.radians(lat)))))


def write(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def make_log(d, chosen="A", status="OK", lat=LAT0, lon=LON0):
    os.makedirs(d, exist_ok=True)
    zcols = ["t", "zone", "flatness", "obstacle", "slope_deg", "free_area", "sensor_confidence",
             "east_m", "north_m", "score", "label", "raw_score", "vetoed_by"]
    write(os.path.join(d, "zones.csv"), zcols, [
        [1.0, "A", 0.9, "NO", 3, "HIGH", 90, 0, 0, 88, "SAFE", 88, ""],
        [1.0, "B", 0.6, "YES", 9, "LOW", 80, 6, 0, 0, "UNSAFE", 30, "obstacle_free"],
        [1.0, "C", 0.9, "NO", 4, "HIGH", 90, -6, 0, 85, "SAFE", 85, ""],
        [2.0, "A", 0.9, "NO", 3, "HIGH", 90, 0, 0, 90, "SAFE", 90, ""],
        [2.0, "B", 0.6, "YES", 9, "LOW", 80, 6, 0, 0, "UNSAFE", 30, "obstacle_free"],
        [2.0, "C", 0.9, "NO", 4, "HIGH", 90, -6, 0, 86, "SAFE", 86, ""],
    ])
    dcols = ["t", "status", "zone", "score", "label", "latitude", "longitude", "coordinate_source", "reasons"]
    write(os.path.join(d, "decisions.csv"), dcols, [
        [1.0, status, chosen, 88, "SAFE", f"{lat:.7f}", f"{lon:.7f}", "zone", ""],
        [2.0, status, chosen, 90, "SAFE", f"{lat:.7f}", f"{lon:.7f}", "zone", ""],
    ])


def test_form_has_all_zones(tmp_path):
    p = str(tmp_path / "gozlem.csv")
    observations.write_form(p)
    with open(p, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [r["zone"] for r in rows] == list("ABCDEFGHI")


def test_correct_selection_and_agreement(tmp_path):
    d = str(tmp_path / "log")
    make_log(d)
    obs = str(tmp_path / "gozlem.csv")
    write(obs, observations.FORM_COLS, [["A", "E", "H", "3", ""], ["B", "H", "E", "", "taş"],
                                        ["C", "e", "h", "", ""]])
    dec = observations.last_decision(os.path.join(d, "decisions.csv"))
    labels = observations.zone_labels_at(os.path.join(d, "zones.csv"), float(dec["t"]))
    rep = observations.compare(dec, labels, observations.read_observations(obs))
    assert rep["agreement"] == 1.0 and not rep["wrong_selection"] and "DOĞRU" in rep["selection"]
    assert labels["A"] == ("SAFE", 90.0)          # t=2 anındaki etiket


def test_wrong_selection_and_dangerous_error_are_flagged(tmp_path):
    d = str(tmp_path / "log")
    make_log(d, chosen="C")
    obs = str(tmp_path / "gozlem.csv")
    write(obs, observations.FORM_COLS, [["A", "E", "H", "", ""], ["B", "H", "E", "", ""],
                                        ["C", "H", "E", "", "çalı var"]])
    dec = observations.last_decision(os.path.join(d, "decisions.csv"))
    rep = observations.compare(dec, observations.zone_labels_at(os.path.join(d, "zones.csv"), 2.0),
                               observations.read_observations(obs))
    assert rep["wrong_selection"] and rep["dangerous"] == ["C"]
    assert "TEHLİKELİ" in observations.format_report(rep)


def test_coordinate_error_measured(tmp_path):
    d = str(tmp_path / "log")
    lat, lon = shift(LAT0, LON0, 3.0, 4.0)        # karar referanstan 5 m uzakta
    make_log(d, lat=lat, lon=lon)
    ref = str(tmp_path / "ref.csv")
    write(ref, ["zone", "latitude", "longitude"], [["A", LAT0, LON0], ["A", LAT0, LON0]])
    res = coords.check_decisions(os.path.join(d, "decisions.csv"), coords.read_reference(ref))
    assert len(res) == 2 and abs(res[0]["error_m"] - 5.0) < 0.05 and res[0]["ok"]
    assert abs(res[0]["east_m"] - 3.0) < 0.05 and abs(res[0]["north_m"] - 4.0) < 0.05
    far = coords.check(*shift(LAT0, LON0, 0.0, 12.0), LAT0, LON0)
    assert not far["ok"]


def test_cli_all_writes_report(tmp_path, capsys):
    d = str(tmp_path / "log")
    make_log(d)
    obs, ref, out = str(tmp_path / "g.csv"), str(tmp_path / "r.csv"), str(tmp_path / "rapor.txt")
    write(obs, observations.FORM_COLS, [["A", "E", "H", "", ""]])
    write(ref, ["zone", "latitude", "longitude"], [["A", LAT0, LON0]])
    assert main(["all", d, obs, ref, "--out", out]) == 0
    text = open(out, encoding="utf-8").read()
    assert "GÖZLEM KARŞILAŞTIRMASI" in text and "KOORDİNAT DOĞRULAMA" in text
