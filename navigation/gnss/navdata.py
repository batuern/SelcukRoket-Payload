"""NavData: IMU yönelimi + GNSS konumu, zaman damgası eşleştirilmiş tek yapı.

Notion görevi "GNSS verisi ve sensör füzyonu" çıktısı:
    NavData { timestamp, latitude, longitude, altitude, roll, pitch, yaw, gnss_fix }

Zaman eşleştirme:
- IMU ~100 Hz, GNSS 1-10 Hz gelir; ikisi de aynı monoton saatle (time.monotonic) damgalanır.
- NavData istenen t anında üretilir: yönelim, t'yi çevreleyen iki IMU örneği arasında
  doğrusal (açı sarmalı) interpolasyonla; konum, t'den önceki en son GEÇERLİ GNSS fix'inden.
- GNSS fix'i MAX_AGE_S'den eskiyse gnss_fix=False ve konum alanları None olur (eski konum
  "güncel" gibi gösterilmez).
"""
from collections import deque
from dataclasses import dataclass

from navigation.gnss.nmea import MAX_AGE_S

IMU_BUFFER = 400            # 100 Hz'de 4 s


@dataclass(frozen=True)
class NavData:
    timestamp: float
    latitude: float | None
    longitude: float | None
    altitude: float | None
    roll: float | None
    pitch: float | None
    yaw: float | None
    gnss_fix: bool
    gnss_age_s: float | None = None
    yaw_source: str | None = None       # "mag" mutlak, "gyro" kayar
    num_sv: int | None = None
    hdop: float | None = None


def _lerp_angle(a, b, w):
    d = (b - a + 180.0) % 360.0 - 180.0
    return a + w * d


class NavFuser:
    def __init__(self, max_age_s=MAX_AGE_S):
        self.max_age = max_age_s
        self._imu = deque(maxlen=IMU_BUFFER)     # Orientation nesneleri (t artan)
        self._gnss = deque(maxlen=50)            # sadece geçerli GnssFix'ler

    def add_orientation(self, o):
        if self._imu and o.t <= self._imu[-1].t:
            return                               # zaman geri gitti / tekrar: at
        self._imu.append(o)

    def add_fix(self, fix):
        if fix.valid:
            self._gnss.append(fix)

    def _orientation_at(self, t):
        if not self._imu or t < self._imu[0].t:
            return None
        last = self._imu[-1]
        if t >= last.t:
            return (last.roll, last.pitch, last.yaw, last.yaw_source) if t - last.t <= 0.1 else None
        prev = self._imu[0]
        for o in self._imu:
            if o.t >= t:
                w = (t - prev.t) / (o.t - prev.t) if o.t > prev.t else 0.0
                return (_lerp_angle(prev.roll, o.roll, w), prev.pitch + w * (o.pitch - prev.pitch),
                        _lerp_angle(prev.yaw, o.yaw, w) % 360.0, o.yaw_source)
            prev = o
        return None

    def at(self, t):
        ori = self._orientation_at(t)
        fix = next((f for f in reversed(self._gnss) if f.t <= t), None)
        age = t - fix.t if fix else None
        fresh = fix is not None and age <= self.max_age
        return NavData(
            timestamp=t,
            latitude=fix.latitude if fresh else None,
            longitude=fix.longitude if fresh else None,
            altitude=fix.altitude if fresh else None,
            roll=ori[0] if ori else None,
            pitch=ori[1] if ori else None,
            yaw=ori[2] if ori else None,
            gnss_fix=fresh,
            gnss_age_s=age,
            yaw_source=ori[3] if ori else None,
            num_sv=fix.num_sv if fresh else None,
            hdop=fix.hdop if fresh else None,
        )

    def latest(self):
        """En son IMU örneği anındaki NavData (canlı kullanım)."""
        return self.at(self._imu[-1].t) if self._imu else None
