#!/usr/bin/env python3
"""
Kamera karelerini telemetri ile eşleştirir (uçuştan / testten sonra çalıştırılır).

    python -m ground_station.session_logging.match_camera logs/20261201_141500 kamera

Mantık:
  Görev yükü her pakette "en son çektiğim kare = Frame" bilgisini gönderiyor.
  Kare dosyası adı frame_00012.png ise, telemetry.csv'de frame=12 olan İLK satır
  o karenin çekildiği ana en yakın telemetridir (irtifa, konum, landing score...).
  O satır kayıp paketlerdeyse, bir önceki karenin son satırı kullanılır ve
  "yaklaşık" diye işaretlenir. Hiç bulunamazsa "eşleşmedi" yazılır.

Çıktı: <oturum klasörü>/camera_match.csv
"""
import csv
import os
import re
import sys

FRAME_RE = re.compile(r"frame_(\d+)\.(png|jpg|jpeg)$", re.IGNORECASE)
OUT_COLUMNS = ["image", "frame", "match", "timestamp", "payload_ms", "seq",
               "altitude", "latitude", "longitude", "landing_status", "landing_score"]


def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    session_dir, image_dir = sys.argv[1], sys.argv[2]

    # frame -> o frame'i bildiren ilk ve son telemetri satırı
    first, last = {}, {}
    previous = -1
    with open(os.path.join(session_dir, "telemetry.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["frame"] == "":
                continue
            fr = int(row["frame"])
            if fr < previous:         # görev yükü yeniden başladı ya da u16 sayaç sardı
                print(f"UYARI: kare numarası geri gitti ({previous} -> {fr}, {row['timestamp']}). "
                      f"Bundan sonraki eşleşmeleri elle kontrol et.")
            previous = fr
            first.setdefault(fr, row)
            last[fr] = row

    images = sorted(name for name in os.listdir(image_dir) if FRAME_RE.search(name))
    out_path = os.path.join(session_dir, "camera_match.csv")
    counts = {"tam": 0, "yaklaşık": 0, "eşleşmedi": 0}

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OUT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for name in images:
            fr = int(FRAME_RE.search(name).group(1))
            if fr in first:
                row, match = first[fr], "tam"
            else:
                earlier = [k for k in last if k < fr]
                if earlier:
                    row, match = last[max(earlier)], "yaklaşık"
                else:
                    row, match = {}, "eşleşmedi"
            counts[match] += 1
            writer.writerow({**row, "image": name, "frame": fr, "match": match})

    print(f"{len(images)} kare: {counts['tam']} tam, {counts['yaklaşık']} yaklaşık, "
          f"{counts['eşleşmedi']} eşleşmedi  ->  {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
