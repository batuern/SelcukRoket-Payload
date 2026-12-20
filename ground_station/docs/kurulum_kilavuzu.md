# Kurulum ve kullanım kılavuzu (Windows, PowerShell)

Komutlar deponun ana klasöründen çalıştırılır (içinde `ground_station` klasörü görünen yer).

## 1. Kurulum (internet varken, evde)
1. [Python](https://www.python.org/downloads/) 3.12 ya da üstünü kur. Kurulumda **Add python.exe to PATH** işaretli olsun.
2. PowerShell'i aç:
```
git clone https://github.com/batuern/SelcukRoket-Payload.git
cd SelcukRoket-Payload
python -m venv .venv
.venv\Scripts\python -m pip install -r ground_station\requirements.txt pytest
.venv\Scripts\python -m pytest tests
```
Son satırda `passed` yazmalı, `failed` olmamalı.

## 2. Yedek bilgisayar için internetsiz kurulum
Alanda internet yok (EK-8). Evde paketleri indir, USB belleğe depo klasörüyle birlikte koy (yaklaşık 280 MB):
```
python -m pip download -r ground_station\requirements.txt pytest -d paketler
```
Diğer bilgisayarda, internet olmadan:
```
python -m venv .venv
.venv\Scripts\python -m pip install --no-index --find-links paketler -r ground_station\requirements.txt pytest
```
İki bilgisayarda da **aynı Python sürümü** olmalı (ör. ikisi de 3.13). Python'un kurulum dosyasını da USB belleğe koy.

## 3. Çalıştırma
**Simülatörle** (iki ayrı PowerShell penceresi):
```
.venv\Scripts\python -m ground_station.tools.telemetry_sim --hatali
.venv\Scripts\python -m ground_station.gui.gcs_app
```
İkinci pencerede program açılınca **Bağlan**'a bas.

**Gerçek alıcıyla:**
1. Portu bul: `.venv\Scripts\python -m serial.tools.list_ports`. Alıcıyı takmadan ve taktıktan sonra çalıştır,
   **yeni çıkan** port alıcıdır. Bilgisayarda başka COM portları da olabilir (Bluetooth gibi).
2. `.venv\Scripts\python -m ground_station.gui.gcs_app --port COM5` (iki alıcı varsa `--port COM5,COM6`)
3. **Bağlan**'a bas. 2 dakika içinde iki kaynak da CANLI olmalı (4.6.39).

**Eski kaydı oynatma:** "Kes" → "Kayıt Aç" → "Tekrar oynat..." → `logs` içinden oturum klasörü.

## 4. Yarışma günü
**Evden çıkmadan:**
- [ ] Kurulum ve testler iki bilgisayarda da tamam, USB bellekte depo + `paketler` + Python kurulum dosyası var
- [ ] Yer istasyonunun koordinatı kağıda yazıldı (telefonlar toplanıyor)
- [ ] Diskte en az 5 GB boş yer var
- [ ] Windows güncellemesi duraklatıldı
- [ ] Yedek USB kablosu ve laptop şarjı / güç kaynağı çantada

**Alanda:**
- [ ] Uyku modu ve ekran koruyucu kapalı (120 dk bekleme + 60 dk kurtarma)
- [ ] İkinci monitör takıldı, `Win + P` → Genişlet, sonra program açıldı
- [ ] Haritaya yer istasyonunun konumu girildi
- [ ] Bağlan'a basıldı, alt çubukta "● KAYIT" yazıyor ve "son yazma" saati ilerliyor
- [ ] İki kaynak da CANLI, "Geçersiz çerçeve: yok"
- [ ] Hakem Ekranı açıldı, üstünde sarı uyarı bandı **yok** (varsa veri simülatörden ya da kayıttan geliyor)

**Uçuştan sonra:** "Kes"e kurtarma bitmeden **basma**. Bitince `logs` klasörünü hemen USB belleğe kopyala.
Kayıtları Excel'de açıp **kaydetme**, dosyayı bozuyor.

## 5. Sorun çözme
| Belirti | Sebep ve çözüm |
|---|---|
| `No module named ground_station` | Yanlış klasördesin, deponun ana klasörüne geç |
| `No module named PySide6` / `serial` | Komutun başında `.venv\Scripts\` yok ya da kurulum yapılmadı |
| PORT HATASI | Kablo, port adı, ya da portu başka program açmış (Arduino, seri monitör). Düzelince kendi bağlanır |
| Port açık ama VERİ YOK | Alıcı kartı paket almıyor. Frekans, SF, BW, CR ve sync word iki tarafta aynı mı? |
| `BAD_SOURCE` artıyor | Kartın kaynak kimliği farklı: `contract.py` → `SOURCE_IDS` |
| `CRC_ERROR` sürekli artıyor | Hız (115200) ya da paket formatı `contract.py` ile uyuşmuyor |
| DİSKE YAZILAMIYOR | Disk dolu. Yer aç, kayıt kendi devam eder |
| Geçersiz çerçeve var ama ekran çalışıyor | Bozuk paketler atılıyor, sorun yok. Ham kayıtta hepsi duruyor |

## 6. Donanım gelince ilk test
Hiçbiri henüz yapılmadı. Sonuçlar [test raporuna](test_raporu_rev04.md) eklenecek.
1. `contract.py`'deki TASLAK değerleri Aviyonik'in son sözleşmesiyle karşılaştır.
2. Bağlan: iki kaynak CANLI, `BAD_SOURCE` ve `CRC_ERROR` yok. Konum ve batarya gerçekle uyuşuyor mu?
3. 5 dakika kaydet, `python -m ground_station.session_logging.rate_report logs\<oturum>` ile görev yükünün uçuş
   modunda en az 5 Hz geldiğini doğrula (4.3.7).
4. USB kablosunu çek, tak: HATA olmalı, sonra kendi bağlanmalı.
5. İkinci monitörle hakem ekranını aç, kabloyu çek: ana ekran açık kalmalı.
6. 3 saat kesintisiz çalıştır.
