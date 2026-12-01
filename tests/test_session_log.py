"""Çalıştırma (depo kökünden): python -m pytest tests"""
import csv
import json
import os
import sys
import threading

import pytest

from ground_station.session_logging import match_camera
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


def test_camera_match(tmp_path, monkeypatch, capsys):
    log = SessionLog(str(tmp_path / "logs"))
    for seq, frame in [(1, 1), (2, 1), (3, 3), (4, 0)]:
        log.row("t", {"seq": seq, "frame": frame, "landing_score": 80})
    log.row("t", {"seq": 5})                       # kamera yokken frame boş
    log.close()
    images = tmp_path / "kamera"
    images.mkdir()
    for n in (1, 2, 3):
        (images / f"frame_{n:05d}.png").write_bytes(b"")
    monkeypatch.setattr(sys, "argv", ["x", log.dir, str(images)])
    assert match_camera.main() == 0
    with open(os.path.join(log.dir, "camera_match.csv"), encoding="utf-8") as f:
        result = [(r["frame"], r["match"], r["seq"]) for r in csv.DictReader(f)]
    assert result == [("1", "tam", "1"), ("2", "yaklaşık", "2"), ("3", "tam", "3")]
    assert "geri gitti" in capsys.readouterr().out
