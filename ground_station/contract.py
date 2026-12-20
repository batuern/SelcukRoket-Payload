"""Telsiz paketi ve seri çerçeve sözleşmesi. Format değişirse ÖNCE bu dosya değişir.

TASLAK: sayılar Aviyonik "Bölüm 2" rehberinden. Onay gelince common/protocol/ altına taşınması önerilecek.
"""
import struct

CONTRACT_STATUS = "TASLAK – Aviyonik onayı bekleniyor (Bölüm 2 rehberi)"

# ---------------------------------------------------------------- kaynaklar
OUKB, PAYLOAD, SKYLOGIC = "OUKB", "PAYLOAD", "SKYLOGIC"
CHANNELS = {0x01: OUKB, 0x02: PAYLOAD}         # seri çerçevedeki kanal baytı -> kaynak
SOURCE_IDS = {OUKB: 0xA1, PAYLOAD: 0xA2}       # TASLAK: paketin 0. baytı, rehberdeki ÖRNEK değerler

# ---------------------------------------------------------------- seri çerçeve (alıcı MCU -> bilgisayar)
# AA 55 | uzunluk=40 | kanal | 37 bayt LoRa paketi | RSSI | SNR | CRC        "<" = little-endian, boşluksuz
SYNC = b"\xAA\x55"
FRAME_FMT = "<2sBB37sbbH"
FRAME_SIZE = struct.calcsize(FRAME_FMT)        # 45
FRAME_LEN = 40                                 # kanal + paket + RSSI + SNR (1 + 37 + 1 + 1)
SNR_SCALE = 0.25                               # dB
BAUD = 115200

# ---------------------------------------------------------------- LoRa paketleri (37 bayt)
PACKET_SIZE = 37
# kimlik, sayaç, zaman, durum, enlem, boylam, GPS irtifa, uydu+fix, baro irtifa, batarya, bilimsel veri
PAYLOAD_FMT = "<BHHBiiHBhB17s"
# kimlik, sayaç, zaman, durum, baro irtifa, dikey hız, basınç, ivme xyz, açı xyz, enlem, boylam,
# GPS irtifa, uydu+fix, batarya
OUKB_FMT = "<BHHHHhH3h3hiiHBB"

TIME_SCALE = 0.1                               # sn. uint16 olduğu için 109.2 dakikada taşar
LATLON_SCALE = 1e-7                            # derece
GPS_ALT_SCALE = 0.2                            # m
BATT_SCALE = 0.1                               # V
PAYLOAD_BARO_SCALE = 0.5                       # m, rampaya göre
OUKB_BARO_SCALE = 0.2                          # m, referansı belli değil (deniz seviyesi olabilir)
VSPEED_SCALE = 0.1                             # m/s
PRESSURE_SCALE = 0.02                          # hPa
ACC_SCALE = 0.01                               # g
ANGLE_SCALE = 0.01                             # derece

# Durum bitleri: bit numarası -> ad
PAYLOAD_BITS = {0: "GPS geçerli", 1: "Kalkış", 2: "Ayrıldı", 3: "Paraşüt açık", 4: "Yere indi",
                5: "SD kayıt", 6: "Bilimsel görev", 7: "Batarya düşük"}
OUKB_BITS = {0: "Kalkış", 1: "Motor süresi doldu", 2: "Min irtifa aşıldı", 3: "Açı/ivme eşiği",
             4: "Alçalıyor", 5: "Sürüklenme paraşütü emri", 6: "Belirlenen irtifanın altı",
             7: "Ana paraşüt emri"}             # 8-15 rezerve (gönderim modu yazılacak, hangi bit belli değil)

# ---------------------------------------------------------------- uçuş modu ve zaman eşikleri (TASLAK)
RAMPA, UCUS, INIS = "RAMPA", "UÇUŞ", "İNİŞ"
STALE_S = {RAMPA: 6.0, UCUS: 1.0, INIS: 6.0}   # bu kadar sn paket gelmezse veri ESKİ
MIN_PAYLOAD_HZ = 5.0                           # şartname 4.3.7 (sadece uçuşta)
FIRST_PACKET_LIMIT_S = 120.0                   # şartname 4.6.39: rampada en geç 2 dk'da bağlantı


def crc16_ccitt_false(data):
    """CRC-16/CCITT-FALSE: polinom 0x1021, başlangıç 0xFFFF. b"123456789" -> 0x29B1."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc = crc << 1
            crc &= 0xFFFF
    return crc
