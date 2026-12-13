"""MPU6050 (ya da MPU9250'nin ivme/jiro kısmı) I2C okuyucu — Raspberry Pi için.

    pip install smbus2        # sadece Pi'de gerekir; testler ve simülasyon bunsuz çalışır

Kullanılan IMU modeli kesinleşince (BNO055, ICM-20948 vb.) aynı arayüzle yeni bir okuyucu
eklenir: read() -> ImuSample döndürmesi yeterli, filtre değişmez.
"""
import struct
import time

from navigation.imu.orientation import ImuSample

ADDR = 0x68
PWR_MGMT_1, SMPLRT_DIV, CONFIG, GYRO_CONFIG, ACCEL_CONFIG, ACCEL_XOUT_H = (
    0x6B, 0x19, 0x1A, 0x1B, 0x1C, 0x3B)

# Tam ölçek aralıkları: register değeri -> LSB başına birim
ACCEL_RANGES = {2: (0x00, 16384.0), 4: (0x08, 8192.0), 8: (0x10, 4096.0), 16: (0x18, 2048.0)}
GYRO_RANGES = {250: (0x00, 131.0), 500: (0x08, 65.5), 1000: (0x10, 32.8), 2000: (0x18, 16.4)}


def decode_raw(block, accel_lsb, gyro_lsb):
    """ACCEL_XOUT_H'den başlayan 14 bayt -> (ax, ay, az [g], gx, gy, gz [°/s]). Sıcaklık atlanır."""
    ax, ay, az, _temp, gx, gy, gz = struct.unpack(">hhhhhhh", bytes(block))
    return (ax / accel_lsb, ay / accel_lsb, az / accel_lsb,
            gx / gyro_lsb, gy / gyro_lsb, gz / gyro_lsb)


class MPU6050:
    def __init__(self, bus=1, address=ADDR, accel_g=8, gyro_dps=1000, dlpf=3):
        """accel ±8 g, gyro ±1000 °/s: paraşüt açılma şokunda doymasın diye ±2 g yerine.
        dlpf=3: dahili alçak geçiren filtre ~44 Hz (titreşimi bastırır)."""
        from smbus2 import SMBus          # sadece donanımda gerekli
        self.bus = SMBus(bus)
        self.addr = address
        a_reg, self.accel_lsb = ACCEL_RANGES[accel_g]
        g_reg, self.gyro_lsb = GYRO_RANGES[gyro_dps]
        self.bus.write_byte_data(address, PWR_MGMT_1, 0x01)   # uyandır, saat = gyro X PLL
        time.sleep(0.05)
        self.bus.write_byte_data(address, CONFIG, dlpf & 0x07)
        self.bus.write_byte_data(address, SMPLRT_DIV, 9)       # 1 kHz / (1+9) = 100 Hz
        self.bus.write_byte_data(address, ACCEL_CONFIG, a_reg)
        self.bus.write_byte_data(address, GYRO_CONFIG, g_reg)

    def read(self):
        block = self.bus.read_i2c_block_data(self.addr, ACCEL_XOUT_H, 14)
        return ImuSample(time.monotonic(), *decode_raw(block, self.accel_lsb, self.gyro_lsb))

    def close(self):
        self.bus.close()
