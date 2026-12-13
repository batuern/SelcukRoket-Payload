"""Uçtan uca demo: IMU (complementary filtre) + GNSS (NMEA) + Halime'nin bölgeleri -> BEST LANDING ZONE.
Donanım gerekmez; sentetik paraşüt salınımı ve NMEA üretir. Ara Kontrol'de gösterilebilir.

    python -m navigation.landing_zone.pipeline_demo
"""
import math

from navigation.gnss.navdata import NavFuser
from navigation.gnss.nmea import NmeaStream, with_checksum
from navigation.imu.orientation import ComplementaryFilter, ImuSample
from navigation.landing_zone.demo import EXAMPLE
from navigation.landing_zone.fusion import LandingDecider
from navigation.landing_zone.terrain import TerrainResult

OFFSETS = {"A": (3.0, -2.0), "B": (-4.0, 5.0), "C": (6.0, 6.0)}


def nmea_at(i):
    lat_min = 1.4820 + i * 0.00002            # yavaş kuzeye sürüklenme
    body = f"GNGGA,1235{19 + i:02d}.00,3801.{int(lat_min * 10000) % 10000:04d},N,03230.4140,E,1,09,0.9,1030.0,M,36.0,M,,"
    return with_checksum(body)


def main():
    filt, fuser, gnss = ComplementaryFilter(), NavFuser(), NmeaStream()
    zones = [TerrainResult.from_dict({**z, "east_m": OFFSETS[z["zone"]][0],
                                      "north_m": OFFSETS[z["zone"]][1]}) for z in EXAMPLE]
    decider = LandingDecider()
    for k in range(500):                      # 5 s, 100 Hz
        t = k / 100
        amp = math.radians(35 if 2.0 <= t < 2.6 else 8)      # 2.0-2.6 s: sert salınım
        roll = amp * math.sin(2 * math.pi * 0.6 * t)
        droll = amp * 2 * math.pi * 0.6 * math.cos(2 * math.pi * 0.6 * t)
        fuser.add_orientation(filt.update(ImuSample(t, 0.0, math.sin(roll), math.cos(roll),
                                                    math.degrees(droll), 0.0, 0.0)))
        if k % 100 == 0:                      # 1 Hz GNSS
            fix = gnss.feed(nmea_at(k // 100), t)
            if fix:
                fuser.add_fix(fix)
        if k % 50 == 49:                      # 2 Hz karar
            nd = fuser.latest()
            r = decider.decide(zones, nd, tilt_rate_dps=math.degrees(droll))
            print(f"t={t:4.1f} s  roll={nd.roll:6.1f}°  ->  {r.status:8s} "
                  f"{(r.zone or '-')}  {'' if r.score is None else f'{r.score:.0f}/100'}")
    print()
    print(decider.last_valid.format())


if __name__ == "__main__":
    main()
