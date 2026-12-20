"""Kayıt klasörünü geri okur. Bozuk dosyada ÇÖKMEZ: okunabileni okur, sorunları satır no + sebep ile listeler.

    python -m ground_station.session_logging.log_reader logs/2026-12-22_14-30-05
    python -m ground_station.session_logging.log_reader parca.csv       # dışa aktarılmış tek dosya

Bozuk değer düzeltilmez ve tahmin edilmez: alan None kalır ve sorun listesine yazılır.
"""
import argparse
import csv
import json
import math
import os
from collections import Counter
from typing import NamedTuple

from ground_station import contract as c
from ground_station.session_logging.session_log import (COLUMNS, CSV_NAMES, EVENT_COLUMNS, FORMAT_LINE,
                                                        RAW_COLUMNS)
from ground_station.telemetry.decode import FrameError, decode_frame

INT_COLUMNS = {"channel", "source_id", "counter", "lost_since_prev", "pkt_time_wraps", "rssi_dbm",
               "status", "valid_fix", "fix", "sats"}
TEXT_COLUMNS = {"pc_time_iso", "port", "mode", "science_hex", "saturated", "result", "hex",
                "timestamp", "level", "source", "event", "detail"}      # geri kalan her kolon ondalık sayı
MAX_PER_CODE = 50              # aynı dosyada aynı sorun en fazla bu kadar listelenir, gerisi sayılır


class Problem(NamedTuple):
    level: str                 # ERROR: veri okunamadı. WARNING: okundu ama dikkat
    file: str
    line: int | None           # dosyadaki satır numarası (metin düzenleyicidekiyle aynı)
    code: str
    detail: str


class Recording:
    """Okunan oturum."""

    def __init__(self, directory, path=None):
        self.dir = directory
        self.path = path or directory                   # ekranda gösterilen yol (tek dosya da olabilir)
        self.meta = {}
        self.frames = []                                # ham kayıt: {pc_time_iso, pc_mono_s, port, result, raw}
        self.rows = {source: [] for source in CSV_NAMES}
        self.events = []
        self.problems = []
        self._counts = Counter()

    def problem(self, level, file, line, code, detail):
        self._counts[file, code] += 1
        if self._counts[file, code] <= MAX_PER_CODE:
            self.problems.append(Problem(level, file, line, code, detail))

    def finish(self):
        for (file, code), count in self._counts.items():
            if count > MAX_PER_CODE:
                self.problems.append(Problem("WARNING", file, None, code,
                                             f"aynı sorundan {count - MAX_PER_CODE} tane daha var"))


def read_recording(directory):
    """Oturum klasörünü ya da tek bir CSV'yi okur. Hiçbir dosya hatasında exception fırlatmaz, sorunlar recording.problems'ta."""
    if os.path.isfile(directory):
        return _read_single_csv(directory)
    rec = Recording(directory)
    names = ["raw_frames.hex", *CSV_NAMES.values(), "events.csv", "meta.json"]
    if not any(os.path.isfile(os.path.join(directory, name)) for name in names):
        rec.problem("ERROR", "", None, "NOT_A_SESSION", f"burada kayıt dosyası yok: {directory}")
        return rec
    _read_meta(rec)
    _read_raw(rec)
    for source, name in CSV_NAMES.items():
        rec.rows[source] = [row for _, row in _read_table(rec, name, COLUMNS[source], time_column="pc_mono_s")]
    rec.events = [row for _, row in _read_table(rec, "events.csv", EVENT_COLUMNS)]
    _compare_with_raw(rec)
    rec.finish()
    return rec


def _read_single_csv(path):
    """Dışa aktarılmış CSV. Hangi kaynağın olduğu kolon adlarından anlaşılır."""
    rec = Recording(os.path.dirname(path), path)
    name = os.path.basename(path)
    try:
        with open(path, "rb") as f:
            start = f.read(2000)
    except OSError as e:
        rec.problem("ERROR", name, None, "CANNOT_OPEN", e.strerror or str(e))
        return rec
    if b"science_hex" in start:
        source = c.PAYLOAD
    elif b"vspeed_ms" in start:
        source = c.OUKB
    else:
        rec.problem("ERROR", name, None, "UNKNOWN_FILE", "görev yükü ya da Ö-UKB kayıt dosyası değil")
        return rec
    if start.startswith(b"# "):
        rec.meta["format"] = start.split(b"\n")[0].decode("utf-8", "replace").strip("# \r")
    rec.rows[source] = [row for _, row in _read_table(rec, name, COLUMNS[source], time_column="pc_mono_s")]
    rec.finish()
    return rec


