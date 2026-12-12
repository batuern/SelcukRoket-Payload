"""Notion'daki örnek bölgelerle LandingScore demosu (Ara Kontrol için).

    python -m navigation.landing_zone.demo
    python -m navigation.landing_zone.demo --json zones.json   # Halime'nin çıktısıyla
"""
import argparse
import json

from navigation.landing_zone.score import format_report, rank_zones
from navigation.landing_zone.terrain import TerrainResult

EXAMPLE = [
    {"zone": "A", "flatness": 0.92, "obstacle": "NO", "slope": 4, "free_area": "HIGH",
     "sensor_confidence": 0.90},
    {"zone": "B", "flatness": 0.55, "obstacle": "YES", "slope": 11, "free_area": "LOW",
     "sensor_confidence": 0.85},
    {"zone": "C", "flatness": 0.81, "obstacle": "NO", "slope": 6.5, "free_area": "MEDIUM",
     "sensor_confidence": 0.75},
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="bölge listesi (Halime'nin formatında)")
    args = ap.parse_args()
    zones = EXAMPLE
    if args.json:
        with open(args.json, encoding="utf-8") as f:
            zones = json.load(f)
    best, results = rank_zones([TerrainResult.from_dict(z) for z in zones])
    print(format_report(best, results))


if __name__ == "__main__":
    main()
