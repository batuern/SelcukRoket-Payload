"""validate.py grafikleri (matplotlib)."""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Rectangle, Circle  # noqa: E402

from navigation.landing_zone.terrain_lidar import ground_point, valid  # noqa: E402

BLUE, ORANGE, GREEN, RED, GREY = "#2a6fdb", "#e8833a", "#2e9d5b", "#d1453b", "#8a8f98"


def plot_all(table, keep, out):
    lidars = list(dict.fromkeys(k[0] for k in table))
    colors = [BLUE, ORANGE, GREEN, "#7b4fc9", "#c94f7c", "#4fa3c9"]
    scen = list(dict.fromkeys(k[1] for k in table))

    # 1) Yanlış seçim + karar oranı
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2))
    w = 0.8 / len(lidars)
    for ax, key, title in ((axes[0], "wrong_sel", "Yanlış seçim oranı (düşük iyi)"),
                           (axes[1], "slope_mae", "Eğim tahmin hatası, ortalama (°)")):
        for i, ln in enumerate(lidars):
            vals = [(table[(ln, s)][key] or 0) * (100 if key == "wrong_sel" else 1) for s in scen]
            ax.bar([x + (i - (len(lidars) - 1) / 2) * w for x in range(len(scen))], vals, w, label=ln,
                   color=colors[i])
        ax.set_xticks(range(len(scen)), [s.split(" (")[0] for s in scen], rotation=15)
        ax.set_title(title, fontsize=11)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_ylabel("%" if key == "wrong_sel" else "°")
    axes[0].legend(frameon=False, fontsize=7.5)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "1_secim_ve_kapsama.png"), dpi=130)
    plt.close(fig)

    # 2) Eğim: tahmin vs gerçek
    fig, axs = plt.subplots(1, 2, figsize=(10, 4.8), sharey=True)
    for ax, want in zip(axs, (False, True)):
      for i, ln in enumerate(lidars):
        if ("Manyetometreli" in ln) != want:
            continue
        xs, ys = [], []
        for s in scen:
            for res in keep[(ln, s)]:
                for r in res["rows"]:
                    if r["est_slope"] is not None:
                        xs.append(r["true_slope"]); ys.append(r["est_slope"])
        ax.scatter(xs, ys, s=8, alpha=0.35, color=colors[i], label=ln.split(" + ")[0])
      ax.plot([0, 16], [0, 16], color=GREY, lw=1)
      ax.axhline(10, color=RED, lw=0.8, ls="--"); ax.text(0.3, 10.3, "UNSAFE eşiği 10°", color=RED, fontsize=8)
      ax.set_xlabel("Gerçek eğim (°)")
      ax.set_title("Manyetometreli IMU" if want else "MPU6050 (manyetometresiz)", fontsize=11)
      ax.spines[["top", "right"]].set_visible(False); ax.legend(frameon=False, fontsize=8)
    axs[0].set_ylabel("Tahmin edilen eğim (°)")
    fig.tight_layout(); fig.savefig(os.path.join(out, "2_egim_tahmini.png"), dpi=130); plt.close(fig)

    # 3) Taşlı senaryodan bir iniş: üstten görünüm
    ln = next(l for l in lidars if "40" in l and "Manyetometreli" in l)
    sname = next(s for s in scen if "Taşlı" in s)
    res = next((r for r in keep[(ln, sname)] if r["status"] == "OK"), keep[(ln, sname)][0])
    out_ = res["out"]; ter = res["terrain"]; lx, ly = out_["land"]
    pts = [ground_point(s) for s in out_["samples"] if valid(s, 40.0)]
    fig, ax = plt.subplots(figsize=(6.4, 6))
    sc = ax.scatter([p[0] - lx for p in pts], [p[1] - ly for p in pts], c=[p[2] for p in pts],
                    s=5, cmap="viridis")
    fig.colorbar(sc, ax=ax, label="zemin yüksekliği (m)", shrink=0.8)
    for z in out_["zones"]:
        e, n = z.east_m, z.north_m
        col = GREY if z.slope_deg is None else (RED if z.obstacle else GREEN)
        ax.add_patch(Rectangle((e - 3, n - 3), 6, 6, fill=False, ec=col, lw=1.6))
        lbl = z.zone if z.slope_deg is None else f"{z.zone}\n{z.slope_deg:.0f}°"
        ax.text(e, n, lbl, ha="center", va="center", fontsize=8, color=col)
    for rk in ter.rocks:
        ax.add_patch(Circle((rk.x - lx, rk.y - ly), rk.radius, color=RED, alpha=0.35))
    r = out_["result"]
    if r.zone:
        z = next(z for z in out_["zones"] if z.zone == r.zone)
        ax.add_patch(Rectangle((z.east_m - 3, z.north_m - 3), 6, 6, fill=False, ec="black", lw=3))
    ax.plot(0, 0, "k+", ms=12)
    ax.set_xlim(-10, 10); ax.set_ylim(-10, 10); ax.set_aspect("equal")
    ax.set_xlabel("doğu (m)"); ax.set_ylabel("kuzey (m)")
    ax.set_title(f"Taşlı arazi, {ln}: LiDAR noktaları ve bölgeler\nkırmızı daire = gerçek taş, "
                 f"kalın çerçeve = seçilen ({r.zone}, {r.score:.0f}/100)", fontsize=9)
    fig.tight_layout(); fig.savefig(os.path.join(out, "3_tasli_inis_ustten.png"), dpi=130); plt.close(fig)

    # 4) IMU açı hatası (bir iniş)
    t = [e[0] for e in out_["imu_err"]]; er = [e[1] for e in out_["imu_err"]]; ep = [e[2] for e in out_["imu_err"]]
    fig, ax = plt.subplots(figsize=(9, 3.2))
    ax.plot(t, er, color=BLUE, lw=1, label="roll hatası"); ax.plot(t, ep, color=ORANGE, lw=1, label="pitch hatası")
    ax.axhline(0, color=GREY, lw=0.6)
    ax.set_xlabel("süre (s)"); ax.set_ylabel("filtre − gerçek (°)")
    ax.set_title("Complementary filtre hatası: paraşüt salınımı + bias + gürültü", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False); ax.legend(frameon=False, fontsize=8)
    fig.tight_layout(); fig.savefig(os.path.join(out, "4_imu_hatasi.png"), dpi=130); plt.close(fig)
