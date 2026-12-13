# GCS Hata Senaryoları Test Raporu (protokol v0.3)

**Hazırlayan:** Sümeyra Yüce · **Tarih:** 13 Aralık 2026 · **Dal:** `sumeyra/gcs-v03`

## Nasıl test edildi

> **Gerçek donanımla test EDİLMEDİ.** Bütün sonuçlar simülatörle ve otomatik testlerle alındı.
> Görev yükü kartı ve telsiz hazır olunca aynı tablo donanımla tekrarlanacak.

- **Ortam:** Windows 11, Python 3.13, PySide6 6.12, pyserial 3.5
- **Uçtan uca:** Simülatör (`python -m ground_station.tools.telemetry_sim --hatali` ve `--hz 3`) ayrı süreç olarak çalıştı, GCS arayüzü TCP üzerinden bağlandı. Ekran görüntüleri bu çalıştırmalardan alındı. "Gözlenen" sütunundaki saatler bu çalıştırmanın event log'undan.
- **Otomatik testler:** `python -m pytest tests` → **112 test geçti** (A5 sonrası). Her senaryonun testi tabloda yazıyor (`tests/test_gcs_app.py`).
- **Not (A5, 13 Ara):** 1–8. satırlardaki uçtan uca gözlemler tek eşikle (0,5 sn) alındı. A5'ten sonra eşik moda göre: uçuşta 0,6 sn, rampada 5 sn. Uçtan uca çalıştırma yeni eşikle ve yeni simülatörle (A6) tekrarlanacak. Otomatik testler yeni eşikle geçiyor.

1–8. satırlardaki gözlemlerde kullanılan eski `--hatali` zaman çizelgesi (10 Hz, bağlantıdan itibaren): 6–9 sn LiDAR menzil dışı, 12–15 sn LiDAR yok, 16–18 sn IMU_OK=0, 20–23 sn GNSS_OK=0, 30–33 sn tam sessizlik, her 6 sn'de bozuk veri.

**A6 sonrası simülatör (13 Ara):** rampada 0.5 Hz, uçuşta 5 Hz, apogee 7000 m, LiDAR 200 m üstünde menzil dışı. `--hatali`: rampada 10 sn sessizlik, kalkıştan sonra K+10 LiDAR arızası, K+16 IMU, K+20 GNSS, K+26 3 sn sessizlik, K+37 5 paket kaybı. Yeni simülatörle 85 sn uçtan uca çalıştırma yapıldı (offscreen, ekran görüntüsü yok). Bütün olaylar beklendiği gibi yazıldı: rampada `COMM_LOST` 5 sn sonra "(RAMPA)" notuyla, uçuşta 600 ms ile.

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
| 7 | Düşük hız | sim `--hz 3` | `BAĞLI — DÜŞÜK HIZ 3 Hz (< 5)` (turuncu), Paket hızı kırmızı | `WARNING, COMM, COMM_LATENCY` | Bağlantıdan ~4 sn sonra (2 sn açılış + 2 sn eşik) uyarı geldi. (O zamanki ayar. Şimdi eşik 4 sn: ~6 sn sonra.) [08](img/08_dusuk_hiz_3hz.png) · Test: `test_low_rate_is_logged_as_comm_latency` | ✅ Geçti |
| 8 | Geri gelme | Hata penceresi bitince | Veri 1 sn kesintisiz gelince OK (RECOVER_S) | `INFO, <kaynak>, LIDAR_OK / IMU_OK / GNSS_OK / COMM_OK`, `INFO, PAYLOAD, LANDING_OK`, `INFO, LIDAR, LIDAR_IN_RANGE`, `INFO, COMM, COMM_RATE_OK` | Hepsi yazıldı, detayda kesinti süresi var (ör. "3.1 sn kesinti"). [06](img/06_geri_geldi_ve_lz.png) · Test: 1, 3, 4, 5 numaralı satırlardaki testler | ✅ Geçti |
| 9 | Rampada yavaş veri (A5) | Otomatik test: ARMED, 2 sn'de bir paket (0.5 Hz) | Gösterge OK, `BAĞLI • 0.x Hz • RAMPA`, Hz kırmızı değil | `INFO, APP, TIMEOUT_MODE` ("RAMPA: zaman aşımı 5 sn"), ERROR/WARNING yok | Beklendiği gibi. · Test: `test_ramp_slow_data_is_normal_not_error` | ✅ Geçti (sadece otomatik) |
| 10 | Rampada kesinti (A5) | Otomatik test: ARMED, 2 paket sonra sessizlik | 3,5 sn'de hâlâ OK, ~5 sn'de COMM ERROR | `ERROR, COMM, COMM_LOST` ("5 sn'den uzun süredir veri yok (RAMPA)") | Beklendiği gibi. · Test: `test_ramp_silence_is_error_after_ramp_timeout` | ✅ Geçti (sadece otomatik) |
| 11 | Kalkışta eşik değişimi (A5) | Otomatik test: ARMED → ASCENT, 10 Hz, sonra sessizlik | Kesintiden 1,2 sn içinde COMM ERROR | `INFO, APP, TIMEOUT_MODE` ("UÇUŞ: zaman aşımı 600 ms") + `ERROR, COMM, COMM_LOST` | Beklendiği gibi. · Test: `test_ramp_to_flight_switches_to_strict_timeout` | ✅ Geçti (sadece otomatik) |

