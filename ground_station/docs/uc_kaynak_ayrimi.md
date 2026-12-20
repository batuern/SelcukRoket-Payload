# Üç kaynak neden ayrı, nasıl ayrılıyor

Sözleşme **TASLAK** (Aviyonik Bölüm 2 rehberi). Kesin sayılar kodda tek yerde: `ground_station/contract.py`.

| | Özgün UKB | Görev yükü | Sky Logic V2 |
|---|---|---|---|
| Radyo | 433.4 MHz | 869.525 MHz | kendi radyosu + SkyGround |
| Kanal baytı | `0x01` | `0x02` | yok (ayrı COM port) |
| Kaynak kimliği | `0xA1` (örnek değer) | `0xA2` (örnek değer) | – |
| Paket | 37 bayt, little-endian | 37 bayt, little-endian | 56 bayt, big-endian |
| Hız: rampa / uçuş / iniş | 0.5 / 10 / 0.5 Hz | 0.5 / 5 / 0.5 Hz | doğrulanmadı |
| Kayıt dosyası | `oukb.csv` | `payload.csv` | henüz yok |
| GCS'de durumu | çalışıyor (simülatörle) | çalışıyor (simülatörle) | sadece boş panel |

## Neden ayrı
- Şartname 4.6.33: uçuş bilgisayarları arasında hiçbir bağlantı olamaz (eleme). Veriler ancak yerde, ekranda yan yana gelir.
- Her birinin vericisi, alıcısı, paket içeriği ve hızı farklı.
- Biri bozulunca diğerinin sağlam olduğu görülmeli.

## GCS'de nasıl ayrılıyor
1. Çerçevedeki **kanal baytı** kaynağı söyler. Tek port da iki ayrı port da olur.
2. Paketin ilk baytı (**kaynak kimliği**) kanalla uyuşmalı. Uyuşmazsa paket atılır, `BAD_SOURCE` yazılır.
3. Her kaynağın kendi takipçisi (`SourceTracker`), paneli, sayaçları ve CSV dosyası var.

## Karışırsa ne olur
İki paket de 37 bayt. Kontrol olmasa görev yükü paketi Ö-UKB gibi çözülür, CRC doğru olduğu için hata çıkmaz,
ekranda **inandırıcı ama yanlış** konum ve irtifa görünür. Kurtarma ekibi yanlış yere gidebilir.
