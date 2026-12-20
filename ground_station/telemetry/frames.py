"""Bayt akışından 45 baytlık seri çerçeveleri ayırır.

AA 55 verinin içinde de geçebilir. Bu yüzden çerçeve ancak uzunluk ve CRC tutarsa kabul edilir.
Tutmazsa 45 baytın hepsi değil SADECE 1 bayt atılıp yeniden aranır: bozuk bir çerçevenin
arkasındaki sağlam çerçeve böylece kaybolmaz.
"""
from typing import NamedTuple

from ground_station import contract as c

MAX_JUNK = 256                 # geçersiz bayt bu kadar birikince bildirilir (bellek büyümesin)


class Chunk(NamedTuple):
    ok: bool                   # True: CRC'si doğru tam çerçeve. False: geçersiz baytlar
    raw: bytes
    reason: str = ""           # ok=False ise: NO_SYNC, BAD_LENGTH, CRC_ERROR, PARTIAL_FRAME


class FrameBuffer:
    def __init__(self):
        self._buf = bytearray()      # henüz karar verilmemiş baytlar
        self._junk = bytearray()     # geçersiz olduğu belli olan baytlar
        self._reason = ""

    def feed(self, data):
        """Gelen baytları ekler, belli olan parçaları sırayla döndürür.
        Her bayt tam olarak bir kez döner (ham kayıt eksiksiz olsun)."""
        self._buf += data
        out = []
        while True:
            start = self._buf.find(c.SYNC)
            if start < 0:
                keep = 1 if self._buf[-1:] == c.SYNC[:1] else 0   # sondaki AA'nın devamı gelebilir
                self._discard(len(self._buf) - keep, "NO_SYNC", out)
                break
            self._discard(start, "NO_SYNC", out)
            if len(self._buf) < 3:
                break                                  # uzunluk baytı henüz gelmedi
            if self._buf[2] != c.FRAME_LEN:
                self._discard(1, "BAD_LENGTH", out)
                continue
            if len(self._buf) < c.FRAME_SIZE:
                break                                  # çerçeve tamamlanmadı, bekle
            raw = bytes(self._buf[:c.FRAME_SIZE])
            if c.crc16_ccitt_false(raw[2:43]) != int.from_bytes(raw[43:45], "little"):
                self._discard(1, "CRC_ERROR", out)
                continue
            self._flush_junk(out)
            out.append(Chunk(True, raw))
            del self._buf[:c.FRAME_SIZE]
        return out

    def finish(self):
        """Bağlantı bitti: elde kalan yarım baytları geçersiz olarak döndürür."""
        out = []
        self._discard(len(self._buf), "PARTIAL_FRAME", out)
        self._flush_junk(out)
        return out

    def _discard(self, n, reason, out):
        if n <= 0:
            return
        self._junk += self._buf[:n]
        del self._buf[:n]
        if self._reason in ("", "NO_SYNC"):            # ilk gerçek neden kalsın
            self._reason = reason
        if len(self._junk) >= MAX_JUNK:
            self._flush_junk(out)

    def _flush_junk(self, out):
        if self._junk:
            out.append(Chunk(False, bytes(self._junk), self._reason))
            self._junk.clear()
        self._reason = ""