def _read_meta(rec):
    name = "meta.json"
    try:
        with open(os.path.join(rec.dir, name), encoding="utf-8") as f:
            meta = json.load(f)
        if not isinstance(meta, dict):
            raise ValueError("sözlük değil")
    except OSError as e:
        rec.problem("WARNING", name, None, "CANNOT_OPEN", e.strerror or str(e))
        return
    except ValueError as e:                              # bozuk JSON ve bozuk kodlama da ValueError
        rec.problem("WARNING", name, None, "BAD_JSON", str(e))
        return
    rec.meta = meta
    if "end" not in meta:
        rec.problem("WARNING", name, None, "NOT_CLOSED",
                    "oturum düzgün kapanmamış (program ya da bilgisayar kapanmış, veya kayıt hâlâ sürüyor)")


def _read_table(rec, name, columns, time_column=None):
    """Bir kayıt dosyasını okur. Dönüş: [(satır no, {kolon: değer})]. Boş alan None olur."""
    try:
        with open(os.path.join(rec.dir, name), "rb") as f:
            lines = f.read().split(b"\n")
    except OSError as e:
        rec.problem("ERROR", name, None, "CANNOT_OPEN", e.strerror or str(e))
        return []
    tail = lines.pop()                                   # son satır sonundan sonraki kısım: normalde boş
    if tail.strip(b"\0\r "):
        # Yarım satırdaki son değer eksik olabilir ("11.7" yerine "1"): kullanma
        rec.problem("WARNING", name, len(lines) + 1, "TRUNCATED", "son satır yarım kalmış, kullanılmadı")
    elif tail:
        rec.problem("WARNING", name, len(lines) + 1, "TRUNCATED", "dosyanın sonu boş baytlarla dolu")
    if not lines:
        if not tail:
            rec.problem("ERROR", name, None, "EMPTY_FILE", "dosya boş")
        return []

    header, rows, last_time = None, [], None
    for number, raw_line in enumerate(lines, start=1):
        try:
            line = raw_line.decode("utf-8-sig" if number == 1 else "utf-8").rstrip("\r")
        except UnicodeDecodeError:
            rec.problem("ERROR", name, number, "BAD_LINE", "okunamayan baytlar var")
            continue
        if number == 1 and line.rstrip(";,") != FORMAT_LINE:
            found = f"beklenmeyen etiket: {line[:60]!r}" if line.startswith("#") else "format etiketi yok"
            rec.problem("WARNING", name, 1, "BAD_FORMAT", found)
        if line.startswith("#") or not line:
            continue
        if header is None:
            header = _read_header(rec, name, number, line, columns, time_column)
            if header is None:
                return []
            continue
        row = _read_row(rec, name, number, line, header, columns)
        if row is None:
            continue
        if time_column:
            now = row[time_column]
            if now is None:
                rec.problem("ERROR", name, number, "NO_TIME", "zamanı olmayan satır kullanılmadı")
                continue
            if last_time is not None and now < last_time:
                rec.problem("WARNING", name, number, "TIME_BACK", f"zaman geri gitti: {last_time} -> {now}")
            last_time = now
        rows.append((number, row))
    if header is None:
        rec.problem("ERROR", name, None, "NO_HEADER", "kolon adları satırı yok")
    return rows


def _read_header(rec, name, number, line, columns, time_column):
    """Kolon adları. Dosya hiç kullanılamayacaksa None."""
    if ";" in line and "," not in line:
        rec.problem("ERROR", name, number, "WRONG_SEPARATOR",
                    "ayraç ';' olmuş. Excel ile açılıp kaydedilmiş olabilir, orijinal dosyayı kullan")
        return None
    header = line.split(",")
    missing = [column for column in columns if column not in header]
    if len(missing) == len(columns):
        rec.problem("ERROR", name, number, "NO_HEADER", "kolon adları satırı yok ya da tanınmıyor")
        return None
    if missing:
        rec.problem("ERROR", name, number, "MISSING_COLUMN", "eksik kolon: " + ", ".join(missing))
        if time_column in missing:
            return None
    return header


