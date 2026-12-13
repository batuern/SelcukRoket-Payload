# LiDAR - Çevrimdışı Veri Kalite Analizi

## Amaç

Sentetik LiDAR verilerinin okunması, geçersiz
ölçümlerin ayıklanması ve görselleştirilmesi.

## Kullanılan Teknolojiler

- Python
- Matplotlib
- CSV
- Git

## Yapılan Çalışmalar

- Ham veri okuma
- Minimum, maksimum ve ortalama hesaplama
- Geçersiz verilerin ayıklanması
- Veri kalitesi analizi
- Grafik oluşturma

## Test Sonuçları

- Toplam ölçüm: 10
- Geçerli ölçüm: 7
- Geçersiz ölçüm: 3
- Geçerli veri oranı: %70

## Ham Veri Grafiği

![Ham Veri](raw_data_plot.png)

## Veri Kalite Grafiği

![Kalite Analizi](quality_report.png)

## Mevcut Durum

Testler sentetik verilerle gerçekleştirilmiştir.
Gerçek sensör testi, engel tespiti ve arazi
analizi henüz gerçekleştirilmemiştir.
## Sentetik Ölçüm Dağılımı Analizi

- Ölçüm sayısı: 10
- Ortalama: 2.1090 m
- Standart sapma: 0.0260 m
- Varyans: 0.000677 m²

![Ölçüm Dağılımı](noise_analysis.png)

Bu sonuçlar sentetik verilere aittir.
Gerçek sensör gürültüsü henüz ölçülmemiştir.
## Zaman Damgali Veri Formati

- timestamp: Olcum zamani (UTC)
- distance_m: Metre cinsinden mesafe
- quality: Ornek kalite bilgisi

[Veri Formati Dokumantasyonu](DATA_FORMAT.md)

[Zaman Damgali Ornek Veriler](sample_timestamped.csv)

Veriler sentetiktir. Sensor secimi ve gercek
donanim dogrulamasi beklenmektedir.