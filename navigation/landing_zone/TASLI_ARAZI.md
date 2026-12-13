# Taşlı arazi: LiDAR neden taşları görmüyor, ne yapılabilir?

Alparslan'ın sorusu (13 Ara): "Taşlı arazide %38-45 yanlış seçim çok yüksek; Aksaray'daki iniş alanı muhtemelen
taşlı. Taşlarda boyut sınırı var mı, yoksa her taşta mı LiDAR haritalandıramıyor?" Ayrıca görülmeyen bölge
"bilinmiyor" sayılmamalı, çünkü taşlı arazide neredeyse her yer bilinmiyor olur.

## Kısa cevap

**Sorun taşın boyutu değil, ışının araziyi ne kadar taradığı.** Yere dik tek ışınlı SF30/D zeminde ince bir
çizgi çizer: görev yükünün rüzgârla sürüklendiği yol ve salınımın küçük sapmaları. 18 × 18 m iniş alanının
yalnızca ~%20'si taranır. Çizginin üstüne denk gelmeyen taş, boyutu ne olursa olsun görülmez. Büyük taşın
çizgiye denk gelme ihtimali biraz daha yüksektir, o kadar.

- **Boyut sınırı:** 30 cm'den alçak çıkıntılar tanım gereği engel değil, düzlüğü düşüren pürüz sayılıyor
  (`terrain_lidar.OBSTACLE_M`). SF30/D'nin ±5-10 cm doğruluğu 30 cm'lik taşı ayırt etmeye yeter.
- **Ölçüm hızını artırmak çözmüyor:** çizgi sıklaşır ama genişlemez. 1000 ve 10 000 ölçüm/s aynı sonucu verir.
- **Çözüm, ışını döndürmek (konik tarama):** ışın birkaç derece eğilip döndürülürse zeminde daralan halkalar
  çizer ve alanın tamamına yakını taranır.

## Simülasyon

`python -m navigation.landing_zone.scan_coverage --runs 100` (18 × 18 m alan, 10 taş, iniş 9-20 m/s, salınım 5-15°,
rüzgâr ±3 m/s, LiDAR 150 m'de açılır):

| LiDAR kurulumu | Alan kapsaması | 40 cm taş görüldü | 60 cm taş görüldü | 100 cm taş görüldü |
|---|---|---|---|---|
| Yere dik, 100 Hz (şu an) | %20 | %2 | %4 | %14 |
| Yere dik, 1000 Hz | %22 | %10 | %14 | %23 |
| Yere dik, 10 000 Hz | %22 | %10 | %14 | %23 |
| Konik tarama 15°, 10 tur/s, 5000 Hz | %95 | %53 | %74 | %93 |
| Konik tarama 20°, 20 tur/s, 10 000 Hz | %99 | %70 | %88 | %99 |
| Konik tarama 20°, 25 tur/s, 20 000 Hz | %100 | %84 | %95 | %100 |

"Görüldü" = taşın üstüne en az 2 ölçüm düştü. Model yalnızca geometri (açı hatası ve gürültü yok); gerçek
oranlar biraz daha düşük olur, ama farkın büyüklüğü değişmez.

## Parafoil ileri gidiyor: iniş bölgesi taranmış şeritten seçilmeli

Parafoil V2.1 tasarım dokümanına göre (Sefa, 10 Ara) parafoil yerde **16.5-18.4 m/s ileri** gider (L/D 1.5-2),
düşey hız 9.2-11 m/s. Yukarıdaki tablo ise görev yükünün sadece rüzgârla (±3 m/s) sürüklendiğini varsayıyordu.
İleri hız eklenince (`--parafoil`) görev yükü iniş noktası çevresindeki 18 × 18 m alanın üstünden yalnızca son
~1 saniyede geçer; o alanın konik taramayla bile ancak ~%13'ü taranır.

LiDAR ancak üstünden geçtiği araziyi görebildiği için doğru yaklaşım: **süzülürken önündeki/altındaki şeridi
taramak, iniş bölgesini taranmış şeritten seçmek ve parafoili oraya yönlendirmek.** 150 m'den 40 m'ye
(karar irtifası) süzülürken taranan 30 m genişliğindeki şerit (`--serit`):

| LiDAR kurulumu | Şerit kapsaması | Şerit boyu |
|---|---|---|
| Yere dik, 100 Hz (şu an) | %12 | ~176 m |
| Yere dik, 1000 Hz | %14 | ~176 m |
| Konik tarama 15°, 10 tur/s, 5000 Hz | %87 | ~176 m |
| Konik tarama 20°, 20 tur/s, 10 000 Hz | %95 | ~176 m |
| Konik tarama 20°, 25 tur/s, 20 000 Hz | %97 | ~176 m |

Bu, iniş algoritmasının yapısını değiştiriyor ve mekanik (parafoil yönlendirme, Sefa) ile birlikte
kararlaştırılmalı:
1. Bölgeler iniş noktasının çevresinde değil, **uçuş izi boyunca** tanımlanmalı (ör. 6 m'lik hücreler, iz boyunca).
2. Seçimde **ulaşılabilirlik** de hesaba katılmalı: karar irtifasından süzülme oranı (L/D 1.5-2) ve dönüş
   yarıçapıyla ulaşılabilen hücreler.
3. Yönlendirme (fren servoları, PID) seçilen hücrenin koordinatına gider; görev yükü kanatla aynı yöne
   bakar (yayıcı bar, fırdöndü yok), bu yüzden GNSS rota açısı da yön bilgisi verir.

## Seçenekler

| Seçenek | Kapsama | Maliyet / risk |
|---|---|---|
| 1. Konik tarama: SF30/D'nin önüne küçük bir motorla dönen eğik ayna ya da kama prizma (sensör sabit kalır) | ~%95-100 | Mekanik parça + motor; ayna/prizma hizası. SF30/D'nin yüksek ölçüm hızı (20 000/s'ye kadar) kullanılır. Aviyonik'in "sensör yere dik (0°), FOV kapanmasın" şartıyla birlikte değerlendirilmeli |
| 2. SF30/D'yi eğik monte edip görev yükünün dönüşüyle taramak | Görev yükü dönüş hızına bağlı (paraşüt altında yavaş, düzensiz) | Ek parça yok ama kapsama garanti değil |
| 3. Taramalı (çok noktalı) bir LiDAR | Modele göre | Ağırlık, güç, maliyet; menzil |
| 4. Parafoille iniş alanı üstünde tarama manevrası | Manevra süresine bağlı | İniş hızı 9-20 m/s olduğu için LiDAR menzilinde birkaç saniye var |

Önerim: **Seçenek 1**. Görev yükü yazılımı tarafında değişiklik sınırlı. LiDAR ölçümü zemine çevrilirken ışının
o anki açısı (motor açısı) da hesaba katılır (`terrain_lidar.ground_point`). Bu kısım Halime'nin LiDAR modülünde.

## "Bilinmiyor" politikası

Şu an hiç ölçüm düşmeyen bölge seçilmiyor (`score.observed`). Alparslan haklı olarak bunun taşlı arazide
neredeyse her bölgeyi dışarıda bırakacağını söylüyor. Tarama kapsamı %95-100'e çıkarsa bu sorun kendiliğinden
kalkar. Kapsama düşük kalırsa ikinci yol: bölgedeki taş yoğunluğunu taranan çizgiden tahmin etmek (çizgi
üstünde 1 m'de kaç taş görüldü) ve en düşük tahmini yoğunluğa sahip bölgeyi seçmek. Bu daha zayıf bir
çözüm, çünkü tahminin güveni tarama uzunluğuna bağlı.