def _read_row(rec, name, number, line, header, columns):
    try:
        values = next(csv.reader([line], strict=True))
    except (csv.Error, StopIteration) as e:
        rec.problem("ERROR", name, number, "BAD_LINE", f"satır çözülemedi: {e}")
        return None
    if len(values) != len(header) or "\0" in line:
        rec.problem("ERROR", name, number, "BAD_LINE", f"{len(header)} alan bekleniyordu, {len(values)} var"
                    if "\0" not in line else "satırda boş baytlar var")
        return None
    row = dict.fromkeys(columns)
    for column, text in zip(header, values):
        if column not in row or text == "":              # tanınmayan kolon atlanır, boş alan None kalır
            continue
        try:
            row[column] = _convert(column, text)
        except ValueError:
            rec.problem("ERROR", name, number, "BAD_VALUE", f"{column} = {text[:30]!r} sayı değil")
    if "saturated" in row:
        row["saturated"] = (row["saturated"] or "").split()
    if "valid_fix" in row and row["valid_fix"] is not None:
        row["valid_fix"] = bool(row["valid_fix"])
    return row


def _convert(column, text):
    if column in TEXT_COLUMNS:
        return text
    if column in INT_COLUMNS:
        return int(text)
    number = float(text)
    if not math.isfinite(number):                        # "nan" ve "inf" yazısını float() kabul ediyor
        raise ValueError(text)
    return number


def _read_raw(rec):
    """Ham kayıt. Kaydedilirken sağlam olan çerçevenin CRC'si yeniden kontrol edilir:
    tutmuyorsa dosya kayıttan SONRA bozulmuştur."""
    name = "raw_frames.hex"
    for number, row in _read_table(rec, name, RAW_COLUMNS, time_column="pc_mono_s"):
        try:
            raw = bytes.fromhex(row.pop("hex") or "")
        except ValueError:
            rec.problem("ERROR", name, number, "BAD_HEX", "hex yazısı bozuk")
            continue
        source = None
        if row["result"] in ("OK", "DUPLICATE"):
            error = _check_frame(raw)
            if error:
                rec.problem("ERROR", name, number, error[0], f"kayıtta {row['result']} yazıyor ama {error[1]}")
                continue
            source = c.CHANNELS[raw[3]]
        rec.frames.append({**row, "raw": raw, "source": source})


def _check_frame(raw):
    """Sağlamsa None, değilse (kod, açıklama)."""
    if len(raw) != c.FRAME_SIZE or raw[:3] != c.SYNC + bytes([c.FRAME_LEN]):
        return "BAD_LENGTH", f"çerçeve değil ({len(raw)} bayt)"
    if c.crc16_ccitt_false(raw[2:43]) != int.from_bytes(raw[43:45], "little"):
        return "CRC_ERROR", "CRC tutmuyor"
    try:
        decode_frame(raw)
    except FrameError as e:
        return e.code, str(e)
    return None


def _compare_with_raw(rec):
    """CSV'de ham kayıttan farklı sayıda paket varsa biri eksiktir."""
    if not rec.frames:
        return
    for source, name in CSV_NAMES.items():
        raw_count = sum(1 for f in rec.frames if f["source"] == source and f["result"] == "OK")
        if raw_count != len(rec.rows[source]):
            rec.problem("WARNING", name, None, "ROW_MISMATCH",
                        f"ham kayıtta {raw_count} sağlam paket, bu dosyada {len(rec.rows[source])} okunabilen satır")


def summary(rec, source):
    """Bir kaynağın kısa özeti (ekran ve komut satırı için)."""
    rows = rec.rows[source]
    if not rows:
        return {"packets": 0, "lost": 0, "duration": None, "rate": None, "first": None, "last": None}
    duration = rows[-1]["pc_mono_s"] - rows[0]["pc_mono_s"]
    return {"packets": len(rows), "lost": sum(row["lost_since_prev"] or 0 for row in rows), "duration": duration,
            "rate": (len(rows) - 1) / duration if duration > 0 else None,
            "first": rows[0]["pc_time_iso"], "last": rows[-1]["pc_time_iso"]}


def main():
    ap = argparse.ArgumentParser(description="Kayıt klasörünü kontrol eder")
    ap.add_argument("directory")
    rec = read_recording(ap.parse_args().directory)
    for source in CSV_NAMES:
        s = summary(rec, source)
        rate = f", ortalama {s['rate']:.2f} Hz" if s["rate"] else ""
        print(f"{source}: {s['packets']} paket, {s['lost']} kayıp{rate}")
    bad = Counter(f["result"] for f in rec.frames if f["result"] != "OK")
    print("Uçuşta reddedilen veri:", ", ".join(f"{code} {n}" for code, n in bad.items()) or "yok")
    print(f"Dosya sorunu: {len(rec.problems) or 'yok'}")
    for p in rec.problems:
        print(f"  [{p.level}] {p.file}{f', satır {p.line}' if p.line else ''}: {p.code}, {p.detail}")


if __name__ == "__main__":
    main()
