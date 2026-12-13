# GNSS + NavData

GNSS'ten konum okur, hatalı fix'leri ayıklar ve IMU yönelimiyle zaman damgası eşleştirilmiş
`NavData` üretir. Sorumlu: Elif. Notion görevi: "GNSS verisi ve sensör füzyonu".

```
NavData { timestamp, latitude, longitude, altitude, roll, pitch, yaw, gnss_fix }
        (+ gnss_age_s, yaw_source, num_sv, hdop)
```

## Çalıştırma

```bash
python -m pytest tests/test_gnss_navdata.py
python -m navigation.gnss.run --port /dev/ttyAMA0          # Pi UART, 9600 baud (pip install pyserial)
python -m navigation.gnss.run --file kayit.nmea            # kayıtlı NMEA
```

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `nmea.py` | GGA + RMC ayrıştırma, sağlama kontrolü, `GnssValidator`, `NmeaStream`, mesafe/ofset hesabı |
| `navdata.py` | `NavFuser`: IMU (100 Hz) ve GNSS (1-10 Hz) zaman eşleştirmesi, `NavData` |
| `run.py` | Canlı / dosyadan test, geçersiz fix'leri nedeniyle yazar |

## Hatalı GNSS ayıklama (ilk eşikler)

| Kontrol | Geçersiz sayılır |
|---|---|
| Fix kalitesi (GGA) / durum (RMC) | kalite 0 veya RMC "V" |
| Konum | boş, aralık dışı, ya da tam 0,0 (fix yokken gelen sahte değer) |
| Uydu sayısı | < 6 |
| HDOP | > 5 |
| Sıçrama | son geçerli fix'e göre > 100 m/s |
| Bayatlık | NavData'da fix > 2 s eskiyse konum None, `gnss_fix=False` |
| Bozuk sağlama | cümle atılır, `bad_checksum` sayılır |

Geçersiz ya da eski değer **None** olur; 0 ile veya önceki değerle doldurulmaz (Sümeyra'nın GCS kuralıyla aynı).

## Zaman eşleştirme

IMU ve GNSS aynı monoton saatle (`time.monotonic()`) damgalanır. `NavFuser.at(t)`:
yönelimi t'yi çevreleyen iki IMU örneği arasında interpolasyonla (yaw 360° sarmalı dahil),
konumu t'den önceki son geçerli fix'ten alır. Gelecekteki bir fix asla kullanılmaz.

## Sınırlar

- Alıcının kendi gecikmesi (fix'in ölçüldüğü an ile UART'tan geldiği an arası, tipik 50-100 ms) şimdilik ihmal edildi. 6 m/s inişte bu ~0.5 m konum hatası demek; GNSS'in 2.5 m CEP hatasının yanında küçük.
- İrtifa GNSS'ten (deniz seviyesine göre). Barometre eklenirse irtifa füzyonu ayrıca yapılmalı.
- Donanımla test edilmedi; GNSS modeli ve baud ayarı netleşince `run.py` ile açık havada doğrulanacak.
