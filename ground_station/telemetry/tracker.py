"""Tek bir kaynağın (Ö-UKB ya da görev yükü) takibi: kayıp paket, zaman taşması, veri yaşı, hız, uyarılar.

Seri port, dosya ve ekran bilmez. Zamanı dışarıdan alır: canlı veri, replay ve testler aynı kodu kullanır.
Olaylar emit(level, source, event, detail) ile bildirilir, sadece durum DEĞİŞİNCE yazılır.
"""
from collections import deque
from statistics import median

from ground_station import contract as c

RATE_WINDOW_S = {c.RAMPA: 30.0, c.UCUS: 5.0, c.INIS: 30.0}   # hız bu penceredeki paketlerden ölçülür
RATE_TOLERANCE_HZ = 0.2        # ölçüm payı: tam 5 Hz'te ölçüm biraz oynar, 4.8 altı düşük sayılır
LOW_RATE_GRACE_S = 6.0         # hız bu kadar süre düşükse log'a yaz (pencereden uzun: tek kayıp yazılmasın)
RECOVER_S = 1.0                # hatadan dönmek için veri bu kadar süre kesintisiz iyi olmalı (yanıp sönmesin)
ADAPT_FACTOR = 2.5             # rampada eşik = ölçülen gönderim aralığı x 2.5 (en az 6, en çok 15 sn)
ADAPT_MAX_S = 15.0
TIME_TOLERANCE_S = 5.0         # paket saati ile PC saati arasında kabul edilen fark
WRAP_S = 65536 * c.TIME_SCALE  # 6553.6 sn


class Flag:
    """İyi/kötü durumu. Kötüye hemen, iyiye RECOVER_S kesintisiz iyi kalınca döner."""

    def __init__(self):
        self.ok = True
        self._good_since = None

    def update(self, good, now):
        """Durum değiştiyse True döner."""
        if not good:
            self._good_since = None
            changed, self.ok = self.ok, False
            return changed
        if self.ok:
            return False
        if self._good_since is None:
            self._good_since = now
        if now - self._good_since < RECOVER_S:
            return False
        self.ok = True
        return True


