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
| `NO_SAFE_ZONE` | tüm bölgeler UNSAFE | `LZ_SCORE = 0`, `UNSAFE`; **en az riskli gözlenmiş bölge** ve koordinatı yine gönderilir (gözlenmiş bölge yoksa bölge boş) |

- En az riskli bölge: önce engel vetosu olmayan, sonra en az kriterde UNSAFE olan, sonra formül skoru en yüksek (`least_risky()`). Etiket UNSAFE kaldığı için GCS'de yanlış "SAFE" riski yok. (PR #11'de Batu ile kararlaştırıldı.)
- Eğim eşikleri bilerek farklı: `terrain_lidar.MAX_TILT_DEG = 20°` tek tek LiDAR ölçümlerini eler, `fusion.MAX_TILT_DEG = 25°` kararın tamamını askıya alır.
- GNSS yoksa ya da 2 s'den eskiyse bölge yine seçilir ama koordinat verilmez ve etiket en iyi ihtimalle RISKY olur.
- Bölge koordinatı = görev yükünün GNSS konumu + Halime'nin verdiği doğu/kuzey ofseti. Ofset yoksa görev yükü konumu kullanılır ve bu not edilir.

## Protokol (v0.3, Batu #12'de uyguladı)

`LandingResult.to_packet_fields()` şu alanları üretir: `LZ_SCORE` (u8, karar yoksa `0xFF`), `FLAGS` bit 2–3 `LZ_STATUS`
(0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE), `LZ_ZONE` (ASCII `'A'`–`'I'`), ve `0x04 LANDING_ZONE` paketi için bölge
koordinatı (lat/lon × 1e7).

**Şartname notu (4.3.7):** bilimsel görev verisi yer istasyonuna en az **5 Hz** inmeli, yoksa görev tam başarılı olsa
bile "kısmî" sayılır. TELEMETRY 10 Hz olduğu için skor/durum/bölge sorunsuz; `0x04 LANDING_ZONE` (koordinat) ise
v0.3'te 1 Hz. Önerim: 5 Hz'e çıkarmak (24 B × 5 = 120 B/s).

## Görev yükü üzeri kayıt (`onboard_log.py`)

Şartname EK-5 madde 1.5: bilimsel veriler yer istasyonuna iletilmekle kalmayıp **görev yükü üzerinde de depolanmalı
ve Komite'ye teslim edilmeli**; yoksa "kısmî başarı". Yer istasyonu kaydı bunun yerine geçmez. Ana kartta MicroSD var.

```python
from navigation.landing_zone.onboard_log import OnboardLogger, rate_hz
with OnboardLogger("/media/sd/gorev_yuku") as log:      # her oturum ayrı klasör
    log.nav(navdata)                                      # her NavData örneği
    log.zones(t, zone_scores)                             # karar anındaki bölge analizi + skorlar
    log.decision(result)                                  # LandingResult
rate_hz(".../decisions.csv")                              # >= 5 Hz mi? (şartname 4.3.7)
```

`nav.csv`, `zones.csv`, `decisions.csv` yazılır; her satırda flush, 25 satırda bir fsync (güç kesintisi). SD hatası
görev yazılımını durdurmaz, `errors` sayacına yazılır. Eksik değer boş bırakılır (0 yazılmaz).

## Simülasyonla doğrulama (`scenario.py`, `validate.py`)

Donanım olmadan gerçekçi iniş: paraşüt salınımı, rüzgâr, IMU gürültü + bias (complementary filtreden geçerek),
tek noktalı LiDAR (menzil, gürültü, kopma), GNSS 2.5 m CEP, eğimli / taşlı / pürüzlü arazi.
`terrain_lidar.py` Halime'nin modülü gelene kadar aynı çıktıyı üreten GEÇİCİ arazi analizidir.

```bash
python -m navigation.landing_zone.validate --runs 40 --out validation_out   # ~5 dk, grafikler + summary.json
```

**Güncel varsayımlar (13 Ara):** iniş hızı **9–20 m/s** (şartname 4.2.8; ilk sürüm 5–8 m/s varsaymıştı),
takımın COTS listesindeki LiDAR **LightWare SF30/D** (tek nokta, 0.2–200 m) ve görev yükü kartındaki IMU **LSM6DSV32X** (15 Ara revizyonu; önceki LSM6DSOX ile aynı davranış, manyetometresiz)
(manyetometre yok) eklendi. LiDAR'ın açıldığı irtifa = min(menzil, 150 m).

1200 iniş (40 koşu × 5 arazi × 3 LiDAR × 2 IMU), iniş hızı 9–20 m/s:

| LiDAR + IMU | Düz | 7° eğim | 14° yamaç: yanlış seçim | Taşlı: yanlış seçim | Görülen bölge |
|---|---|---|---|---|---|
| TFmini 12 m + manyetometresiz | karar %75, eğim hatası 1.4° | karar %52, 3.5° | %10 | %38 | 0.8 / 9 |
| SF30/D 200 m + manyetometresiz (**şu anki kart**) | %100, 3.6° | %70, **8.5°** | **%18** (eğim hatası 13.5°) | %42 | 5.0 / 9 |
| SF30/D 200 m + manyetometreli | %100, 1.5° | %100, 1.3° | %10 | %45 | 4.9 / 9 |
| LIDAR-Lite 40 m + manyetometreli | %100, 1.7° | %100, 1.4° | %8 | %42 | 3.0 / 9 |

