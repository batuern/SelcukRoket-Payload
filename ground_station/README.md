# Yer İstasyonu (Rev 04, salt okunur)

Özgün UKB ve görev yükü telemetrisini ayrı ayrı gösterir, gelen her baytı kaydeder. Hiçbir şey göndermez.
Sorumlu: Sümeyra. Eski sürüm (LiDAR, iniş bölgesi, protokol v0.3) `arsiv/gcs-lidar-landing` dalında.

> **Durum:** sadece simülatörle test edildi, gerçek alıcı kart ve telsizle denenmedi.
> Paket sözleşmesi TASLAK, Aviyonik onayı bekleniyor.

## Kurulum ve çalıştırma
Python 3.12 ya da üstü. Komutlar depo kökünden. Kurulumdan sonra internet gerekmez.
**Adım adım kurulum, internetsiz kurulum, yarışma günü listesi ve sorun çözme: [kurulum kılavuzu](docs/kurulum_kilavuzu.md).**

```
pip install -r ground_station/requirements.txt

python -m ground_station.tools.telemetry_sim --hatali     # 1. terminal: simülatör
python -m ground_station.gui.gcs_app                      # 2. terminal: ekran, sonra "Bağlan"

python -m ground_station.gui.gcs_app --port COM3          # gerçek alıcı
python -m ground_station.gui.gcs_app --port COM3,COM4     # her kaynağın alıcısı ayrı
python -m pytest tests                                    # testler (pip install pytest)
```

## Dosyalar
| Dosya | Ne yapar |
|---|---|
| `contract.py` | Paket ve çerçeve tabloları, ölçekler, eşikler, CRC. **Format değişince önce burası** |
| `telemetry/frames.py` | Bayt akışından 45 baytlık çerçeveleri ayırır |
| `telemetry/decode.py` | Çerçeveyi gerçek birimli değerlere çevirir |
| `telemetry/tracker.py` | Tek kaynağın takibi: kayıp, veri yaşı, hız, zaman taşması, olaylar |
| `station.py` | Hepsini bağlar: baytlar girer, kayıt ve durum çıkar. Ekran bilmez |
| `serial_reader.py` | Port başına okuma thread'i, koparsa 2 sn'de bir yeniden dener |
| `session_logging/session_log.py` | Oturum kaydı |
| `session_logging/log_reader.py` | Kayıt klasörünü geri okur, dosya sorunlarını satır no + sebep ile listeler |
| `session_logging/series.py` | Grafik serileri (kesintide çizgi kopar) ve CSV dışa aktarma |
| `session_logging/rate_report.py` | Kayıt sıklığı raporu: evre başına Hz, kayıp, en uzun boşluk |
| `replay.py` | Kaydı canlı veriyle aynı koddan geçirerek tekrar oynatır |
| `geo.py` | Mesafe, yön, harita koordinatı, uçuş izi |
| `gui/map_view.py` | İnternetsiz harita |
| `gui/judge_window.py` | Hakem ekranı (ikinci monitör) |
| `gui/style.py` | Ortak renkler ve yazı biçimleri |
| `gui/charts.py` | Altı grafik, canlı ekran ve eski kayıt ortak kullanır |
| `gui/log_window.py` | Geçmiş kayıt penceresi: özet, dosya sorunları, grafikler, dışa aktarma |
| `gui/gcs_app.py` | Ekran. 200 ms'de bir `station.py`'ye bakıp çizer |
| `tools/telemetry_sim.py` | İki kaynağı da taklit eden simülatör, hata senaryoları dosyanın başında |

Belgeler: [teslim ve kabul kriterleri](docs/teslim_rev04.md), [kurulum kılavuzu](docs/kurulum_kilavuzu.md), [kavram notu](docs/kavram_notu.md), [üç kaynak ayrımı](docs/uc_kaynak_ayrimi.md), [hakem ekranı ihtiyaçları](docs/hakem_ekrani_ihtiyaclari.md), [test raporu](docs/test_raporu_rev04.md)

![Görev yükü kesintisi](docs/img/gy_kesinti.png)

