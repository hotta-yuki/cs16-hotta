"""synthetic.py の結果から 1 ケース分だけの図を作る（推定はやり直さない）。

    python vscode/surrogate_inverse/plot_case.py --case noiseless

出力（synthetic_test_spec/ の中）
    parity_<case>.png      真値 vs 推定値（p, r, h）の 1 段
    landscape_<case>.png   そのケースで誤差が中央値の点と最大の点の目的関数の断面
"""

import argparse
import csv
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from synthetic import NAMES, UNITS, landscape, plt  # noqa: E402
from train_gpr import load_set  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--tag", default="synthetic_test_spec")
    ap.add_argument("--case", default="noiseless", choices=["noiseless", "noisy"])
    ap.add_argument("--noise", default="lw")
    a = ap.parse_args()
    if a.case != "noiseless":
        raise SystemExit("noisy の観測は synthetic.py の乱数で作り直す必要があるので、parity.png / landscape.png を使う")

    out = os.path.join(OUT_ROOT, a.model, a.tag)
    rows = [r for r in csv.DictReader(open(os.path.join(out, "results.csv"), encoding="utf-8"))
            if r["case"] == a.case]
    T = np.array([[float(r[f"{k}_true"]) for k in NAMES] for r in rows])
    E = np.array([[float(r[f"{k}_est"]) for k in NAMES] for r in rows])
    comp = np.array([int(r["n_competing"]) > 0 for r in rows])

    # ---- parity
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
    for c, ax in enumerate(axes):
        lo_, hi_ = T[:, c].min(), T[:, c].max()
        pad = 0.08 * (hi_ - lo_)
        ax.plot([lo_ - pad, hi_ + pad], [lo_ - pad, hi_ + pad], color="#9a9893", lw=1)
        ax.scatter(T[~comp, c], E[~comp, c], s=16, color="#2a6fb0", label="解が 1 つ")
        ax.scatter(T[comp, c], E[comp, c], s=22, color="#d9822b", marker="^", label="競合する別解あり")
        ax.set_xlabel(f"真値 {NAMES[c]} {UNITS[c]}"), ax.set_ylabel(f"推定値 {NAMES[c]} {UNITS[c]}")
        e = E[:, c] - T[:, c]
        ax.set_title(f"{NAMES[c]}  RMSE {np.sqrt((e**2).mean()):.4f}", fontsize=10)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"parity_{a.case}.png"), dpi=150)
    plt.close(fig)

    # ---- landscape（観測 = FDTD 波形の係数そのもの）
    sf = Surrogate(a.model)
    obj = Objective(sf, load_noise(a.model, a.noise), use_surrogate_var="nosv" not in a.tag)
    fz = np.load(os.path.join(SIM_DIR, "features", a.model.split("_J")[0], "features.npz"))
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
        cs = landscape(axes[row], obj, C[i], T[i], E[i],
                       f"{lab} (p {T[i,0]:.2f}, r {T[i,1]:.2f}, h {T[i,2]:.2f})")
        print(f"{lab}: {rows[i]['name']}  真 {T[i].round(3)}  推定 {E[i].round(3)}")
    fig.colorbar(cs, ax=axes, shrink=0.8, label="f − min f（白線 = 4）")
    fig.savefig(os.path.join(out, f"landscape_{a.case}.png"), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
