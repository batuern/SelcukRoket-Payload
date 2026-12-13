# IMU: yönelim hesabı (roll / pitch / yaw)

İvmeölçer ve jiroskop verisinden complementary filtre ile filtrelenmiş roll, pitch, yaw üretir.
Sorumlu: Elif. Notion görevi: "IMU verisi ve yönelim hesabı".
Çıktı Halime'ye (LiDAR eğim düzeltmesi için roll/pitch) ve NavData'ya (GNSS ile birleşim) gider.

## Çalıştırma

```bash
python -m pytest tests/test_imu_orientation.py          # testler (donanım gerekmez)
python -m navigation.imu.run --sim                       # sentetik veriyle canlı çıktı
python -m navigation.imu.run --mpu6050 --csv imu.csv     # Raspberry Pi + MPU6050 (pip install smbus2)
```

İlk 2 saniye sensörü hareket ettirme: jiroskop bias'ı bu sürede ölçülür.

## Dosyalar

| Dosya | Ne yapar |
|---|---|
| `orientation.py` | `ComplementaryFilter`, `ImuSample`, `Orientation`, bias kalibrasyonu, eğim düzeltmeli pusula |
| `mpu6050.py` | MPU6050 I2C okuyucu (±8 g, ±1000 °/s, 100 Hz, dahili 44 Hz filtre) |
| `run.py` | Canlı gösterim + CSV kaydı (donanım doğrulaması için) |

## Yöntem

```
açı = α · (açı + jiro · dt) + (1 − α) · ivmeölçer_açısı,     α = τ / (τ + dt),  τ = 0.5 s  (100 Hz'de α ≈ 0.98)
```

- Jiroskop entegrasyonu tam Euler kinematiği ile yapılır (küçük açı varsayımı yok).
- **İvme güven kapısı:** |a| 1 g'den 0.15 g'den fazla saparsa (paraşüt açılma şoku, sarsıntı, serbest düşüş) o adımda sadece jiroskop kullanılır. Test: 3 g'lik şokta roll < 0.5° kalıyor; kapı olmasa > 5° bozuluyor.
- **Bias kalibrasyonu:** hareketsizken jiro ortalaması çıkarılır. Test: 0.3 °/s bias kalibre edilmezse 60 s'de yaw 18° kayıyor.
- **Veri boşluğu:** 0.5 s'den uzun kesintide filtre ivmeölçerle yeniden başlar.

## Eksenler ve birimler

Sensör çerçevesi: z yukarı (düz dururken +1 g), x ileri, y sol (sağ el kuralı). İvme g, açısal hız °/s, açılar derece.
Roll x, pitch y, yaw z ekseni etrafında; yaw yukarıdan bakınca saat yönünün tersine pozitif.

## Sınırlar

- **Yaw manyetometresiz kayar.** MPU6050'de manyetometre yok: yaw sadece jiro integralidir ve `yaw_source="gyro"` olarak işaretlenir. Karar algoritması mutlak yöne güvenmemeli. Manyetometreli bir IMU (MPU9250, ICM-20948, BNO055) seçilirse `ImuSample`'a `mx, my, mz` verildiğinde yaw otomatik olarak mutlak olur.
- **IMU modeli henüz kesin değil.** MPU6050 varsayıldı. Başka model seçilirse sadece yeni bir okuyucu yazılır (`read() -> ImuSample`), filtre değişmez.
- **Donanım doğrulaması yapılmadı.** Testler simülasyonla. Gerçek sensörde `run.py` başındaki 3 adımlı doğrulama (sabit, bilinen açı, hareketli) yapılıp CSV Notion'daki görevin DÖKÜMAN alanına eklenmeli.
