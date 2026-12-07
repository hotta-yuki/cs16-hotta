"""浅いきずの当たり率を、ノイズの乱数を変えて繰り返し求める（dynesty。2026-12-06）。

    python vscode/surrogate_inverse/diag_reps.py --reps 1 2 3 4

mcmc.py・nested.py の観測は点 i ごとに種 1000 + i の 1 通りだけで、浅いきずは 15 点しかない。
当たり率 0.60 が偶然か、決まった傾向かを見るため、種 1000 + i + 100000·rep の観測で dynesty を回す。

当たりの判定は 2 通り出す。
  等裾       2.5–97.5% 区間に真値が入る
  端を含める 真値が事前分布の箱の端（d = 0.02 mm など）にあり、区間がその端から 1 メッシュ（0.01 mm）
             以内まで来ていれば当たりとする。サンプルは箱の内側からしか出ないので、端にある真値は
             等裾でも HPD でも原理的に区間に入らないため
出力: synthetic_test_spec/diag_reps_noisy.csv と diag_reps_noisy.txt（rep 0 は nested_noisy.csv を流用）
"""

import argparse
import csv
import os
import sys
import time
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from mcmc import VARS  # noqa: E402
from nested import run_one  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from train_gpr import load_set  # noqa: E402

TOL = 0.01   # mm（1 メッシュ）


def hits(t, lo, hi, box_lo, box_hi):
    eq = (t >= lo) & (t <= hi)
    edge = eq | ((np.abs(t - box_lo) < 1e-9) & (lo - box_lo <= TOL)) | ((np.abs(t - box_hi) < 1e-9) & (box_hi - hi <= TOL))
    return eq, edge


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", nargs="+", type=int, default=[1, 2, 3, 4])
    ap.add_argument("--nlive", type=int, default=500)
    a = ap.parse_args()
    model = DEFAULT_MODEL
    out = os.path.join(OUT_ROOT, model, "synthetic_test_spec")
    sf = Surrogate(model)
    Sn = load_noise(model, "lw")
    obj = Objective(sf, Sn)
    fz = np.load(os.path.join(model_root(model), "features", model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
    names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    c_true = sf.project(X)
    Ln = np.linalg.cholesky(Sn)
    idx = [i for i in range(len(names)) if P_true[i, 2] < 0.07]

    rows = []
    for r in csv.DictReader(open(os.path.join(out, "nested_noisy.csv"), encoding="utf-8")):
        rows.append({"rep": 0, **{k: r[k] for k in ["name"] + [f"{v}_{s}" for v in VARS for s in ("true", "lo95", "hi95")]}})
    t0 = time.time()
    for rep in a.reps:
        for n, i in enumerate(idx, 1):
            c = c_true[i] + Ln @ np.random.default_rng(1000 + i + 100000 * rep).standard_normal(sf.J)
            s, _, _, _ = run_one(obj, c, 3000 + i + 100000 * rep, a.nlive, 0.1)
            q = np.percentile(s, [2.5, 97.5], axis=0)
            row = {"rep": rep, "name": names[i]}
            for k, v in enumerate(VARS):
                row.update({f"{v}_true": round(P_true[i, k], 5), f"{v}_lo95": round(q[0, k], 5), f"{v}_hi95": round(q[1, k], 5)})
            rows.append(row)
            print(f"rep {rep} [{n}/{len(idx)}] {names[i]}  （{time.time() - t0:.0f} s）", flush=True)
    with open(os.path.join(out, "diag_reps_noisy.csv"), "w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)

    T = np.array([[float(r[f"{v}_true"]) for v in VARS] for r in rows])
    LO = np.array([[float(r[f"{v}_lo95"]) for v in VARS] for r in rows])
    HI = np.array([[float(r[f"{v}_hi95"]) for v in VARS] for r in rows])
    eq, edge = hits(T, LO, HI, obj.lo, obj.hi)
    reps = np.array([int(r["rep"]) for r in rows])
    L = [f"浅いきず 15 点 × ノイズ {len(set(reps))} 通り = {len(rows)} 回（dynesty）", ""]
    L.append("            当たり率  p      w      d      3 つとも")
    for lab, h in (("等裾", eq), ("端を含める", edge)):
        L.append(f"  {lab:10s}      " + "  ".join(f"{h[:, k].mean():.3f}" for k in range(3)) + f"   {h.all(1).mean():.3f}")
    L.append("")
    L.append("ノイズの乱数ごと（端を含める、3 つとも）: " + "  ".join(
        f"rep {r} {edge[reps == r].all(1).mean():.2f}" for r in sorted(set(reps))))
    L.append("")
    L.append("点ごと（p が外れた回数 / 全回数、端を含める）")
    for nm in dict.fromkeys(r["name"] for r in rows):
        m = np.array([r["name"] == nm for r in rows])
        L.append(f"  {nm:42s} 真 p {T[m][0,0]:.2f} d {T[m][0,2]:.2f}   p 外れ {(~edge[m, 0]).sum()}/{m.sum()}  "
                 f"w 外れ {(~edge[m, 1]).sum()}/{m.sum()}  d 外れ {(~edge[m, 2]).sum()}/{m.sum()}   "
                 f"p 区間の下端の平均 {LO[m, 0].mean():.2f}")
    txt = "\n".join(L)
    open(os.path.join(out, "diag_reps_noisy.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
