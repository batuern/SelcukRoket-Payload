# Kavram notu: seri port, binary veri, CRC

## Seri port
Alıcı kart bilgisayara USB ile bağlanır ve COM port olarak görünür. Veri satır satır değil, bayt bayt akar.
Tek okumada yarım çerçeve ya da iki çerçeve birden gelebilir. Bu yüzden baytlar biriktirilir, çerçevenin
başını ve sonunu program bulur (`telemetry/frames.py`). Baud (115200) iki tarafta aynı olmalı, yoksa çöp okunur.

```python
ser = serial.Serial("COM3", 115200, timeout=0.1)
data = ser.read(45)      # en fazla 45 bayt; 0.1 sn'de gelmezse elindekini döndürür
```

## Binary veri ve ölçekleme
Sayılar yazı olarak değil bayt olarak gönderilir. "38.1234567" yazısı 10 bayt, aynı bilgi `int32` olarak 4 bayt.
Ondalık sayılar tam sayıya çevrilir: 11.7 V, 0.1 ölçeğiyle 117 olarak gider, yerde 0.1 ile çarpılır.
Uydu+fix gibi alanlarda tek bayta iki bilgi sığar: alt 6 bit uydu sayısı, üst 2 bit fix.

```python
struct.unpack("<h", bytes.fromhex("85FF"))   # (-123,)  -> x 0.1 = -12.3 m/s
sats, fix = 0x8C & 0x3F, 0x8C >> 6           # 12 uydu, fix 2 (3D)
```

## Endian
Birden çok baytlı sayının hangi baytının önce geldiğidir. STM32 ve PC little-endian: küçük bayt önce (`<`).
Sky Logic ise big-endian (`>`). Karıştırılırsa program hata vermez, yanlış sayı gösterir. O yüzden testte
bilinen bir değer kontrol edilir.

```python
struct.pack("<H", 1) == b"\x01\x00"
struct.pack(">H", 1) == b"\x00\x01"
```

## CRC
Gönderen, baytlardan 2 baytlık bir kontrol sayısı hesaplayıp sona ekler. Alan aynı hesabı yapar, tutmuyorsa
çerçeve bozuktur ve atılır. Baytları toplamaktan (checksum) daha güvenlidir: iki baytın yer değiştirmesini de
yakalar. Bizimki CRC-16/CCITT-FALSE (polinom 0x1021, başlangıç 0xFFFF).

```python
crc16_ccitt_false(b"123456789") == 0x29B1    # herkesin kullandığı doğrulama değeri
```

## Sayaç ve taşma
Sayaç 16 bit: 65535'ten sonra 0 gelir. Kayıp paket sayısı bu yüzden modüler farkla bulunur. Paket saati de
16 bit (0.1 sn) ve **109.2 dakikada** başa döner. Rampada 120 dk bekleme olabildiği için bu olacak.
Ana zaman bilgisayarın saatidir.

```python
(2 - 65534) % 65536 - 1      # 65534'ten sonra 2 geldi: 3 paket kayıp (65535, 0, 1)
```
