"""synthetic.py の結果から 1 ケース分だけの図を作る（推定はやり直さない）。

    python vscode/surrogate_inverse/plot_case.py --case noiseless
    python vscode/surrogate_inverse/plot_case.py --case noiseless --vars pwd   # (p, w, d) で描く
    python vscode/surrogate_inverse/plot_case.py --case noiseless --vars pwd --plain   # 別解の印なし
    python vscode/surrogate_inverse/plot_case.py --case noiseless --err-depth          # 真の深さ vs 誤差
    python vscode/surrogate_inverse/plot_case.py --case noiseless --err-vs p           # 真のピッチ vs 誤差（w も同様）

出力（synthetic_test_spec/ の中）
    parity_<case>[_pwd].png      真値 vs 推定値（p, r, h または p, w, d）の 1 段
    landscape_<case>[_pwd].png   そのケースで誤差が中央値の点と最大の点の目的関数の断面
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
from objective import Objective  # noqa: E402
from synthetic import COMPETE, NAMES, UNITS, landscape, plt  # noqa: E402
from train_gpr import load_set  # noqa: E402


def landscape_pwd(ax_row, obj, c_obs, t, est, title):
    """真値を通る (p,w), (p,d), (w,d) の断面で Δf = f − min f を描く。t, est は (p, w, d)。"""
    n = 61
    names = ("p", "w", "d")
    for ax, (a, b) in zip(ax_row, [(0, 1), (0, 2), (1, 2)]):
        ga = np.linspace(obj.lo[a], obj.hi[a], n)
        gb = np.linspace(obj.lo[b], obj.hi[b], n)
        A, B = np.meshgrid(ga, gb)
        P = np.tile(t, (n * n, 1))
        P[:, a], P[:, b] = A.ravel(), B.ravel()
        F = obj.batch(P, c_obs)[0]
        F = (F - F.min()).reshape(n, n)
        cs = ax.contourf(A, B, np.minimum(F, 60), levels=np.linspace(0, 60, 16), cmap="viridis_r")
        ax.contour(A, B, F, levels=[COMPETE], colors="w", linewidths=1)
        ax.plot(t[a], t[b], "r+", ms=12, mew=2, label="真値")
        ax.plot(est[a], est[b], "wx", ms=9, mew=2, label="推定値")
        ax.set_xlabel(f"{names[a]} mm"), ax.set_ylabel(f"{names[b]} mm")
        ax.set_title(f"{title}  ({names[a]}, {names[b]}) 断面", fontsize=9)
    ax_row[0].legend(fontsize=7, loc="upper right")
    return cs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--tag", default="synthetic_test_spec")
    ap.add_argument("--case", default="noiseless", choices=["noiseless", "noisy"])
    ap.add_argument("--noise", default="lw")
    ap.add_argument("--vars", default="prh", choices=["prh", "pwd"], help="図の変数（推定の結果は同じ）")
    ap.add_argument("--err-depth", action="store_true",
                    help="横軸 真の深さ d、縦軸 p, w, d の誤差の絶対値を探索範囲の幅で割ったもの（err_depth_<case>.png）")
    ap.add_argument("--err-vs", choices=["p", "w", "d"], default=None,
                    help="--err-depth の横軸を真の p / w / d にしたもの（err_vs_<p|w>_<case>.png、d は err_depth_<case>.png）")
    ap.add_argument("--plain", action="store_true", help="別解の有無で印を分けない（parity のみ、_plain を付けて保存）")
    a = ap.parse_args()
    if a.case != "noiseless" and not (a.err_vs or a.err_depth):
        raise SystemExit("noisy の観測は synthetic.py の乱数で作り直す必要があるので、parity.png / landscape.png を使う")

    out = os.path.join(OUT_ROOT, a.model, a.tag)
    rows = [r for r in csv.DictReader(open(os.path.join(out, "results.csv"), encoding="utf-8"))
            if r["case"] == a.case]
    cols = NAMES if a.vars == "prh" else ("p", "w", "h")
    T = np.array([[float(r[f"{k}_true"]) for k in cols] for r in rows])
    E = np.array([[float(r[f"{k}_est"]) for k in cols] for r in rows])
    names_ = NAMES if a.vars == "prh" else ("p", "w", "d")
    units_ = UNITS if a.vars == "prh" else ("mm", "mm", "mm")
    suf = "" if a.vars == "prh" else "_pwd"
    comp = np.array([int(r["n_competing"]) > 0 for r in rows])
    if a.err_depth and a.err_vs is None:
        a.err_vs = "d"
    if a.err_vs:
        xi = "pwd".index(a.err_vs)
        Tp = np.array([[float(r[f"{k}_true"]) for k in ("p", "w", "h")] for r in rows])
        Ep = np.array([[float(r[f"{k}_est"]) for k in ("p", "w", "h")] for r in rows])
        sf = Surrogate(a.model)
        width = Objective(sf, load_noise(a.model, a.noise)).hi - Objective(sf, load_noise(a.model, a.noise)).lo
        err = np.abs(Ep - Tp) / width   # 探索範囲（学習の範囲）の幅で正規化
        print("探索範囲の幅 p, w, d [mm]:", np.round(width, 3), " 正規化誤差の最大:", err.max(0).round(3))
        ymax = 1.05 * err.max()
        if a.case == "noisy":   # noiseless の図と縦軸をそろえて比べられるよう、両ケースの最大に合わせる
            allr = list(csv.DictReader(open(os.path.join(out, "results.csv"), encoding="utf-8")))
            Ta = np.array([[float(r[f"{k}_true"]) for k in ("p", "w", "h")] for r in allr])
            Ea = np.array([[float(r[f"{k}_est"]) for k in ("p", "w", "h")] for r in allr])
            ymax = 1.05 * (np.abs(Ea - Ta) / width).max()
        lo = Objective(sf, load_noise(a.model, a.noise)).lo
        xlim = (0, 0.3) if xi == 2 else (lo[xi], lo[xi] + width[xi])
        fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
        for c, ax in enumerate(axes):
            ax.scatter(Tp[:, xi], err[:, c], s=16, color="#2a6fb0")
            ax.set_xlabel(f"真値 {a.err_vs} mm"), ax.set_ylabel(f"|推定値 − 真値| / 範囲の幅（{'pwd'[c]}）")
            ax.set_title("pwd"[c], fontsize=10)
            ax.set_xlim(*xlim), ax.set_ylim(0, ymax)
            ax.grid(alpha=0.3)
        fig.tight_layout()
        name = f"err_depth_{a.case}.png" if xi == 2 else f"err_vs_{a.err_vs}_{a.case}.png"
        fig.savefig(os.path.join(out, name), dpi=150)
        plt.close(fig)
        print(f"出力: {out}")
        return
    if a.plain:
        comp[:] = False

    # ---- parity
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
    for c, ax in enumerate(axes):
        lo_, hi_ = T[:, c].min(), T[:, c].max()
        pad = 0.08 * (hi_ - lo_)
        ax.plot([lo_ - pad, hi_ + pad], [lo_ - pad, hi_ + pad], color="#9a9893", lw=1)
        ax.scatter(T[~comp, c], E[~comp, c], s=16, color="#2a6fb0", label="解が 1 つ")
        if comp.any():
            ax.scatter(T[comp, c], E[comp, c], s=22, color="#d9822b", marker="^", label="競合する別解あり")
        ax.set_xlabel(f"真値 {names_[c]} {units_[c]}"), ax.set_ylabel(f"推定値 {names_[c]} {units_[c]}")
        e = E[:, c] - T[:, c]
        ax.set_title(f"{names_[c]}  RMSE {np.sqrt((e**2).mean()):.4f}", fontsize=10)
        ax.grid(alpha=0.3)
    if not a.plain:
        axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"parity_{a.case}{suf}{'_plain' if a.plain else ''}.png"), dpi=150)
    plt.close(fig)
    if a.plain:
        print(f"出力: {out}")
        return

    # ---- landscape（観測 = FDTD 波形の係数そのもの）
    sf = Surrogate(a.model)
    obj = Objective(sf, load_noise(a.model, a.noise), use_surrogate_var="nosv" not in a.tag)
    fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
    names, _, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    assert list(names) == [r["name"] for r in rows], "results.csv と test_spec の並びが違う"
    C = sf.project(X)

    span = T.max(0) - T.min(0)
    d = np.linalg.norm((E - T) / span, axis=1)
    picks = [("誤差 中央値", int(np.argsort(d)[len(d) // 2])), ("誤差 最大", int(np.argmax(d)))]
    fig, axes = plt.subplots(2, 3, figsize=(13, 8))
    for row, (lab, i) in enumerate(picks):
        title = f"{lab} ({names_[0]} {T[i,0]:.2f}, {names_[1]} {T[i,1]:.2f}, {names_[2]} {T[i,2]:.2f})"
        lf = landscape if a.vars == "prh" else landscape_pwd
        cs = lf(axes[row], obj, C[i], T[i], E[i], title)
        print(f"{lab}: {rows[i]['name']}  真 {T[i].round(3)}  推定 {E[i].round(3)}")
    fig.colorbar(cs, ax=axes, shrink=0.8, label="f − min f（白線 = 4）")
    fig.savefig(os.path.join(out, f"landscape_{a.case}{suf}.png"), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
