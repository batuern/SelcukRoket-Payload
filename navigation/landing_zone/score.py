"""LandingScore: aday bölgeleri puanlar ve en iyisini seçer.

Notion formülü (Landing Zone Score algoritması görevi):
    LandingScore = 0.35·Flatness + 0.30·ObstacleFree + 0.15·SlopeScore
                 + 0.10·FreeArea + 0.10·SensorConfidence

Formüle eklenen iki güvenlik kuralı (23 Kasım raporundaki öneri; Batu onaylamazsa
VETO=False ile kapatılabilir):
1. VETO: herhangi bir kriter UNSAFE ise (engel var, eğim > 10°, düzlük < 0.5, alan LOW, güven < 40)
   skor 0. Ağırlıklı toplam tek başına engelli bir bölgeyi diğer kriterlerden aldığı puanla
   seçtirebilir (ör. düz ve geniş ama ortasında engel olan bölge formülle ~70 alır).
2. Herhangi bir kriter RISKY ise (bilinmeyen değer dahil) etiket en iyi ihtimalle RISKY.

Nihai etiket: LS >= 75 SAFE, 40-75 RISKY, < 40 UNSAFE.
"""
from dataclasses import dataclass, field

from navigation.landing_zone import criteria as c

WEIGHTS = {"flatness": 0.35, "obstacle_free": 0.30, "slope": 0.15,
           "free_area": 0.10, "sensor_confidence": 0.10}
SAFE_MIN_SCORE = 75.0
RISKY_MIN_SCORE = 40.0
VETO = True


@dataclass
class ZoneScore:
    terrain: object                      # TerrainResult
    score: float                         # 0-100
    label: str                           # SAFE / RISKY / UNSAFE
    criteria: dict = field(default_factory=dict)   # ad -> (skor, etiket)
    vetoed_by: list = field(default_factory=list)
    raw_score: float = 0.0               # vetodan önceki ağırlıklı toplam (log / analiz için)

    @property
    def zone(self):
        return self.terrain.zone


def score_zone(tr, t=c.THRESHOLDS, veto=VETO):
    crit = {
        "flatness": c.flatness(tr.flatness, t),
        "obstacle_free": c.obstacle_free(tr.obstacle, tr.obstacle_height_m, t),
        "slope": c.slope(tr.slope_deg, t),
        "free_area": c.free_area(tr.free_area, t),
        "sensor_confidence": c.confidence(tr.sensor_confidence, t),
    }
    raw = round(sum(WEIGHTS[k] * s for k, (s, _) in crit.items()), 1)
    vetoed = [k for k, (_, lbl) in crit.items() if lbl == c.UNSAFE]
    if veto and vetoed:
        return ZoneScore(tr, 0.0, c.UNSAFE, crit, vetoed, raw)
    label = c.SAFE if raw >= SAFE_MIN_SCORE else c.RISKY if raw >= RISKY_MIN_SCORE else c.UNSAFE
    if veto:
        label = c.worst(label, *(lbl for _, lbl in crit.values()))
    return ZoneScore(tr, raw, label, crit, [], raw)


def observed(tr):
    """LiDAR bölgeyi hiç görmediyse (düzlük, engel ve eğimin hepsi bilinmiyor) seçilemez."""
    return not (tr.flatness is None and tr.obstacle is None and tr.slope_deg is None
                and tr.obstacle_height_m is None)


def rank_zones(terrains, t=c.THRESHOLDS, veto=VETO):
    """Dönüş: (seçilen ZoneScore ya da None, skora göre sıralı tüm sonuçlar).
    Seçilebilmek için bölge UNSAFE olmamalı VE LiDAR tarafından görülmüş olmalı.
    (Simülasyon: görülmemiş bölgeler "bilinmiyor = 50 puan" ile seçilip dik yamaçta
    %32 yanlış seçime yol açıyordu.)
    Uygun bölge yoksa seçilen None: 'güvenli bölge yok' demek, UNSAFE ya da hiç görülmemiş
    bir bölgeyi 'en iyi' diye göndermekten iyidir. Eşitlikte zone adına göre sabit sıra."""
    results = sorted((score_zone(tr, t, veto) for tr in terrains),
                     key=lambda r: (-r.score, r.zone))
    best = next((r for r in results if r.label != c.UNSAFE and observed(r.terrain)), None)
    return best, results


def status_code(label):
    """Protokol için 2 bit: 0 bilinmiyor, 1 SAFE, 2 RISKY, 3 UNSAFE."""
    return {None: 0, c.SAFE: 1, c.RISKY: 2, c.UNSAFE: 3}[label]


def format_report(best, results):
    lines = [f"Zone {r.zone} = {r.score:.0f}/100  {r.label}"
             + (f"  (veto: {', '.join(r.vetoed_by)}; formül {r.raw_score:.0f})" if r.vetoed_by else "")
             for r in results]
    lines.append(f"Selected Landing Zone = Zone {best.zone}" if best
                 else "Selected Landing Zone = YOK (güvenli bölge bulunamadı)")
    return "\n".join(lines)
