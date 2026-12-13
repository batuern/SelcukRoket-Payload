# Ornek paketler (otomatik uretildi - `python packet.py`)

Tum degerler hex, little-endian. Uretici: `packet.py`.

### 1. TELEMETRY - IDLE (rampada, GNSS ve IMU gecerli, LiDAR gecersiz)
state=IDLE lat=38.0247 lon=32.5069 alt=1020.00 m az=1.000 g yaw=90.00 flags=GNSS_OK|IMU_OK

`55 bayt`
```
AA 55 2A 01 64 00 10 27 00 00 00 D8 1B AA 16 C8 28 60 13 70 8E 01 00 01 00 FE FF E8 03 00 00 00 00 00 00 32 00 9C FF 28 23 FF FF FF 08 20 03 00 FF FF FF FF 73 B1 BB
```

### 2. TELEMETRY - ASCENT (LiDAR menzil disi)
state=ASCENT alt=2500.00 m az=4.500 g lidar=0xFFFE (menzil disi) flags=GNSS_OK|IMU_OK

`55 bayt`
```
AA 55 2A 01 92 09 08 BD 03 00 02 78 2B AA 16 80 34 60 13 90 D0 03 00 64 00 00 00 94 11 19 00 F6 FF 00 00 64 00 C8 00 8C 23 FE FF FF A4 1F 03 00 FF FF FF FF 67 E6 BB
```

### 3. TELEMETRY - DESCENT, Landing Zone skoru hesapli
state=DESCENT alt=450.00 m lidar=450 cm lz_score=87 flags=GNSS_OK|IMU_OK|LZ_STATUS=SAFE zone=E flatness=92 slope=4.20 deg obstacle=0

`55 bayt`
```
AA 55 2A 01 B2 16 88 DD 08 00 04 70 56 AA 16 D0 7A 60 13 C8 AF 00 00 00 00 00 00 E8 03 00 00 00 00 05 00 38 FF 96 00 E0 2E C2 01 57 DC 1E 07 45 5C A4 01 00 52 5A BB
```

### 4. TELEMETRY - LANDED, GNSS kaybi (lat/lon son bilinen deger)
state=LANDED alt=1018.50 m lidar=20 cm lz_score=90 flags=IMU_OK|LZ_STATUS=SAFE (GNSS_OK=0) zone=E flatness=95 slope=3.00 deg obstacle=0

`55 bayt`
```
AA 55 2A 01 F4 1A 50 87 0A 00 05 B0 75 AA 16 C8 A5 60 13 DA 8D 01 00 00 00 00 00 E8 03 00 00 00 00 00 00 00 00 00 00 E0 2E 14 00 5A 14 1E 06 45 5F 2C 01 00 4C E8 BB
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

### 9. LANDING_ZONE - secilen bolge (1 Hz, payload -> yer istasyonu)
zone=E lat=38.02621 lon=32.50905 score=87 status=SAFE(1)

`24 bayt`
```
AA 55 0B 04 B3 16 EC DD 08 00 45 D4 56 AA 16 C4 7C 60 13 57 01 B9 7D BB
```

### 10. GECERSIZ - bozuk CRC (decode reddetmeli)
HEARTBEAT paketinin payload'ındaki STATE baytının bir biti bozuk; alici paketi atar ve crc_err sayacini artirir.

`16 bayt`
```
AA 55 03 02 0E 00 B0 36 00 00 00 00 00 21 66 BB
```