## Ekran kuralları
- **CANLI** veri geliyor, **ESKİ** zaman aşımı, **HATA** port bozuk, **VERİ YOK** hiç paket gelmedi.
- Eski değer silinmez ama gri yazılır. Geçersiz konum gösterilmez, "SON GEÇERLİ KONUM" yaşıyla kalır.
- Zaman aşımı: uçuşta 1 sn, rampada ve inişten sonra en az 6 sn. Rampada kart yavaşlarsa (0.2 Hz) eşik ölçülen
  gönderim aralığının 2.5 katına çıkar (en çok 15 sn). Uçuşta uyarlanmaz.
- Görev yükü uçuşta 5 Hz altına düşerse kırmızı (şartname 4.3.7, ölçüm payı 0.2 Hz), 6 sn sürerse `RATE_LOW`.

## Kayıt (her "Bağlan" yeni klasör, geçici format v0)
```
logs/2026-12-22_14-30-05/
  meta.json         oturum bilgisi, sözleşme durumu, sayaçlar
  raw_frames.hex    gelen her bayt, bozuklar dahil
  oukb.csv  payload.csv
  events.csv        timestamp, level, source, event, detail
```
Dosyaların ilk satırı `# FORMAT: GECICI v0 ...` yorumudur (pandas: `read_csv(yol, comment="#")`).
Geçersiz alan boştur. Ana zaman `pc_time_iso`, paket saati ek kolondur.

| Olay kaynağı | Olaylar |
|---|---|
| OUKB / PAYLOAD | `FIRST_PACKET`, `NO_FIRST_PACKET`, `LINK_LOST/OK`, `PACKET_LOSS`, `MODE_CHANGE`, `STATUS_CHANGE`, `GPS_INVALID/OK`, `SCALE_LIMIT/OK`, `TIME_WRAP`, `SOURCE_RESTART` |
| sadece PAYLOAD | `RATE_LOW/OK`, `BATT_LOW/OK`, `SD_OFF/OK` |
| PARSER | `CRC_ERROR`, `BAD_LENGTH`, `NO_SYNC`, `PARTIAL_FRAME`, `UNKNOWN_CHANNEL`, `BAD_SOURCE` |
| SERIAL | `PORT_OK`, `PORT_LOST`, `PORT_OPEN_FAILED` |
| APP | `SESSION_START/END`, `DISK_ERROR/OK`, `LOG_READ_ERROR` |

## Kayıt okuma
Ekranda "Kayıt Aç" ya da `python -m ground_station.session_logging.log_reader logs/<oturum>`.
Bozuk dosyada program durmaz: sağlam satırlar okunur, bozuk değer tahmin edilmez, boş kalır.

| Kod | Anlamı |
|---|---|
| `BAD_LINE`, `BAD_VALUE`, `BAD_HEX`, `NO_TIME` | O satır ya da o alan bozuk |
| `TRUNCATED` | Son satır yarım (elektrik kesilmiş olabilir), kullanılmaz |
| `EMPTY_FILE`, `NO_HEADER`, `MISSING_COLUMN`, `CANNOT_OPEN` | Dosya boş, başlıksız, kolonu eksik ya da açılamıyor |
| `BAD_FORMAT` | İlk satırdaki format etiketi yok ya da farklı, yine de okumayı dener |
| `WRONG_SEPARATOR` | Excel ile kaydedilmiş. Orijinal dosyayı kullanın |
| `CRC_ERROR`, `BAD_LENGTH`, `UNKNOWN_CHANNEL`, `BAD_SOURCE` | Kaydedilirken sağlam olan ham çerçeve artık tutmuyor: dosya sonradan bozulmuş ya da sözleşme değişmiş |
| `ROW_MISMATCH` | Ham kayıt ile CSV'nin paket sayısı farklı |
| `TIME_BACK`, `NOT_CLOSED`, `BAD_JSON`, `NOT_A_SESSION` | Zaman geri gitmiş, oturum düzgün kapanmamış, `meta.json` bozuk, klasör kayıt değil |

![Bozuk kayıt örneği](docs/img/kayit_okuyucu.png)

