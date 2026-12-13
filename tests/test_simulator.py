"""Simülatörün ürettiği paketler protokole uyuyor mu? (referans decoder ile)"""
import random
import struct

from common.protocol import packet as proto
from ground_station.tools import telemetry_sim as sim
from ground_station.tools.telemetry_sim import steps

STATE, ALT, LIDAR, FLAGS = 0, 3, 13, 16      # TELEMETRY_FMT içindeki sıra


def run(hatali):
    return list(steps(hatali, rng=random.Random(1)))


def telemetry(all_steps):
    """[(t_ms, değerler), ...] sadece geçerli TELEMETRY paketleri."""
    rows = []
    for out, _ in all_steps:
        for raw in out:
            try:
                f = proto.decode(raw)
            except ValueError:
                continue
            if f["type"] == proto.TYPE_TELEMETRY:
                rows.append((f["t_ms"], struct.unpack(proto.TELEMETRY_FMT, f["payload"])))
    return rows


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


def test_ramp_is_half_hz_and_flight_is_five_hz():
    """A6: Aviyonik telsiz raporu. Rampada (IDLE/ARMED) 2 sn'de bir, uçuşta 0.2 sn'de bir paket."""
    rows = telemetry(run(False))
    ramp = [t for t, v in rows if v[STATE] in (0, 1)]
    flight = [t for t, v in rows if v[STATE] in (2, 3, 4)]
    assert {b - a for a, b in zip(ramp, ramp[1:])} == {2000}
    assert {b - a for a, b in zip(flight, flight[1:])} == {200}


def test_apogee_7000_m_then_two_seconds_free_fall():
    rows = telemetry(run(False))
    top = max(v[ALT] for _, v in rows) / 100 - sim.GROUND_M
    assert 6990 <= top <= 7000
    apogee = [t for t, v in rows if v[STATE] == 3]
    assert apogee[-1] - apogee[0] == 1800               # 2 sn = 10 paket (0.2 sn arayla)
    landed = [t for t, v in rows if v[STATE] == 5]
    descent_s = (landed[0] - apogee[-1]) / 1000
    assert 7000 / 16.5 < descent_s < 7000 / 13.5        # ~15 m/s


def test_normal_flight_has_no_error_flags():
    """--hatali olmadan IMU_OK ve GNSS_OK hep 1, LiDAR hiç arızalı değil.
    200 m'nin üstünde menzil dışı (0xFFFE), altında ölçüm var."""
    for _, v in telemetry(run(False)):
        assert v[FLAGS] & 0b11 == 0b11 and v[LIDAR] != proto.INVALID_U16
        height = v[ALT] / 100 - sim.GROUND_M
        if height > sim.LIDAR_MAX_M + 1:
            assert v[LIDAR] == proto.LIDAR_OUT_OF_RANGE
        elif height < sim.LIDAR_MAX_M - 1:
            assert v[LIDAR] != proto.LIDAR_OUT_OF_RANGE


def test_error_scenarios_are_present():
    all_steps = run(True)
    broken = sum(1 for out, _ in all_steps for raw in out if not _valid(raw))
    rows = telemetry(all_steps)
    lost_lidar = sum(v[LIDAR] == proto.INVALID_U16 for _, v in rows)
    lost_gnss = sum(not v[FLAGS] & proto.FLAG_GNSS_OK for _, v in rows)
    imu_bad = sum(not v[FLAGS] & proto.FLAG_IMU_OK for _, v in rows)
    assert broken >= 5
    assert 14 <= lost_lidar <= 15 and 14 <= lost_gnss <= 15   # 3 sn × 5 Hz (±1: bozuk paket)
    assert 9 <= imu_bad <= 10                                 # 2 sn × 5 Hz
    waits = [wait for _, wait in all_steps]
    assert 10.0 in waits                                      # rampada 10 sn sessizlik
    assert any(abs(w - 3.2) < 1e-6 for w in waits)            # uçuşta 0.2 + 3 sn sessizlik
    assert sum(1 for out, _ in all_steps if out == []) == 5   # 5 paket kayıp


def _valid(raw):
    try:
        proto.decode(raw)
        return True
    except ValueError:
        return False
