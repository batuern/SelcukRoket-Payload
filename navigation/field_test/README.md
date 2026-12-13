# Saha testi: iniş bölgesi kararının doğrulanması

Notion: "⚑ Gerçek saha testi" (18 Ara), Elif'in maddeleri:
1. Skorların fiziksel gözlemle uyuşup uyuşmadığını kontrol et.
2. Yanlış seçimleri kayıt altına al.
3. Seçilen bölgenin GNSS koordinatını doğrula.

Görev yükü kaydı (`navigation/landing_zone/onboard_log.py`, PR #13) her oturumda `nav.csv`, `zones.csv` ve
`decisions.csv` yazar. Bu klasördeki araçlar o kaydı sahada tutulan gözlem ve referans ölçümüyle karşılaştırır.

## Gerekenler

- Görev yükü (LiDAR + IMU + GNSS çalışır, SD kayıt açık), yer istasyonu (Sümeyra)
- 9 koni / kazık ve şerit metre (bölge merkezlerini işaretlemek için)
- GNSS'i olan bir telefon (referans koordinat; bir GNSS uygulamasıyla enlem/boylam okunur)
- Görev yükünü bilinen bir yükseklikte tutacak düzen (yüksek bina, iskele ya da izin varsa drone)
- Bu klasördeki formlar (çıktı alınabilir ya da telefonda doldurulabilir)

## Hazırlık (testten önce, ~30 dk)

1. **Izgarayı işaretle.** Görev yükünün tam altındaki nokta `E`. 6 m'lik hücreler, kuzey yukarı:
   ```
   A B C      (kuzey)
   D E F
   G H I      (güney)
   ```
   Her hücrenin ortasına bir koni koy.
2. **Referans koordinatları al.** Her koninin yanında telefonla 3-5 okuma yap, `referans.csv`'ye yaz:
   ```
   zone,latitude,longitude
   A,38.0247512,32.5068893
   A,38.0247498,32.5068921
   ```
   Aynı bölgenin okumalarının ortalaması alınır.
3. **Gözlem formunu algoritmadan ÖNCE doldur** (algoritmanın kararını görmeden):
   ```bash
   python -m navigation.field_test.run form gozlem.csv
   ```
   Her bölge için: `guvenli` (E/H: buraya inilir mi?), `tas_engel` (E/H: 30 cm'den büyük taş, çalı, çukur),
   `egim_deg` (tahmini eğim), `not`.

## Test senaryoları

| # | Senaryo | Nasıl | Beklenen |
|---|---|---|---|
| 1 | Düz zemin | Çimen / toprak, engel yok | En az bir SAFE bölge, doğru seçim |
| 2 | Engel | Bir bölgeye koli / taş / sandalye koy (≥30 cm) | O bölge UNSAFE ya da seçilmiyor |
| 3 | Eğim | Eğimli bir alan (yamaç, rampa) | Eğim ~doğru ölçülüyor; >10° bölge seçilmiyor |
| 4 | Salınım | Görev yükünü sallayarak tut (>25° ya da hızlı salınım) | Karar askıya alınıyor (SUSPENDED), sonra geri geliyor |
| 5 | GNSS yok | Anteni sök ya da kapalı alanda başla | Bölge seçiliyor ama koordinat yok, etiket en fazla RISKY |

Her senaryo ayrı bir kayıt oturumu olsun; oturum klasörünün adını ve senaryoyu not et.

## Analiz (testten hemen sonra, sahada)

```bash
python -m navigation.field_test.run all /media/sd/gorev_yuku/20261218_143000 gozlem.csv referans.csv --out rapor_senaryo1.txt
```

Örnek çıktı:

```
SAHA TESTİ - GÖZLEM KARŞILAŞTIRMASI

Bölge  Algoritma   Skor  Gözlem   Engel  Sonuç
A      SAFE          90  güvenli  yok    uyumlu
B      UNSAFE         0  güvensiz var    uyumlu
C      SAFE          86  güvenli  yok    uyumlu

Uyum: %100 (3 bölge değerlendirildi)
Seçim: A seçildi: DOĞRU (gözlemde güvenli)

SAHA TESTİ - KOORDİNAT DOĞRULAMA
Tolerans: 8.0 m

Son karar: bölge A, hata 5.0 m (doğu +3.0, kuzey +4.0) -> TAMAM
Tüm kararlar (2): ortalama 5.0 m, medyan 5.0 m, %95 5.0 m, en kötü 5.0 m, tolerans içinde %100
```

Ayrı ayrı da çalıştırılabilir: `run compare KLASOR gozlem.csv`, `run coords KLASOR referans.csv --tol 8`.

## Başarı ölçütleri (öneri, KTR'ye girecek)

| Ölçüt | Hedef |
|---|---|
| Tehlikeli hata (algoritma SAFE, gözlem güvensiz) | **0** |
| Bölge etiketlerinin gözlemle uyumu | ≥ %80 |
| Seçilen bölgenin koordinat hatası | ≤ 8 m (bölge yarı genişliği 3 m + iki GNSS'in belirsizliği) |
| Karar frekansı (decisions.csv) | ≥ 5 Hz (şartname 4.3.7) |

Koordinat toleransı: SAM-M10Q ~2.5 m, telefon GNSS'i ~3-5 m → 3 + 5 = 8 m.

## Sümeyra'ya teslim edilecekler ("Saha testi kayıtları ve test raporu")

- Her senaryonun görev yükü kayıt klasörü (`nav.csv`, `zones.csv`, `decisions.csv`)
- `gozlem.csv`, `referans.csv`
- `rapor_senaryoN.txt` dosyaları
- Yanlış seçimlerin ve tehlikeli hataların listesi (raporlarda "YANLIŞ SEÇİM" ve "TEHLİKELİ" satırları)
- Bölgelerin fotoğrafları (mümkünse görev yükünün üstünden)
