# Görev Yükü Ground Station

Görev yükü telemetrisini canlı gösterir, hataları açıkça uyarır ve gelen her baytı diske kaydeder.
Paket formatı: [`common/protocol/README.md`](../common/protocol/README.md) (v0.1 taslak). Sorumlu: Sümeyra.

## Kurulum ve çalıştırma

Komutlar **depo kökünden** çalıştırılır. Kurulumdan sonra internet gerekmez.

```bash
pip install -r ground_station/requirements.txt

python -m ground_station.tools.telemetry_sim --hatali     # 1. terminal: sahte görev yükü
python -m ground_station.gui.gcs_app                      # 2. terminal: Ground Station -> "Bağlan"
python -m ground_station.tools.telemetry_sim --hz 3       # uçuşta düşük hız denemesi (COMM_LATENCY)
python -m ground_station.tools.telemetry_sim --inis-hizi 40   # kısa deneme (15 m/s'de iniş ~8 dk)
python -m ground_station.gui.gcs_app --port COM3          # gerçek cihaz

python -m pytest tests                                    # testler (pip install pytest)
```

Test ya da uçuş sonrası:

```bash
python -m ground_station.session_logging.plot_log logs/<oturum>/telemetry_<oturum>.csv
```

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `telemetry/frames.py` | Bayt akışından çerçeve ayırır (sync, LEN, END, CRC), bozuk veriden sonra kendini toparlar |
| `telemetry/decode.py` | Çerçeve → sözlük. Protokol değişirse GCS'de sadece `telemetry/` değişir |
| `session_logging/session_log.py` | Oturum kaydı |
| `session_logging/plot_log.py` | Uçuş sonrası grafik |
| `gui/gcs_app.py` | PySide6 arayüzü |
| `tools/telemetry_sim.py` | Protokol formatında paket üreten simülatör. Rampada 0.5 Hz, uçuşta 5 Hz, apogee 7000 m, 2 sn serbest düşüş, 15 m/s iniş. Senaryolar dosyanın başında |

## Ekran

| Grup | Alanlar |
|---|---|
| GNSS | Latitude, Longitude, Altitude, son geçerli konum (GNSS kesilse de ekranda kalır, saatiyle) |
| IMU | Roll, Pitch, Yaw |
| LiDAR | Distance, Flatness, Slope, Obstacle |
| Landing | Zone, Score, Status (SAFE yeşil, RISKY sarı, UNSAFE kırmızı) |
| System | Uçuş durumu, batarya, paket hızı (Hz), son paketten beri geçen süre, **LiDAR / IMU / GNSS / COMM** için OK/ERROR |

Taze verisi olmayan her alan **NO DATA** yazar (boş bırakılmaz, eski değer gösterilmez).

### Hangi veri nereden geliyor

Hepsi tek bir 10 Hz TELEMETRY paketinin içinde gelir (`common/protocol/README.md`). GCS sensöre doğrudan bağlanmaz.

| Ekrandaki alan | Paketteki alan | Kaynağı (sorumlu) | Durumu |
|---|---|---|---|
| Latitude, Longitude | `LAT`, `LON` (+ `FLAGS` bit0 `GNSS_OK`) | GNSS (Elif) | Var |
| Altitude | `ALT` | Görev yükü irtifası (Elif) | Var |
| Roll, Pitch, Yaw | `ROLL`, `PITCH`, `YAW` | IMU (Elif) | Var |
| Distance | `LIDAR` (`0xFFFF` = veri yok) | LiDAR (Halime) | Var |
| Flatness, Slope, Obstacle | — | LiDAR arazi analizi (Halime) | **Protokolde yok** |
| Score | `LZ_SCORE` (`0xFF` = hesaplanmadı) | Landing Zone algoritması (Elif) | Var |
| Zone, Status | — | Landing Zone algoritması (Elif) | **Protokolde yok** |
| Uçuş durumu, Batarya | `STATE`, `BATT` | Görev yükü bilgisayarı (Batu) | Var |
| COMM, Hz, son paket, kayıp paket | Paketin gelme zamanı ve `SEQ` | GCS'nin kendi ölçümü | Var |

İvme ve açısal hız (`ACC`, `GYR`) ekranda değil, CSV'ye kaydediliyor (uçuş sonrası analiz için).

