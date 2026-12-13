"""Halime (LiDAR arazi analizi) -> Elif (Landing Zone) arayüzü.

Notion'daki beklenen çıktı (Halime):
    Zone A: Flatness = 0.92, Obstacle = NO, Slope = 4 deg, Free Area = HIGH
Buna Sensor Confidence da eklenir. Bu dosya o çıktının Python karşılığıdır; format Halime ile
kesinleşince sadece burası değişir.

Kural: Bilinmeyen değer None bırakılır. None hiçbir zaman SAFE sayılmaz.
"""
from dataclasses import dataclass

FREE_AREA_LEVELS = ("LOW", "MEDIUM", "HIGH")


@dataclass(frozen=True)
class TerrainResult:
    zone: str                              # "A", "B", ...
    flatness: float | None = None          # 0-1 (1 = tamamen düz)
    obstacle: bool | None = None           # True = engel VAR
    slope_deg: float | None = None         # derece
    free_area: str | float | None = None   # "LOW" / "MEDIUM" / "HIGH" ya da engelsiz yarıçap (m)
    sensor_confidence: float | None = None # 0-100 (0-1 verilirse 100 ile çarpılır)
    obstacle_height_m: float | None = None # varsa: engel kararını kademelendirmek için
    # Bölgenin konumu: görev yükü konumuna göre doğu / kuzey ofseti (m). Füzyon katmanı
    # GNSS ile bunu enlem/boylama çevirir.
    east_m: float | None = None
    north_m: float | None = None

    @staticmethod
    def from_dict(d):
        """Halime'nin çıktısı sözlük olarak gelirse: {"zone": "A", "flatness": 0.92,
        "obstacle": "NO", "slope": 4, "free_area": "HIGH", "sensor_confidence": 0.9}"""
        obstacle = d.get("obstacle")
        if isinstance(obstacle, str):
            obstacle = {"YES": True, "NO": False}.get(obstacle.strip().upper())
        conf = d.get("sensor_confidence")
        if conf is not None and conf <= 1.0:
            conf *= 100.0
        free = d.get("free_area")
        if isinstance(free, str):
            free = free.strip().upper()
            if free not in FREE_AREA_LEVELS:
                free = None
        return TerrainResult(
            zone=str(d["zone"]),
            flatness=d.get("flatness"),
            obstacle=obstacle,
            slope_deg=d.get("slope", d.get("slope_deg")),
            free_area=free,
            sensor_confidence=conf,
            obstacle_height_m=d.get("obstacle_height_m"),
            east_m=d.get("east_m"),
            north_m=d.get("north_m"),
        )
