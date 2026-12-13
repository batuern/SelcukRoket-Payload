# GCS Hata Senaryoları Test Raporu (protokol v0.3)

**Hazırlayan:** Sümeyra Yüce · **Tarih:** 13 Aralık 2026 · **Dal:** `sumeyra/gcs-v03`

## Nasıl test edildi

> **Gerçek donanımla test EDİLMEDİ.** Bütün sonuçlar simülatörle ve otomatik testlerle alındı.
> Görev yükü kartı ve telsiz hazır olunca aynı tablo donanımla tekrarlanacak.

- **Ortam:** Windows 11, Python 3.13, PySide6 6.12, pyserial 3.5
- **Uçtan uca:** Simülatör (`python -m ground_station.tools.telemetry_sim --hatali` ve `--hz 3`) ayrı süreç olarak çalıştı, GCS arayüzü TCP üzerinden bağlandı. Ekran görüntüleri bu çalıştırmalardan alındı. "Gözlenen" sütunundaki saatler bu çalıştırmanın event log'undan.
- **Otomatik testler:** `python -m pytest tests` → **109 test geçti**. Her senaryonun testi tabloda yazıyor (`tests/test_gcs_app.py`).

`--hatali` zaman çizelgesi (bağlantıdan itibaren): 6–9 sn LiDAR menzil dışı, 12–15 sn LiDAR yok, 16–18 sn IMU_OK=0, 20–23 sn GNSS_OK=0, 30–33 sn tam sessizlik, her 6 sn'de bozuk veri.

## Sonuçlar

| # | Senaryo | Nasıl yapıldı | Beklenen ekran | Beklenen event log | Gözlenen | Sonuç |
|---|---|---|---|---|---|---|
| 1 | LiDAR kopması | sim `--hatali` 12–15 sn: LIDAR=0xFFFF | LIDAR ERROR (kırmızı), Distance NO DATA | `ERROR, LIDAR, LIDAR_LOST` | Kopmadan ~0,5 sn sonra LIDAR ERROR, `LIDAR_LOST` tek sefer yazıldı. [02](img/02_lidar_error.png) · Test: `test_lidar_lost_mid_flight_and_back`, `test_lidar_dead_from_start_and_gnss_lost` | ✅ Geçti |
| 2 | LiDAR menzil dışı | sim `--hatali` 6–9 sn: LIDAR=0xFFFE | Distance `OUT OF RANGE` (sarı), gösterge `LIDAR OUT OF RANGE` (sarı), ERROR değil | `INFO, LIDAR, LIDAR_OUT_OF_RANGE` (dönüşte `INFO, LIDAR, LIDAR_IN_RANGE`) | Sarı gösterildi, `LIDAR_LOST` yazılmadı, olay bir kez yazıldı. 3 sn sonra `LIDAR_IN_RANGE`. [01](img/01_lidar_menzil_disi.png) · Test: `test_lidar_out_of_range_is_yellow_not_error`, `test_lidar_out_of_range_then_broken_is_error` | ✅ Geçti |
| 3 | GNSS kaybı | sim `--hatali` 20–23 sn: GNSS_OK=0 | GNSS LOST, Lat/Lon NO DATA, "Son geçerli konum" saatiyle ve turuncu | `ERROR, GNSS, GNSS_LOST` | Beklendiği gibi, irtifa gelmeye devam etti. [04](img/04_gnss_lost.png) · Test: `test_gnss_lost_and_back_logs_both_transitions` | ✅ Geçti |
| 4 | IMU hatası | sim `--hatali` 16–18 sn: IMU_OK=0 | IMU ERROR, Roll/Pitch/Yaw NO DATA | `ERROR, IMU, IMU_ERROR` | ~0,5 sn sonra IMU ERROR, GNSS/LiDAR OK kaldı. CSV'de IMU alanları boş. [03](img/03_imu_error.png) · Test: `test_imu_not_ok_flag_shows_imu_error_and_recovers` | ✅ Geçti |
| 5a | Haberleşme kesintisi (port açık, veri yok) | sim `--hatali` 30–33 sn sessizlik | Üstte `BAĞLI — VERİ GELMİYOR` (turuncu), COMM ERROR, bütün sensörler hata, son konum saatiyle | `ERROR, COMM, COMM_LOST` + diğer sensörler "(iletişim de yok)" | Beklendiği gibi. Son geçerli konum ve Zone Lat/Lon ekranda kaldı. [05](img/05_comm_error.png) · Test: `test_comm_lost_shows_big_warning_and_last_fix_with_time` | ✅ Geçti |
| 5b | Haberleşme kesintisi (bağlantı kopar) | TCP bağlantısı kapatıldı (otomatik test) | `BAĞLANTI YOK — yeniden deneniyor` (kırmızı), 2 sn'de bir yeniden bağlanma | `ERROR, COMM, DISCONNECTED` + `ERROR, COMM, COMM_LOST` | Otomatik testte beklendiği gibi. Simülatör süreci elle durdurularak **denenmedi**. · Test: `test_silence_then_reconnect` | ✅ Geçti (sadece otomatik) |
| 6 | CRC hatalı paket | sim `--hatali` her 6 sn | Paket atılır, alt çubukta "geçersiz" sayacı artar | `ERROR, PARSER, INVALID_PACKET` (+ `WARNING, COMM, PACKET_LOSS`) | Beklendiği gibi. Bozuk paket ham log'da `BAD` olarak duruyor. · Test: `test_corrupt_and_lost_packets` | ✅ Geçti |
| 7 | Düşük hız | sim `--hz 3` | `BAĞLI — DÜŞÜK HIZ 3 Hz (< 5)` (turuncu), Paket hızı kırmızı | `WARNING, COMM, COMM_LATENCY` | Bağlantıdan ~4 sn sonra (2 sn açılış + 2 sn eşik) uyarı geldi. [08](img/08_dusuk_hiz_3hz.png) · Test: `test_low_rate_is_logged_as_comm_latency` | ✅ Geçti |
| 8 | Geri gelme | Hata penceresi bitince | Veri 1 sn kesintisiz gelince OK (RECOVER_S) | `INFO, <kaynak>, LIDAR_OK / IMU_OK / GNSS_OK / COMM_OK`, `INFO, PAYLOAD, LANDING_OK`, `INFO, LIDAR, LIDAR_IN_RANGE`, `INFO, COMM, COMM_RATE_OK` | Hepsi yazıldı, detayda kesinti süresi var (ör. "3.1 sn kesinti"). [06](img/06_geri_geldi_ve_lz.png) · Test: 1, 3, 4, 5 numaralı satırlardaki testler | ✅ Geçti |