"Karar" = güvenli bölge seçilebilen iniş oranı. Dik yamaçta doğru davranış "güvenli bölge yok"tur; oradaki her seçim yanlıştır.

| Bulgu | Sonuç |
|---|---|
| **SF30/D menzil sorununu çözüyor** | 12 m LiDAR gerçek iniş hızında bölgelerin ~1/9'unu görüyor, düz zeminde bile karar %75; SF30/D ~5/9 bölge, düz zeminde %100 |
| **Uzun menzil + manyetometresiz IMU kötü bir ikili** | Yön (yaw) kayınca uzaktaki noktalar yanlış yere oturur; hata mesafeyle büyür. SF30/D + LSM6DSV32X'te 7° eğimde ort. 8.5°, 14° yamaçta 13.5° eğim hatası |
| Manyetometre eklenince | Eğim hatası 1.3–2.0°'ye iniyor (SF30/D). Kart değişmeyecekse yön için GNSS rota açısı (MAX-M10S, parafoil ileri süzülürken) yedek olarak kullanılabilir |
| Tek noktalı LiDAR ve taşlar | Taşların ~%2'si ışının altına giriyor; taşlı arazide %38–45 yanlış seçim. Menzil bunu düzeltmiyor: tek ışın ince bir çizgi tarar |
| Ölçüm gürültüsü tabanı | ~4.5 cm; düzlükten karesel olarak çıkarılıyor |

Simülasyonla bulunup düzeltilen hata: hiç görülmemiş bölgeler "bilinmiyor = 50 puan" ile seçilebiliyordu
(`test_unobserved_zone_never_selected`).

**Donanım önerileri (öncelik sırasıyla):** (1) Manyetometre (ana karta ya da ayrı modül: ör. LIS3MDL, MMC5983MA) —
SF30/D ile en büyük kazanç bu. (2) Taşlar için tek ışın yeterli değil: Alparslan'ın COTS notundaki "SF30/D ile iniş alanı
algoritması onayı (D-51)" sorusuna cevabım: eğim ve düzlük için **onay**, engel (taş) tespiti için **şartlı** — ya
taramalı/çok noktalı bir sensör ya da engel kararının "görülmedi = bilinmiyor" olarak raporlanması gerekir.

## Sümeyra'nın sorularına cevaplar (GCS README, "Ekipten beklenen cevaplar" → Elif)

**1. SAFE / RISKY / UNSAFE eşikleri ne? Durumu kim hesaplayacak?**
Görev yükü hesaplayıp gönderir; GCS skordan durum türetmemeli (doğru karar, mevcut davranış da bu).
Eşikler: herhangi bir kriter UNSAFE ise skor 0 ve UNSAFE (veto); aksi halde skor ≥ 75 SAFE, 40–75 RISKY, < 40 UNSAFE,
bir kriter RISKY ise en iyi ihtimalle RISKY. Kriter eşikleri yukarıdaki tabloda. Önerilen kodlama: `FLAGS` bit 2–3 =
0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE (kameradan boşalan bitler).

| Görev yükü durumu | LZ_SCORE | Status | Zone | GCS'de |
|---|---|---|---|---|
| Bölge seçildi | 0–100 | 1/2/3 | `'A'`–`'I'` | Zone A · 90 · SAFE |
| Güvenli bölge yok | 0 | 3 UNSAFE | en az riskli bölge (yoksa 0) | Zone B · 0 · UNSAFE |
| Karar askıda (aşırı açı, IMU yok) | `0xFF` | 0 | 0 | NO DATA |

`LandingResult.gcs_fields()` bunu doğrudan `landing_score`, `landing_status`, `landing_zone` anahtarlarıyla üretir (değer yoksa anahtar yok = NO DATA).

**2. Landing Zone neyi ifade edecek?**
Bölge adı: görev yükünün altındaki 3×3 ızgarada `A`–`I` (6 m'lik hücreler, soldan sağa, kuzeyden güneye; `E` = tam altı).
TELEMETRY'de `u8` (ASCII harf) yeterli. Seçilen bölgenin koordinatı ayrıca `0x04 LANDING_ZONE` paketinde (lat/lon × 1e7; v0.3'te 1 Hz, 5 Hz önerildi);
GCS "BEST LANDING ZONE" olarak harita/koordinat gösterebilir.

**3. YAW aralığı?**
Pakete **±180°** (`[-180, 180)`) gönderilir: `navigation.imu.orientation.yaw_for_packet()`. Filtre içeride 0–360 kullanıyor ama
`i16 × 0.01°` 0–360'ı taşıyamaz. GCS göstermek için `yaw % 360` yapabilir. Not: manyetometresiz IMU'da (MPU6050, LSM6DSV32X) yaw
mutlak yön değil, başlangıca göre göreli ve kayan bir açıdır; GCS'de "yaw (göreli)" yazılması önerilir.
