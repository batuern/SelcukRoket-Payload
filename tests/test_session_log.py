"""Çalıştırma (depo kökünden): python -m pytest tests"""
import csv
import json
import os
import threading

import pytest

from ground_station.session_logging.session_log import SessionLog, new_session_dir


def read(log, name):
    with open(os.path.join(log.dir, name), encoding="utf-8") as f:
        return f.read()


def rows(log):
    with open(os.path.join(log.dir, "telemetry.csv"), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_required_columns_and_missing_values_stay_empty(tmp_path):
    log = SessionLog(str(tmp_path / "yok" / "logs"))
    log.row("2026-12-01T10:00:00.000", {"seq": 1, "altitude": 450.0, "bilinmeyen": 5})
    log.close()
    (row,) = rows(log)
    for column in ("timestamp", "latitude", "longitude", "altitude", "roll", "pitch",
                   "lidar", "landing_score"):
        assert column in row
    assert row["timestamp"] and row["altitude"] == "450.0"
    assert row["latitude"] == "" and row["landing_score"] == "" and row["landing_status"] == ""


def test_data_is_on_disk_before_close(tmp_path):
    """Program çökse bile son paket dosyada olmalı."""
    log = SessionLog(str(tmp_path))
    log.raw("t", b"\xaa\x55\x01", True)
    log.raw("t", b"\xff", False)
    log.row("t", {"seq": 7})
    log.flush()
    log.event("INFO", "deneme")
    assert rows(log)[0]["seq"] == "7"
    assert read(log, "raw.log") == "t\tOK\taa 55 01\nt\tBAD\tff\n"
    assert "deneme" in read(log, "events.log")
    log.close({"valid_packets": 1})
    assert json.loads(read(log, "session.json"))["valid_packets"] == 1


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
    assert real.closed and log._raw.closed and log._events.closed

