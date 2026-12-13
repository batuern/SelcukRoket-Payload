# Landing Zone Algorithm

Halime'nin bölge bazlı arazi analizini (Flatness, Obstacle, Slope, Free Area, Sensor Confidence)
puanlar ve en uygun iniş bölgesini seçer. Sorumlu: Elif. Notion görevi: "Landing Zone Score algoritması".

## Çalıştırma

```bash
python -m pytest tests/test_landing_zone.py
python -m navigation.landing_zone.demo                    # Notion'daki örnek bölgeler
python -m navigation.landing_zone.demo --json zones.json  # Halime'nin çıktısıyla
```

Örnek çıktı:

```
Zone A = 90/100  SAFE
Zone C = 77/100  RISKY
Zone B = 0/100  UNSAFE  (veto: obstacle_free, slope, free_area; formül 28)
Selected Landing Zone = Zone A
```

## Formül

```
LandingScore = 0.35·Flatness + 0.30·ObstacleFree + 0.15·SlopeScore + 0.10·FreeArea + 0.10·SensorConfidence
```

Ağırlıklar Notion'daki formülün aynısı. Üstüne iki güvenlik kuralı eklendi (23 Kasım raporundaki öneri,
`score.VETO = False` ile kapatılabilir):

1. **Veto:** herhangi bir kriter UNSAFE ise skor 0. Aksi halde düz ve geniş ama ortasında engel olan
   bir bölge formülle ~69 alıp seçilebilir (`test_obstacle_vetoes_even_if_rest_perfect`).
2. Herhangi bir kriter RISKY ise (bilinmeyen değer dahil) etiket en iyi ihtimalle RISKY.

Etiket: LS ≥ 75 SAFE, 40–75 RISKY, < 40 UNSAFE. Hiç güvenli bölge yoksa seçim **None** döner.

## Kriterler (ilk öneri)

| Kriter | Skor | SAFE | RISKY | UNSAFE (veto) |
|---|---|---|---|---|
| Flatness (0–1) | ×100 | ≥ 0.80 | 0.50–0.80 | < 0.50 |
| Obstacle | NO = 100, YES = 0 | NO | 10–30 cm (yükseklik verilirse) | YES / > 30 cm |
| Slope | 0° = 100 → 10° = 0 | ≤ 5° | 5–10° | > 10° |
| Free Area | HIGH 100, MEDIUM 60, LOW 0 ya da metre | HIGH / ≥ 10 m | MEDIUM / 5–10 m | LOW / < 5 m |
| Sensor Confidence (0–100) | aynen | ≥ 70 | 40–70 | < 40 |

Bilinmeyen değer (None): skor 50, etiket RISKY.

## Halime ile arayüz (`terrain.py`)

```python
TerrainResult.from_dict({"zone": "A", "flatness": 0.92, "obstacle": "NO", "slope": 4,
                         "free_area": "HIGH", "sensor_confidence": 0.9,
                         "east_m": 3.0, "north_m": -2.0})      # konum: görev yüküne göre ofset (opsiyonel)
```

**Halime ile netleştirilecek:** Flatness'ın 0–1 ölçeği (rapordaki 10/20 cm pürüzlülüğe karşılığı),
Free Area kategori mi metre mi, ve her bölgenin görev yüküne göre konumu (`east_m`, `north_m`).
Konum, füzyon görevinde BEST LANDING ZONE koordinatını hesaplamak için gerekli.

## Füzyon: koordinatlı BEST LANDING ZONE (`fusion.py`)

Notion görevi "LiDAR arazi analizi + IMU / GNSS birleştirme".

```python
from navigation.landing_zone.fusion import LandingDecider
decider = LandingDecider()
result = decider.decide(terrains, navdata, tilt_rate_dps=gyro_rate)   # navdata: NavFuser.latest()
print(result.format())
```

```
BEST LANDING ZONE
Zone:      A
Latitude:  38.024682
Longitude: 32.506934
Score:     90/100 (SAFE)
```

```bash
python -m pytest tests/test_landing_fusion.py
python -m navigation.landing_zone.pipeline_demo       # IMU + GNSS + bölgeler, uçtan uca (donanımsız)
```

| Durum | Ne zaman | Ne gönderilir |
|---|---|---|
| `OK` | IMU güvenilir, en az bir bölge UNSAFE değil | bölge, skor, etiket, koordinat |
| `SUSPENDED` | eğim > 25° ya da salınım hızı > 60 °/s ya da IMU yok | `LZ_SCORE = 0xFF`; son geçerli karar `last_valid`'de tutulur |
| `NO_SAFE_ZONE` | tüm bölgeler UNSAFE | `LZ_SCORE = 0xFF` |

- GNSS yoksa ya da 2 s'den eskiyse bölge yine seçilir ama koordinat verilmez ve etiket en iyi ihtimalle RISKY olur.
- Bölge koordinatı = görev yükünün GNSS konumu + Halime'nin verdiği doğu/kuzey ofseti. Ofset yoksa görev yükü konumu kullanılır ve bu not edilir.

## Protokol önerisi (Batu'nun onayı gerekiyor; bu PR `common/protocol`'ü değiştirmez)

`LandingResult.to_packet_fields()` bu alanları üretir:

