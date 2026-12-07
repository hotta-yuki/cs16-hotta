"""合成データでの推定性能（plan.md 3 章 1・3・4）。

    python vscode/surrogate_inverse/synthetic.py                    # test_spec 80 点、初期値 50
    python vscode/surrogate_inverse/synthetic.py --n-start 100 --no-surrogate-var

test_spec（試験体の範囲、学習に未使用）の **FDTD 波形**から係数 c_true を作り（inverse crime を避ける）、
    noiseless: c_obs = c_true
    noisy    : c_obs = c_true + ξ,  ξ ~ N(0, Σ_noise)（点ごとに乱数の種を変える）
の 2 通りで多点開始 L-BFGS-B により θ̂ を求め、真値と比べる。θ は (p, r = w/p, h = d) で報告する。

主な出力（vscode/surrogate_inverse/tmp_output/<model>/synthetic_test_spec/）
    summary.txt     まずこれを読む。変数ごとの偏り・RMSE、局所解の数
    results.csv     点ごとの真値・推定値・目的関数・局所解の数
    parity.png      真値 vs 推定値（p, r, h）。上段 noiseless、下段 noisy
    landscape.png   noisy で誤差が中央値の点と最大の点の目的関数の断面（(p,r), (p,h), (r,h)）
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
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from train_gpr import load_set  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
try:
    import japanize_matplotlib  # noqa: F401,E402
except ImportError:
    pass

NAMES = ("p", "r", "h")
UNITS = ("mm", "", "mm")
COMPETE = 4.0   # 目的関数 = −2 log L なので差 4 は尤度比 e^-2。これ以内の別解を「競合する解」と数える


def to_prh(P):
    P = np.atleast_2d(P)
    return np.c_[P[:, 0], P[:, 1] / P[:, 0], P[:, 2]]


def stats_lines(T, E, label):
    L = [f"[{label}]   偏り(平均)   RMSE   |誤差|中央値   |誤差|95%点   真値の範囲の幅に対する RMSE"]
    for k in range(3):
        e = E[:, k] - T[:, k]
        span = T[:, k].max() - T[:, k].min()
        L.append(f"  {NAMES[k]:2s}{UNITS[k]:3s}  {e.mean():+9.4f}  {np.sqrt((e**2).mean()):8.4f}  "
                 f"{np.median(np.abs(e)):10.4f}  {np.percentile(np.abs(e), 95):10.4f}   "
                 f"{np.sqrt((e**2).mean()) / span:6.3f}")
    return L


def landscape(ax_row, obj, c_obs, t, est, title):
    """真値を通る 3 つの断面で Δf = f − min f を描く。r は w/p。"""
    n = 61
    lo, hi = obj.lo, obj.hi
    rng = {"p": (lo[0], hi[0]), "r": (lo[1] / hi[0], hi[1] / lo[0]), "h": (lo[2], hi[2])}
    for ax, (a, b) in zip(ax_row, [(0, 1), (0, 2), (1, 2)]):
        ga = np.linspace(*rng[NAMES[a]], n)
        gb = np.linspace(*rng[NAMES[b]], n)
        A, B = np.meshgrid(ga, gb)
        Q = np.tile(t, (n * n, 1))
        Q[:, a], Q[:, b] = A.ravel(), B.ravel()
        P = np.c_[Q[:, 0], Q[:, 1] * Q[:, 0], Q[:, 2]]
        ok = np.all((P >= lo - 1e-12) & (P <= hi + 1e-12), axis=1)
        F = np.full(len(P), np.nan)
        F[ok] = obj.batch(P[ok], c_obs)[0]
        F = (F - np.nanmin(F)).reshape(n, n)
        cs = ax.contourf(A, B, np.minimum(F, 60), levels=np.linspace(0, 60, 16), cmap="viridis_r")
        ax.contour(A, B, F, levels=[COMPETE], colors="w", linewidths=1)
        ax.plot(t[a], t[b], "r+", ms=12, mew=2, label="真値")
        ax.plot(est[a], est[b], "wx", ms=9, mew=2, label="推定値")
        ax.set_xlabel(NAMES[a]), ax.set_ylabel(NAMES[b])
        ax.set_title(f"{title}  ({NAMES[a]}, {NAMES[b]}) 断面", fontsize=9)
    ax_row[0].legend(fontsize=7, loc="upper right")
    return cs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--set", nargs="+", default=["test_spec"])
    ap.add_argument("--phase", nargs="+", type=int, default=[6])
    ap.add_argument("--n-start", type=int, default=50)
    ap.add_argument("--n-screen", type=int, default=4000, help="初期値を選ぶための LHS の点数（0 なら LHS n-start 点をそのまま）")
    ap.add_argument("--h-split", type=float, default=0.07, help="深さ別の集計の境目 [mm]")
    ap.add_argument("--noise", default="lw", choices=["lw", "full", "diag"])
    ap.add_argument("--no-surrogate-var", action="store_true", help="Σ_surrogate を入れない（比較用）")
    ap.add_argument("--limit", type=int, default=None, help="先頭の何点だけ（動作確認用）")
    a = ap.parse_args()

    sf = Surrogate(a.model)
    Sn = load_noise(a.model, a.noise)
    obj = Objective(sf, Sn, use_surrogate_var=not a.no_surrogate_var)
    fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=a.set, phase=a.phase, sim_dir=SIM_DIR)
    names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    if a.limit:
        names, P_true, X = names[:a.limit], P_true[:a.limit], X[:a.limit]
    c_true = sf.project(X)
    Ln = np.linalg.cholesky(Sn)

    tag = "synthetic_" + "_".join(a.set) + ("_nosv" if a.no_surrogate_var else "") + \
          ("" if a.noise == "lw" else f"_{a.noise}")
    out = os.path.join(OUT_ROOT, a.model, tag)
    os.makedirs(out, exist_ok=True)

    cases = {"noiseless": c_true}
    cases["noisy"] = np.array([c + Ln @ np.random.default_rng(1000 + i).standard_normal(sf.J)
                               for i, c in enumerate(c_true)])
    res = {k: [] for k in cases}
    t0 = time.time()
    for k, C in cases.items():
        for i in range(len(C)):
            g = obj.multistart(C[i], n_start=a.n_start, seed=i, n_screen=a.n_screen)
            f_true = obj(P_true[i], C[i])
            comp = [x for x in g[1:] if x["f"] - g[0]["f"] < COMPETE]
            res[k].append(dict(P=g[0]["P"], f=g[0]["f"], f_true=f_true, n_min=len(g), n_comp=len(comp),
                               alt=comp[0]["P"] if comp else None, n_best=g[0]["n"]))
            print(f"  {k:9s} {i+1:3d}/{len(C)}  真 {P_true[i].round(3)}  推定 {g[0]['P'].round(3)}  "
                  f"局所解 {len(g)}（競合 {len(comp)}）  {time.time()-t0:6.0f} s", flush=True)

    T = to_prh(P_true)
    E = {k: to_prh(np.array([r["P"] for r in v])) for k, v in res.items()}

    with open(os.path.join(out, "results.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["name", "case", "p_true", "r_true", "h_true", "w_true", "p_est", "r_est", "h_est", "w_est",
                    "f_est", "f_at_true", "n_local_minima", "n_competing", "alt_p", "alt_w", "alt_h"])
        for k, v in res.items():
            for i, r in enumerate(v):
                alt = r["alt"] if r["alt"] is not None else [np.nan] * 3
                w.writerow([names[i], k, *np.round(T[i], 5), round(P_true[i, 1], 5),
                            *np.round(E[k][i], 5), round(r["P"][1], 5), f"{r['f']:.4f}", f"{r['f_true']:.4f}",
                            r["n_min"], r["n_comp"], *np.round(alt, 5)])

    # ---- summary
    L = [f"モデル {a.model}  J = {sf.J}  Σ_noise = {a.noise}  Σ_surrogate {'なし' if a.no_surrogate_var else 'あり'}",
         f"評価: {' '.join(a.set)} phase {' '.join(map(str, a.phase))}（{len(T)} 点、FDTD 波形）  初期値 {a.n_start}"
         + (f"（LHS {a.n_screen} 点のうち目的関数の小さい順）" if a.n_screen > a.n_start else "（LHS）"),
         f"真値の範囲: p {T[:,0].min():.2f}-{T[:,0].max():.2f} mm, r {T[:,1].min():.3f}-{T[:,1].max():.3f}, "
         f"h {T[:,2].min():.2f}-{T[:,2].max():.2f} mm",
         f"計算時間 {time.time()-t0:.0f} s", ""]
    for k in cases:
        L += stats_lines(T, E[k], k)
        sh = T[:, 2] < a.h_split
        for lab, m in ((f"h < {a.h_split:g} mm", sh), (f"h ≥ {a.h_split:g} mm", ~sh)):
            e = np.abs(E[k][m] - T[m])
            L.append(f"  {lab:12s}（{m.sum():2d} 点）|誤差|中央値 p {np.median(e[:,0]):.4f} r {np.median(e[:,1]):.4f} "
                     f"h {np.median(e[:,2]):.4f}   95%点 p {np.percentile(e[:,0],95):.4f} "
                     f"r {np.percentile(e[:,1],95):.4f} h {np.percentile(e[:,2],95):.4f}   "
                     f"別解あり {sum(res[k][i]['n_comp'] > 0 for i in np.where(m)[0])}")
        v = res[k]
        fail = sum(r["f_true"] < r["f"] - 1e-6 for r in v)
        L.append(f"  局所解が 2 個以上: {sum(r['n_min'] > 1 for r in v)}/{len(v)}、"
                 f"最良解との差 {COMPETE:g} 以内の別解あり: {sum(r['n_comp'] > 0 for r in v)}/{len(v)}、"
                 f"真値の方が目的関数が小さい（探索の失敗）: {fail}/{len(v)}")
        L.append("")
    C = np.corrcoef((E["noisy"] - T).T)
    L += ["noisy の推定誤差の相関係数（p, r, h）"] + ["  " + "  ".join(f"{x:+.2f}" for x in row) for row in C]
    txt = "\n".join(L)
    open(os.path.join(out, "summary.txt"), "w", encoding="utf-8").write(txt + "\n")
    print("\n" + txt)

    # ---- parity
    fig, axes = plt.subplots(2, 3, figsize=(12, 7.6))
    for row, k in enumerate(cases):
        comp = np.array([r["n_comp"] > 0 for r in res[k]])
        for c in range(3):
            ax = axes[row, c]
            lo_, hi_ = T[:, c].min(), T[:, c].max()
            pad = 0.08 * (hi_ - lo_)
            ax.plot([lo_ - pad, hi_ + pad], [lo_ - pad, hi_ + pad], color="#9a9893", lw=1)
            ax.scatter(T[~comp, c], E[k][~comp, c], s=16, color="#2a6fb0", label="解が 1 つ")
            ax.scatter(T[comp, c], E[k][comp, c], s=22, color="#d9822b", marker="^", label="競合する別解あり")
            ax.set_xlabel(f"真値 {NAMES[c]} {UNITS[c]}"), ax.set_ylabel(f"推定値 {NAMES[c]} {UNITS[c]}")
            e = E[k][:, c] - T[:, c]
            ax.set_title(f"{k}: {NAMES[c]}  RMSE {np.sqrt((e**2).mean()):.4f}", fontsize=10)
            ax.grid(alpha=0.3)
        axes[row, 0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "parity.png"), dpi=150)
    plt.close(fig)

    # ---- landscape（noisy、誤差が中央値の点と最大の点。誤差は範囲で正規化した距離）
    span = T.max(0) - T.min(0)
    d = np.linalg.norm((E["noisy"] - T) / span, axis=1)
    picks = [("誤差 中央値", int(np.argsort(d)[len(d) // 2])), ("誤差 最大", int(np.argmax(d)))]
    fig, axes = plt.subplots(2, 3, figsize=(13, 8))
    for row, (lab, i) in enumerate(picks):
        cs = landscape(axes[row], obj, cases["noisy"][i], T[i], E["noisy"][i],
                       f"{lab} (p {T[i,0]:.2f}, r {T[i,1]:.2f}, h {T[i,2]:.2f})")
    fig.colorbar(cs, ax=axes, shrink=0.8, label="f − min f（白線 = 4）")
    fig.savefig(os.path.join(out, "landscape.png"), dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
