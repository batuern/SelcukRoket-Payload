# Açık konular ve notlar (2026-12-12)

Kamera iptali (PR #10, protokol v0.2) sonrası takip edilecekler.

## Dikkat edilecekler
1. **STM32 encoder v0.2'ye göre yazılmalı.** TELEMETRY artık 50 bayt (LEN 37). `FRAME` ve `CAM_OK` yok. Eski v0.1 paketleri çözülmez. Sahibi: Batu (`embedded/`). Ekibe duyurulacak.
2. **Halime'nin yeni görevi netleşmeli.** README'de "LiDAR veri işleme (Elif ile birlikte)" yazıyor, gerçek iş tanımı (filtreleme, menzil/arıza ayrımı vb.) kendisine söylenecek.
3. **Halime'nin repo daveti süresi dolmuştu**, 2026-12-12'de yeniden gönderildi. Kabul etmesi gerekiyor.

## Protokol kararları (v0.3: PR'da uygulandı, 2026-12-13)
Elif'in önerisi v0.3 olarak uygulandı (PR #12). Aşağıdakilerden hâlâ açık olanlar: Flatness/Slope/Obstacle birimleri (Halime), LiDAR menzili, HEARTBEAT bitleri, baud/radyo, şartname.

Eski liste:
- Flatness, Slope, Obstacle, Landing Zone, Landing Status pakete hangi tip ve ölçekte girecek?
- LiDAR "menzil dışı" ile "arıza" ayrı değer olsun mu? (şu an ikisi de `0xFFFF`)
- IMU için geçerlilik bayrağı (`IMU_OK`, FLAGS bit1 artık boş).
- HEARTBEAT `ERRORS` bitlerinin anlamı.
- YAW aralığı ±180° mi, 0–360° mi? (0–360 `i16 × 0.01°`'ye sığmaz)
- SAFE/RISKY/UNSAFE eşikleri ve durumu kimin hesaplayacağı (Elif).
- LiDAR en yüksek ölçüm mesafesi.
- Gerçek baud ve radyo hava hızı: 10 Hz × 50 bayt sığıyor mu?

## Diğer
- GCS ve STM32 gerçek donanımla (COM port, radyo) henüz denenmedi.
- CI yalnızca Python'u kontrol ediyor, `embedded/` (C) derleme adımı yok.
- GitHub Projects: ekibin panoya erişimi (Settings → Manage access) elle doğrulanmalı. Workflows kuruldu ama yeni PR'lar BACKLOG olarak giriyor (PR OPEN'a otomatik geçmiyor).
- TEKNOFEST şartnamesinde zorunlu telemetri formatı/hızı var mı kontrol edilecek.
