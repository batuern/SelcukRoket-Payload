# Telsiz paketinde bilimsel görev verisi: 17 bayt önerisi

Haberleşme Sistemi Tasarım Raporu (Ali & Mert, Aviyonik): görev yükü telsiz paketi **37 bayt, uçuşta 5 Hz**
(LoRa SF7 / BW125, 869.525 MHz, BTK %10 görev çevrimi sınırı). Kimlik, sayaç, zaman, durum, GPS, basınç irtifası
ve batarya 20 bayt; **bilimsel görev verisine 17 bayt** kalıyor ("alanları netleşince paket kesinleşecek").

> **15 Ara notu:** Aviyonik'in revizyon planında görev yükü kartı ana UKB'nin kopyası olarak çıkarılıyor ve üzerinde
> **E22-400M22S** (433 MHz) kalıyor. Haberleşme raporundaki 37 bayt / 5 Hz hesabı ise görev yükü için **E22-900M30S**
> (869.525 MHz, 500 mW ERP, %10 görev çevrimi) varsayıyor; 433 MHz bandında sınır 10 mW ERP ve aynı bant Ö-UKB
> tarafından kullanılıyor. Modül 400M22S kalırsa 5 Hz ve 17 baytlık bütçe yeniden hesaplanmalı. → Aviyonik (Ali, Mert, Sinan)

Şartname 4.3.7 bilimsel verinin en az 5 Hz inmesini istiyor; bu paket bunu karşılıyor. Görev yükü konumu
ortak 20 baytta zaten var. Ayrıntılı veri (nav, bölge analizi, kararlar) SD karta yazılıyor (EK-5 1.5,
`landing_zone/onboard_log.py`).

Not: Batu'nun protokolündeki TELEMETRY (55 B, 10 Hz) ve 0x04 LANDING_ZONE paketi telsizden bu haliyle geçemez
(37 baytlık paketin hava süresi 82 ms; 55 B × 10 Hz kanalı aşar). O protokol görev yükü bilgisayarı ↔ STM32
arasındaysa sorun yok; telsize giden kısım aşağıdaki 17 bayta indirgenmeli. Batu ve Aviyonik ile netleşmeli.

## Önerilen 17 bayt

| Bayt | Alan | Tip / ölçek | Açıklama |
|---|---|---|---|
| 0 | LZ_SCORE | u8 | 0-100; karar yoksa 0xFF |
| 1 | LZ_FLAGS | u8 | bit0-1 durum (0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE); bit2 IMU_OK; bit3 GNSS_OK; bit4 LIDAR_OK; bit5 karar askıda; bit6 yere değdi; bit7 paraşüt bırakıldı |
| 2 | LZ_ZONE | u8 | seçilen bölge, ASCII ('A'-'I'); yoksa 0 |
| 3-6 | LZ_LAT | i32 | seçilen bölgenin enlemi × 1e7 |
| 7-10 | LZ_LON | i32 | seçilen bölgenin boylamı × 1e7 |
| 11 | FLATNESS | u8 | 0-100 (seçilen bölge) |
| 12 | SLOPE | u8 | 0.25° (0-63.75°) |
| 13 | OBS_COV | u8 | bit7 engel var; bit0-6 bölgenin taranan oranı % |
| 14-15 | LIDAR_DIST | u16 | cm; 0xFFFF ölçüm yok, 0xFFFE menzil dışı |
| 16 | ZONES_AGE | u8 | üst 4 bit: gözlenen bölge sayısı (0-9); alt 4 bit: kararın yaşı (0.2 s birimiyle, 15 = 3 s+) |

Toplam 17 bayt. Paket formatı `fusion.LandingResult.to_packet_fields()` ve `touchdown.TouchdownDetector`
çıktılarından doldurulur.
