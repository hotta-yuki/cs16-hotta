"""深いきずで p が大きく外れた点は「ディップの番号の取り違え」か（2026-12-07 の確認）。

    python vscode/surrogate_inverse/diag_dip_order.py

synthetic.py の noisy で、d ≥ 0.07 mm なのに |p 誤差| > 0.05 mm だった 4 点について
  - FDTD の |R|（真値、ノイズなし）
  - ノイズを加えた観測（係数 c_obs を R に戻したもの）
  - GPR の予測: 真値 θ と推定値 θ̂
を重ね、ディップの目安 f_n = n c_R / p（c_R はレイリー波の速さ）の位置に縦線を引く。
推定値の f_n と真値の f_{n±1} が帯域内で重なっていれば、番号を 1 つずらした解に移ったと読める。

出力（vscode/surrogate_inverse/tmp_output/<model>/synthetic_test_spec/diag_dip_order.png・.txt）
"""

import argparse
import csv
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from train_gpr import load_set, to_R  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
try:
    import japanize_matplotlib  # noqa: F401,E402
except ImportError:
    pass

C_R = 2900.0          # レイリー波の速さ [m/s]（夏セミナーの値）
C_FDTD = "#3d3c39"    # 真値の FDTD
C_OBS = "#b9b6ae"     # ノイズを加えた観測
C_TRUE = "#2a78d6"    # GPR(真値)
C_EST = "#c0392b"     # GPR(推定値)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--h-min", type=float, default=0.07)
    ap.add_argument("--p-err", type=float, default=0.05)
    a = ap.parse_args()

    sf = Surrogate(a.model)
    Ln = np.linalg.cholesky(load_noise(a.model, "lw"))
    fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
    names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    c_true = sf.project(X)

    out = os.path.join(OUT_ROOT, a.model, "synthetic_test_spec")
    res = [r for r in csv.DictReader(open(os.path.join(out, "results.csv"), encoding="utf-8"))
           if r["case"] == "noisy"]
    picks = [r for r in res if float(r["h_true"]) >= a.h_min
             and abs(float(r["p_est"]) - float(r["p_true"])) > a.p_err]
    if not picks:
        raise SystemExit("該当する点が無い")

    f = sf.freq / 1e6
    fmin, fmax = f.min(), f.max()
    fig, axes = plt.subplots(len(picks), 1, figsize=(10, 2.9 * len(picks)), sharex=True, squeeze=False)
    L = [f"モデル {a.model}  c_R = {C_R:.0f} m/s  帯域 {fmin:.2f}-{fmax:.2f} MHz",
         "f_n = n c_R / p [MHz]（帯域内のもの）", ""]
    for ax, r in zip(axes[:, 0], picks):
        i = names.index(r["name"])
        rng = np.random.default_rng(1000 + i)                 # synthetic.py と同じ観測
        c_obs = c_true[i] + Ln @ rng.standard_normal(sf.J)
        R_obs = to_R(sf.mean + c_obs @ sf.V, sf.K)
        R_fdtd = to_R(X[i], sf.K)
        th = P_true[i]
        est = np.array([float(r["p_est"]), float(r["w_est"]), float(r["h_est"])])
        R_t, R_e = sf.predict(np.vstack([th, est]), return_std=False)

        ax.plot(f, np.abs(R_obs), color=C_OBS, lw=2.5, label="観測（FDTD＋ノイズ）")
        ax.plot(f, np.abs(R_fdtd), color=C_FDTD, lw=1.2, label="FDTD（真値・ノイズなし）")
        ax.plot(f, np.abs(R_t), color=C_TRUE, lw=1.2, ls="--", label="GPR（真値）")
        ax.plot(f, np.abs(R_e), color=C_EST, lw=1.2, label="GPR（推定値）")
        lines = []
        for p, col, lab in ((th[0], C_TRUE, "真値"), (est[0], C_EST, "推定")):
            fn = [(n, n * C_R / (p * 1e-3) / 1e6) for n in range(1, 12)]
            fn = [(n, x) for n, x in fn if fmin <= x <= fmax]
            for n, x in fn:
                ax.axvline(x, color=col, lw=0.8, ls=":", alpha=0.9)
                ax.text(x, 1.02, f"{n}", color=col, fontsize=7, ha="center", va="bottom",
                        transform=ax.get_xaxis_transform())
            lines.append(f"  {lab} p {p:.3f} mm: " + "  ".join(f"n={n} {x:.2f}" for n, x in fn))
        ax.set_ylabel("|R|")
        ax.set_title(f"真値 p {th[0]:.2f} w {th[1]:.2f} d {th[2]:.2f} mm → 推定 p {est[0]:.2f} w {est[1]:.2f} "
                     f"d {est[2]:.3f} mm（比 {est[0]/th[0]:.2f}）。縦線と数字はディップの目安 n（青=真値、赤=推定）",
                     fontsize=9, pad=14)
        ax.grid(alpha=0.3)
        L += [f"{r['name']}  比 p̂/p = {est[0]/th[0]:.3f}", *lines]
        # 帯域内で一番近い組（推定の n と 真値の m）
        pairs = sorted(((abs(n * C_R / est[0] - m * C_R / th[0]) / 1e3, n, m)
                        for n in range(1, 12) for m in range(1, 12)
                        if fmin <= n * C_R / est[0] / 1e3 <= fmax), key=lambda x: x[0])[:2]
        L += [f"  重なりの近い組: " + "  ".join(f"推定 n={n} と 真値 n={m}（差 {d:.2f} MHz）" for d, n, m in pairs), ""]
    axes[0, 0].legend(fontsize=8, loc="lower left", ncol=2)
    axes[-1, 0].set_xlabel("周波数 [MHz]")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "diag_dip_order.png"), dpi=150)
    txt = "\n".join(L)
    open(os.path.join(out, "diag_dip_order.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
