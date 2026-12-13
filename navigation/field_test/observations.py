"""Saha gözlemi ile algoritma kararını karşılaştırma.

Sahada her bölge için insan gözlemi bir CSV'ye yazılır (gözlem formu). Görev yükünün kaydı
(`onboard_log.py`: zones.csv ve decisions.csv) ile karşılaştırılır ve şunlar raporlanır:
- Her bölge için algoritma etiketi (SAFE/RISKY/UNSAFE) gözlemle uyuşuyor mu
- Seçilen bölge gözlemde güvensizse -> YANLIŞ SEÇİM
- Gözlemde güvensiz ama algoritmanın SAFE dediği bölgeler -> tehlikeli hata
- Gözlemde güvenli ama algoritmanın UNSAFE dediği bölgeler -> gereksiz red

Gözlem formu sütunları:
  zone           : A-I
  guvenli        : E / H  (gözlemcinin kararı: buraya inilir mi?)
  tas_engel      : E / H  (30 cm'den büyük taş, çalı, çukur vb.)
  egim_deg       : tahmini eğim (derece, boş bırakılabilir)
  not            : serbest not
"""
import csv

FORM_COLS = ["zone", "guvenli", "tas_engel", "egim_deg", "not"]
YES = {"E", "EVET", "Y", "YES", "1", "TRUE"}
NO = {"H", "HAYIR", "N", "NO", "0", "FALSE"}


def write_form(path, zones="ABCDEFGHI"):
    """Boş gözlem formu yazar (sahada doldurulmak üzere)."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(FORM_COLS)
        for z in zones:
            w.writerow([z, "", "", "", ""])


def _yn(v):
    v = (v or "").strip().upper()
    if v in YES:
        return True
    if v in NO:
        return False
    return None


def read_observations(path):
    """{zone: {"safe": bool|None, "obstacle": bool|None, "slope": float|None, "note": str}}"""
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            z = (r.get("zone") or "").strip().upper()
            if not z:
                continue
            slope = (r.get("egim_deg") or "").strip().replace(",", ".")
            out[z] = {"safe": _yn(r.get("guvenli")), "obstacle": _yn(r.get("tas_engel")),
                      "slope": float(slope) if slope else None, "note": (r.get("not") or "").strip()}
    return out


def last_decision(decisions_csv):
    """decisions.csv'deki son kararı döndürür (dict) ya da None."""
    rows = []
    with open(decisions_csv, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f)]
    return rows[-1] if rows else None


def zone_labels_at(zones_csv, t):
    """zones.csv'de t anındaki (yoksa t'den önceki en son) bölge etiketleri: {zone: (label, score)}."""
    best_t, out = None, {}
    with open(zones_csv, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    times = sorted({float(r["t"]) for r in rows if r["t"]})
    cand = [x for x in times if x <= t + 1e-6]
    if not cand:
        return {}
    best_t = cand[-1]
    for r in rows:
        if r["t"] and abs(float(r["t"]) - best_t) < 1e-6:
            score = float(r["score"]) if r.get("score") else None
            out[r["zone"]] = (r.get("label") or "", score)
    return out


def compare(decision, labels, obs):
    """Karar + bölge etiketleri + gözlem -> rapor sözlüğü."""
    rows, agree, judged = [], 0, 0
    dangerous, needless = [], []
    for z in sorted(set(labels) | set(obs)):
        lab, score = labels.get(z, ("", None))
        o = obs.get(z, {})
        safe = o.get("safe")
        verdict = "gözlem yok"
        if safe is not None and lab:
            judged += 1
            algo_ok = lab in ("SAFE", "RISKY")
            if algo_ok == safe or (lab == "RISKY" and not safe):
                agree += 1
                verdict = "uyumlu"
            elif lab == "SAFE" and not safe:
                verdict = "TEHLİKELİ: algoritma SAFE, gözlem güvensiz"
                dangerous.append(z)
            else:
                verdict = "gereksiz red: algoritma UNSAFE, gözlem güvenli"
                needless.append(z)
        elif safe is not None:
            verdict = "algoritma bu bölgeyi görmedi"
        rows.append({"zone": z, "label": lab or "-", "score": score, "observed_safe": safe,
                     "observed_obstacle": o.get("obstacle"), "verdict": verdict})

    chosen = (decision or {}).get("zone") or None
    status = (decision or {}).get("status") or None
    chosen_obs = obs.get(chosen, {}).get("safe") if chosen else None
    if chosen is None:
        selection = "bölge seçilmedi"
        if any(o.get("safe") for o in obs.values()):
            selection += " (gözlemde güvenli bölge vardı)"
    elif chosen_obs is None:
        selection = f"{chosen} seçildi, gözlem yok"
    elif status == "NO_SAFE_ZONE":
        selection = f"güvenli bölge yok dendi, en az riskli {chosen}"
    elif chosen_obs:
        selection = f"{chosen} seçildi: DOĞRU (gözlemde güvenli)"
    else:
        selection = f"{chosen} seçildi: YANLIŞ SEÇİM (gözlemde güvensiz)"
    return {"rows": rows, "agreement": (agree / judged) if judged else None, "judged": judged,
            "dangerous": dangerous, "needless": needless, "chosen": chosen, "status": status,
            "selection": selection, "wrong_selection": "YANLIŞ" in selection}


def format_report(rep):
    lines = ["SAHA TESTİ - GÖZLEM KARŞILAŞTIRMASI", ""]
    lines.append(f"{'Bölge':6} {'Algoritma':10} {'Skor':>5}  {'Gözlem':8} {'Engel':6} Sonuç")
    for r in rep["rows"]:
        sc = "-" if r["score"] is None else f"{r['score']:.0f}"
        ob = {True: "güvenli", False: "güvensiz", None: "-"}[r["observed_safe"]]
        en = {True: "var", False: "yok", None: "-"}[r["observed_obstacle"]]
        lines.append(f"{r['zone']:6} {r['label']:10} {sc:>5}  {ob:8} {en:6} {r['verdict']}")
    lines.append("")
    ag = "-" if rep["agreement"] is None else f"%{rep['agreement'] * 100:.0f}"
    lines.append(f"Uyum: {ag} ({rep['judged']} bölge değerlendirildi)")
    lines.append(f"Seçim: {rep['selection']}")
    if rep["dangerous"]:
        lines.append("TEHLİKELİ HATA (SAFE dendi, gözlemde güvensiz): " + ", ".join(rep["dangerous"]))
    if rep["needless"]:
        lines.append("Gereksiz red (UNSAFE dendi, gözlemde güvenli): " + ", ".join(rep["needless"]))
    return "\n".join(lines)