Normal iniş ekranı (5 grubun hepsi dolu, LZ koordinatı): [07](img/07_inis_normal.png)

### Görev dokümanındaki tabloya göre düzeltilen olay adları

- **6:** Doküman `WARNING` diyordu, kodda `ERROR, PARSER, INVALID_PACKET`. Kod değiştirilmedi. Bozuk paket veri kaybı demek, ERROR seviyesi uygun.
- **2:** `LIDAR_OUT_OF_RANGE` bu çalışmada eklendi. Menzile dönüş için `LIDAR_IN_RANGE` eklendi.
- **8:** Genel `*_OK` yerine gerçek adlar yazıldı. LANDING'in kaynağı `PAYLOAD` (sensör değil, görev yükünün hesabı).

## Test sırasında bulunanlar

1. **Düzeltildi: "Kes"e basınca sahte kayıp olayları.** Düşük hızda (3 Hz) "Kes"e basınca event log'a `SESSION_END`'den hemen önce sahte `COMM_LOST`, `LIDAR_LOST`, `IMU_ERROR` ve `GNSS_LOST` yazılıyordu. Sebep: okuma thread'i beklenirken durum kontrolü çalışmaya devam ediyordu. Düzeltme: kapanış sırasında zamanlayıcı durduruluyor. Test: `test_disconnect_at_low_rate_does_not_log_fake_losses`. Test, düzeltme olmadan kalıyor, düzeltmeyle geçiyor.
2. **Bilinen sınırlama: arayüz takılırsa sahte COMM_LOST.** Paketin geliş zamanı arayüz thread'inde alınıyor. Ekran görüntüsü alınırken arayüz kısa süre durdu ve 3 Hz'te bir kez 0,6 sn'lik `COMM_LOST`/`COMM_OK` çifti yazıldı. Ekran görüntüsü almadan tekrarlanınca 15 sn boyunca hiç görülmedi. Pay paketler arası süreye bağlı: o sırada eşik 0,5 sn'ydi, 10 Hz'te büyük (100 ms'ye karşı 500 ms), 3 Hz'te küçük (333 ms'ye karşı 500 ms). Uçuşta 5 Hz ve 0,6 sn eşikle 200 ms'ye karşı 600 ms. Önerilen iyileştirme: geliş zamanını okuma thread'inde damgalamak. Yapılmadı, takipte.
3. **Bilinen sınırlama (A5): rampada kopma + kalkış.** Mod, son gelen uçuş durumundan seçiliyor. Bağlantı rampada koparsa ve roket o sırada kalkarsa, GCS kalkışı göremez. Veri dönene kadar 5 sn'lik rampa eşiğinde kalır, yani uçuşun ilk saniyelerinde ERROR en fazla 5 sn geç görünür. Veri dönünce ilk pakette UÇUŞ'a geçer.
4. **Düzeltildi (A6 uçtan uca): tam 5 Hz'te "DÜŞÜK HIZ" yanıp sönüyordu.** Telsiz uçuşta tam 5 Hz gönderiyor, şartname sınırı da 5 Hz: hiç pay yok. Hız "son 1 sn'de kaç paket" diye sayılıyordu. Geliş zamanı oynadıkça pencereye bazen 4 paket düşüyor, uçuşun ~%15'inde üst çubuk turuncu "DÜŞÜK HIZ" gösteriyordu.
   - **Çözüm:** hız son 3 sn'deki paketlerin **aralıklarından** ölçülüyor: (paket sayısı − 1) / (ilk ile son paket arası). 0.2 Hz ölçüm payı (4.8 Hz altı düşük). Son kesintiden önceki paketler sayılmıyor (yoksa her `COMM_LOST`'tan sonra hız 3 sn düşük görünürdü). `COMM_LATENCY` için bekleme 2 sn'den 4 sn'ye çıktı (3 sn'lik pencereden uzun olmalı, yoksa tek bir kayıp paket uyarı yazdırıyordu: ilk düzeltme denemesinde görüldü).
   - **Test:** `test_exactly_five_hz_with_jitter_is_not_low_rate` (±40 ms oynayan 5 Hz: hiç "DÜŞÜK HIZ" yok; eski kodla kalıyor, yeniyle geçiyor), `test_short_outage_does_not_cause_fake_low_rate`. Uçtan uca tekrar: sahte `COMM_LATENCY` yok, titremeden kaynaklı 4.8–4.9 Hz ölçümü yok.
   - **Kalan, bilinçli:** `--hatali`'de her 6 sn'deki bozuk paket son 3 sn'yi gerçekten ~4.7 Hz yapıyor. Ekran bunu 3 sn "DÜŞÜK HIZ" olarak gösteriyor (doğru), log'a yazılmıyor (sürmüyor). **Batuhan + Aviyonik:** tam 5 Hz'te tek kayıp bile şartname altı. Telsiz hızının 5 Hz'in biraz üstünde olması gerekir.

## Açık soru (Batuhan)

- **Zaman aşımı:** Notion "2 s" diyordu, kodda 0,5 sn vardı. Aviyonik telsiz raporuna göre (rampada 0.5 Hz, uçuşta 5 Hz) eşik moda bağlandı: rampada 5 sn, uçuşta 0,6 sn (`TIMEOUTS`). Batuhan'ın onayı bekleniyor. Değer değişirse sadece `TIMEOUTS` ve bu rapor güncellenecek.

## Alparslan'ın güvenlik notu

| Madde | Durum |
|---|---|
| COMM kopunca uyarı + son geçerli konum ve saati | **Kısmen.** Üst barda turuncu/kırmızı uyarı var, bütün göstergeler kırmızı. Son konum saatiyle ve turuncu olarak kalıyor (test 5a). Ekranı kaplayan büyük bir uyarı bandı **yok**. |
| Mod geçişleri event log'da | **Var.** Her geçiş bir kez yazılıyor, geri gelişte kesinti süresiyle (ör. "LIDAR_OK, 3.1 sn kesinti"). `plot_log.py` şu an sadece telemetry CSV'yi çiziyor, event zaman çizelgesi grafiği **eklenmedi**. |
| SMS yedek telemetri, geofence, flare, cut-away | Donanım işi, bu haftaya sığmıyor. "Yarışmaya kadar" listesinde. |