class SourceTracker:
    def __init__(self, source, emit, started, last_fix=None):
        self.source = source
        self._emit = emit
        self.started = started             # oturum başı (monotonic)
        self.data = None                   # son paket
        self.port = None                   # son paketin geldiği port
        self.first_at = self.last_at = None
        self.packets = self.lost = self.duplicates = self.restarts = 0
        self.wraps = 0                     # paket saati kaç kez başa döndü
        # (lat, lon, gps_alt_m, iso zaman, monotonic). Yeni oturuma da taşınır: kurtarma ekibi
        # son geçerli konuma gider (şartname EK-8).
        self.last_fix = last_fix
        self.link_ok = None                # None: hiç paket gelmedi, True: canlı, False: eski
        self._resumed_at = None            # kesintiden sonraki ilk paket
        self._lost_at = None               # kesintiden önceki son paket
        self._rx = deque()                 # son paketlerin geliş zamanı (hız için)
        self._intervals = deque(maxlen=5)  # kartın gönderim aralığı (kayıplar çıkarılmış)
        self._low_since = None
        self.low_rate_logged = False
        self._gps, self._batt, self._scale, self._sd = Flag(), Flag(), Flag(), Flag()
        self._late_logged = False

    # ---- paket geldi
    def on_packet(self, data, now, iso, port):
        """Paketi işler. CSV'ye yazılacak ek alanları döndürür. Aynı paket ikinci kez geldiyse None."""
        previous = self.data
        if previous and (data["counter"], data["ticks"]) == (previous["counter"], previous["ticks"]):
            self.duplicates += 1
            return None
        if self.link_ok and not self.fresh(now):
            self._mark_lost()                       # tick araya girmeden uzun boşluk bitti: yine de yaz
        self.packets += 1
        lost = self._check_sequence(previous, data, now)
        if previous is None:
            self.first_at = now
            self._emit("INFO", self.source, "FIRST_PACKET",
                       f"oturumun {now - self.started:.1f}. saniyesinde, mod {data['mode']}")
        elif data["mode"] != previous["mode"]:
            self._rx.clear()                        # rampa ve uçuş hızları karışmasın
            self._intervals.clear()
            self._low_since = None
            self._emit("INFO", self.source, "MODE_CHANGE", f"{previous['mode']} -> {data['mode']}")
        if self.link_ok is False and self._resumed_at is None:
            self._resumed_at = now
            self._rx.clear()                        # kesintiyi LINK_LOST yazdı, hızı düşürmesin
        self._rx.append(now)
        self.data, self.port, self.last_at = data, port, now
        if self.link_ok is None:
            self.link_ok = True
        if data["valid_fix"]:
            self.last_fix = (data["lat"], data["lon"], data["gps_alt_m"], iso, now)
        self._check_flags(previous, data, now)
        return {"lost_since_prev": lost, "pkt_time_wraps": self.wraps,
                "pkt_time_s": round(data["ticks"] * c.TIME_SCALE + self.wraps * WRAP_S, 1)}

    def _check_sequence(self, previous, data, now):
        """Sayaç atlaması, paket saatinin taşması ve kartın yeniden başlaması. Dönüş: kayıp paket sayısı."""
        if previous is None:
            return 0
        step = (data["counter"] - previous["counter"]) % 65536      # 65535 -> 0 geçişi de doğru çıkar
        elapsed = now - self.last_at                                # PC saatine göre geçen süre
        moved = (data["ticks"] - previous["ticks"]) * c.TIME_SCALE  # paket saatine göre
        # Saat geri gittiyse iki ihtimal var. Taşma: farka 6553.6 sn eklenince PC saatini tutar.
        # Yeniden başlama: tutmaz.
        wraps = max(0, round((elapsed - moved) / WRAP_S))
        time_ok = abs(elapsed - moved - wraps * WRAP_S) <= TIME_TOLERANCE_S + elapsed * 0.01
        if (moved < 0 and not time_ok) or step == 0 or step >= 32768:
            self.restarts += 1
            self.wraps = 0
            self._emit("WARNING", self.source, "SOURCE_RESTART",
                       f"sayaç {previous['counter']} -> {data['counter']}, saat "
                       f"{previous['ticks'] * c.TIME_SCALE:.1f} -> {data['ticks'] * c.TIME_SCALE:.1f} sn: "
                       "kart yeniden başlamış olabilir")
            return 0
        if wraps and time_ok:
            self.wraps += wraps
            self._emit("INFO", self.source, "TIME_WRAP",
                       f"paket saati başa döndü ({self.wraps}. kez), PC saati esas")
        self._intervals.append(elapsed / step)
        lost = step - 1
        if lost:
            self.lost += lost
            self._emit("WARNING", self.source, "PACKET_LOSS", f"{lost} paket kayıp (toplam {self.lost})")
        return lost

    def _check_flags(self, previous, data, now):
        """Durum bitleri ve paketin içindeki uyarılar."""
        if self._gps.update(data["valid_fix"], now):
            if self._gps.ok:
                self._emit("INFO", self.source, "GPS_OK", f"{data['sats']} uydu")
            else:
                self._emit("WARNING", self.source, "GPS_INVALID",
                           f"fix {data['fix']}, {data['sats']} uydu: konum kullanılmıyor")
        if self._scale.update(not data["saturated"], now):
            if self._scale.ok:
                self._emit("INFO", self.source, "SCALE_OK", "değerler yeniden aralıkta")
            else:
                self._emit("WARNING", self.source, "SCALE_LIMIT",
                           "sınıra yapışmış değer: " + ", ".join(data["saturated"]))
        skip = ()
        if self.source == c.PAYLOAD:
            skip = (0, 5, 7)                        # bu bitlerin kendi olayları var
            if self._batt.update(not data["status"] & (1 << 7), now):
                if self._batt.ok:
                    self._emit("INFO", self.source, "BATT_OK", f"{data['batt_v']:.1f} V")
                else:
                    self._emit("WARNING", self.source, "BATT_LOW", f"{data['batt_v']:.1f} V")
            if self._sd.update(bool(data["status"] & (1 << 5)), now):
                if self._sd.ok:
                    self._emit("INFO", self.source, "SD_OK", "görev yükü SD kaydı çalışıyor")
                else:
                    self._emit("WARNING", self.source, "SD_OFF",
                               "görev yükü SD'ye kaydetmiyor (EK-5: veri yükte de depolanmalı)")
        names = c.PAYLOAD_BITS if self.source == c.PAYLOAD else c.OUKB_BITS
        before = previous["status"] if previous else 0
        for bit, name in names.items():
            if bit not in skip and (before ^ data["status"]) & (1 << bit):
                self._emit("INFO", self.source, "STATUS_CHANGE",
                           f"{name}: {'1' if data['status'] & (1 << bit) else '0'}")

    # ---- zaman geçti
    def tick(self, now):
        """Saniyede birkaç kez çağrılır: kesinti, geri dönüş ve düşük hız kontrolü."""
        if self.data is None:
            if not self._late_logged and now - self.started > c.FIRST_PACKET_LIMIT_S:
                self._late_logged = True
                self._emit("ERROR", self.source, "NO_FIRST_PACKET",
                           "2 dakikadır hiç paket yok (şartname 4.6.39). Frekans, SF, BW, CR ve sync word "
                           "iki tarafta aynı mı?")
            return
        if not self.fresh(now):
            if self.link_ok:
                self._mark_lost()
            self._resumed_at = None
        elif self.link_ok is False and self._resumed_at is not None and now - self._resumed_at >= RECOVER_S:
            self.link_ok = True
            self._emit("INFO", self.source, "LINK_OK",
                       f"veri geri geldi, {self._resumed_at - self._lost_at:.1f} sn kesinti")
        self._check_rate(now)

    def _mark_lost(self):
        self.link_ok = False
        self._lost_at = self.last_at
        self._emit("ERROR", self.source, "LINK_LOST",
                   f"{self.stale_s():.1f} sn'den uzun süredir paket yok (mod {self.data['mode']})")

    def _check_rate(self, now):
        rate = self.rate(now)
        if self.low_rate(now):
            if self._low_since is None:
                self._low_since = now
            if not self.low_rate_logged and now - self._low_since >= LOW_RATE_GRACE_S:
                self.low_rate_logged = True
                self._emit("WARNING", self.source, "RATE_LOW",
                           f"{rate:.1f} Hz (şartname 4.3.7: en az {c.MIN_PAYLOAD_HZ:.0f} Hz)")
        else:
            self._low_since = None
            if self.low_rate_logged and rate is not None:
                self.low_rate_logged = False
                self._emit("INFO", self.source, "RATE_OK", f"{rate:.1f} Hz, mod {self.data['mode']}")

    # ---- sorular (ekran da bunları kullanır)
    def stale_s(self):
        """Veri kaç saniye sonra ESKİ sayılır. Rampada hız 0.2 Hz'e düşebilir: eşik gönderim aralığına uyar.
        Uçuşta uyarlanmaz, yoksa yavaşlayan bağlantı kendini gizler."""
        limit = c.STALE_S[self.data["mode"]]
        if self.data["mode"] != c.UCUS and self._intervals:
            limit = max(limit, min(ADAPT_MAX_S, ADAPT_FACTOR * median(self._intervals)))
        return limit

    def fresh(self, now):
        return self.last_at is not None and now - self.last_at <= self.stale_s()

    def rate(self, now):
        """Paket hızı (Hz): penceredeki aralık sayısı / süre. Ölçülemiyorsa None."""
        if not self.fresh(now):
            return None
        window = RATE_WINDOW_S[self.data["mode"]]
        while now - self._rx[0] > window and len(self._rx) > 1:
            self._rx.popleft()
        span = self._rx[-1] - self._rx[0]
        return (len(self._rx) - 1) / span if span > 0 else None

    def low_rate(self, now):
        """5 Hz şartı sadece görev yükünün uçuştaki verisi için."""
        if self.source != c.PAYLOAD or self.data is None or self.data["mode"] != c.UCUS:
            return False
        rate = self.rate(now)
        return rate is not None and rate < c.MIN_PAYLOAD_HZ - RATE_TOLERANCE_HZ
