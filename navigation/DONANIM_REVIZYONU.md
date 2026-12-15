# Aviyonik revizyonu (15 Aralık) ve yazılıma etkisi

Kaynak: Aviyonik'in "UKB ve Görev Yükü Şartname Uyum ve Revizyon Planı" (15 Ara), sensör listesi ve şema revizyon
notları; Haberleşme Sistemi Tasarım Raporu (Ali, Mert); Mekanik günlük raporları (10 ve 12 Ara).

## Ne değişti

| Konu | Önce | Şimdi | Yazılıma etkisi | Durum |
|---|---|---|---|---|
| Mimari | Görev yükü bilgisayarı belirsiz (RPi/Jetson ya da STM32) | Görev yükü **ayrı STM32F405 kartı** (ana UKB şemasının kopyası) | Uçuş kodu C ile STM32'de; Python kodu referans ve test vektörü | Kod düzeni hazır, C'ye taşıma planlanacak |
| IMU | LSM6DSOX (±16 g) | **LSM6DSV32X (±32 g)** | Açılma şoku (17-23 g) artık doymadan ölçülür. Manyetometre yok, yaw göreli | Belgeler güncellendi |
| GNSS | SAM-M10Q | **MAX-M10S** | Doğruluk benzer; sürücü ve sabitler aynı kalır | Belgeler güncellendi |
| Telsiz (görev yükü) | E22-900M30S, 869.525 MHz, 500 mW ERP | Planda **E22-400M22S** (ana UKB kopyasından kalmış olabilir) | 433 MHz'de sınır 10 mW ERP ve bant Ö-UKB ile paylaşılıyor. 5 Hz / 37 bayt hesabı 900M30S içindi | **Aviyonik'e soruldu** |
| Batarya | — | **INA226** (gerilim + akım) | Protokoldeki batarya alanı doldurulabilir; düşük pil uyarısı eklenebilir | Batu |
| LiDAR | SF30/D | SF30/D, JST-GH (UART/I2C), tabanda Ø40 pencere | Yüksek ölçüm hızı için UART tercih edilmeli | Değişiklik yok |
| Eyleyiciler | Fren servoları + bırakma servosu | **2 servo çıkışı** (TIM3 PWM) | Bırakma mekanizması için ayrı çıkış görünmüyor | **Aviyonik/Mekanik'e soruldu** |
| Buzzer, flaşör | — | 95-105 dB siren + 3 W flaşör (MOSFET ile) | Yere değince sesli ve ışıklı uyarıyı yazılım başlatabilir | Öneri |
| Kayıt | MicroSD isteniyordu | Planda **MicroSD yok**, USB-C teşhis portu var | EK-5 1.5 (veri görev yükünde de saklanmalı) için hafıza gerekli | **Aviyonik'e soruldu** |
| Kurtarma kuralı | — | "Kurtarma tetiklemesinde GPS ve zaman sayacı yok; BMP581 + LSM6DSV32X filtrelenmiş, ≥2 bağımsız kriter" | Yere değmedeki zaman sayacı (`arm_after_s`) kaldırıldı | **Yapıldı** |
| Ana UKB | — | Lojik besleme pyro hattından ayrıldı, pyro süreklilik ölçümü düzeltildi, kristal / pull-up / buzzer düzeltildi | UKB yazılımı: reset sonrası uçuş aşamasını koruma, süreklilik testi ve telemetrisi, saat ayarı | Batu / UKB yazılımı |

## Bu dalda yapılanlar

1. **Yere değme:** zaman sayacıyla ARM kaldırıldı. LiDAR ve basınç ikisi de arızalıysa ARM artık GNSS irtifasıyla
   (kalkış noktasına göre < 25 m) olur; GNSS de yoksa bırakma yapılmaz. 9 senaryo × 200 koşuda havada bırakma 0,
   gecikmeler değişmedi. Yeni test: zaman sayacı olmadığını ve üç sensör birden yokken bırakma olmadığını doğrular.
2. **Paketler:** `landing_zone/packets.py` sonucu Batu'nun 0x04 LANDING_ZONE yüküne (11 bayt) ve telsiz için önerilen
   17 baytlık bilimsel veri kısmına çevirir; yer istasyonu için çözücü de var. Notion görevi "LiDAR arazi analizi +
   IMU / GNSS birleştirme"nin son maddesi ("Sonucu Batu'nun paket formatında ver") bununla kapanıyor.
3. **Belgeler:** sensör adları (LSM6DSV32X, MAX-M10S), mimari (ayrı bilgisayar yok) ve telsiz notu güncellendi.

## STM32'ye taşıma notları (C)

- Yere değme: sabit boyutlu halka tampon (basınç penceresi 0.4 s → 100 Hz'de 40 örnek), kayan nokta yerine `float` yeter.
- İniş alanı: 9 bölge × 5 ölçüt, bölge başına sabit dizi; LiDAR noktaları bölgeye düşerken artımlı istatistik (ortalama,
  varyans, en küçük kareler düzlemi için toplamlar) tutulursa nokta saklamaya gerek kalmaz.
- Python testleri aynı girdiyle aynı çıktıyı verecek C sürümü için test vektörü olarak kullanılabilir.

## Açık sorular (16 Aralık toplantısı)

1. Görev yükü telsizi E22-400M22S mi kalacak, E22-900M30S mi olacak? 400M22S kalırsa 5 Hz ve 17 bayt mümkün mü?
2. Paraşüt bırakma mekanizması hangi çıkıştan sürülecek? (2 servo çıkışı fren servolarına gidiyorsa 3. çıkış gerekli.)
3. MicroSD (ya da başka kalıcı hafıza) görev yükü kartına eklenecek mi?
4. Manyetometre eklenecek mi? Eklenmezse yön için GNSS rota açısı kullanılacak. Mekanik raporuna göre askı tek merkezi
   halkadan olursa görev yükü kanopi altında dönebilir; bu durumda IMU yaw'ı kanadın yönünü göstermez.
5. C'ye taşıma kimde? Önerimiz: iniş alanı ve yere değme algoritmalarını Elif taşır, kart sürücüleri ve görev
   zamanlayıcısı Batu'da kalır.
