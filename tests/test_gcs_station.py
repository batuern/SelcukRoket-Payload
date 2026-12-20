"""Çekirdek (Station) testleri. Zaman elle verilir: beklemeden, her seferinde aynı sonuç."""
import csv
import json
import os
import random

import pytest

from ground_station import contract as c
from ground_station import station as st
from ground_station.tools.telemetry_sim import frame, oukb_packet, payload_packet, stream_events

FLIGHT = 0b00100011            # GPS geçerli + kalkış + SD
PAD = 0b00100001


class Bench:
    """Sahte saatli istasyon. run(t) saati 50 ms adımlarla ilerletir (gerçek okuma thread'i gibi tick atar)."""

    def __init__(self, root, ports=("A",)):
        self.now = 0.0
        self.station = st.Station(ports, str(root), now=0.0)
        self.log = []

    def run(self, until):
        while self.now + 0.05 < until:
            self.now += 0.05
            self.station.tick(self.now)
        self.now = until

    def send(self, raw, port="A"):
        self.station.feed(port, raw, now=self.now)

    def stream(self, start, stop, hz, make, port="A"):
        """make(i) çerçevelerini start'tan stop'a kadar hz hızında gönderir."""
        for i in range(round((stop - start) * hz)):
            self.run(start + i / hz)
            self.send(make(i), port)

    def events(self, source=None):
        self.log += self.station.take_events()
        return [e[3] for e in self.log if source is None or e[2] == source]

    def source(self, name):
        return self.station.snapshot(self.now)["sources"][name]


@pytest.fixture
def bench(tmp_path):
    b = Bench(tmp_path)
    yield b
    b.station.close("test bitti")


def gy(counter, status=FLIGHT, ticks=None, **kw):
    return frame(0x02, payload_packet(counter=counter, ticks=counter * 2 if ticks is None else ticks, status=status, **kw))


def ukb(counter, status=1):
    return frame(0x01, oukb_packet(counter=counter, ticks=counter, status=status))


def rows(bench, name):
    with open(os.path.join(bench.station.session.dir, name), encoding="utf-8", newline="") as f:
        assert next(f).startswith("# FORMAT: GECICI v0")
        return list(csv.DictReader(f))


