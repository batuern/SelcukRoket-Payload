"""Simülatörün ürettiği paketler protokole uyuyor mu? (referans decoder ile)"""
import random
import struct

from common.protocol import packet as proto
from ground_station.tools.telemetry_sim import steps


def run(hatali):
    return list(steps(hatali, rng=random.Random(1)))


def test_normal_flight_is_all_valid():
    raws = [raw for out, _ in run(False) for raw in out]
    frames = [proto.decode(raw) for raw in raws]
    assert [f["seq"] for f in frames] == list(range(len(frames)))   # bütün tipler ortak sayaç
    times = [f["t_ms"] for f in frames]
    assert times == sorted(times)
    states = [struct.unpack(proto.TELEMETRY_FMT, f["payload"])[0]
              for f in frames if f["type"] == proto.TYPE_TELEMETRY]
    assert list(dict.fromkeys(states)) == [0, 1, 2, 3, 4, 5]
    events = [f["payload"][0] for f in frames if f["type"] == proto.TYPE_EVENT]
    assert events == [1, 2, 3, 4, 5]


def test_normal_flight_has_no_error_flags():
    """--hatali olmadan IMU_OK ve GNSS_OK hep 1, LiDAR hiç 0xFFFE/0xFFFF değil."""
    for out, _ in run(False):
        for raw in out:
            f = proto.decode(raw)
            if f["type"] == proto.TYPE_TELEMETRY:
                v = struct.unpack(proto.TELEMETRY_FMT, f["payload"])
                assert v[16] & 0b11 == 0b11 and v[13] not in (proto.INVALID_U16, proto.LIDAR_OUT_OF_RANGE)


def test_error_scenarios_are_present():
    all_steps = run(True)
    broken = lost_lidar = lost_gnss = out_of_range = imu_bad = 0
    for out, _ in all_steps:
        for raw in out:
            try:
                f = proto.decode(raw)
            except ValueError:
                broken += 1
                continue
            if f["type"] == proto.TYPE_TELEMETRY:
                v = struct.unpack(proto.TELEMETRY_FMT, f["payload"])
                lost_lidar += v[13] == proto.INVALID_U16
                lost_gnss += not v[16] & proto.FLAG_GNSS_OK
                out_of_range += v[13] == proto.LIDAR_OUT_OF_RANGE
                imu_bad += not v[16] & proto.FLAG_IMU_OK
    assert broken >= 5
    assert 28 <= lost_lidar <= 30 and 28 <= lost_gnss <= 30
    assert 28 <= out_of_range <= 30 and 19 <= imu_bad <= 20     # ±1: bozuk paket denk gelebilir
    assert all_steps[300][1] == 30                                  # 3 sn sessizlik
    assert all(all_steps[i][0] == [] for i in range(350, 355))      # 5 adım kayıp
