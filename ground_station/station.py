"""Yer istasyonunun çekirdeği: baytlar girer, kayıt + kaynak durumları + olaylar çıkar. Ekran bilmez.

Okuma thread'leri feed() ve tick() çağırır, arayüz sadece snapshot() ile bakar. Kesinti kararı okuma
tarafında verildiği için ekran donsa bile sahte LINK_LOST yazılmaz. Hepsi tek kilit altında çalışır.
"""
import threading
import time
from collections import deque

from ground_station import contract as c
from ground_station.session_logging.session_log import SessionLog, now_iso
from ground_station.telemetry.decode import FrameError, decode_frame
from ground_station.telemetry.frames import FrameBuffer
from ground_station.telemetry.tracker import SourceTracker

SOURCES = (c.OUKB, c.PAYLOAD)
BAD_EVENT_S = 5.0              # aynı tür çerçeve hatası en fazla 5 sn'de bir yazılır (ham kayıtta hepsi var)
MAX_WAITING_ROWS = 12000       # 10 Hz'te 20 dakika

# Ekrandaki durum rozetleri
NO_DATA, LIVE, STALE, FAULT, OFF = "VERİ YOK", "CANLI", "ESKİ", "HATA", "BAĞLI DEĞİL"
RECORDED = "KAYIT"             # geçmiş kayıt penceresinde


class PcClock:
    """Canlı oturumun saati. Tekrar oynatmada yerine replay.ReplayClock gelir."""
    now = staticmethod(time.monotonic)
    iso = staticmethod(now_iso)