## Kayıt (her "Bağlan" = yeni klasör)

Dosya adlarında oturumun başlangıç zamanı var, klasör dışına kopyalansa da karışmaz.

```
logs/2026-12-18_10-30-00/
    telemetry_2026-12-18_10-30-00.csv   her satır bir TELEMETRY paketi, timestamp'li (eksik alan BOŞ)
    events_2026-12-18_10-30-00.csv      timestamp, level, source, event, detail
    raw_2026-12-18_10-30-00.log         gelen her bayt: zaman, OK/BAD, hex
    session_2026-12-18_10-30-00.json    port, baud, başlangıç/bitiş, paket sayaçları
```

**telemetry CSV kolonları:** `timestamp, latitude, longitude, altitude, roll, pitch, yaw,
lidar_distance, flatness, slope, obstacle, landing_zone, landing_score, landing_status,
lidar_status, imu_status, gnss_status, comm_status`, ardından analiz için `gcs_t_s, seq, payload_ms,
state, acc_*, gyr_*, batt_v, flags`. `*_status` o paketteki durumdur (OK / ERROR).

**Event log:** sadece durum değişimleri yazılır (OK→ERROR, ERROR→OK), aynı hata her pakette tekrar yazılmaz.

| source | event | Ne zaman |
|---|---|---|
| LIDAR | `LIDAR_LOST` / `LIDAR_OK` | LiDAR mesafesi zaman aşımı* boyunca gelmedi / geri geldi |
| LIDAR | `LIDAR_OUT_OF_RANGE` / `LIDAR_IN_RANGE` | Zemin menzil dışı (`0xFFFE`, arıza değil, sarı) / yeniden ölçülüyor |
| IMU | `IMU_ERROR` / `IMU_OK` | Roll/Pitch/Yaw zaman aşımı* boyunca gelmedi (ya da `IMU_OK=0`) / geri geldi |
| GNSS | `GNSS_LOST` / `GNSS_OK` | Geçerli konum zaman aşımı* boyunca gelmedi / geri geldi |
| COMM | `COMM_LOST` / `COMM_OK` | Hiç TELEMETRY paketi zaman aşımı* boyunca gelmedi / geri geldi |
| COMM | `COMM_LATENCY` / `COMM_RATE_OK` | Uçuşta hız 4 sn boyunca < 4.8 Hz / normale döndü (rampada kapalı) |
| COMM | `CONNECTED`, `DISCONNECTED`, `PORT_OPEN_FAILED`, `PACKET_LOSS`, `SEQ_JUMP` | Port ve sıra numarası |
| PARSER | `INVALID_PACKET` | CRC hatalı, yarım ya da bozuk paket (atılır, raw log'da durur) |
| PARSER | `OUT_OF_RANGE` / `RANGE_OK`, `UNKNOWN_TYPE` | CRC doğru ama değer aralık dışı |
| PAYLOAD | `STATE_CHANGE`, `FLIGHT_EVENT`, `HEARTBEAT_ERRORS`, `PAYLOAD_RESTART`, `ACK`, `LANDING_LOST` / `LANDING_OK` | Görev yükünün kendi bildirdikleri |
| APP | `SESSION_START`, `SESSION_END`, `DISK_ERROR`, `LOG_DIR_ERROR`, `LOG_CLOSE_ERROR` | Yer istasyonu programı |
| APP | `TIMEOUT_MODE` | Mod değişti: RAMPA ya da UÇUŞ, geçerli zaman aşımıyla |

\* **Zaman aşımı uçuş moduna göre** (`gcs_app.py` → `TIMEOUTS`). Aviyonik telsiz raporuna göre görev yükü rampada
0.5 Hz, uçuşta 5 Hz gönderiyor:

| Mod | Ne zaman | Zaman aşımı | Hz ölçümü | 5 Hz uyarısı |
|---|---|---|---|---|
| RAMPA | Son durum IDLE ya da ARMED | 5 sn (~2 paket) | son 10 sn | kapalı (0.5 Hz normal) |
| UÇUŞ | Diğer her durum (durum bilinmiyorsa da) | 0.6 sn (5 Hz'de 3 paket) | son 1 sn | açık (şartname 4.3.7) |

Kesin değerler Batuhan ve Aviyonik ile netleşince sadece `TIMEOUTS` değişir.

## Davranış

- Geçersiz değer **boş** bırakılır, 0 ya da önceki değerle doldurulmaz. `GNSS_OK=0` iken paketteki eski konum kullanılmaz.
- Bir sensörden zaman aşımı süresince (uçuşta 0.6 sn, rampada 5 sn; bağlantıdan sonra ilk kez 3 sn) veri gelmezse
  göstergesi ERROR olur, alanları NO DATA yazar, olay yazılır. Tek tük kayıp alarm vermez.
- Mod, son gelen uçuş durumuna göre seçilir. Veri kesilse de son durum geçerli kalır. **Sınırlama:** bağlantı rampada
  koparsa ve roket o sırada kalkarsa GCS kalkışı göremez, veri dönene kadar 5 sn'lik eşikte kalır.
- ERROR'dan OK'a dönmek için veri 1 sn kesintisiz gelmeli. Böylece uçuşta 2 Hz altında gösterge yanıp sönmez, log dolmaz:
  2 Hz altı tek bir `COMM_LOST` olarak, 2–5 Hz arası `COMM_LATENCY` olarak görünür.
- İletişim tamamen kesilirse COMM ile birlikte diğer sensörler de ERROR olur. Olay detayına "(iletişim de yok)" eklenir.
- CRC'si doğru ama aralık dışı değerde (|Lat| > 90, |Lon| > 180, skor > 100) sadece o sensörün verisi atılır.
- Kayıp paket `SEQ` ile bulunur. `T_MS` geri giderse "görev yükü yeniden başlamış olabilir" yazılır.
- **Hız ölçümü (şartname 4.3.7, en az 5 Hz):** son 3 sn'deki (rampada 10 sn) paketlerin aralıklarından
  ölçülür: (paket sayısı − 1) / (ilk ile son paket arası süre). Son kesintiden önceki paketler sayılmaz
  (kesintiyi `COMM_LOST` yazar). 0.2 Hz ölçüm payı var: 4.8 Hz altı ekranda "DÜŞÜK HIZ" (turuncu).
  4 sn sürerse event log'a `COMM_LATENCY` yazılır. Rampada bu uyarı kapalı.
  - Neden: eskiden "son 1 sn'de kaç paket" sayılıyordu. Telsiz tam 5 Hz gönderince geliş zamanındaki küçük
    oynamayla pencereye bazen 4 paket düşüyor, ekran yanıp sönüyordu (simülatörle uçtan uca testte uçuşun ~%15'i).
  - Bilinmesi gereken: telsiz tam 5 Hz gönderdiği için **tek bir kayıp paket** bile son 3 sn'yi ~4.7 Hz yapar
    ve ekranda 3 sn "DÜŞÜK HIZ" görünür. Bu ölçüm hatası değil, gerçekten 5 Hz altı. Şartnameye pay için
    telsiz hızının 5 Hz'in biraz üstünde olması gerekir (Batuhan + Aviyonik).
- İniş skoru DESCENT/LANDED'dan önce beklenmez: Landing kutusu "İNİŞTE HESAPLANACAK" yazar, hata sayılmaz.

## Bilinen eksikler ve açık noktalar

GCS bunları beklemeden çalışır. Aşağıdaki varsayımlar kullanılıyor, protokole eklenince ilgili yer güncellenecek.

| Konu | Şu anki davranış | Protokole eklenince |
|---|---|---|
| **Paket boyutu ve hızı değişecek** | v0.3: 55 bayt, 10 Hz + 1 Hz LANDING_ZONE. Aviyonik telsiz raporu (E22-900M30S, LoRa SF7): 37 bayt, uçuşta 5 Hz, rampada 0.5 Hz. v0.3 bu telsize sığmıyor | Arayüz ve log sadece `decode.py`'nin ürettiği **anahtar isimlerini** kullanır, paket boyutuna bağlı değil. Format değişince sadece `decode.py` (Batu) ve simülatör değişir |
| Flatness, Slope, Obstacle birimleri | v0.3'e göre gösteriliyor: `%`, `°`, YES/NO | Halime ile doğrulanacak |
| SAFE/RISKY/UNSAFE | GCS skordan durum **türetmez**. v0.3: görev yükü FLAGS bit 2-3 ile gönderiyor | - |
| ALT için geçersiz değer tanımı yok | Gelen değer doğru kabul edilir | - |
| Zaman aşımı değerleri (rampa 5 sn, uçuş 0.6 sn) | Batu'nun onayı bekleniyor. Notion'daki "2 sn" kuralı da buna göre güncellenecek | Sadece `TIMEOUTS` değişir |
| YAW i16 × 0.01°, en fazla ±327.67° | ±180 varsayılıyor. 0-360 sığmaz | Aralık README'de kesinleşince kontrol eklenecek |
| ACC i16 mg, en fazla ±32.77 g | Gelen değer gösterilir | Uçuş ivmesi aşarsa ölçek güncellenecek |
| SEQ sayacı | TELEMETRY, HEARTBEAT, EVENT, ACK için ortak sayaç varsayılıyor | Farklıysa `_check_seq` değişecek |
| HEARTBEAT hata bitleri tanımsız | Maske hex olarak yazılır | İsimleriyle gösterilecek |
| `examples.md` örnek 1 ve 9 (v0.2'de düzeltildi) | - | - |
| `FRAME` alanı ve `CAM_OK` biti | Protokol v0.2'de kaldırıldı, `decode.py` güncellendi | - |
| Komut gönderme (CMD) | Yok, GCS sadece dinler | Gerekirse eklenecek |

## Ekipten beklenen cevaplar

GCS bunlar gelmeden de çalışıyor (eksik alanlar NO DATA). Cevaplar gelince sadece `telemetry/decode.py` güncellenecek.
Cevabı bu PR'a yorum olarak ya da `common/protocol/README.md`'ye yazabilirsiniz.

**Batu (protokol):**
1. ~~Flatness, Slope, Obstacle, Landing Zone ve Landing Status tipleri~~ **Cevaplandı (v0.3).**
2. ~~Kamera çıktığına göre `FRAME` ve `CAM_OK` kalkacak mı?~~ **Cevaplandı (v0.2):** kaldırıldı.
3. ~~IMU için geçerlilik bayrağı~~ **Cevaplandı (v0.3):** FLAGS bit1 `IMU_OK`.
4. ~~LiDAR'da "menzil dışı" ile "arıza" ayrı değer~~ **Cevaplandı (v0.3):** `0xFFFE` menzil dışı, `0xFFFF` arıza.
5. HEARTBEAT `ERRORS` bitlerinin anlamı ne? Şu an hex olarak gösteriliyor.
6. Telsiz raporuyla uyum: 37 bayt / 5 Hz (rampada 0.5 Hz) mı olacak? Uçuş durumu (rampa/uçuş) yeni pakette kalacak mı? GCS zaman aşımını buna göre seçiyor.
7. ~~Kök README ve CI'daki kamera kalıntıları~~ **Temizlendi (v0.2).**
8. Zaman aşımı rampada 5 sn, uçuşta 0.6 sn uygun mu?

**Elif (IMU/GNSS, Landing Zone):**
1. ~~SAFE / RISKY / UNSAFE eşikleri~~ **Cevaplandı (#9, v0.3):** görev yükü hesaplayıp gönderiyor.
2. ~~Landing Zone neyi ifade edecek~~ **Cevaplandı (v0.3):** 'A'–'I' 3×3 ızgara, 'E' görev yükünün altı.
3. YAW aralığı ±180° mi, 0–360° mi? (0–360 şu anki `i16` alana sığmıyor.) Manyetometre yok, ekranda "Yaw (göreli)".

**Halime (LiDAR):**
1. Flatness (%), Slope (°) ve Obstacle (evet/hayır) v0.3'teki birimlerle mi çıkıyor? Doğrulanacak.
2. LiDAR'ın en yüksek ölçüm mesafesi ne? Bunun üstünde "menzil dışı" gösterilecek.

**Test durumu:** Otomatik testler (`tests/`) ve simülatör (TCP, `--hatali`). Gerçek STM32, COM port, radyo hattı ve 3 saatlik kesintisiz çalışma henüz denenmedi.
