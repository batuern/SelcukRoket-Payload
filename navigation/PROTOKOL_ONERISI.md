# Protokol v0.3 önerisi: navigation alanları (Elif)

`docs/acik-konular.md` ("Protokol kararları (v0.3 için)") ve Ground Station README'deki sorulara navigation tarafının önerisi.
Karar Batu'da; bu dosya `common/protocol`'ü değiştirmez. Halime'nin alanları (Flatness, Slope, Obstacle) onunla birlikte netleşmeli.

## TELEMETRY'ye eklenecekler (10 Hz)

| Alan | Tip | Ölçek / değerler | Geçersiz | Kaynak |
|---|---|---|---|---|
| `FLAGS` bit1 `IMU_OK` | bit | 1 = IMU verisi geçerli (kamera biti boşaldı) | 0 | `navigation/imu` |
| `FLAGS` bit2-3 `LZ_STATUS` | 2 bit | 0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE | 0 | `landing_zone/fusion.py` |
| `LZ_ZONE` | u8 | ASCII `'A'`-`'I'` (3×3 ızgara, `'E'` = görev yükünün altı) | 0 | `landing_zone/fusion.py` |
| `FLATNESS` | u8 | 0-100 (%) | `0xFF` | Halime |
| `SLOPE` | u16 | derece × 0.01 (0-655.34°) | `0xFFFF` | Halime |
| `OBSTACLE` | u8 | 0 yok, 1 var | `0xFF` | Halime |

Mevcut `LZ_SCORE` (u8, 0-100, `0xFF` = hesaplanmadı) aynen kalır. Ek yük 5 bayt: TELEMETRY 50 → 55 bayt, 10 Hz'de 550 B/s (115200 baud'un ~%5'i).

## Mevcut alanlar için netleştirmeler

- **YAW:** pakete `[-180, 180)` gönderilir (`imu.orientation.yaw_for_packet()`); `i16 × 0.01°` 0-360'ı taşıyamaz. Manyetometresiz IMU'da yaw göreli ve kayan bir açıdır.
- **LIDAR (u16, cm):** `0xFFFF` = arıza / ölçüm yok, `0xFFFE` = menzil dışı (yüksekte normal durum). GCS yüksekte "LIDAR ERROR" yerine "OUT OF RANGE" gösterebilir.
- **LiDAR en yüksek ölçüm mesafesi:** model kesinleşmedi. TFmini Plus 12 m (koyu zeminde 4 m), LIDAR-Lite v3HP 40 m. Simülasyonda 12 m menzil iniş noktası çevresindeki 9 bölgenin sadece ~1'ini görebiliyor (`landing_zone/README.md`).
- **SAFE/RISKY/UNSAFE:** görev yükü hesaplar, GCS türetmez. Eşikler `landing_zone/README.md`'de.

## Yeni paket: `0x04 LANDING_ZONE` (1 Hz, LEN = 11)

| Alan | Tip | Açıklama |
|---|---|---|
| `ZONE` | u8 | ASCII bölge harfi, 0 = bölge yok |
| `LAT` | i32 | seçilen bölgenin enlemi × 1e7 |
| `LON` | i32 | seçilen bölgenin boylamı × 1e7 |
| `SCORE` | u8 | 0-100, `0xFF` = karar yok |
| `STATUS` | u8 | 0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE |

TELEMETRY'yi büyütmemek için koordinat ayrı ve seyrek gönderilir. Toplam çerçeve 24 bayt, 1 Hz'de 24 B/s.
Alanları üreten kod hazır: `LandingResult.to_packet_fields()`.
