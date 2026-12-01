# SelcukRoket-Payload

TEKNOFEST yüksek irtifa roketi görev yükü yazılım ekibi ortak reposu.

## Ekip

| Kişi | Sorumluluk |
|------|------------|
| Batu | Birim lideri, embedded ve sistem entegrasyonu |
| Halime | Kamera ve görüntü işleme |
| Elif | LiDAR, IMU, GNSS ve Landing Zone Algorithm |
| Sümeyra | Ground Station, logging ve test |

## Depo yapısı

```
embedded/        stm32/, communication/
vision/          camera/, detection/, segmentation/
navigation/      lidar/, imu/, gnss/, landing_zone/
ground_station/  gui/, telemetry/, session_logging/
common/          protocol/, data_types/
tests/
docs/
```

## Ekip çalışma yöntemi

1. Her geliştirici kendi alanında branch açar.
2. Küçük ve sık commitler yapar.
3. Tamamlanan her anlamlı özellik için PR açar.
4. Çok büyük PR'lar yerine küçük ve incelenebilir PR'lar tercih edilir.
5. `main` her zaman çalışabilir durumda tutulur.
6. Başkasının modülünü bozabilecek değişiklikler PR açıklamasında belirtilir.
7. Yeni bir modül eklenirken nasıl çalıştırılacağı README veya ilgili `docs/` dosyasına yazılır.

### Branch kuralları

`main`'e doğrudan push yapılamaz; her değişiklik Pull Request ile gelir, merge için en az 1 approval gerekir. Force push ve `main`'in silinmesi engellidir.

Branch adı: `<isim>/<özellik>`

```
batu/stm32-payload-protocol
halime/camera-opencv
elif/lidar-driver
elif/landing-zone-score
sumeyra/gcs-telemetry
```

### Pull Request başlığı

```
[BATU] ...
[HALIME] ...
[ELIF] ...
[SUMEYRA] ...
```

Örnek: `[HALIME] OpenCV kamera yakalama modülü`

### Günlük akış

```bash
git switch main && git pull
git switch -c halime/camera-opencv
# küçük commitler
git push -u origin halime/camera-opencv
# GitHub'da PR aç, başlık [HALIME] ... ile başlasın
```

### CODEOWNERS

`.github/CODEOWNERS` her alanın doğal sahibini ve genel review sorumlusu Batu'yu belirler. Herkes her alanda PR açabilir; CODEOWNERS yalnızca review'a otomatik atama içindir.

### Proje panosu

GitHub Projects kolonları: BACKLOG → IN PROGRESS → PR OPEN → REVIEW → DONE. Görev atamak için değil, çalışma ve PR durumunu izlemek için kullanılır.
