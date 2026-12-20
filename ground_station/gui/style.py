"""Ekranların ortak renkleri ve küçük yardımcıları."""
from ground_station import contract as c
from ground_station import station as st

GREEN, YELLOW, ORANGE, RED, GREY = "#2e7d32", "#f9a825", "#ef6c00", "#c62828", "#757575"
BADGE_COLORS = {st.LIVE: GREEN, st.STALE: ORANGE, st.FAULT: RED, st.NO_DATA: GREY, st.OFF: GREY,
                st.RECORDED: GREY}
TITLES = {c.OUKB: "ÖZGÜN UKB", c.PAYLOAD: "GÖREV YÜKÜ", c.SKYLOGIC: "SKY LOGIC V2"}
OLD_INK = "#a6a6a6"            # eski değerin yazı rengi: soluk ama güneşte de okunur
EMPTY = "—"


def set_label(label, text, style):
    """Sadece değiştiyse günceller (stil hesaplamak pahalı, 200 ms'de bir çağrılıyor)."""
    if label.text() != text:
        label.setText(text)
    if label.styleSheet() != style:
        label.setStyleSheet(style)


def paint(label, color, text, size=17):
    set_label(label, text, f"color: white; background: {color}; padding: 5px; font-size: {size}px; font-weight: bold;")


def duration(seconds):
    """Okunaklı süre: 0.4 sn, 35 sn, 12 dk 05 sn, 2 sa 03 dk."""
    if seconds < 10:
        return f"{seconds:.1f} sn"
    if seconds < 60:
        return f"{seconds:.0f} sn"
    if seconds < 3600:
        return f"{seconds // 60:.0f} dk {seconds % 60:02.0f} sn"
    return f"{seconds // 3600:.0f} sa {seconds % 3600 // 60:02.0f} dk"


def badge_text(info):
    """Durum rozetinin yazısı: 'ESKİ • 12 sn' gibi."""
    if info["state"] != st.STALE:
        return info["state"]
    return f"{info['state']}  •  " + ("veri dönüyor" if info["returning"] else duration(info["age"]))


def position_is_live(info):
    """Konum ŞU AN geçerli mi? Değilse ekranda 'son geçerli konum' olarak, yaşıyla gösterilir."""
    return bool(info["fresh"] and info["data"]["valid_fix"] and info["state"] != st.OFF)


def active_bits(source, status):
    names = c.PAYLOAD_BITS if source == c.PAYLOAD else c.OUKB_BITS
    skip = (0, 5, 7) if source == c.PAYLOAD else ()     # bunların kendi satırı var
    return [name for bit, name in names.items() if status & (1 << bit) and bit not in skip]
