# Görev Yükü Ground Station

Görev yükü telemetrisini canlı gösterir, hataları açıkça uyarır ve gelen her baytı diske kaydeder.
Paket formatı: [`common/protocol/README.md`](../common/protocol/README.md) (v0.1 taslak). Sorumlu: Sümeyra.

## Kurulum ve çalıştırma

Komutlar **depo kökünden** çalıştırılır. Kurulumdan sonra internet gerekmez.

```bash
pip install -r ground_station/requirements.txt

python -m ground_station.tools.telemetry_sim --hatali     # 1. terminal: sahte görev yükü
python -m ground_station.gui.gcs_app                      # 2. terminal: Ground Station -> "Bağlan"
python -m ground_station.tools.telemetry_sim --hz 3       # düşük hız denemesi (COMM_LATENCY)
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
| `tools/telemetry_sim.py` | Protokol formatında paket üreten simülatör |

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
| LIDAR | `LIDAR_LOST` / `LIDAR_OK` | LiDAR mesafesi 500 ms gelmedi / geri geldi |
| IMU | `IMU_ERROR` / `IMU_OK` | Roll/Pitch/Yaw 500 ms gelmedi / geri geldi |
| GNSS | `GNSS_LOST` / `GNSS_OK` | Geçerli konum 500 ms gelmedi / geri geldi |
| COMM | `COMM_LOST` / `COMM_OK` | Hiç TELEMETRY paketi 500 ms gelmedi / geri geldi |
| COMM | `COMM_LATENCY` / `COMM_RATE_OK` | Hız 2 sn boyunca < 5 Hz / normale döndü |
| COMM | `CONNECTED`, `DISCONNECTED`, `PORT_OPEN_FAILED`, `PACKET_LOSS`, `SEQ_JUMP` | Port ve sıra numarası |
| PARSER | `INVALID_PACKET` | CRC hatalı, yarım ya da bozuk paket (atılır, raw log'da durur) |
| PARSER | `OUT_OF_RANGE` / `RANGE_OK`, `UNKNOWN_TYPE` | CRC doğru ama değer aralık dışı |
| PAYLOAD | `STATE_CHANGE`, `FLIGHT_EVENT`, `HEARTBEAT_ERRORS`, `PAYLOAD_RESTART`, `ACK`, `LANDING_LOST` / `LANDING_OK` | Görev yükünün kendi bildirdikleri |
| APP | `SESSION_START`, `SESSION_END`, `DISK_ERROR`, `LOG_DIR_ERROR`, `LOG_CLOSE_ERROR` | Yer istasyonu programı |

## Davranış

- Geçersiz değer **boş** bırakılır, 0 ya da önceki değerle doldurulmaz. `GNSS_OK=0` iken paketteki eski konum kullanılmaz.
- Bir sensörden 500 ms (bağlantıdan sonra ilk kez 3 sn) veri gelmezse göstergesi ERROR olur, alanları NO DATA yazar, olay yazılır.
  500 ms = 10 Hz'de arka arkaya 5 paket. Tek tük kayıp alarm vermez.
- ERROR'dan OK'a dönmek için veri 1 sn kesintisiz gelmeli. Böylece 2 Hz altında gösterge yanıp sönmez, log dolmaz:
  2 Hz altı tek bir `COMM_LOST` olarak, 2–5 Hz arası `COMM_LATENCY` olarak görünür.
- İletişim tamamen kesilirse COMM ile birlikte diğer sensörler de ERROR olur. Olay detayına "(iletişim de yok)" eklenir.
- CRC'si doğru ama aralık dışı değerde (|Lat| > 90, |Lon| > 180, skor > 100) sadece o sensörün verisi atılır.
- Kayıp paket `SEQ` ile bulunur. `T_MS` geri giderse "görev yükü yeniden başlamış olabilir" yazılır.
- Telemetri 2 sn boyunca 5 Hz'in altında kalırsa uyarı verilir (şartname 4.3.7).
- İniş skoru DESCENT/LANDED'dan önce beklenmez: Landing kutusu "İNİŞTE HESAPLANACAK" yazar, hata sayılmaz.

## Bilinen eksikler ve açık noktalar

GCS bunları beklemeden çalışır. Aşağıdaki varsayımlar kullanılıyor, protokole eklenince ilgili yer güncellenecek.

| Konu | Şu anki davranış | Protokole eklenince |
|---|---|---|
| Flatness, Slope, Obstacle (Halime), Zone, Status SAFE/RISKY/UNSAFE (Elif) v0.1'de yok | Ekranda NO DATA, CSV'de boş. Arayüz bu anahtarlar gelince göstermeye hazır (testli) | `decode.py`'de `flatness`, `slope`, `obstacle`, `landing_zone`, `landing_status` anahtarlarıyla üretilecek. Tip/ölçek Batu'dan |
| SAFE/RISKY/UNSAFE eşiği | GCS skordan durum **türetmez** (yanlış "SAFE" göstermemek için) | Görev yükü gönderecek. Eşikler Elif'te |
| LiDAR "menzil dışı" ile "arıza" aynı değer (`0xFFFF`) | İkisi de LIDAR ERROR, yüksekte de görünür | Ayrı gösterilecek |
| ALT ve IMU için geçersiz değer tanımı yok | Gelen değer doğru kabul edilir. IMU ERROR sadece paket akışı kesilince görünür | IMU_OK bayrağı (FLAGS bit) eklenince sensör ayrıca izlenecek |
| YAW i16 × 0.01°, en fazla ±327.67° | ±180 varsayılıyor. 0-360 sığmaz | Aralık README'de kesinleşince kontrol eklenecek |
| ACC i16 mg, en fazla ±32.77 g | Gelen değer gösterilir | Uçuş ivmesi aşarsa ölçek güncellenecek |
| SEQ sayacı | TELEMETRY, HEARTBEAT, EVENT, ACK için ortak sayaç varsayılıyor | Farklıysa `_check_seq` değişecek |
| HEARTBEAT hata bitleri tanımsız | Maske hex olarak yazılır | İsimleriyle gösterilecek |
| `examples.md` örnek 1: "GNSS fix var" yazıyor, FLAGS=0 | FLAGS esas alınır, konum boş kalır | Örnek düzeltilince ek işlem gerekmez |
| `examples.md` örnek 9: bozulan bayt `t_ms` değil STATE | Etkisi yok, paket reddedilir | - |
| `FRAME` alanı ve `CAM_OK` biti (kamera mimariden çıktı) | Okunmuyor | Protokolden çıkarılınca `decode.py`'deki `struct` sırası güncellenecek |
| Komut gönderme (CMD) | Yok, GCS sadece dinler | Gerekirse eklenecek |

## Ekipten beklenen cevaplar

GCS bunlar gelmeden de çalışıyor (eksik alanlar NO DATA). Cevaplar gelince sadece `telemetry/decode.py` güncellenecek.
Cevabı bu PR'a yorum olarak ya da `common/protocol/README.md`'ye yazabilirsiniz.

**Batu (protokol):**
1. Flatness, Slope, Obstacle, Landing Zone ve Landing Status pakete hangi tip ve ölçekte eklenecek? (ör. Flatness `u8` 0-100, Slope `i16` × 0.01°, Obstacle `u8` 0/1, Zone `u8` numara, Status FLAGS bit 2-3)
2. Kamera çıktığına göre `FRAME` alanı ve `CAM_OK` biti kaldırılacak mı? Kalkarsa paket boyu değişir, GCS'ye haber verilmeli.
3. IMU için geçerlilik bayrağı (ör. FLAGS bit `IMU_OK`) eklenebilir mi? Şu an IMU arızası ancak bütün telemetri kesilirse görünüyor.
4. LiDAR'da "menzil dışı" ile "arıza" ayrı değer olabilir mi? İkisi de `0xFFFF`.
5. HEARTBEAT `ERRORS` bitlerinin anlamı ne? Şu an hex olarak gösteriliyor.
6. Gerçek hatta baud ve radyo hava hızı ne olacak? 10 Hz × 52 bayt sığıyor mu?
7. Kök `README.md` ve `.github/workflows/ci.yml`'de hâlâ kamera örnekleri var (`vision/camera`, "OpenCV kamera yakalama"). Dosyalar senin, güncellemek ister misin?

**Elif (IMU/GNSS, Landing Zone):**
1. SAFE / RISKY / UNSAFE eşikleri ne? Durumu görev yükü mü hesaplayıp gönderecek (öneri), GCS mi skordan türetecek?
2. Landing Zone neyi ifade edecek: bölge numarası mı, merkeze göre konum mu?
3. YAW aralığı ±180° mi, 0–360° mi? (0–360 şu anki `i16` alana sığmıyor.)

**Halime (LiDAR):**
1. Flatness, Slope ve Obstacle hangi birimde ve aralıkta çıkacak? Obstacle evet/hayır mı, mesafe mi?
2. LiDAR'ın en yüksek ölçüm mesafesi ne? Bunun üstünde "menzil dışı" gösterilecek.

**Test durumu:** Otomatik testler (`tests/`) ve simülatör (TCP, `--hatali`). Gerçek STM32, COM port, radyo hattı ve 3 saatlik kesintisiz çalışma henüz denenmedi.
