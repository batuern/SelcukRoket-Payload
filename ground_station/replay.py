"""Kaydı tekrar oynatır: raw_frames.hex'teki baytlar canlı veriyle AYNI koddan (Station.feed) geçer.

Fark sadece saatte: Station PC saati yerine kaydın saatini (ReplayClock) kullanır. Duraklatınca o saat de
durur, 5x'te hızlı akar. Bu yüzden veri yaşı, kesinti ve Hz hesabı her hızda canlıdakiyle aynı çıkar.

Sınırlama: kontrol anları (tick) kayıtta yok, 0.1 sn'de bir varsayılır. Kesinti olaylarının saati
canlıdakinden en çok 0.1-0.2 sn farklı olabilir.
"""
import threading
import time
from bisect import bisect_right
from datetime import datetime, timedelta

TICK_S = 0.1                   # canlıda da tick en geç 0.1 sn'de bir çağrılır (serial_reader.READ_TIMEOUT_S)
UP, FRAME, DOWN, END = range(4)    # aynı anda olanların sırası da bu


class ReplayClock:
    """Kaydın saati. Oturum başı = 0 sn."""

    def __init__(self, reference):
        self.t = 0.0
        self._reference = reference        # (saniye, datetime): saniyeyi günün saatine çevirmek için

    def now(self):
        return self.t

    def iso(self):
        t, moment = self._reference
        return (moment + timedelta(seconds=self.t - t)).isoformat(timespec="milliseconds")

    def set_reference(self, moment):
        self._reference = (self.t, moment)


def parse_iso(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):        # boş ya da bozuk
        return None


def prepare(recording):
    """Kayıttan oynatma listesi çıkarır. Dönüş: (portlar, [(saniye, tür, port, veri, iso)], ReplayClock).
    Ham kayıt yoksa ValueError."""
    if not recording.frames:
        raise ValueError("ham kayıt (raw_frames.hex) yok ya da okunamadı, oynatılamaz")
    items, times, known = [], [], []       # times/known: saati okunabilen satırlar (olayları yerleştirmek için)
    last = 0.0
    for f in recording.frames:
        t = last = max(last, f["pc_mono_s"])               # bozuk kayıtta zaman geri gitse de saat geri gitmez
        port, moment = f["port"] or "?", parse_iso(f["pc_time_iso"])
        if moment:
            times.append(moment)
            known.append(t)
        items.append((t, FRAME, port, f["raw"], f["pc_time_iso"] if moment else None))

    end = last
    opened = set()
    for event in recording.events:                         # port açılıp kapanması ham kayıtta yok, olaylarda var
        moment = parse_iso(event["timestamp"])
        if moment is None or not times:
            continue
        i = max(0, bisect_right(times, moment) - 1)        # önceki pakete göre kaçıncı saniye
        t = max(0.0, known[i] + (moment - times[i]).total_seconds())
        end = max(end, t)                                  # son paketten sonraki sessizlik de oynatılır
        port, _, error = (event["detail"] or "").partition(": ")
        if event["source"] == "SERIAL" and event["event"] == "PORT_OK":
            opened.add(port)
            items.append((t, UP, port, None, None))
        elif event["source"] == "SERIAL" and event["event"] in ("PORT_LOST", "PORT_OPEN_FAILED"):
            items.append((t, DOWN, port, error.removesuffix(". Yeniden deneniyor"), None))
    ports = list(dict.fromkeys(item[2] for item in items))
    items += [(0.0, UP, port, None, None) for port in ports if port not in opened]
    items.sort(key=lambda item: item[:2])
    items.append((end, END, None, None, None))
    reference = (known[0], times[0]) if times else (0.0, datetime(2000, 1, 1))
    return ports, items, ReplayClock(reference)


class ReplayReader(threading.Thread):
    """PortReader'ın yerine geçer: baytları porttan değil kayıttan verir."""

    def __init__(self, station, items, clock, speed=1.0):
        super().__init__(daemon=True, name="tekrar-oynatma")
        self.station, self.items, self.clock = station, items, clock
        self.speed = speed
        self.paused = False
        self.finished = False
        self.error = None
        self.duration = items[-1][0]
        self._step = threading.Event()
        self._stop_requested = threading.Event()
        self._real = 0.0                   # clock.t'nin karşılık geldiği gerçek an

    def stop(self):
        self._stop_requested.set()

    def step(self):
        """Duraklatır ve sıradaki paketi oynatır."""
        self.paused = True
        self._step.set()

    def run(self):
        self._real = time.monotonic()
        try:
            for t, kind, port, data, iso in self.items:
                if not self._advance_to(t):
                    return
                self._apply(kind, port, data, iso)
            self.finished = True
        except Exception as e:             # thread sessizce ölmesin, ekranda görünsün
            self.error = f"{type(e).__name__}: {e}"

    def _apply(self, kind, port, data, iso):
        if kind == UP:
            self.station.port_up(port)
        elif kind == DOWN:
            self.station.port_down(port, data)
        elif kind == FRAME:
            if iso:
                self.clock.set_reference(parse_iso(iso))
            self.station.feed(port, data, iso=iso)
            self.station.tick()
            self._step.clear()

    def _advance_to(self, t):
        """Kaydın saatini t'ye kadar ilerletir. Durdurulduysa False."""
        while not self._stop_requested.is_set():
            if self._step.is_set():
                target, self._real = t, time.monotonic()       # beklemeden sıradaki pakete
            elif self.paused:
                self._real = time.monotonic()
                time.sleep(0.02)
                continue
            else:
                speed, now = self.speed, self.clock.t
                target = max(now, min(t, now + (time.monotonic() - self._real) * speed))
                self._real += (target - now) / speed           # artan süre sıradaki pakete kalır, hız kaymaz
            while self.clock.t < target and not self._stop_requested.is_set():
                self.clock.t = min(target, self.clock.t + TICK_S)
                self.station.tick()
            if self.clock.t >= t:
                return True
            time.sleep(0.01)
        return False
