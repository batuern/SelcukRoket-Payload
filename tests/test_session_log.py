"""Çalıştırma (depo kökünden): python -m pytest tests"""
import csv
import json
import os
import re
import threading

import pytest

from ground_station.session_logging.session_log import (CSV_COLUMNS, SessionLog,
                                                        new_session_dir)

PLAN_COLUMNS = ["timestamp", "latitude", "longitude", "altitude", "roll", "pitch", "yaw",
                "lidar_distance", "flatness", "slope", "obstacle",
                "landing_zone", "landing_score", "landing_status",
                "lidar_status", "imu_status", "gnss_status", "comm_status"]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_file_names_carry_session_start_time(tmp_path):
    log = SessionLog(str(tmp_path))
    log.close()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d", log.name)
    assert sorted(os.listdir(log.dir)) == sorted(
        [f"telemetry_{log.name}.csv", f"events_{log.name}.csv",
         f"raw_{log.name}.log", f"session_{log.name}.json"])


def test_plan_columns_first_and_missing_values_stay_empty(tmp_path):
    log = SessionLog(str(tmp_path / "yok" / "logs"))
    log.row("2026-12-01T10:00:00.000", {"seq": 1, "altitude": 450.0, "bilinmeyen": 5})
    log.close()
    assert CSV_COLUMNS[:len(PLAN_COLUMNS)] == PLAN_COLUMNS
    assert "frame" not in CSV_COLUMNS                     # kamera yok
    (row,) = rows(log.telemetry_path)
    assert row["timestamp"] and row["altitude"] == "450.0" and "bilinmeyen" not in row
    assert all(row[c] == "" for c in ("latitude", "flatness", "landing_score", "landing_status"))


def test_event_log_is_csv_and_quotes_commas(tmp_path):
    log = SessionLog(str(tmp_path))
    log.event("ERROR", "LIDAR", "LIDAR_LOST", "500 ms veri yok")
    log.event("ERROR", "PARSER", "INVALID_PACKET", "CRC hatalı, 52 bayt: aa 55, 01")
    assert read(log.events_path).splitlines()[0] == "timestamp,level,source,event,detail"
    events = rows(log.events_path)                        # close'dan ÖNCE diskte olmalı
    assert [(e["level"], e["source"], e["event"]) for e in events] == [
        ("ERROR", "LIDAR", "LIDAR_LOST"), ("ERROR", "PARSER", "INVALID_PACKET")]
    assert events[1]["detail"] == "CRC hatalı, 52 bayt: aa 55, 01" and events[0]["timestamp"]
    log.close()


def test_data_is_on_disk_before_close(tmp_path):
    """Program çökse bile son paket dosyada olmalı."""
    log = SessionLog(str(tmp_path))
    log.raw("t", b"\xaa\x55\x01", True)
    log.raw("t", b"\xff", False)
    log.row("t", {"seq": 7})
    log.flush()
    log.event("INFO", "APP", "TEST", "deneme")
    assert rows(log.telemetry_path)[0]["seq"] == "7"
    assert read(log.raw_path) == "t\tOK\taa 55 01\nt\tBAD\tff\n"
    assert "deneme" in read(log.events_path)
    log.close({"valid_packets": 1})
    assert json.loads(read(log.meta_path))["valid_packets"] == 1


def test_existing_session_is_never_overwritten(tmp_path):
    dirs = []

    def work():
        for _ in range(5):
            dirs.append(new_session_dir(str(tmp_path)))
    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(dirs) == 40 and len(set(dirs)) == 40


def test_file_in_the_way_raises_oserror(tmp_path):
    (tmp_path / "logs").write_text("")
    with pytest.raises(OSError):
        new_session_dir(str(tmp_path / "logs"))


def test_close_on_full_disk_closes_the_other_files(tmp_path):
    log = SessionLog(str(tmp_path))
    real = log._csv_file

    class Full:
        def flush(self):
            raise OSError(28, "disk dolu")

        def close(self):
            real.close()
    log._csv_file = Full()
    with pytest.raises(OSError):
        log.close()
    assert real.closed and log._raw.closed and log._events_file.closed