Normal iniş ekranı (5 grubun hepsi dolu, LZ koordinatı): [07](img/07_inis_normal.png)

### Görev dokümanındaki tabloya göre düzeltilen olay adları

- **6:** Doküman `WARNING` diyordu, kodda `ERROR, PARSER, INVALID_PACKET`. Kod değiştirilmedi. Bozuk paket veri kaybı demek, ERROR seviyesi uygun.
- **2:** `LIDAR_OUT_OF_RANGE` bu çalışmada eklendi. Menzile dönüş için `LIDAR_IN_RANGE` eklendi.
- **8:** Genel `*_OK` yerine gerçek adlar yazıldı. LANDING'in kaynağı `PAYLOAD` (sensör değil, görev yükünün hesabı).

## Test sırasında bulunanlar

1. **Düzeltildi: "Kes"e basınca sahte kayıp olayları.** Düşük hızda (3 Hz) "Kes"e basınca event log'a `SESSION_END`'den hemen önce sahte `COMM_LOST`, `LIDAR_LOST`, `IMU_ERROR` ve `GNSS_LOST` yazılıyordu. Sebep: okuma thread'i beklenirken durum kontrolü çalışmaya devam ediyordu. Düzeltme: kapanış sırasında zamanlayıcı durduruluyor. Test: `test_disconnect_at_low_rate_does_not_log_fake_losses`. Test, düzeltme olmadan kalıyor, düzeltmeyle geçiyor.
2. **Bilinen sınırlama: arayüz takılırsa sahte COMM_LOST.** Paketin geliş zamanı arayüz thread'inde alınıyor. Ekran görüntüsü alınırken arayüz kısa süre durdu ve 3 Hz'te bir kez 0,6 sn'lik `COMM_LOST`/`COMM_OK` çifti yazıldı. Ekran görüntüsü almadan tekrarlanınca 15 sn boyunca hiç görülmedi. 10 Hz'te pay büyük (100 ms'ye karşı 500 ms), 3 Hz'te küçük (333 ms'ye karşı 500 ms). Önerilen iyileştirme: geliş zamanını okuma thread'inde damgalamak. Yapılmadı, takipte.

## Açık soru (Batuhan)

- **COMM ERROR süresi:** Notion "2 s" diyor, kodda `STALE_S = 0.5`. Cevap gelene kadar 0,5 sn kalıyor. Kısa süre, kesintiyi hızlı gösterir ama 5 Hz civarında yanlış alarm payı küçülür. 2 sn ise kısa kesintileri gizleyebilir. Cevaba göre sabit ve bu tablo güncellenecek.

## Alparslan'ın güvenlik notu

| Madde | Durum |
|---|---|
| COMM kopunca uyarı + son geçerli konum ve saati | **Kısmen.** Üst barda turuncu/kırmızı uyarı var, bütün göstergeler kırmızı. Son konum saatiyle ve turuncu olarak kalıyor (test 5a). Ekranı kaplayan büyük bir uyarı bandı **yok**. |
| Mod geçişleri event log'da | **Var.** Her geçiş bir kez yazılıyor, geri gelişte kesinti süresiyle (ör. "LIDAR_OK, 3.1 sn kesinti"). `plot_log.py` şu an sadece telemetry CSV'yi çiziyor, event zaman çizelgesi grafiği **eklenmedi**. |
| SMS yedek telemetri, geofence, flare, cut-away | Donanım işi, bu haftaya sığmıyor. "Yarışmaya kadar" listesinde. |
