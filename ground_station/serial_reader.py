"""Bir seri portu SADECE OKUYAN thread. Her port için bir tane açılır.

Yer istasyonu hiçbir şey göndermez: bu dosyada porta yazan kod yok, olmamalı.
"""
import threading
import time

import serial

from ground_station import contract as c

RECONNECT_S = 2.0              # kopan port kaç saniyede bir yeniden denensin
READ_TIMEOUT_S = 0.1           # veri gelmese de bu sıklıkta tick() çağrılır


class PortReader(threading.Thread):
    def __init__(self, port, station):
        super().__init__(daemon=True, name=f"okuyucu-{port}")
        self.port, self.station = port, station
        self._stop_requested = threading.Event()

    def stop(self):
        self._stop_requested.set()

    def run(self):
        while not self._stop_requested.is_set():
            try:
                self._read_until_error()
            except Exception as e:
                # Kablo çekilince sürücüye göre farklı hatalar gelir (SerialException, OSError,
                # PermissionError...). Hangisi olursa olsun thread ölmesin, yeniden denensin.
                self.station.port_down(self.port, f"{type(e).__name__}: {e}")
                self._wait(RECONNECT_S)

    def _read_until_error(self):
        ser = serial.serial_for_url(self.port, baudrate=c.BAUD, timeout=READ_TIMEOUT_S)
        try:
            self.station.port_up(self.port)
            while not self._stop_requested.is_set():
                data = ser.read(max(1, ser.in_waiting))
                if data:
                    self.station.feed(self.port, data)     # zaman burada, okuma anında damgalanır
                self.station.tick()
        finally:
            try:
                ser.close()
            except Exception:
                pass                                       # kopmuş port kapanırken de hata verebilir

    def _wait(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self._stop_requested.wait(READ_TIMEOUT_S):
            self.station.tick()
