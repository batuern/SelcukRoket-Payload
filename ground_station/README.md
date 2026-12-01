# Görev Yükü Ground Station

Görev yükü telemetrisini canlı gösterir, hataları açıkça uyarır ve gelen her baytı diske kaydeder.
Paket formatı: [`common/protocol/README.md`](../common/protocol/README.md) (v0.1 taslak). Sorumlu: Sümeyra.

## Kurulum ve çalıştırma

Komutlar **depo kökünden** çalıştırılır. Kurulumdan sonra internet gerekmez.

```bash
pip install -r ground_station/requirements.txt

python -m ground_station.tools.telemetry_sim --hatali     # 1. terminal: sahte görev yükü
python -m ground_station.gui.gcs_app                      # 2. terminal: Ground Station -> "Bağlan"
python -m ground_station.gui.gcs_app --port COM3          # gerçek cihaz

python -m pytest tests                                    # testler (pip install pytest)
```

Test ya da uçuş sonrası:

```bash
python -m ground_station.session_logging.match_camera logs/<oturum> kamera   # kamera kareleri <-> telemetri
python -m ground_station.session_logging.plot_log logs/<oturum>/telemetry.csv
```

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `telemetry/frames.py` | Bayt akışından çerçeve ayırır (sync, LEN, END, CRC), bozuk veriden sonra kendini toparlar |
| `telemetry/decode.py` | Çerçeve → sözlük. Protokol değişirse GCS'de sadece `telemetry/` değişir |
| `session_logging/session_log.py` | Oturum kaydı |
| `session_logging/match_camera.py`, `plot_log.py` | Uçuş sonrası kamera eşleştirme ve grafik |
| `gui/gcs_app.py` | PySide6 arayüzü |
| `tools/telemetry_sim.py` | Protokol formatında paket üreten simülatör |

## Kayıt (her "Bağlan" = yeni klasör)

```
logs/20261201_141500/
    telemetry.csv   timestamp, seq, konum, açılar, lidar, landing_score ... (eksik alan BOŞ)
    raw.log         gelen her bayt: zaman, OK/BAD, hex
    events.log      bağlantı, geçersiz paket, paket kaybı, sensör kaybı, uçuş durumu
    session.json    port, baud, başlangıç/bitiş, paket sayaçları
```

## Davranış

- Geçersiz değer **boş** bırakılır, 0 ya da önceki değerle doldurulmaz. `GNSS_OK=0` iken paketteki eski konum kullanılmaz.
- Bir sensörden 1 sn (bağlantıdan sonra ilk kez 3 sn) veri gelmezse panel kırmızı olur, olay yazılır, son değer gri kalır.
- CRC'si doğru ama aralık dışı değerde (|Lat| > 90, |Lon| > 180, skor > 100) sadece o sensörün verisi atılır.
- Kayıp paket `SEQ` ile bulunur. `T_MS` geri giderse "görev yükü yeniden başlamış olabilir" yazılır.
- Telemetri 2 sn boyunca 5 Hz'in altında kalırsa uyarı verilir (şartname 4.3.7).

## Bilinen eksikler ve açık noktalar

GCS bunları beklemeden çalışır. Aşağıdaki varsayımlar kullanılıyor, protokole eklenince ilgili yer güncellenecek.

| Konu | Şu anki davranış | Protokole eklenince |
|---|---|---|
| SAFE/RISKY/UNSAFE alanı v0.1'de yok | "—" gösterilir, eşik uydurulmaz | `decode.py`'de okunacak. Öneri: FLAGS bit 2-3, paket boyu değişmez |
| LiDAR "menzil dışı" ile "arıza" aynı değer (`0xFFFF`) | İkisi de LIDAR ERROR, yüksekte de görünür | Ayrı gösterilecek |
| ALT ve IMU için geçersiz değer tanımı yok | Gelen değer doğru kabul edilir | Bayrak okunup hata gösterilecek |
| YAW i16 × 0.01°, en fazla ±327.67° | ±180 varsayılıyor. 0-360 sığmaz | Aralık README'de kesinleşince kontrol eklenecek |
| ACC i16 mg, en fazla ±32.77 g | Gelen değer gösterilir | Uçuş ivmesi aşarsa ölçek güncellenecek |
| SEQ sayacı | TELEMETRY, HEARTBEAT, EVENT, ACK için ortak sayaç varsayılıyor | Farklıysa `_check_seq` değişecek |
| HEARTBEAT hata bitleri tanımsız | Maske hex olarak yazılır | İsimleriyle gösterilecek |
| `examples.md` örnek 1: "GNSS fix var" yazıyor, FLAGS=0 | FLAGS esas alınır, konum boş kalır | Örnek düzeltilince ek işlem gerekmez |
| `examples.md` örnek 9: bozulan bayt `t_ms` değil STATE | Etkisi yok, paket reddedilir | - |
| Kamera dosya adı | `frame_00012.png` varsayılıyor | `match_camera.py`'deki `FRAME_RE` güncellenecek |
| Komut gönderme (CMD) | Yok, GCS sadece dinler | Gerekirse eklenecek |

**Test durumu:** Otomatik testler ve simülatör (TCP). Gerçek STM32, COM port, radyo hattı ve 3 saatlik kesintisiz çalışma henüz denenmedi.
