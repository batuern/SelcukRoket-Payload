"""GNSS fix'lerini canlı gösterir; geçersizleri nedenleriyle yazar.

    python -m navigation.gnss.run --port /dev/ttyAMA0            # Pi UART (varsayılan 9600 baud)
    python -m navigation.gnss.run --port COM4 --baud 38400
    python -m navigation.gnss.run --file kayit.nmea               # kayıtlı NMEA dosyası

Doğrulama: açık havada 5 dk kaydet. Beklenen: uydu >= 6, HDOP <= 2, sabit konumda
saçılma birkaç metre; binanın içine girince "az uydu" / "fix yok" ile geçersiz olmalı.
"""
import argparse
import time

from navigation.gnss.nmea import FIX_QUALITY, NmeaStream


def lines_from_serial(port, baud):
    import serial
    with serial.Serial(port, baud, timeout=1) as ser:
        while True:
            raw = ser.readline()
            if raw:
                yield raw.decode("ascii", errors="replace"), time.monotonic()


def lines_from_file(path):
    with open(path, encoding="ascii", errors="replace") as f:
        for i, line in enumerate(f):
            yield line, i * 0.1


def main():
    ap = argparse.ArgumentParser(description="GNSS testi")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--port")
    src.add_argument("--file")
    ap.add_argument("--baud", type=int, default=9600)
    args = ap.parse_args()
    lines = lines_from_serial(args.port, args.baud) if args.port else lines_from_file(args.file)
    stream = NmeaStream()
    ok = bad = 0
    try:
        for line, t in lines:
            fix = stream.feed(line, t)
            if fix is None:
                continue
            if fix.valid:
                ok += 1
                print(f"OK   {fix.latitude:.6f}, {fix.longitude:.6f}  alt {fix.altitude} m  "
                      f"uydu {fix.num_sv}  HDOP {fix.hdop}  ({FIX_QUALITY.get(fix.fix_quality, '?')})")
            else:
                bad += 1
                print(f"GEÇERSİZ  {', '.join(fix.reasons)}")
    except KeyboardInterrupt:
        pass
    print(f"\n{ok} geçerli, {bad} geçersiz fix, {stream.bad_checksum} bozuk sağlama")


if __name__ == "__main__":
    main()
