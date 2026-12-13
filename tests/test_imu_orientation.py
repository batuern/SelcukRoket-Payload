"""Çalıştırma (depo kökünden): python -m pytest tests/test_imu_orientation.py

Gerçekçi test: dönüş matrisiyle simüle edilen bir gövde, ondan üretilen ivme/jiro okumaları.
"""
import math
import random
import struct

import pytest

from navigation.imu.mpu6050 import decode_raw
from navigation.imu.orientation import (ComplementaryFilter, ImuSample, accel_angles,
                                        estimate_gyro_bias, tilt_compensated_heading,
                                        yaw_for_packet)


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _step(w, dt):
    th = math.sqrt(sum(x * x for x in w)) * dt
    if th < 1e-12:
        return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    k = [x * dt / th for x in w]
    kk = [[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]]
    k2 = _mul(kk, kk)
    return [[(i == j) + math.sin(th) * kk[i][j] + (1 - math.cos(th)) * k2[i][j]
             for j in range(3)] for i in range(3)]


def simulate(wfun, seconds=5.0, rate=100, bias=(0, 0, 0), noise_g=0.0, noise_dps=0.0,
             extra_acc=None, mag=False, start=None, seed=0):
    """Dönüş matrisli gövde. wfun(t) -> gövde açısal hızı (rad/s).
    Dönüş: [(örnek, gerçek_roll, gerçek_pitch, gerçek_yaw)]"""
    rng = random.Random(seed)
    r = start or [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    out = []
    dt = 1 / rate
    for i in range(int(seconds * rate)):
        t = i * dt
        w = wfun(t)
        up = [r[2][0], r[2][1], r[2][2]]                  # R^T·z: ivmeölçer (durağan)
        acc = list(up)
        if extra_acc:
            acc = [a + e for a, e in zip(acc, extra_acc(t))]
        north = [r[0][0], r[0][1], r[0][2]]               # R^T·x: manyetik kuzey (yatay)
        roll, pitch = accel_angles(*up)
        yaw = math.degrees(math.atan2(r[1][0], r[0][0])) % 360
        s = ImuSample(t, *(a + rng.gauss(0, noise_g) if noise_g else a for a in acc),
                      *(math.degrees(x) + b + (rng.gauss(0, noise_dps) if noise_dps else 0)
                        for x, b in zip(w, bias)),
                      *(north if mag else (None, None, None)))
        out.append((s, roll, pitch, yaw))
        r = _mul(r, _step(w, dt))
    return out


def angdiff(a, b):
    return abs((a - b + 180) % 360 - 180)


def run(data, **kw):
    f = ComplementaryFilter(**kw)
    return [(f.update(s), r, p, y) for s, r, p, y in data]


def test_accel_angles_static():
    assert accel_angles(0, 0, 1) == pytest.approx((0, 0))
    r, p = accel_angles(0, math.sin(math.radians(30)), math.cos(math.radians(30)))
    assert r == pytest.approx(30)
    r, p = accel_angles(-math.sin(math.radians(20)), 0, math.cos(math.radians(20)))
    assert p == pytest.approx(20)


def test_static_with_bias_and_noise_no_drift():
    """Masada sabit (sabit doğrulama adımı): bias kalibre edilince 60 s'de kayma yok."""
    data = simulate(lambda t: (0, 0, 0), seconds=60, bias=(0.8, -0.5, 0.3),
                    noise_g=0.01, noise_dps=0.2)
    bias = estimate_gyro_bias([s for s, *_ in data[:200]])
    assert bias == pytest.approx((0.8, -0.5, 0.3), abs=0.05)
    res = run(data, gyro_bias=bias)
    last = res[-1][0]
    assert abs(last.roll) < 1 and abs(last.pitch) < 1
    assert last.yaw_source == "gyro"
    assert angdiff(last.yaw, 0) < 1.0                 # 60 s'de < 1° yaw kayması


def test_without_bias_calibration_yaw_drifts():
    data = simulate(lambda t: (0, 0, 0), seconds=60, bias=(0, 0, 0.3))
    assert angdiff(run(data)[-1][0].yaw, 0) > 15     # 0.3 °/s × 60 s = 18°


def test_tracks_parachute_swing():
    """Hareketli doğrulama: iki eksende ±10-15° sarkaç salınımı + yavaş dönüş, gürültülü."""
    data = simulate(lambda t: (0.25 * math.sin(2 * math.pi * 0.6 * t),
                               0.2 * math.cos(2 * math.pi * 0.45 * t), 0.3),
                    seconds=20, noise_g=0.01, noise_dps=0.2)
    res = run(data)
    worst = max(max(angdiff(o.roll, r), abs(o.pitch - p)) for o, r, p, _ in res[100:])
    assert worst < 2.0


def test_shock_rejected():
    """Paraşüt açılma şoku (3 g, 0.3 s): ivmeölçere güvenilmez, açı bozulmaz."""
    def shock(t):
        return (0.0, 1.5, 2.0) if 5.0 <= t < 5.3 else (0.0, 0.0, 0.0)
    data = simulate(lambda t: (0, 0, 0), seconds=8, extra_acc=shock)
    res = run(data)
    during = [o for o, *_ in res if 5.0 <= o.t < 5.3]
    assert all(not o.accel_trusted for o in during)
    assert max(abs(o.roll) for o, *_ in res) < 0.5
    # güven kapısı olmasa açı belirgin bozulurdu
    loose = run(data, g_tolerance=10)
    assert max(abs(o.roll) for o, *_ in loose) > 5


def test_magnetometer_gives_absolute_yaw():
    start = _step((0, 0, math.radians(120)), 1.0)          # 120° yaw
    data = simulate(lambda t: (0.1 * math.sin(t), 0.1 * math.cos(t), 0), seconds=10,
                    mag=True, start=start, bias=(0, 0, 0.5))
    res = run(data)
    o, _, _, true_yaw = res[-1]
    assert o.yaw_source == "mag"
    assert angdiff(o.yaw, true_yaw) < 3


def test_tilt_compensated_heading_flat():
    assert tilt_compensated_heading(1, 0, 0, 0, 0) == pytest.approx(0)
    assert tilt_compensated_heading(0, -1, 0, 0, 0) == pytest.approx(90)


def test_data_gap_reinitializes():
    f = ComplementaryFilter()
    f.update(ImuSample(0.0, 0, 0, 1, 0, 0, 0))
    f.update(ImuSample(0.01, 0, 0, 1, 50, 0, 0))
    o = f.update(ImuSample(5.0, 0, math.sin(math.radians(20)), math.cos(math.radians(20)), 0, 0, 0))
    assert o.roll == pytest.approx(20)                     # 5 s boşluk: ivmeölçerle yeniden başla


def test_roll_wraparound_near_180():
    f = ComplementaryFilter()
    a = math.radians(179)
    f.update(ImuSample(0, 0, math.sin(a), math.cos(a), 0, 0, 0))
    b = math.radians(-179)
    o = f.update(ImuSample(0.01, 0, math.sin(b), math.cos(b), 0, 0, 0))
    assert angdiff(o.roll, 179) < 1                        # 358° değil, ~0.04° düzeltme


def test_mpu6050_decode():
    raw = struct.pack(">hhhhhhh", 0, 0, 4096, 0, 328, -328, 0)
    ax, ay, az, gx, gy, gz = decode_raw(raw, 4096.0, 32.8)
    assert (ax, ay, az) == (0, 0, 1.0)
    assert gx == pytest.approx(10.0) and gy == pytest.approx(-10.0)


def test_yaw_for_packet_fits_i16():
    assert yaw_for_packet(0) == 0 and yaw_for_packet(90) == 90
    assert yaw_for_packet(270) == -90 and yaw_for_packet(359.9) == pytest.approx(-0.1)
    assert yaw_for_packet(180) == -180
    for y in range(0, 360, 7):
        assert -32768 <= round(yaw_for_packet(y) * 100) <= 32767
