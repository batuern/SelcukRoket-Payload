# Hakem ekranı ihtiyaçları

## Şartname ne istiyor
| Madde | İstek | Ekranda karşılığı |
|---|---|---|
| 4.6.38 | Hakemlere yer istasyonuna bağlı **ayrı ekran** | "Hakem Ekranı" düğmesi: ikinci monitörde tam ekran, sadece görüntü |
| 4.6.39, 4.8.25 (eleme) | Rampada aktivasyondan sonra en geç 2 dk'da bağlantı | Kaynak başına CANLI / ESKİ / VERİ YOK rozeti. İlk paketin kaçıncı saniyede geldiği ana ekranda ve kayıtta |
| 4.1.9, 4.6.37 (eleme) | Roket ve görev yükü konumu kesintisiz yere | İki kaynağın konumu yan yana, canlı mı değil mi yazıyor |
| 4.3.7 | Bilimsel veri en az 5 Hz | Veri hızı satırı |
| 4.2.17 | Kurtarılan parçanın konumu GCS verisiyle kanıtlanır | Son geçerli konum + kayıt dosyası + harita |
| EK-8 | Kurtarma ekibi tahmini düşme koordinatına gider | Haritada son geçerli konum, yaşı, mesafe/yön, "Konumu kopyala" |
| EK-8 | Hakem kodu görmek ya da değiştirtmek isteyebilir | Kurulum ve çalışma internetsiz, yapı `README.md`'de |

## Ekran kuralları
- Düğme ve giriş alanı yok, hiçbir şey değiştirilemez. Açma ve kapama ana ekrandan.
- Eski veri gri. Konum canlı değilse "SON GEÇERLİ KONUM, ... önce" yazar.
- Simülatör çalışıyorsa üstte "SİMÜLATÖR VERİSİ, GERÇEK UÇUŞ DEĞİL" yazar.
- Tek monitör varsa normal pencere açılır. Monitör kablosu çıkarsa tam ekrandan çıkar, operatörün ekranını kapatmaz.

## Alanda kurulum
1. Monitörü **programı açmadan önce** tak. Windows'ta `Win + P` → **Genişlet** (Yinele değil).
2. Haritada "Yer istasyonunun konumu" kutusuna enlem, boylam yaz ve kaydet. Telefonlar toplanacağı için koordinatı önceden öğren.
3. "Hakem Ekranı" düğmesine bas.
4. Uyku modu ve ekran koruyucu kapalı olsun (120 dk bekleme).

## Cevap bekleyenler
**Danışman**
- Hakemler bu ekranda başka ne görmek ister? Harita da olsun mu?
- Uçuş sonrası veri hangi formatta teslim edilecek?
- Sky Logic verisi de bu ekranda mı görünmeli, yoksa üretici yazılımı mı gösterilecek?

**Mekanik**
- İkinci monitörü kim getiriyor, elektriği nereden alıyor? Güneş altında okunuyor mu?

## Denenmeyenler
İkinci monitör gerçekten takılıp denenmedi, ekran seçimi sahte ekran bilgisiyle test edildi. Uzaktan ve güneşte
okunabilirlik denenmedi.
