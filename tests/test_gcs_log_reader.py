"""Kayıt okuyucu: yazılan kayıt aynen geri okunuyor, bozuk dosyada çökmeden sebep söyleniyor (Görev 3)."""
import os
import random

import pytest

from ground_station import contract as c
from ground_station import station as st
from ground_station.session_logging.log_reader import MAX_PER_CODE, read_recording, summary
from ground_station.session_logging.session_log import FORMAT_LINE
from ground_station.telemetry.decode import decode_frame
from ground_station.tools.telemetry_sim import frame, oukb_packet, payload_packet


@pytest.fixture
def folder(tmp_path):
    """Sağlam kayıt: 10 Ö-UKB, 10 görev yükü (6. paketten sonra 2 kayıp, sonuncusu GPS'siz), 1 bozuk çerçeve."""
    station = st.Station(["COM3"], str(tmp_path), now=0.0)
    for i in range(10):
        station.feed("COM3", frame(0x01, oukb_packet(i, i, vspeed=-1.5)), now=i * 0.2)
        n = i if i < 6 else i + 2
        station.feed("COM3", frame(0x02, payload_packet(n, n * 2, 0b100011, fix=0 if i == 9 else 2)), now=i * 0.2 + 0.1)
    station.feed("COM3", b"bozuk", now=2.0)
    station.close("bitti, virgüllü \"tırnaklı\"\nsatırlı")
    return station.session.dir


def edit(folder, name, change):
    """Dosyanın satırlarını değiştirir. Satır 1 = lines[0] (format), satır 2 = kolon adları."""
    path = os.path.join(folder, name)
    with open(path, "rb") as f:
        lines = f.read().split(b"\r\n")
    with open(path, "wb") as f:
        f.write(change(lines))


def join(lines):
    return b"\r\n".join(lines)


def found(folder, name):
    return [(p.code, p.line) for p in read_recording(folder).problems if p.file == name]


def test_round_trip(folder):
    rec = read_recording(folder)
    assert rec.problems == []
    frames = [f for f in rec.frames if f["source"] == c.PAYLOAD]
    assert len(frames) == len(rec.rows[c.PAYLOAD]) == 10
    for f, row in zip(frames, rec.rows[c.PAYLOAD]):           # CSV'den okunan = ham kayıttan çözülen
        for key, value in decode_frame(f["raw"]).items():
            if key in row:
                assert row[key] == value, key
    assert rec.rows[c.OUKB][0]["vspeed_ms"] == -1.5
    last = rec.rows[c.PAYLOAD][-1]
    assert last["valid_fix"] is False and last["lat"] is None
    assert rec.events[-1]["event"] == "SESSION_END" and '"tırnaklı" satırlı' in rec.events[-1]["detail"]
    s = summary(rec, c.PAYLOAD)
    assert (s["packets"], s["lost"]) == (10, 2) and s["rate"] == pytest.approx(5)
    assert [f["result"] for f in rec.frames if f["source"] is None] == ["NO_SYNC"]


def replace(line, old, new):
    def change(lines):
        assert old in lines[line - 1]
        lines[line - 1] = lines[line - 1].replace(old, new, 1)
        return join(lines)
    return change


@pytest.mark.parametrize("change,expected", [
    (lambda _: b"", [("EMPTY_FILE", None)]),
    (lambda s: join(s[:1]) + b"\r\n", [("NO_HEADER", None)]),
    (lambda s: join(s[1:]), [("BAD_FORMAT", 1)]),
    (replace(1, b"v0", b"v9"), [("BAD_FORMAT", 1)]),
    (replace(5, "UÇUŞ".encode(), b"\xff\xfe"), [("BAD_LINE", 5)]),
    (lambda s: join(s[:4] + [s[4][:40]] + s[5:]), [("BAD_LINE", 5)]),
    (lambda s: join(s[:4] + [b"\0" * 60] + s[5:]), [("BAD_LINE", 5)]),
    (lambda s: join(s[:4] + [s[4] + b',"acik'] + s[5:]), [("BAD_LINE", 5)]),
    (replace(5, b"12.0", b"1x.0"), [("BAD_VALUE", 5)]),
    (replace(5, b"12.0", b"nan"), [("BAD_VALUE", 5)]),
    (replace(2, b"batt_v", b"pil"), [("MISSING_COLUMN", 2)]),
    (replace(2, b"pc_mono_s", b"zaman"), [("MISSING_COLUMN", 2)]),
    (lambda s: join(s).replace(b",", b";"), [("WRONG_SEPARATOR", 2)]),
    (lambda s: join(s)[:-30], [("TRUNCATED", 12)]),
    (lambda s: join(s) + b"\0" * 100, [("TRUNCATED", 13)]),
    (lambda s: join(s[:5] + [s[6], s[5]] + s[7:]), [("TIME_BACK", 7)]),
])
def test_broken_csv(folder, change, expected):
    edit(folder, "payload.csv", change)
    problems = [p for p in found(folder, "payload.csv") if p[0] != "ROW_MISMATCH"]
    assert problems == expected
    assert len(read_recording(folder).rows[c.OUKB]) == 10     # diğer kaynak etkilenmedi


