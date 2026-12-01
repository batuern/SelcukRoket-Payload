# Ornek paketler (otomatik uretildi - `python packet.py`)

Tum degerler hex, little-endian. Uretici: `packet.py`.

### 1. TELEMETRY - IDLE (rampada, GNSS fix var, LiDAR gecersiz)
state=IDLE lat=38.0247 lon=32.5069 alt=1020.00 m az=1.000 g yaw=90.00

`52 bayt`
```
AA 55 27 01 64 00 10 27 00 00 00 D8 1B AA 16 C8 28 60 13 70 8E 01 00 01 00 FE FF E8 03 00 00 00 00 00 00 32 00 9C FF 28 23 FF FF 00 00 FF 08 20 00 59 17 BB
```

### 2. TELEMETRY - ASCENT
state=ASCENT alt=2500.00 m az=4.500 g lidar=5000 cm frame=735 flags=GNSS_OK

`52 bayt`
```
AA 55 27 01 92 09 08 BD 03 00 02 78 2B AA 16 80 34 60 13 90 D0 03 00 64 00 00 00 94 11 19 00 F6 FF 00 00 64 00 C8 00 8C 23 88 13 DF 02 FF A4 1F 01 3D 2A BB
```

### 3. TELEMETRY - DESCENT, Landing Zone skoru hesapli
state=DESCENT alt=450.00 m lidar=450 cm lz_score=87 flags=GNSS_OK|CAM_OK

`52 bayt`
```
AA 55 27 01 B2 16 88 DD 08 00 04 70 56 AA 16 D0 7A 60 13 C8 AF 00 00 00 00 00 00 E8 03 00 00 00 00 05 00 38 FF 96 00 E0 2E C2 01 CF 06 57 DC 1E 03 19 BF BB
```

### 4. TELEMETRY - LANDED, GNSS kaybi (lat/lon son bilinen deger)
state=LANDED alt=1018.50 m lidar=20 cm lz_score=90 flags=CAM_OK (GNSS_OK=0)

`52 bayt`
```
AA 55 27 01 F4 1A 50 87 0A 00 05 B0 75 AA 16 C8 A5 60 13 DA 8D 01 00 00 00 00 00 E8 03 00 00 00 00 00 00 00 00 00 00 E0 2E 14 00 D0 07 5A 14 1E 02 25 1A BB
```

### 5. HEARTBEAT (state=ARMED, hata maskesi=0)
state=ARMED errors=0x0000

`16 bayt`
```
AA 55 03 02 0C 00 E0 2E 00 00 01 00 00 17 5D BB
```

### 6. EVENT - APOGEE (event=0x03, arg=irtifa/10 m)
event=APOGEE arg=300 -> 3000 m

`16 bayt`
```
AA 55 03 03 C3 0B 2C 98 04 00 03 2C 01 3D 7A BB
```

### 7. CMD - ARM (yer istasyonu -> payload)
cmd=ARM arg=0

`16 bayt`
```
AA 55 03 10 01 00 88 13 00 00 01 00 00 40 08 BB
```

### 8. ACK - ARM kabul edildi (payload -> yer istasyonu)
cmd=ARM status=OK(0)

`15 bayt`
```
AA 55 02 11 0D 00 9C 13 00 00 01 00 F4 CD BB
```

### 9. GECERSIZ - bozuk CRC (decode reddetmeli)
HEARTBEAT paketinin bir biti (t_ms) bozuk; alici paketi atar ve crc_err sayacini artirir.

`16 bayt`
```
AA 55 03 02 0E 00 B0 36 00 00 00 00 00 21 66 BB
```
