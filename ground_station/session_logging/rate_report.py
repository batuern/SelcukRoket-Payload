"""Kayıt sıklığı raporu: kaynak ve uçuş evresi başına Hz, kayıp oranı, en uzun boşluk.

    python -m ground_station.session_logging.rate_report logs/2026-12-22_14-30-05
"""
import argparse

from ground_station import contract as c
from ground_station.session_logging.log_reader import read_recording
from ground_station.session_logging.session_log import CSV_NAMES
from ground_station.telemetry.tracker import RATE_TOLERANCE_HZ

WINDOW_S = 5.0                 # "en düşük Hz" bu uzunluktaki en kötü parçadan


def phases(rows):
    """Art arda aynı moddaki satırları gruplar: [(mod, satırlar)]."""
    groups = []
    for row in rows:
        if not groups or groups[-1][0] != row["mode"]:
            groups.append((row["mode"], []))
        groups[-1][1].append(row)
    return groups


def measure(rows, following=None):
    """Bir evrenin ölçümü. following: sonraki evrenin ilk satırı (aradaki boşluk bu evreye sayılır)."""
    times = [row["pc_mono_s"] for row in rows]
    span = times[-1] - times[0]
    ends = times[1:] + ([following["pc_mono_s"]] if following else [])
    lost = sum(row["lost_since_prev"] or 0 for row in rows)
    return {"packets": len(rows), "span": span, "lost": lost, "loss_percent": 100 * lost / (len(rows) + lost),
            "rate": (len(rows) - 1) / span if span > 0 else None,
            "lowest": lowest_rate(times) if rows[0]["mode"] == c.UCUS else None,    # rampada 2 sn'de bir paket var
            "gap": max((end - start for start, end in zip(times, ends)), default=None)}


def lowest_rate(times):
    """En kötü WINDOW_S saniyedeki hız (sessiz geçen süre dahil). Evre pencereden kısaysa None."""
    worst, end = None, 0
    for i, start in enumerate(times):
        if start + WINDOW_S > times[-1]:
            break
        while times[end] < start + WINDOW_S:
            end += 1
        worst = min(end - i, worst if worst is not None else end - i)
    return None if worst is None else worst / WINDOW_S


def verdict(source, mode, rate):
    """Şartname 4.3.7 sadece görev yükünün uçuştaki verisi için."""
    if source != c.PAYLOAD or mode != c.UCUS or rate is None:
        return ""
    if round(rate, 2) >= c.MIN_PAYLOAD_HZ:
        return "sağlıyor"
    return "SINIRDA" if rate >= c.MIN_PAYLOAD_HZ - RATE_TOLERANCE_HZ else "SAĞLAMIYOR"


def report(recording):
    """Markdown tablo."""
    def number(value, digits=2):
        return "-" if value is None else f"{value:.{digits}f}"

    lines = [f"| Kaynak | Evre | Süre (sn) | Paket | Kayıp | Ortalama Hz | En düşük Hz ({WINDOW_S:.0f} sn) | "
             "En uzun boşluk (sn) | 4.3.7 (en az 5 Hz) |", "|---|---|---|---|---|---|---|---|---|"]
    for source in CSV_NAMES:
        groups = phases(recording.rows[source])
        if not groups:
            lines.append(f"| {source} | veri yok | | | | | | | |")
        for i, (mode, rows) in enumerate(groups):
            m = measure(rows, groups[i + 1][1][0] if i + 1 < len(groups) else None)
            lines.append(f"| {source} | {mode or '?'} | {m['span']:.1f} | {m['packets']} | "
                         f"{m['lost']} (%{m['loss_percent']:.1f}) | {number(m['rate'])} | {number(m['lowest'], 1)} | "
                         f"{number(m['gap'])} | {verdict(source, mode, m['rate'])} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="Kayıt sıklığı raporu")
    ap.add_argument("directory")
    recording = read_recording(ap.parse_args().directory)
    print(report(recording))
    if recording.problems:
        print(f"\nDikkat: kayıtta {len(recording.problems)} sorun var (log_reader ile bak), sonuç eksik olabilir.")


if __name__ == "__main__":
    main()
