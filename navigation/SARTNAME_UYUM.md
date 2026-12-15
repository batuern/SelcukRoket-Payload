# Görev yükü yazılımı: şartname uyumu ve takım kararları

Kaynak: TEKNOFEST 2026 Roket Yarışması Teknik Şartnamesi (v1.9), EK-5 Bilimsel Görev Yükleri, EK-13 Bilimsel
Görev Yükü Değerlendirme Formu ve Notion'daki takım kararları (13 Aralık 2026 itibarıyla). Hazırlayan: Elif.

## 1. Şartname maddeleri ve yazılımdaki karşılığı

| Madde | Ne istiyor | Yazılımda karşılığı | Durum |
|---|---|---|---|
| 4.2.8 | Görev yükü iniş hızı **9–20 m/s** | Simülasyon artık 9–20 m/s ile çalışıyor (`scenario.py`, `validate.py`) | Tamam |
| 4.3.7 | Bilimsel veri yer istasyonuna **en az 5 Hz** inmeli, yoksa "kısmî başarı" | TELEMETRY 10 Hz (skor, durum, bölge). `0x04 LANDING_ZONE` (koordinat) v0.3'te 1 Hz | **5 Hz'e çıkarılmalı** (Batu) |
| EK-5 1.5 | Veriler kesintisiz iletilmeli **ve görev yükü üzerinde de depolanıp** Komite'ye teslim edilmeli | `onboard_log.py`: nav / zones / decisions CSV, SD karta | Kod hazır, karta bağlanacak |
| EK-5 1.1–1.2 | Bilimsel görevi takım tanımlar; başarı ölçütleri ve puanlama ÖTR'de kabaca, KTR'de ayrıntılı önerilir, Komite onaylar | Veto kuralı, SAFE/RISKY/UNSAFE eşikleri, "güvenli bölge yoksa en az riskli bölge" davranışı başarı ölçütü olarak yazılmalı | KTR'ye girecek |
| EK-5 1.7 | Görev yükünde sıcak/soğuk gaz üreteci ve piroteknik **yasak** | Paraşüt bırakma (cut-away) servo/mekanik olmalı | Mekanik/Kurtarma |
| 4.1.9, 4.2.17 | Görev yükünün anlık konumu yer istasyonuna kesintisiz; konum indirilen veriyle kanıtlanır | NavData (GNSS) TELEMETRY'de 10 Hz; GCS kaydediyor | Tamam |
| 4.3.4–4.3.5, EK-13 | Bilimsel görev zorluğuna göre ilave puan: Basit en çok 50, Orta 100, Karmaşık 150 (kısmî başarıda daha az) | Zorluğu Komite, EK-13 formundaki tanıma bakarak belirler | Form doldurulacak |
| 4.3.7 | Bilimsel görev yükü apogee'de ayrılır; görev uçuşun herhangi bir aralığında yapılabilir | LiDAR inişin son bölümünde açılır (min(menzil, 150 m)) | Tamam |

Not: Şartname her durumda bir iniş koordinatı göndermeyi zorunlu tutmuyor; bu yüzden "güvenli bölge yoksa ne
gönderilir" bizim başarı ölçütümüzün parçası. Karar: en az riskli gözlenmiş bölge, skor 0 ve UNSAFE etiketiyle.

## 2. Notion'daki takım kararları (yazılımı etkileyenler)

Kaynak: "Görev Yükü Elektronik Bileşen Listesi" (PRD_GY_A3 COTS, 10 Ara), mekanik görevler, Görev Yükü Mimarisi.

| Konu | Karar | Yazılıma etkisi |
|---|---|---|
| Ana kart (15 Ara revizyonu) | Görev yükü ayrı STM32F405 kartı: BMP581 (basınç) + LSM6DSV32X (IMU, ±32 g) + INA226 (batarya) + MAX-M10S (GNSS) + SF30/D (JST-GH, UART/I2C) + 2 servo + buzzer + flaşör. Planda telsiz E22-400M22S, MicroSD yok | IMU'da **manyetometre yok** → yaw kayar. **MicroSD planda yok** → EK-5 1.5 için gerekli. Telsiz için bkz. `DONANIM_REVIZYONU.md` |
| LiDAR | LightWare SF30/D, tek nokta, 0.2–200 m | Simülasyona eklendi. Menzil sorunu çözülüyor, taş tespiti sorunu kalıyor |
| Paraşüt | Otonom güdümlü ram-air parafoil, 2 fren servosu (DS3235SG) | Seçilen bölgeye yönelmek mümkün; iniş kararının servo kontrolüne bağlanması gerekecek |
| Ek mekanizmalar (Alparslan'ın notu) | Yere değince paraşütü bırakan servo; yere 1 m kala LiDAR'ı içeri çeken mekanizma | SF30/D en kısa 0.2 m ölçüyor; LiDAR içeri çekilmeden önce son kararın verilmiş olması gerekir. Bırakma servosu piroteknik olamaz (EK-5 1.7) |
| Mimari | LiDAR + IMU + GNSS → görev yükü STM32F405 kartı → telemetri → GCS (ayrı Linux bilgisayar yok) | Python kodu referans ve test vektörü; uçuş kodu STM32'de C ile (Batu, PR #15 yorumu) |

## 3. Açık sorular

1. **Payload Computer hangisi?** *(15 Ara: çözüldü, ayrı bilgisayar yok, görev yükü STM32F405 kartı.)* Mimari sayfası Raspberry Pi / Jetson diyor; COTS listesinde ise sadece STM32F405 ana kart
   var. Mekanik "Kuvvet Tespiti B" görevinde ise Pixhawk 4, Benewake TF03, RPi 4, RFD900 geçiyor (eski liste olabilir).
   Ayrı bir Linux bilgisayar yoksa arazi analizi + iniş algoritmasının STM32'ye C ile taşınması gerekir. → Batu / Alparslan
2. **Manyetometre eklenebilir mi?** Simülasyonda SF30/D + manyetometresiz IMU ile 7° eğimde ortalama eğim hatası 8.5°,
   manyetometreyle 1.3°. Eklenemezse GNSS rota açısı (parafoil ileri süzülürken) yaw için yedek olarak kullanılabilir.
   → Aviyonik (Sinan)
3. **Taş tespiti:** Tek ışınlı LiDAR taşların çok azını görüyor. Ya taramalı sensör ya da engel kararının "görülmedi =
   bilinmiyor" olarak raporlanması (şu anki davranış: gözlenmemiş bölge seçilmez). → Takım kararı
4. **LANDING_ZONE paketi 5 Hz** (şartname 4.3.7). → Batu
5. **Bilimsel görev tanımı ve başarı ölçütleri** EK-13 formuna ve KTR'ye yazılmalı (zorluk derecesi buna göre verilir). → Alparslan
