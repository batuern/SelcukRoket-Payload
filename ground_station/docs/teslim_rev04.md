# Yer istasyonu teslimi (Rev 04)

**20 Aralık 2026, Sümeyra Yüce.** Yazılım simülatörle çalışıyor ve test edildi.
**Gerçek donanımla denenmedi, bu teslim uçuşa hazır onayı değildir.**

## Kabul kriterleri
| Kriter | Durum | Kanıt |
|---|---|---|
| Kayıtlar kaynaklarına göre ayrılıyor | Tamam | `oukb.csv` ve `payload.csv` ayrı, [üç kaynak ayrımı](uc_kaynak_ayrimi.md) |
| Eski / geçersiz veri uyarısı var | Tamam | [Test raporu](test_raporu_rev04.md) satır 2, 3, 10, 13 |
| CSV tekrar okunabiliyor | Tamam | `test_gcs_log_reader.py`, `test_gcs_charts.py` |
| Hata testleri belgelenmiş | Tamam | [Test raporu](test_raporu_rev04.md) |
| 5 Hz gerçek bağlantıda doğrulandı (4.3.7) | **Bekliyor** | Donanım yok, simülatörde 5.00 Hz |

## Teslim edilenler
Uygulama (`ground_station/`), testler (`tests/test_gcs_*.py`), [kurulum kılavuzu](kurulum_kilavuzu.md),
[test raporu](test_raporu_rev04.md), [hakem ekranı ihtiyaçları](hakem_ekrani_ihtiyaclari.md), [kavram notu](kavram_notu.md).

## Teslim denemesi (20 Aralık 2026)
| Deneme | Sonuç |
|---|---|
| Depo yeni klasöre klonlandı, kılavuzdaki gibi sıfırdan kuruldu (Windows 11, Python 3.13) | Kurulum 72 sn, 225 testin hepsi geçti, program simülatörle açıldı ve kapandı |
| `paketler` klasöründen, internet kullanılmadan kurulum (`--no-index`) | Kuruldu, program yüklendi |
| 3 saatlik uçuş verisi (61 200 paket) sahte saatle 71 sn'de işlendi, ekran açık | Bellek 222 MB'ta kaldı, kayıp 0, en yavaş çizim 0.5 sn |

Son satır 3 saatlik **veriyi** dener, 3 saatlik **süreyi** değil. Aynı bilgisayarda yapıldı, başka bilgisayarda kurulum denenmedi.

## Bilinen eksikler
| Eksik | Ne gerekiyor | Kimden |
|---|---|---|
| Gerçek kart, telsiz, COM portu, USB çekme denenmedi | Alıcı ve verici kart | Aviyonik |
| Paket sözleşmesi TASLAK, kaynak kimlikleri örnek değer | Onaylı sözleşme | Aviyonik, Batu |
| Görev yükü tam 5 Hz, tek kayıpta şartın altına düşer | Daha yüksek gönderim hızı | Aviyonik, Batu |
| 17 baytlık bilimsel verinin içeriği belli değil, ham yazılıyor | İçerik kararı | Batu, danışman |
| Sıcaklık iki pakette de yok, görev yükünde basınç yok | Pakete eklenmesi ya da ekrandan çıkması kararı | Batu |
| Ö-UKB'de "yere indi" biti yok, inişten sonra ESKİ görünür | Durum biti | Aviyonik |
| Sky Logic okunmuyor | Kart ve veri formatı | Aviyonik |
| Basınç (BMP581) ve GNSS (NMEA/UBX) kayıtları okunmuyor | Örnek kayıt dosyası | Halime, Elif |
| İkinci monitör, güneşte okunabilirlik, 3 saat kesintisiz çalışma denenmedi | Monitör, saha denemesi | Sümeyra |

Donanım gelince yapılacaklar sırayla: [kurulum kılavuzu, bölüm 6](kurulum_kilavuzu.md#6-donanım-gelince-ilk-test).
