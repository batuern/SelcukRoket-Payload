"""Bayt akışından çerçeve (frame) ayırma. Format: common/protocol/README.md

    AA 55 | LEN | TYPE | SEQ | T_MS | PAYLOAD | CRC | BB

AA 55 ve BB verinin içinde de geçebilir. Bu yüzden paketin bittiği yer LEN'den hesaplanır,
paket ancak END ve CRC tutarsa kabul edilir. Tutmazsa paketin tamamı değil SADECE 1 bayt
atılıp tekrar aranır: bozuk bir paketin arkasındaki sağlam paket böylece kaybolmaz.
"""
import struct
from typing import NamedTuple

from common.protocol import packet as proto

OVERHEAD = 13                  # SYNC 2 + LEN..T_MS 8 + CRC 2 + END 1
MAX_UNKNOWN_LEN = 64           # bilinmeyen tipte LEN bundan büyükse sahte başlık say (boşuna bekleme)
MAX_JUNK = 256                 # geçersiz bayt bu kadar birikince bildirilir (bellek büyümesin)

# Bilinen tiplerin payload uzunluğu. LEN bozulursa hemen anlarız, boşuna beklemeyiz.
KNOWN_LEN = {
    proto.TYPE_TELEMETRY: struct.calcsize(proto.TELEMETRY_FMT),
    proto.TYPE_HEARTBEAT: 3,
    proto.TYPE_EVENT: 3,
    proto.TYPE_CMD: 3,
    proto.TYPE_ACK: 2,
}


class Chunk(NamedTuple):
    ok: bool                   # True: CRC'si doğru tam çerçeve, False: geçersiz baytlar
    raw: bytes
    reason: str = ""           # ok=False ise neden


class FrameBuffer:
    def __init__(self):
        self._buf = bytearray()      # henüz karar verilmemiş baytlar
        self._junk = bytearray()     # geçersiz olduğu belli olan baytlar
        self._reason = ""

    def feed(self, data):
        """Gelen baytları ekler, belli olan parçaları sırasıyla döndürür.
        Her bayt tam olarak bir kez döner (kayıt eksiksiz olsun)."""
        self._buf += data
        out = []
        while True:
            start = self._buf.find(proto.SYNC)
            if start < 0:
                # son bayt AA ise devamı (55) gelebilir, onu tut
                keep = 1 if self._buf[-1:] == proto.SYNC[:1] else 0
                self._discard(len(self._buf) - keep, "senkron yok", out)
                break
            if start > 0:
                self._discard(start, "senkron yok", out)
            if len(self._buf) < 4:
                break                                  # LEN ve TYPE henüz gelmedi
            length, ptype = self._buf[2], self._buf[3]
            if ptype in KNOWN_LEN:
                length_ok = length == KNOWN_LEN[ptype]
            else:
                length_ok = length <= MAX_UNKNOWN_LEN
            if not length_ok:
                self._discard(1, "LEN hatalı", out)
                continue
            total = length + OVERHEAD
            if len(self._buf) < total:
                break                                  # paket tamamlanmadı, bekle
            raw = bytes(self._buf[:total])
            if raw[-1] != proto.END:
                self._discard(1, "END hatalı", out)
                continue
            if proto.crc16_ccitt_false(raw[2:-3]) != int.from_bytes(raw[-3:-1], "little"):
                self._discard(1, "CRC hatalı", out)
                continue
            self._flush_junk(out)
            out.append(Chunk(True, raw))
            del self._buf[:total]
        return out

    def finish(self):
        """Bağlantı bitti: elde kalan (yarım) baytları geçersiz olarak döndürür."""
        out = []
        self._discard(len(self._buf), "yarım paket", out)
        self._flush_junk(out)
        return out

    def _discard(self, n, reason, out):
        if n <= 0:
            return
        self._junk += self._buf[:n]
        del self._buf[:n]
        if self._reason in ("", "senkron yok"):        # ilk gerçek neden kalsın
            self._reason = reason
        if len(self._junk) >= MAX_JUNK:
            self._flush_junk(out)

    def _flush_junk(self, out):
        if self._junk:
            out.append(Chunk(False, bytes(self._junk), self._reason))
            self._junk.clear()
        self._reason = ""