def test_broken_line_loses_only_itself(folder):
    edit(folder, "payload.csv", lambda s: join(s[:4] + [b"cop"] + s[5:]))
    rec = read_recording(folder)
    assert len(rec.rows[c.PAYLOAD]) == 9
    assert [p.code for p in rec.problems] == ["BAD_LINE", "ROW_MISMATCH"]


def test_bad_value_is_empty_not_guessed(folder):
    edit(folder, "payload.csv", replace(5, b"12.0", b"1x.0"))
    row = read_recording(folder).rows[c.PAYLOAD][2]
    assert row["batt_v"] is None and row["counter"] == 2


def raw_line(lines, position, value):
    """3. satırdaki çerçevenin hex'inde bir karakteri değiştirir."""
    head, text = lines[2].rsplit(b",", 1)
    lines[2] = head + b"," + text[:position] + value + text[position + len(value):]
    return join(lines)


@pytest.mark.parametrize("change,code", [
    (lambda s: raw_line(s, 40, b"77"), "CRC_ERROR"), (lambda s: raw_line(s, 40, b"zz"), "BAD_HEX"),
    (lambda s: raw_line(s, 0, b"00"), "BAD_LENGTH"),
    (lambda s: join(s[:2] + [s[2].rsplit(b",", 1)[0] + b"," + frame(0x07, payload_packet()).hex().encode()] + s[3:]),
     "UNKNOWN_CHANNEL"),
])
def test_broken_raw_record(folder, change, code):
    edit(folder, "raw_frames.hex", change)
    assert found(folder, "raw_frames.hex") == [(code, 3)]


def test_missing_files(folder):
    os.remove(os.path.join(folder, "oukb.csv"))
    with open(os.path.join(folder, "meta.json"), "w") as f:
        f.write('{"start": ')
    rec = read_recording(folder)
    assert [(p.file, p.code) for p in rec.problems] == [
        ("meta.json", "BAD_JSON"), ("oukb.csv", "CANNOT_OPEN"), ("oukb.csv", "ROW_MISMATCH")]
    assert len(rec.rows[c.PAYLOAD]) == 10


def test_not_a_session(tmp_path):
    for path in (tmp_path, tmp_path / "yok"):
        assert [p.code for p in read_recording(str(path)).problems] == ["NOT_A_SESSION"]


def test_open_session_can_be_read(tmp_path):
    station = st.Station(["A"], str(tmp_path))
    station.feed("A", frame(0x02, payload_packet()))
    rec = read_recording(station.session.dir)
    assert [p.code for p in rec.problems] == ["NOT_CLOSED"] and len(rec.rows[c.PAYLOAD]) == 1
    station.close("bitti")


def test_many_problems_are_summarised(folder):
    edit(folder, "payload.csv", lambda s: join(s[:2] + [b"cop"] * 500 + [b""]))
    bad = [p for p in read_recording(folder).problems if p.code == "BAD_LINE"]
    assert len(bad) == MAX_PER_CODE + 1 and "450 tane daha" in bad[-1].detail


def test_random_damage_never_crashes(folder):
    rng = random.Random(3)
    names = ["raw_frames.hex", "payload.csv", "oukb.csv", "events.csv", "meta.json"]
    original = {name: open(os.path.join(folder, name), "rb").read() for name in names}
    for _ in range(300):
        name = rng.choice(names)
        data = bytearray(original[name])
        for _ in range(rng.randint(1, 5)):
            kind, i = rng.randrange(3), rng.randrange(len(data))
            if kind == 0:
                data[i] = rng.randrange(256)
            elif kind == 1:
                del data[i:i + rng.randint(1, 50)]
            else:
                data[i:i] = rng.randbytes(5)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
        read_recording(folder)                                # exception çıkarsa test kalır
        with open(os.path.join(folder, name), "wb") as f:
            f.write(original[name])
    assert read_recording(folder).problems == [] and original["payload.csv"].startswith(FORMAT_LINE.encode())
