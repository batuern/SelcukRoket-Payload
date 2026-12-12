# Payload ↔ Yer İstasyonu Paket Protokolü (v0.2 TASLAK)

> **Durum:** Taslak. Aşağıdaki değerler (baud, Hz, alan listesi) başlangıç önerisidir; ekip onayından sonra `v1.0` olarak işaretlenir. Değişiklik PR ile yapılır ve `Versiyon geçmişi`ne yazılır.

## Özet

| Konu | Karar |
|------|-------|
| Format | **Binary**, little-endian, hizalama (padding) yok |
| Fiziksel katman | UART, **115200 baud, 8N1**, akış kontrolü yok |
| Telemetri hızı | **10 Hz** (TELEMETRY), **1 Hz** (HEARTBEAT), EVENT/CMD/ACK ihtiyaca göre |
| Başlangıç | `0xAA 0x55` (sync) |
| Bitiş | `0xBB` (end) |
| CRC | **CRC-16/CCITT-FALSE** (poly `0x1021`, init `0xFFFF`, refin/refout yok, xorout yok), test: `"123456789"` → `0x29B1` |
| Seq | Var, `u16`, her gönderilen pakette +1, 65535'ten sonra 0'a sarar. Kayıp paket = sıra atlaması |
| T | Var, `T_MS` `u32`, payload açılışından beri milisaniye |
| Frame | **Yok** (kamera projeden çıkarıldı, v0.2'de `FRAME` alanı kaldırıldı) |

Text yerine binary seçildi: bant genişliği ve ayrıştırma maliyeti düşük, CRC ile bozuk paket kesin tespit edilir. Hata ayıklama için `packet.py` decode eder; ham akışı okunur yapmak isteyenler onu kullanır.

Bant genişliği: TELEMETRY 50 bayt × 10 Hz = 500 B/s. 115200 baud ≈ 11 520 B/s kapasite → yaklaşık %4–5 kullanım.

## Çerçeve (frame) yapısı

```
ofs  alan   tip  açıklama
 0   SYNC   2    0xAA 0x55
 2   LEN    u8   PAYLOAD uzunluğu (bayt)
 3   TYPE   u8   paket tipi
 4   SEQ    u16  sıra numarası
 6   T_MS   u32  ms (açılıştan beri)
10   PAYLOAD LEN bayt
10+LEN CRC  u16  LEN..PAYLOAD sonu üzerinden (SYNC ve END hariç)
12+LEN END  u8   0xBB
```

Toplam uzunluk = `LEN + 13`. Alıcı: `AA 55` bulur → `LEN` okur → `LEN+13` bayt toplar → END ve CRC doğrular; hatalıysa paketi atar, bir sonraki `AA 55`'i arar, `crc_err` sayacını artırır.

## Paket tipleri

| TYPE | Ad | Yön | Hız |
|------|----|-----|-----|
| `0x01` | TELEMETRY | payload → yer | 10 Hz |
| `0x02` | HEARTBEAT | payload → yer | 1 Hz |
| `0x03` | EVENT | payload → yer | olay anında |
| `0x10` | CMD | yer → payload | komut anında |
| `0x11` | ACK | payload → yer | CMD'ye yanıt |

### 0x01 TELEMETRY (LEN = 37)

| Alan | Tip | Birim / ölçek | Geçersiz değer |
|------|-----|---------------|----------------|
| STATE | u8 | 0 IDLE, 1 ARMED, 2 ASCENT, 3 APOGEE, 4 DESCENT, 5 LANDED | – |
| LAT | i32 | derece × 1e7 | – (FLAGS.GNSS_OK=0 ise eski değer) |
| LON | i32 | derece × 1e7 | – |
| ALT | i32 | cm (deniz seviyesine göre) | – |
| ACC_X, ACC_Y, ACC_Z | i16 ×3 | mg (1 g = 1000) | – |
| GYR_X, GYR_Y, GYR_Z | i16 ×3 | 0.1 °/s | – |
| ROLL, PITCH, YAW | i16 ×3 | 0.01 ° | – |
| LIDAR | u16 | cm | `0xFFFF` |
| LZ_SCORE | u8 | Landing Zone skoru 0–100 | `0xFF` |
| BATT | u16 | mV | – |
| FLAGS | u8 | bit0 GNSS_OK, bit1–7 ayrılmış (0; eski CAM_OK biti kaldırıldı) | – |

### 0x02 HEARTBEAT (LEN = 3)
`STATE u8, ERRORS u16` (hata bit maskesi, 0 = sorun yok; bitler `docs/`ta tanımlanacak).

### 0x03 EVENT (LEN = 3)
`EVENT u8, ARG u16`. Olaylar: `0x01` ARMED, `0x02` LAUNCH, `0x03` APOGEE (ARG = irtifa/10 m), `0x04` DEPLOY, `0x05` LANDED.

### 0x10 CMD (LEN = 3)
`CMD u8, ARG u16`. Komutlar: `0x01` ARM, `0x02` DISARM, `0x03` RESET_COUNTERS.

### 0x11 ACK (LEN = 2)
`CMD u8` (yanıtlanan komut), `STATUS u8` (0 = OK, 1 = geçersiz, 2 = reddedildi).

## Örnekler

Bkz. [`examples.md`](examples.md) — 9 paket (4 TELEMETRY, HEARTBEAT, EVENT, CMD, ACK, 1 bozuk CRC). Dosya `packet.py` ile üretilir ve doğrulanır:

```bash
python -I common/protocol/packet.py
```

## Açık sorular (ekip onayı bekliyor)

- [ ] Baud 115200 yeterli mi, radyo modülünün hızı kısıtlıyor mu?
- [ ] Alan listesi: Elif ve Halime (LiDAR/navigation) eksik/fazla alan var mı kontrol etsin.
- [ ] TEKNOFEST şartnamesi zorunlu bir telemetri formatı veya hızı veriyor mu? Veriyorsa bu belge ona uyarlanır.
- [ ] STM32 tarafı `float` kullanıyorsa ölçekli tamsayıya dönüşüm `embedded/` içinde yapılır.

## Versiyon geçmişi

- v0.2 (2026-12-12): kamera iptal. `FRAME` (u16) alanı ve `CAM_OK` biti kaldırıldı. TELEMETRY LEN 39 → 37, toplam çerçeve 52 → 50 bayt. **Wire format değişti**: STM32 encoder ve GCS decoder v0.2'ye göre güncellenmeli. Örnek 1 (FLAGS=GNSS_OK) ve örnek 9 (bozulan bayt STATE) düzeltildi.
- v0.1 (2026-12-01): ilk taslak.
