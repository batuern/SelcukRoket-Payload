# Test raporu ve kayıt sıklığı (Rev 04)

**20 Aralık 2026. Veri kaynağı: simülatör. Gerçek kart, telsiz ve USB kablosu ile hiçbir test yapılmadı.**

Yöntem: gerçek uygulama simülatöre TCP ile bağlandı, uçuş gerçek zamanında oynatıldı. Ekran görüntüleri ve
olaylar bu çalıştırmalardan. Aynı senaryoların otomatik testi de var: `python -m pytest tests`.

| Oturum | Simülatör komutu (`python -m ground_station.tools.telemetry_sim ...`) |
|---|---|
| A (18:53:44) | parametresiz: normal uçuş |
| B (18:53:44) | `--hatali` |
| C (18:53:44) | `--rampa-hz 0.2` |
| D (18:53:44) | `--gy-hz 3` |
| E (18:58:21) | `--rampa-hz 5`, 8. saniyede simülatör kapatıldı, 12. saniyede yeniden açıldı |

## Sonuç
17 senaryodan **15 geçti, 1 kısmen denendi (USB), 1 denenmedi (gerçek donanım)**.

| # | Senaryo | Beklenen | Gözlenen | Olay kaydı | Sonuç |
|---|---|---|---|---|---|
| 1 | Normal akış (A) | Modlar doğru, hız rampada ~0.5 Hz, uçuşta 5 ve 10 Hz | 0.5 / 5.0 / 10.0 Hz, kayıp 0. Ö-UKB inişten sonra ESKİ oluyor (not 1) | `18:54:15 PAYLOAD MODE_CHANGE RAMPA -> UÇUŞ`, `18:55:47 ... UÇUŞ -> İNİŞ` | Geçti ([görüntü](img/test_01_normal.png)) |
| 2 | Uçuşta görev yükü 3 sn susuyor (B) | 1 sn sonra ESKİ, Ö-UKB etkilenmez | Öyle. Ö-UKB 10 Hz, kayıp 0 | `18:54:52 LINK_LOST`, `18:54:55 LINK_OK ... 3.2 sn kesinti` | Geçti ([görüntü](img/test_02_kesinti.png)) |
| 3 | Rampada görev yükü 12 sn susuyor (B) | 6 sn sonra ESKİ | Öyle | `18:53:57 LINK_LOST 6.0 sn'den uzun süredir paket yok (mod RAMPA)` | Geçti ([görüntü](img/test_03_rampa_kesinti.png)) |
| 4 | Rampada 5 sn'de bir paket (C) | Yanlış alarm yok | CANLI, 0.2 Hz | LINK_LOST yok | Geçti ([görüntü](img/test_04_yavas_rampa.png)) |
| 5 | Bozuk CRC (B) | Paket atılır, sayaç artar | Öyle, sonraki paket kaybolmadı | `18:54:23 PARSER CRC_ERROR` | Geçti ([görüntü](img/test_05_bozuk_cerceve.png)) |
| 6 | Yanlış uzunluk, yarım çerçeve, çöp bayt (B) | Sıradaki sağlam çerçeve bulunur | Öyle | `18:54:27 BAD_LENGTH`, `18:54:31 CRC_ERROR 25 bayt`, `18:54:43 NO_SYNC` | Geçti (görüntü 5) |
| 7 | Bilinmeyen kanal, yanlış kimlik (B) | Atılır | Öyle | `18:54:35 UNKNOWN_CHANNEL`, `18:54:39 BAD_SOURCE` | Geçti (görüntü 5) |
| 8 | 5 paket kayboluyor (B) | Kayıp tam 5 artar | 21 -> 26. Boşluk 1.2 sn olduğu için ayrıca LINK_LOST (doğru) | `18:55:01 PACKET_LOSS 5 paket kayıp (toplam 26)` | Geçti ([görüntü](img/test_08_paket_kaybi.png)) |
| 9 | Paket saati taşıyor (B) | Zaman geri gitmez | Öyle, "yeniden başladı" denmedi | `18:54:39 TIME_WRAP paket saati başa döndü (1. kez)` | Geçti |
| 10 | GPS fix kaybı (B) | Konum canlı gösterilmez | Haritada çarpı ve "SON KONUM, 4.2 sn önce" | `18:55:05 GPS_INVALID fix 0, 3 uydu`, `18:55:12 GPS_OK` | Geçti ([görüntü](img/test_10_gps_kaybi.png)) |
| 11 | Uçuşta 3 Hz (D) | Kırmızı "< 5 Hz" | Öyle | `18:54:21 RATE_LOW 3.0 Hz (şartname 4.3.7: en az 5 Hz)` | Geçti ([görüntü](img/test_11_dusuk_hiz.png)) |
| 12 | Düşük batarya (B) | Batarya uyarısı | "10.2 V DÜŞÜK" kırmızı | `18:55:15 BATT_LOW 10.2 V` | Geçti ([görüntü](img/test_12_batarya.png)) |
| 13 | USB çekildi (E) | HATA, sonra kendi bağlanır | TCP bağlantısı koparılarak denendi: HATA, 4 sn sonra kendi bağlandı (not 2) | `18:58:30 PORT_LOST`, `18:58:34 PORT_OK` | **Kısmen**: gerçek USB denenmedi ([görüntü](img/test_13_port_koptu.png)) |
| 14 | Bozuk kayıt dosyası | Anlaşılır hata, çökme yok | Satır no ve sebep yazıyor, sağlam satırlar okunuyor. 300 rastgele bozmada çökme yok | `LOG_READ_ERROR` | Geçti ([görüntü](img/kayit_okuyucu.png)) |
| 15 | Tekrar oynatma = canlı (A-E) | Aynı değerler ve olaylar | 5 kaydın 5'inde bütün satırlar, ham baytlar, olayların sırası ve açıklaması aynı. Olay saati farkı en çok 0.2 sn | Aynı | Geçti ([görüntü](img/test_15_tekrar_oynatma.png)) |
| 16 | Arayüz 2 sn donuyor (B, 33. sn) | Sahte LINK_LOST yok | Yok, paket kaybı da yok | 18:54:18-20 arası olay yok | Geçti |
| 17 | Gerçek alıcı ve verici | 5 Hz, RSSI/SNR | - | - | **Denenmedi, donanım bekleniyor** |

