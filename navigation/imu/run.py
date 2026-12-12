"""IMU yönelimini canlı gösterir ve CSV'ye yazar (doğrulama için).

    python -m navigation.imu.run --sim                 # donanımsız: sentetik sallanma
    python -m navigation.imu.run --mpu6050             # Pi + MPU6050
    python -m navigation.imu.run --mpu6050 --csv imu_test.csv --seconds 60

Doğrulama adımları (Notion görevi "sabit ve hareketli durumda doğrula"):
1. SABİT: Sensörü masaya koy, 60 s kaydet. Beklenen: roll/pitch ~0 ± 1°, kayma < 1°/dk.
2. EĞİK: Bilinen bir açıyla (ör. 30° takoz / telefon açıölçer) eğ. Beklenen: ±2°.
3. HAREKETLİ: Elde salla, sonra masaya geri koy. Beklenen: birkaç saniyede başlangıç değerine döner.
Başlangıçta ilk 2 s hareketsiz kalmalı: jiroskop bias'ı bu sürede ölçülür.
"""
import argparse
import csv
import math
import time

from navigation.imu.orientation import ComplementaryFilter, ImuSample, estimate_gyro_bias

CALIB_S = 2.0


def sim_source(rate_hz=100):
    """Sentetik IMU: 2 s hareketsiz, sonra paraşüt altı gibi ±10° sallanma + gürültü + bias."""
    import random
    rng = random.Random(0)
    t0 = time.monotonic()
    i = 0
    while True:
        t = i / rate_hz
        amp = 0.0 if t < CALIB_S else math.radians(10)
        roll = amp * math.sin(2 * math.pi * 0.6 * t)
        droll = amp * 2 * math.pi * 0.6 * math.cos(2 * math.pi * 0.6 * t)
        yield ImuSample(t0 + t, rng.gauss(0, .01), math.sin(roll) + rng.gauss(0, .01),
                        math.cos(roll) + rng.gauss(0, .01),
                        math.degrees(droll) + 0.8 + rng.gauss(0, .2), -0.5 + rng.gauss(0, .2),
                        0.3 + rng.gauss(0, .2))
        i += 1
        time.sleep(max(0.0, t0 + i / rate_hz - time.monotonic()))


def hw_source(sensor, rate_hz=100):
    period = 1 / rate_hz
    nxt = time.monotonic()
    while True:
        yield sensor.read()
        nxt += period
        time.sleep(max(0.0, nxt - time.monotonic()))


def main():
    ap = argparse.ArgumentParser(description="IMU yönelim testi")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--sim", action="store_true")
    src.add_argument("--mpu6050", action="store_true")
    ap.add_argument("--csv", help="kayıt dosyası")
    ap.add_argument("--seconds", type=float, default=0, help="0 = Ctrl+C'ye kadar")
    args = ap.parse_args()

    if args.mpu6050:
        from navigation.imu.mpu6050 import MPU6050
        samples = hw_source(MPU6050())
    else:
        samples = sim_source()

    print(f"Kalibrasyon: {CALIB_S:.0f} s hareket ettirme...")
    calib, start = [], None
    for s in samples:
        start = start or s.t
        calib.append(s)
        if s.t - start >= CALIB_S:
            break
    bias = estimate_gyro_bias(calib)
    print(f"Jiro bias: {bias[0]:+.2f} {bias[1]:+.2f} {bias[2]:+.2f} °/s")

    filt = ComplementaryFilter(gyro_bias=bias)
    writer = f = None
    if args.csv:
        f = open(args.csv, "w", newline="", encoding="utf-8")
        writer = csv.writer(f)
        writer.writerow(["t", "ax", "ay", "az", "gx", "gy", "gz", "roll", "pitch", "yaw",
                         "yaw_source", "accel_trusted"])
    last_print = 0.0
    try:
        for s in samples:
            o = filt.update(s)
            if writer:
                writer.writerow([f"{s.t - start:.3f}", s.ax, s.ay, s.az, s.gx, s.gy, s.gz,
                                 f"{o.roll:.2f}", f"{o.pitch:.2f}", f"{o.yaw:.2f}",
                                 o.yaw_source, int(o.accel_trusted)])
            if s.t - last_print >= 0.1:
                last_print = s.t
                print(f"Roll: {o.roll:6.1f} deg | Pitch: {o.pitch:6.1f} deg | "
                      f"Yaw: {o.yaw:6.1f} deg ({o.yaw_source})", end="\r", flush=True)
            if args.seconds and s.t - start >= args.seconds + CALIB_S:
                break
    except KeyboardInterrupt:
        pass
    finally:
        print()
        if f:
            f.close()
            print(f"Kaydedildi: {args.csv}")


if __name__ == "__main__":
    main()
