# GNSS notu ve modül ayrımı

Görev 1 (gün 1–2) çıktısı. Kayıt okuyucu ve saçılım ölçümünde bu nota göre çalışacağım.

## Temel kavramlar

**Enlem / boylam.** Alıcı konumu WGS84 üzerinde derece olarak verir. NMEA'da `ddmm.mmmm` biçiminde gelir, ondalık dereceye çevirmek gerekiyor (mevcut `nmea.py` bunu yapıyor). Burada 0.00001° enlem yaklaşık 1.1 m.

**İrtifa.** İki farklı irtifa var, karıştırılmamalı:
- GGA'daki irtifa deniz seviyesine (MSL, geoid) göre.
- UBX-NAV-PVT iki değeri de veriyor: `hMSL` (deniz seviyesi) ve `height` (elipsoid). Aradaki fark geoid ayrımı, Türkiye'de birkaç on metre.
- Kayıtta hangisinin kullanıldığı her zaman yazılacak. GNSS irtifası yerden yükseklik (AGL) değildir, barometre de değildir.

**Fix.** Alıcının konum çözüp çözmediğini gösterir. Birkaç yerden okunabiliyor:
- GGA fix kalitesi: 0 yok, 1 GPS, 2 DGPS.
- GSA fix tipi: 1 yok, 2 = 2D, 3 = 3D. 2D fix'te irtifa güvenilmez.
- RMC durum: A geçerli, V geçersiz.
- UBX-NAV-PVT: `fixType` (0–5) ve `gnssFixOK` bayrağı. En net olanı bu.

**Doğruluk göstergeleri.**
- HDOP / PDOP: uydu geometrisi, birimsiz. Küçük olan iyi.
- Uydu sayısı.
- hAcc / vAcc (UBX-NAV-PVT): alıcının kendi tahmini hatası, mm cinsinden. HDOP'tan daha kullanışlı.
- Veri sayfasındaki 1.5 m CEP, 24 saat sabit ve güçlü sinyalde ölçülmüş. Bizim sahadaki değerimiz bundan kötü olacak. Bunu gün 9–10'da ölçeceğim.

## MAX-M10S ve SAM-M10Q farkı

İkisi de aynı u-blox M10 çipini kullanıyor. Mesajlar (NMEA ve UBX) aynı olduğu için yazılım tarafı neredeyse aynı. Asıl fark donanımda.

| | MAX-M10S | SAM-M10Q |
|---|---|---|
| Anten | Yok, harici anten gerekli (RF_IN, 50 Ω) | Üzerinde 15×15 mm patch anten |
| Boyut / ağırlık | 10.1 × 9.7 × 2.5 mm, 0.5 g | 15.5 × 15.5 mm, 5.6 g |
| Besleme | 1.76–3.6 V | 2.7–3.6 V |
| Varsayılan UART | 9600 8N1 | 9600 8N1 |
| I2C | Var, adres 0x42 | Var |
| Varsayılan uydu sistemleri | GPS + Galileo + BeiDou B1I | GPS + Galileo + GLONASS + BeiDou B1C |
| Varsayılanda en yüksek güncelleme hızı | 3 Hz | 4 Hz |
| Sadece GPS + Galileo ile | 10 Hz (yüksek performans modunda 20 Hz) | 10 Hz (yüksek performans modunda 20 Hz) |
| Sınırlar | 80 km irtifa, 500 m/s, 4 g | 80 km irtifa, 500 m/s, 4 g |
| Zaman darbesi (PPS) | Var, varsayılan 1 Hz | Var, varsayılan 1 Hz |

Yazılım için çıkan sonuçlar:
1. Varsayılan ayarlarla iki modül de 3–4 Hz'in üstüne çıkamıyor. 5 Hz veya 10 Hz istiyorsak uydu sistemi sayısını azaltmak (örneğin GPS + Galileo) ve bunu UBX komutuyla ayarlamak gerekiyor.
2. 9600 baud, 10 Hz'te bütün NMEA mesajlarını taşıyamaz. Baud hızı yükseltilmeli (ICD'de 115200 yazıyor) ve gereksiz mesajlar (GSV, GLL, VTG) kapatılmalı. En temizi sadece UBX-NAV-PVT almak.
3. MAX-M10S seçildiyse harici antenin modeli ve kablosu belli olmalı. Antenin gökyüzünü görmesi gerekiyor.
4. Uçuş sırasında GNSS'in dinamik modeli "airborne" olarak ayarlanmalı. Varsayılan model yüksek ivmede fix'i kaybedebilir.

## Belgelerdeki çelişki

- Sinan'ın sensör listesinde MAX-M10S yazıyor.
- UKB_Main arayüz dokümanında SAM-M10Q yazıyor.
- Revizyon planında görev yükü kartı için MAX-M10S yazıyor.

Görev yükü kartında hangisinin olduğu Aviyonik'ten teyit bekleniyor. Cevap gelene kadar kayıt okuyucuyu iki modüle de uyacak şekilde yazacağım.

## Mevcut kodun durumu

- `navigation/gnss/nmea.py` GGA ve RMC okuyor. Fix kalitesini, uydu sayısını ve HDOP'u kontrol ediyor, sıçramaları ve eski veriyi eliyor. Bu kısım korunacak.
- Eksikler, gün 3–4'te eklenecek:
  - GSA (2D/3D ayrımı)
  - UBX-NAV-PVT (`gnssFixOK`, hAcc/vAcc, iTOW zamanı)
  - İrtifanın MSL mi elipsoid mi olduğunun etiketlenmesi

## Kaynaklar

- u-blox MAX-M10S Data Sheet, UBX-20035208
- u-blox SAM-M10Q Data Sheet, UBX-22013293
- u-blox M10 SPG 5.10 Interface Description (UBX-NAV-PVT ve NMEA alanları)
- TEKNOFEST EK-1 (eksenler), EK-5 (bilimsel görev yükü)