def test_one_source_lost_does_not_touch_the_other(bench):
    for i in range(80):                                   # Ö-UKB 10 Hz kesintisiz, görev yükü 2-5. sn arası susar
        bench.run(i / 10)
        bench.send(ukb(i))
        if i % 2 == 0 and not 20 <= i < 50:
            bench.send(gy(i // 2))
        if i == 40:
            assert bench.source(c.PAYLOAD)["state"] == st.STALE
            assert bench.source(c.OUKB)["state"] == st.LIVE
            assert bench.source(c.PAYLOAD)["data"] is not None       # eski değer silinmez
    assert bench.source(c.PAYLOAD)["state"] == st.LIVE
    events = bench.events(c.PAYLOAD)
    assert events.count("LINK_LOST") == events.count("LINK_OK") == 1
    assert not {"LINK_LOST", "PACKET_LOSS"} & set(bench.events(c.OUKB))
    assert bench.source(c.PAYLOAD)["lost"] == 15


def test_single_lost_packet_in_flight_is_not_link_loss(bench):
    for i in range(50):
        bench.run(i / 5)
        if i != 25:
            bench.send(gy(i))
    assert "LINK_LOST" not in bench.events() and bench.source(c.PAYLOAD)["lost"] == 1
    assert "RATE_LOW" not in bench.events()


def test_pad_threshold(bench):
    bench.stream(0, 10, 0.5, lambda i: gy(i, PAD, ticks=i * 20))      # son paket 8. saniyede
    bench.run(13.9)
    assert bench.source(c.PAYLOAD)["state"] == st.LIVE
    bench.run(14.5)
    assert bench.source(c.PAYLOAD)["state"] == st.STALE


def test_slow_pad_rate_with_one_loss_is_not_an_alarm(bench):
    for i in range(12):                                   # 0.2 Hz
        bench.run(i * 5)
        if i != 6:
            bench.send(gy(i, PAD, ticks=i * 50))
    assert "LINK_LOST" not in bench.events()


def test_low_rate(bench):
    bench.stream(0, 12, 3, lambda i: gy(i, ticks=round(i / 3 * 10)))
    info = bench.source(c.PAYLOAD)
    assert info["low_rate"] and info["rate"] == pytest.approx(3, abs=0.1)
    bench.stream(12, 24, 5, lambda i: gy(36 + i, ticks=120 + i * 2))
    assert not bench.source(c.PAYLOAD)["low_rate"]
    events = bench.events(c.PAYLOAD)
    assert events.count("RATE_LOW") == events.count("RATE_OK") == 1


def test_pad_rate_is_not_low(bench):
    bench.stream(0, 60, 0.5, lambda i: gy(i, PAD, ticks=i * 20))
    assert not bench.source(c.PAYLOAD)["low_rate"] and "RATE_LOW" not in bench.events()


def test_very_slow_flight_data_does_not_flood_events(bench):
    bench.stream(0, 60, 0.5, lambda i: gy(i, ticks=i * 20))
    assert bench.events().count("LINK_LOST") == 1


def test_counter_and_time_wrap(bench):
    bench.stream(0, 4, 5, lambda i: gy(65530 + i, ticks=65530 + i * 2))
    info = bench.source(c.PAYLOAD)
    assert info["lost"] == 0 and info["wraps"] == 1
    assert "SOURCE_RESTART" not in bench.events() and bench.events().count("TIME_WRAP") == 1
    times = [float(r["pkt_time_s"]) for r in rows(bench, "payload.csv")]
    assert times == sorted(times) and times[-1] > 6553.6


def test_restart_is_not_counted_as_loss_or_wrap(bench):
    bench.stream(0, 4, 5, lambda i: gy(5000 + i, ticks=20000 + i * 2))
    bench.run(6)
    bench.send(gy(0, ticks=5))
    info = bench.source(c.PAYLOAD)
    assert info["lost"] == 0 and info["wraps"] == 0 and "SOURCE_RESTART" in bench.events()


def test_duplicate_is_not_recorded_twice(bench):
    bench.send(gy(1))
    bench.send(gy(1))
    assert bench.source(c.PAYLOAD)["duplicates"] == 1 and len(rows(bench, "payload.csv")) == 1
    assert [r["result"] for r in rows(bench, "raw_frames.hex")] == ["OK", "DUPLICATE"]


def test_gps_loss_keeps_last_valid_position(bench):
    bench.stream(0, 2, 5, lambda i: gy(i, lat=38.1))
    bench.stream(2, 4, 5, lambda i: gy(10 + i, lat=39.9, fix=0))
    info = bench.source(c.PAYLOAD)
    assert info["last_fix"][0] == 38.1 and info["fix_age"] > 1.5 and info["data"]["lat"] is None
    last = rows(bench, "payload.csv")[-1]
    assert last["lat"] == last["lon"] == last["gps_alt_m"] == "" and last["valid_fix"] == "0"
    bench.stream(4, 6, 5, lambda i: gy(20 + i))
    events = bench.events(c.PAYLOAD)
    assert events.count("GPS_INVALID") == events.count("GPS_OK") == 1


def test_battery_sd_and_status_events(bench):
    bench.send(gy(0, PAD))
    bench.run(0.2)
    bench.send(gy(1, 0b10000011))                         # kalkış, SD durdu, batarya düşük
    events = bench.events(c.PAYLOAD)
    assert {"BATT_LOW", "SD_OFF", "STATUS_CHANGE", "MODE_CHANGE"} <= set(events)


def test_bad_frames_are_counted_not_flooded(bench):
    crc = bytearray(gy(0))
    crc[20] ^= 1
    for i in range(100):
        bench.run(i / 10)
        bench.send(bytes(crc) + gy(i))
    snap = bench.station.snapshot(bench.now)
    assert snap["bad"] == {"CRC_ERROR": 100} and snap["sources"][c.PAYLOAD]["packets"] == 100
    assert bench.events("PARSER").count("CRC_ERROR") == 2


def test_no_first_packet_in_two_minutes(bench):
    bench.run(121)
    assert bench.events(c.PAYLOAD) == ["NO_FIRST_PACKET"] and bench.source(c.PAYLOAD)["state"] == st.NO_DATA


def test_port_fault_only_affects_its_own_source(tmp_path):
    b = Bench(tmp_path, ports=("A", "B"))
    b.station.port_up("A")
    b.station.port_up("B")
    b.send(ukb(0), "A")
    b.send(gy(0), "B")
    b.station.port_down("B", "kablo çekildi")
    b.station.port_down("B", "hâlâ yok")                  # tekrar denemeler log'u doldurmaz
    assert b.source(c.PAYLOAD)["state"] == st.FAULT and b.source(c.OUKB)["state"] == st.LIVE
    assert b.events("SERIAL").count("PORT_LOST") == 1
    b.station.close("bitti")


def test_lost_port_is_not_shown_as_fresh_on_the_pad(bench):
    """Rampada zaman aşımı 6 sn: kablo çıkınca eski değerler o süre boyunca canlı görünmemeli."""
    bench.station.port_up("A")
    bench.send(gy(0, status=PAD))
    assert bench.source(c.PAYLOAD)["fresh"]
    bench.station.port_down("A", "kablo")
    info = bench.source(c.PAYLOAD)
    assert info["state"] == st.FAULT and not info["fresh"]


def test_disk_error_does_not_stop_the_display(bench, monkeypatch):
    def full(*args):
        raise OSError("disk dolu")
    bench.send(gy(0))
    original = bench.station.session.raw
    monkeypatch.setattr(bench.station.session, "raw", full)
    for i in range(1, 5):
        bench.run(i / 5)
        bench.send(gy(i))
    assert bench.source(c.PAYLOAD)["packets"] == 5
    assert bench.events("APP").count("DISK_ERROR") >= 1
    monkeypatch.setattr(bench.station.session, "raw", original)
    bench.run(1.0)
    bench.send(gy(5))
    assert bench.station.disk_error is None


def test_session_files(bench):
    raw = gy(3, science=bytes(range(17)))
    bench.send(raw[:20])
    bench.send(raw[20:] + ukb(9) + b"xyz" + gy(4)[:10])
    directory = bench.station.session.dir
    assert bench.station.close("bitti") is None
    meta = json.load(open(os.path.join(directory, "meta.json"), encoding="utf-8"))
    assert "TASLAK" in meta["contract_status"] and meta["sources"][c.PAYLOAD]["packets"] == 1
    recorded = b"".join(bytes.fromhex(r["hex"]) for r in rows(bench, "raw_frames.hex"))
    assert recorded == raw + ukb(9) + b"xyz" + gy(4)[:10]            # her bayt kayıtta
    assert rows(bench, "payload.csv")[0]["science_hex"] == bytes(range(17)).hex()
    assert rows(bench, "oukb.csv")[0]["counter"] == "9"
    assert rows(bench, "events.csv")[-1]["event"] == "SESSION_END"


def test_two_sessions_in_the_same_second_do_not_overwrite(tmp_path):
    stations = [st.Station(["A"], str(tmp_path)) for _ in range(4)]
    assert len({s.session.dir for s in stations}) == 4
    for s in stations:
        s.close("bitti")


def fly(bench, **options):
    for t, _, raw in stream_events(rng=random.Random(1), **options):
        bench.run(t)
        bench.send(raw)


def test_normal_flight_has_no_payload_alarm(bench):
    fly(bench)
    events = [e for e in bench.station.take_events()]
    payload = [e for e in events if e[2] == c.PAYLOAD]
    assert [e[3] for e in payload].count("MODE_CHANGE") == 2
    assert all(e[1] == "INFO" for e in payload) and bench.station.bad == {}


def test_faulty_flight_reports_every_scenario(bench):
    fly(bench, hatali=True)
    events = bench.events(c.PAYLOAD)
    # rampada ve uçuşta susma + 5 paketlik kayıp (5 Hz'te 1.2 sn boşluk, 1 sn eşiği aşar)
    assert events.count("LINK_LOST") == events.count("LINK_OK") == 3
    assert {"TIME_WRAP", "PACKET_LOSS", "GPS_INVALID", "GPS_OK", "BATT_LOW"} <= set(events)
    assert "SOURCE_RESTART" not in events
    assert bench.station.bad == {"CRC_ERROR": 2, "BAD_LENGTH": 1, "UNKNOWN_CHANNEL": 1, "BAD_SOURCE": 1, "NO_SYNC": 1}
    assert bench.source(c.OUKB)["lost"] == 0