**Not 1:** Ö-UKB paketinde "yere indi" biti yok. İnişten sonra 0.5 Hz'e düşünce uçuş eşiği (1 sn) yüzünden ESKİ görünür.
Çözümü paket sözleşmesinde, Aviyonik'in kararı.

**Not 2, testte bulunup düzeltilen hata:** Port koptuğunda rozet HATA oluyordu ama rampada 6 saniye boyunca eski
değerler canlı gibi beyaz yazılıyor, harita konuma "canlı" diyordu. Artık port koptuğu anda değerler gri ve
konum "son geçerli". Testi: `test_lost_port_is_not_shown_as_fresh_on_the_pad`.

## Kayıt sıklığı raporu
Komut: `python -m ground_station.session_logging.rate_report logs/<oturum>`

**A, normal uçuş:**

| Kaynak | Evre | Süre (sn) | Paket | Kayıp | Ortalama Hz | En düşük Hz (5 sn) | En uzun boşluk (sn) | 4.3.7 (en az 5 Hz) |
|---|---|---|---|---|---|---|---|---|
| OUKB | RAMPA | 28.0 | 15 | 0 (%0.0) | 0.50 | - | 2.00 |  |
| OUKB | UÇUŞ | 118.1 | 935 | 0 (%0.0) | 7.91 | 0.6 | 2.00 |  |
| PAYLOAD | RAMPA | 28.0 | 15 | 0 (%0.0) | 0.50 | - | 2.05 |  |
| PAYLOAD | UÇUŞ | 91.8 | 460 | 0 (%0.0) | 5.00 | 5.0 | 0.28 | sağlıyor |
| PAYLOAD | İNİŞ | 26.0 | 14 | 0 (%0.0) | 0.50 | - | 2.03 |  |

**B, hata senaryoları:**

| Kaynak | Evre | Süre (sn) | Paket | Kayıp | Ortalama Hz | En düşük Hz (5 sn) | En uzun boşluk (sn) | 4.3.7 (en az 5 Hz) |
|---|---|---|---|---|---|---|---|---|
| OUKB | RAMPA | 28.0 | 15 | 0 (%0.0) | 0.50 | - | 2.00 |  |
| OUKB | UÇUŞ | 118.1 | 935 | 0 (%0.0) | 7.91 | 0.6 | 2.00 |  |
| PAYLOAD | RAMPA | 28.0 | 9 | 6 (%40.0) | 0.29 | - | 14.00 |  |
| PAYLOAD | UÇUŞ | 91.8 | 440 | 20 (%4.3) | 4.78 | 2.0 | 3.20 | SAĞLAMIYOR |
| PAYLOAD | İNİŞ | 26.0 | 14 | 0 (%0.0) | 0.50 | - | 2.00 |  |

- "En düşük Hz" uçuştaki en kötü 5 saniyedir. Ortalama iyi görünse de kısa kesintiyi gösterir.
- Ö-UKB'nin "UÇUŞ" satırı inişten sonraki yavaş paketleri de içerir (not 1), ortalaması bu yüzden 10'un altında.
- Görev yükü tam 5 Hz gönderiyor: **hiç pay yok, tek paket kaybı bile ortalamayı 5 Hz'in altına düşürür.**
  Gönderim hızının 5 Hz'ten yüksek seçilmesi önerilir.
- **Bu sayılar simülatörün hızıdır, telsizin değil. 5 Hz gerçek bağlantıda ayrıca doğrulanacak.**

## Denenmeyenler
Gerçek kart ve telsiz, gerçek COM portu, USB kablosunu çekme, saatlerce kesintisiz çalışma (EK-8: 120 + 60 dk),
gerçek ikinci monitör, güneş altında okunabilirlik.
