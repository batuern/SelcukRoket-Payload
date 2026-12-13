# Yere değme tespiti (paraşüt bırakma)

Alparslan'ın isteği (13 Ara): paraşüt yere değdiği anda bırakılacak; bunun hangi verilerle ve nasıl
tespit edileceği. Bırakma düzeneği servo/mekanik olmalı (EK-5 madde 1.7: görev yükünde piroteknik yasak).

**Öncelik: havada asla bırakmamak.** Havada bırakılırsa görev yükü serbest düşer, iniş hızı 20 m/s'yi
aşar (şartname 4.2.8). Geç bırakmanın bedeli ise birkaç saniye sürüklenme.

## Kullanılan veriler

| Sensör (ana kart) | Ne verir | Havada | Yerde |
|---|---|---|---|
| SF30/D LiDAR (yere dik) | yere mesafe | > 0.5 m | montaj yüksekliği (~0.25 m) ya da ölçüm yok (0.2 m altı / taşa dayandı) |
| BMP581 basınç | dikey hız | **9-20 m/s** | **~0** |
| LSM6DSOX ivme | çarpma | ~1 g (+ salınım) | çarpma anında 3-10 g, sonra ~1 g |
| LSM6DSOX jiroskop | dönüş hızı | 20-40 °/s salınım | ~0 (sürüklenmiyorsa) |

Basınçtan dikey hız en ayırt edici işaret: paraşütle inişte en az 9 m/s, yerde sıfır.

## Karar

Üç işaretten **en az ikisi**:

- **Çarpma:** |a| > 2.5 g (son 1.5 s)
- **LiDAR yerde:** mesafe < 0.5 m ya da son geçerli ölçüm < 1.5 m iken ölçüm kesildi
- **Durdu:** basınçtan dikey hız < 1 m/s, en az 0.5 s

**Kilitler** (hiçbiri geçmeden bırakma yok):

1. **ARM:** LiDAR 10 m'nin altını görmüş olmalı ya da basınç irtifası kalkış seviyesine 15 m'den yakın olmalı.
   Yüksekteki çarpmalar (paraşüt açılma şoku) yok sayılır.
2. **Havada:** geçerli LiDAR ölçümü 3 m'den büyükse bırakma yok.
3. **Hızlı iniş:** son 0.3 s'de dikey hız 4 m/s'den büyükse bırakma yok.

**Yedekler** (sensör arızası):

- Sadece basınç çalışıyorsa: ARM'dan sonra "durdu" 3 s sürerse bırak.
- LiDAR ve basınç ikisi de yoksa: ARM uçuş süresiyle olur (`arm_after_s` = ayrılma irtifası / 20 m/s).
  Sonra çarpma + 3 s hareketsizlik (ivme ~1 g **ve** jiroskop < 8 °/s) gerekir. Jiroskop şartı,
  paraşüt altındaki salınım yüzünden havada sağlanmaz.

Bırakma kararı bir kez verilince geri alınmaz.

## Simülasyon sonucu

`python -m navigation.touchdown.sim` (her senaryo 200 iniş, 9-20 m/s):

| Senaryo | Bırakıldı | Havada bırakma | Gecikme ort. / en kötü (s) |
|---|---|---|---|
| Normal iniş | 200/200 | 0 | 0.56 / 0.60 |
| Taşa iniş (LiDAR kesilir) | 200/200 | 0 | 0.56 / 0.60 |
| Yerde sürüklenme | 200/200 | 0 | 0.55 / 0.59 |
| Yere 1.5 s kala sert sarsıntı | 200/200 | 0 | 0.56 / 0.60 |
| Yüksekte açılma şoku | 200/200 | 0 | 0.56 / 0.60 |
| LiDAR arızalı | 200/200 | 0 | 0.85 / 0.88 |
| Basınç arızalı | 200/200 | 0 | 0.00 / 0.01 |
| LiDAR + basınç arızalı | 200/200 | 0 | 3.07 / 3.08 |
| LiDAR + basınç arızalı, havada sarsıntı | 200/200 | 0 | 3.14 / 3.56 |

Normal inişteki ~0.5 s gecikme "hızlı iniş" kilidinden: basınçtan hesaplanan dikey hız 0.4 s'lik pencereyle
ölçüldüğü için yere değdikten sonra birkaç yüz ms daha yüksek görünüyor. Sahada sürüklenme sorun olursa
pencere kısaltılabilir (gürültü artar).

## Kullanım

```python
from navigation.touchdown.detector import Sample, TouchdownDetector

det = TouchdownDetector(ground_alt_m=rampada_olculen_basinc_irtifasi, arm_after_s=ayrilma_irtifasi / 20)
d = det.update(Sample(t, lidar_m, (ax, ay, az), baro_alt_m, (gx, gy, gz)))   # 100 Hz
if d.release:
    birakma_servosu()          # d.reasons: hangi işaretlerle karar verildi (kayda yazılmalı)
```

## Parafoil tasarımından gelen notlar (V2.1, 10 Ara)

- Yerde düşey hız 9.2-11 m/s, **ileri hız 16.5-18.4 m/s**: görev yükü yere kayarak/yuvarlanarak değebilir;
  çarpma ivmesi yatay eksende de büyük olur (karar |a| ile verildiği için eksenden bağımsız).
- Yere 2-3 m kala **flare** (son frenleme) yapılacak: düşey hız kısa süre düşer. Kilit 2 (LiDAR > 3 m) flare'ın
  başını, "LiDAR yerde" şartı (< 0.5 m) ise sonunu korur; flare tek başına bırakma için yetmez.
- Açılma şoku tasarımda 750-1000 N (4.5 kg için ~17-23 g). LSM6DSOX en fazla ±16 g ölçer; şok anında doyabilir.
  Bu yere değme kararını etkilemez (yüksekte ARM yok), ama IMU ±16 g aralığında çalıştırılmalı.

## Sahada doğrulanacaklar

- LiDAR'ın yerde gördüğü mesafe (montaj yüksekliği) ve 0.2 m altında ne döndürdüğü
- Gerçek çarpma ivmesi (zemin türüne göre; yumuşak toprakta 2.5 g'nin altında kalabilir mi?)
- BMP581'in yere yakın gürültüsü ve paraşüt altındaki basınç dalgalanması
- Bırakma servosunun tepki süresi
- Flare sırasında LiDAR ve basınç verisi (flare'ın yanlışlıkla "durdu" sayılmadığı)