1. **LZ_SCORE** (mevcut, u8): 0–100, karar yoksa `0xFF`.
2. **İniş durumu:** `FLAGS` bit 2–3 = `status_code` (0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE). Paket boyu değişmez; Sümeyra'nın GCS README'sindeki önerisiyle aynı.
3. **Seçilen bölgenin koordinatı:** yeni paket `0x04 LANDING_ZONE`, 1 Hz: `ZONE u8 (ASCII), LAT i32 (×1e7), LON i32 (×1e7), SCORE u8, STATUS u8` (LEN = 11). TELEMETRY'yi büyütmemek için ayrı paket.

## Simülasyonla doğrulama (`scenario.py`, `validate.py`)

Donanım olmadan gerçekçi iniş: paraşüt salınımı, rüzgâr, IMU gürültü + bias (complementary filtreden geçerek),
tek noktalı LiDAR (menzil, gürültü, kopma), GNSS 2.5 m CEP, eğimli / taşlı / pürüzlü arazi.
`terrain_lidar.py` Halime'nin modülü gelene kadar aynı çıktıyı üreten GEÇİCİ arazi analizidir.

```bash
python -m navigation.landing_zone.validate --runs 25 --out validation_out   # ~2.5 dk, grafikler + summary.json
```

500 inişten çıkan sonuçlar (25 koşu × 5 arazi × 2 LiDAR × 2 IMU):

| Bulgu | Sayı | Sonuç |
|---|---|---|
| Manyetometresiz IMU (MPU6050) ile eğim hatası | dik yamaçta ort. 6.7–8.1° | Yön (yaw) bilinmeyince nokta bulutu döner; 14° yamaçta %16–36 yanlış seçim |
| Manyetometreli IMU ile eğim hatası | 0.6–1.1° | Dik yamaçta yanlış seçim %0 (doğru şekilde "güvenli bölge yok") |
| Tek noktalı LiDAR'ın taşları görmesi | taşların %3–4'ü | Taşlı arazide %28–48 yanlış seçim: LiDAR ince bir çizgi tarar, çoğu taşın üstünden geçmez |
| Görülen taşı yakalama | %67–100 | Üstünden geçtiği taşı genelde yakalıyor |
| Değerlendirilebilen bölge | 12 m LiDAR: ~1/9, 40 m LiDAR: ~3/9 | 12 m menzilde sadece iniş noktasının altı görülüyor |
| Ölçüm gürültüsü tabanı | ~4.5 cm | Düzlükten karesel olarak çıkarılıyor; yoksa düz zemin bile "pürüzlü" görünüyor |

Simülasyonla bulunup düzeltilen hata: hiç görülmemiş bölgeler "bilinmiyor = 50 puan" ile seçilebiliyordu
(`test_unobserved_zone_never_selected`).

**Donanım önerileri:** (1) Manyetometreli IMU (ICM-20948, BNO055, MPU9250) ya da yön için başka bir kaynak.
(2) Taşları görebilmek için tek noktalı yerine çok noktalı / taramalı LiDAR (ör. 2B tarayıcı, ToF matris sensörü)
veya kameranın geri gelmesi; tek noktalı LiDAR ile engel kararı güvenilir değil.

## Sümeyra'nın sorularına cevaplar (GCS README, "Ekipten beklenen cevaplar" → Elif)

**1. SAFE / RISKY / UNSAFE eşikleri ne? Durumu kim hesaplayacak?**
Görev yükü hesaplayıp gönderir; GCS skordan durum türetmemeli (doğru karar, mevcut davranış da bu).
Eşikler: herhangi bir kriter UNSAFE ise skor 0 ve UNSAFE (veto); aksi halde skor ≥ 75 SAFE, 40–75 RISKY, < 40 UNSAFE,
bir kriter RISKY ise en iyi ihtimalle RISKY. Kriter eşikleri yukarıdaki tabloda. Önerilen kodlama: `FLAGS` bit 2–3 =
0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE (kameradan boşalan bitler).

| Görev yükü durumu | LZ_SCORE | Status | Zone | GCS'de |
|---|---|---|---|---|
| Bölge seçildi | 0–100 | 1/2/3 | `'A'`–`'I'` | Zone A · 90 · SAFE |
| Güvenli bölge yok | 0 | 3 UNSAFE | 0 | UNSAFE, zone yok |
| Karar askıda (aşırı açı, IMU yok) | `0xFF` | 0 | 0 | NO DATA |

`LandingResult.gcs_fields()` bunu doğrudan `landing_score`, `landing_status`, `landing_zone` anahtarlarıyla üretir (değer yoksa anahtar yok = NO DATA).

**2. Landing Zone neyi ifade edecek?**
Bölge adı: görev yükünün altındaki 3×3 ızgarada `A`–`I` (6 m'lik hücreler, soldan sağa, kuzeyden güneye; `E` = tam altı).
TELEMETRY'de `u8` (ASCII harf) yeterli. Seçilen bölgenin koordinatı ayrıca önerilen `0x04 LANDING_ZONE` paketinde (lat/lon × 1e7, 1 Hz);
GCS "BEST LANDING ZONE" olarak harita/koordinat gösterebilir.

**3. YAW aralığı?**
Pakete **±180°** (`[-180, 180)`) gönderilir: `navigation.imu.orientation.yaw_for_packet()`. Filtre içeride 0–360 kullanıyor ama
`i16 × 0.01°` 0–360'ı taşıyamaz. GCS göstermek için `yaw % 360` yapabilir. Not: manyetometresiz IMU'da (MPU6050) yaw
mutlak yön değil, başlangıca göre göreli ve kayan bir açıdır; GCS'de "yaw (göreli)" yazılması önerilir.
