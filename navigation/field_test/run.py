"""Saha testi komutları.

  python -m navigation.field_test.run form gozlem.csv                     # boş gözlem formu
  python -m navigation.field_test.run compare KAYIT_KLASORU gozlem.csv    # karar vs gözlem
  python -m navigation.field_test.run coords KAYIT_KLASORU referans.csv   # koordinat doğrulama
  python -m navigation.field_test.run all KAYIT_KLASORU gozlem.csv referans.csv --out rapor.txt

KAYIT_KLASORU: görev yükü kaydının oturum klasörü (zones.csv ve decisions.csv içerir).
"""
import argparse
import os
import sys

from navigation.field_test import coords, observations


def _compare(log_dir, obs_csv):
    dec = observations.last_decision(os.path.join(log_dir, "decisions.csv"))
    t = float(dec["t"]) if dec and dec.get("t") else float("inf")
    labels = observations.zone_labels_at(os.path.join(log_dir, "zones.csv"), t)
    rep = observations.compare(dec, labels, observations.read_observations(obs_csv))
    return observations.format_report(rep), rep


def _coords(log_dir, ref_csv, tol):
    res = coords.check_decisions(os.path.join(log_dir, "decisions.csv"),
                                 coords.read_reference(ref_csv), tol)
    return coords.format_report(res, tol), res


def main(argv=None):
    p = argparse.ArgumentParser(description="Saha testi araçları (Elif)")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("form")
    f.add_argument("path")
    f.add_argument("--zones", default="ABCDEFGHI")
    c = sub.add_parser("compare")
    c.add_argument("log_dir")
    c.add_argument("obs")
    k = sub.add_parser("coords")
    k.add_argument("log_dir")
    k.add_argument("ref")
    k.add_argument("--tol", type=float, default=coords.DEFAULT_TOL_M)
    a = sub.add_parser("all")
    a.add_argument("log_dir")
    a.add_argument("obs")
    a.add_argument("ref")
    a.add_argument("--tol", type=float, default=coords.DEFAULT_TOL_M)
    a.add_argument("--out")
    args = p.parse_args(argv)

    if args.cmd == "form":
        observations.write_form(args.path, args.zones)
        print(f"Gözlem formu yazıldı: {args.path}")
        return 0
    if args.cmd == "compare":
        print(_compare(args.log_dir, args.obs)[0])
        return 0
    if args.cmd == "coords":
        print(_coords(args.log_dir, args.ref, args.tol)[0])
        return 0
    text = _compare(args.log_dir, args.obs)[0] + "\n\n" + _coords(args.log_dir, args.ref, args.tol)[0]
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