class Station:
    def __init__(self, ports, log_root="logs", last_fixes=None, now=None, clock=PcClock):
        """OSError fırlatabilir: kayıt klasörü açılamadıysa oturum başlamaz."""
        self._lock = threading.RLock()
        self.clock = clock
        self.started = clock.now() if now is None else now
        self.closed = False
        self.disk_error = None
        self.session = SessionLog(log_root, {"ports": list(ports), "baud": c.BAUD})
        self.ports = {port: None for port in ports}    # None: deneniyor, True: açık, metin: hata
        self._buffers = {port: FrameBuffer() for port in ports}
        self.bad = {}                                  # hata kodu -> kaç kez
        self._bad_logged = {}                          # hata kodu -> (son yazma zamanı, o andaki sayı)
        self._events = []                              # arayüzün henüz almadığı olaylar
        # Arayüzün henüz almadığı paketler (grafik için). Arayüz donarsa bellek büyümesin, dosyada hepsi var
        self._rows = {source: deque(maxlen=MAX_WAITING_ROWS) for source in SOURCES}
        fixes = last_fixes or {}
        self.trackers = {s: SourceTracker(s, self.event, self.started, fixes.get(s)) for s in SOURCES}
        self.event("INFO", "APP", "SESSION_START", self.session.dir)

    # ---- okuma thread'i çağırır
    def feed(self, port, data, now=None, iso=None):
        """Porttan gelen baytlar. Zaman verilmezse şu an."""
        now = self.clock.now() if now is None else now
        iso = iso or self.clock.iso()
        with self._lock:
            if not self.closed:
                self._handle(port, self._buffers[port].feed(data), now, iso)

    def _handle(self, port, chunks, now, iso, count_bad=True):
        for chunk in chunks:
            data, row = None, None
            result, detail = chunk.reason or "OK", f"{len(chunk.raw)} bayt"
            if chunk.ok:
                try:
                    data = decode_frame(chunk.raw)
                except FrameError as e:
                    result, detail = e.code, str(e)
            if data is not None:
                extra = self.trackers[data["source"]].on_packet(data, now, iso, port)
                if extra is None:
                    result = "DUPLICATE"
                else:
                    row = {**data, **extra, "pc_time_iso": iso, "pc_mono_s": now - self.started, "port": port}
                    self._rows[data["source"]].append(row)
            elif count_bad:
                self._bad_frame(result, f"{detail}: {chunk.raw[:16].hex(' ')}", now)
            self._write(self._record, port, iso, now - self.started, result, chunk.raw, row)

    def _record(self, port, iso, mono_s, result, raw, row):
        self.session.raw(iso, mono_s, port, result, raw)
        if row is not None:
            self.session.packet(row)

    def _bad_frame(self, code, detail, now):
        self.bad[code] = count = self.bad.get(code, 0) + 1
        last, logged = self._bad_logged.get(code, (None, 0))
        if last is not None and now - last < BAD_EVENT_S:
            return
        more = f" (önceki kayıttan beri {count - logged} tane)" if count - logged > 1 else ""
        self.event("ERROR", "PARSER", code, detail + more)
        self._bad_logged[code] = (now, count)

    def port_up(self, port):
        with self._lock:
            self.ports[port] = True
            self._buffers[port] = FrameBuffer()        # eski yarım çerçeve yeni bağlantıya taşınmasın
            self.event("INFO", "SERIAL", "PORT_OK", port)

    def port_down(self, port, error):
        """Port açılamadı ya da koptu. Yeniden denemelerde aynı hata tekrar yazılmaz."""
        with self._lock:
            if self.closed:
                return
            was, self.ports[port] = self.ports[port], error
            self._handle(port, self._buffers[port].finish(), self.clock.now(), self.clock.iso())
            if was is True:
                self.event("ERROR", "SERIAL", "PORT_LOST", f"{port}: {error}")
            elif was is None:
                self.event("ERROR", "SERIAL", "PORT_OPEN_FAILED", f"{port}: {error}. Yeniden deneniyor")

    def tick(self, now=None):
        now = self.clock.now() if now is None else now
        with self._lock:
            if not self.closed:
                for tracker in self.trackers.values():
                    tracker.tick(now)

    # ---- olaylar ve disk
    def event(self, level, source, event, detail=""):
        with self._lock:
            iso = self.clock.iso()
            self._events.append((iso, level, source, event, detail))
            del self._events[:-2000]                   # arayüz donarsa bellek büyümesin (dosyada hepsi var)
            self._write(self.session.event, iso, level, source, event, detail)

    def _write(self, action, *args):
        """Diske yazar. Disk hatasında program durmaz: bir kez uyarır, düzelirse kayda devam eder."""
        if self.closed:
            return
        try:
            action(*args)
            self.session.flush()
        except (OSError, ValueError) as e:             # ValueError: dosya beklenmedik şekilde kapanmış
            if self.disk_error is None:
                self.disk_error = str(e)               # önce işaretle: event() de tekrar buraya düşer
                self.event("ERROR", "APP", "DISK_ERROR", f"DİSKE YAZILAMIYOR: {e}")
            return
        if self.disk_error is not None:
            self.disk_error = None
            self.event("INFO", "APP", "DISK_OK", "diske yeniden yazılıyor")

    # ---- arayüz çağırır
    def take_events(self):
        with self._lock:
            events, self._events = self._events, []
            return events

    def take_rows(self):
        """Son çağrıdan beri gelen paketler: {kaynak: [satır]}. Satırlar CSV'dekiyle aynı alanları taşır."""
        with self._lock:
            rows = {source: list(waiting) for source, waiting in self._rows.items()}
            for waiting in self._rows.values():
                waiting.clear()
            return rows

    def snapshot(self, now=None):
        """Ekranın ihtiyacı olan her şey, tek seferde ve tutarlı."""
        with self._lock:
            now = self.clock.now() if now is None else now
            return {
                "elapsed": now - self.started, "dir": self.session.dir, "rows": dict(self.session.rows),
                "last_write": self.session.last_write, "disk_error": self.disk_error,
                "ports": dict(self.ports), "bad": dict(self.bad),
                "sources": {name: self._source(t, now) for name, t in self.trackers.items()},
            }

    def _source(self, t, now):
        state = self._state(t)
        fresh = t.fresh(now) and state != FAULT        # port koptuysa süre dolmasını bekleme: veri canlı değil
        return {
            "state": state, "data": t.data, "fresh": fresh,
            "returning": t.link_ok is False and fresh,
            "age": None if t.last_at is None else now - t.last_at,
            "first_after": None if t.first_at is None else t.first_at - self.started,
            "rate": t.rate(now), "low_rate": t.low_rate(now),
            "packets": t.packets, "lost": t.lost, "duplicates": t.duplicates, "wraps": t.wraps,
            "last_fix": t.last_fix, "fix_age": None if t.last_fix is None else now - t.last_fix[4],
        }

    def _state(self, t):
        if self.closed:
            return OFF
        # HATA: bu kaynağın portu bozuk. Kaynak hiç görülmediyse hangi portta olduğu bilinmez,
        # o zaman ancak bütün portlar bozuksa HATA denir.
        mine = [self.ports[t.port]] if t.port else list(self.ports.values())
        if all(isinstance(status, str) for status in mine):
            return FAULT
        if t.data is None:
            return NO_DATA
        return LIVE if t.link_ok else STALE

    def close(self, reason):
        """Oturumu bitirir. Okuma thread'leri durdurulduktan sonra çağrılır. Dönüş: hata metni ya da None."""
        with self._lock:
            if self.closed:
                return None
            for port, buffer in self._buffers.items():  # yarım çerçeve ham kayda girer, hata sayılmaz
                self._handle(port, buffer.finish(), self.clock.now(), self.clock.iso(), count_bad=False)
            stats = {name: {"packets": t.packets, "lost": t.lost, "duplicates": t.duplicates,
                            "restarts": t.restarts, "time_wraps": t.wraps}
                     for name, t in self.trackers.items()}
            self.event("INFO", "APP", "SESSION_END", f"{reason}. " + ", ".join(
                f"{name}: {s['packets']} paket, {s['lost']} kayıp" for name, s in stats.items()))
            self.closed = True
            try:
                self.session.close({"sources": stats, "bad_frames": self.bad})
            except (OSError, ValueError) as e:
                return str(e)
            return None