## Grafikler ve CSV dışa aktarma
- **Canlı:** "Grafikler" sekmesi son 10 dakikayı gösterir, saniyede bir çizilir. **Eski kayıt:** "Kayıt Aç" → "Grafikler".
- İrtifa (basınç + GPS), Ö-UKB dikey hızı, batarya, RSSI, paket hızı. Fareyi üstüne getirince o andaki son paketin değerleri yazar.
- Veri olmayan yerde çizgi **kopar**, düz çizgiyle birleştirilmez. Kesinti: sayaçta kayıp var ve zaman aşımı geçmiş, ya da 15 sn'den uzun boşluk.
- Ö-UKB ve görev yükü irtifası ayrı grafikte: referansları farklı (biri belirsiz, biri rampaya göre).
- **Dışa aktarma:** kaynak ve oturum saniyesi aralığı seçilir, çıkan dosya "Kayıt Aç → Dışa aktarılmış CSV" ile geri açılır.
  Oturum klasörünün içine yazmaz, orijinal kayıt bozulmasın.

![Eski kaydın grafikleri](docs/img/grafikler.png)

## Harita ve hakem ekranı
- **Harita** internet istemez: metre cinsinden doğu/kuzey düzlemi. Uydu görüntüsü yok.
- Yer istasyonunun konumu elle girilir (`enlem, boylam`), `logs/yer_istasyonu.json`'da saklanır. Mesafe ve yön buna göre.
- Yön gerçek kuzeye göredir, pusula birkaç derece farklı gösterir.
- Konum geçersizse ya da veri eskiyse işaret çarpı olur, "SON KONUM, ... önce" yazar. İz o arada kopar.
- "Kes"ten sonra son konum kalır. Program kapandıysa "Kayıt Aç" → "Harita" ile son konuma yine ulaşılır.
- **Hakem ekranı** ikinci monitörde tam ekran açılır, sadece görüntüdür. Port `socket://` ise simülatör uyarısı gösterir.

![Harita: görev yükünün GPS'i 4 saniyedir yok](docs/img/harita.png)
![Hakem ekranı](docs/img/hakem_ekrani.png)

## Tekrar oynatma ve kayıt sıklığı
- "Kayıt Aç" → "Tekrar oynat..." → oturum klasörü. 1x ya da 5x hız, duraklatma, "Sonraki paket" ile adım adım.
- Baytlar canlı veriyle aynı koddan geçer, sadece saat kaydın saatidir. Sonuç canlıyla aynıdır (test raporu, satır 15).
- Canlı bağlantı açıkken oynatılmaz. Ekranda ve hakem ekranında "TEKRAR OYNATMA, CANLI DEĞİL" yazar.
- `logs/` içine yazmaz, eski konum canlı oturuma taşınmaz. İleri sarma yok.
- Kayıt sıklığı raporu: `python -m ground_station.session_logging.rate_report logs/<oturum>`

![Tekrar oynatma](docs/img/test_15_tekrar_oynatma.png)

## Bilinen eksikler ve varsayımlar
- İkinci monitör gerçekten takılıp denenmedi.
- Halime (BMP581) ve Elif (NMEA/UBX) kayıtları henüz okunmuyor: örnek dosya bekleniyor.
- Gerçek donanım, COM port, USB çekme ve saatler süren çalışma denenmedi. 5 Hz şartı gerçek bağlantıda ayrıca ölçülecek.
- Kaynak kimlikleri (`0xA1`, `0xA2`) rehberdeki örnek değerler. Kart farklı gönderirse bütün paketler `BAD_SOURCE`
  olur (ham kayıtta durur): `contract.py` → `SOURCE_IDS`.
- Görev yükü tam 5 Hz gönderdiği için tek paket kaybı bile şartname sınırının altına düşürür. Telsiz hızında pay gerekli.
- Ö-UKB paketinde "yere indi" biti yok. İnişten sonra 0.5 Hz'e düşünce 1 sn'lik eşik yüzünden ESKİ görünür.
- Sıcaklık iki pakette de yok, görev yükünde basınç da yok. 17 baytlık bilimsel verinin içeriği belli değil, ham yazılıyor.
- Sky Logic okunmuyor.
