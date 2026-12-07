"""実験波形での逆推定（plan.md の「実験への適用」）と、合成データでの誤差との比較。

    python vscode/surrogate_inverse/experiment.py                  # 既定モデル（200 点）
    python vscode/surrogate_inverse/experiment.py --model train_ph1478_reserve_refpeak_J17_invp_duty
    python vscode/surrogate_inverse/experiment.py --no-mcmc        # 最適化だけ（数分）

観測は試験体の範囲に入る実験 12 条件（ex_index.csv のうち w 0.15/0.40 mm。w 0.60/0.80 mm の 6 条件は
設計の箱の外なので除く）。R_exp = mean(D_i) / mean(D_flat,j) は eval_specimen_range.py (B) と同じ。
これを係数 c_obs に射影し、合成データ（synthetic.py・mcmc.py）と同じ目的関数・同じ Σ_noise で
  1. 多点開始 L-BFGS-B で θ̂（最尤）
  2. emcee で 95% 区間（mcmc.run_one と同じ設定）
を求め、公称寸法（試験体の図面値）と比べる。

合成データとの違い（誤差が大きくなりうる理由）
  - FDTD と実験の差（モデル化の誤差）。eval_specimen_range.py の FDTD−実験は中央値 0.10
  - 平滑面（2026-11-05）ときず面（2026-06）の測定日の違いで |R| 全体に倍率 a ≈ 0.90–1.05 がかかる
  - Σ_noise は 1 組ずつのばらつきなので、10〜20 本平均の R_exp に対しては大きめ（保守側）
いずれも Σ に入っていないので、区間の当たり率は合成データより下がりうる。

出力（vscode/surrogate_inverse/tmp_output/<model>/experiment/）
    summary.txt     まずこれを読む。実験と合成データ（深いきず）の誤差・区間の幅・当たり率
    results.csv     条件ごとの公称値・推定値・95% 区間
    parity.png      公称値 vs 推定値（実験は 95% 区間つき、合成データの深いきずを灰色で重ねる）
"""

import argparse
import csv
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SURR, Surrogate  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402

sys.path.insert(0, SURR)
from eval_specimen_range import inside, specimen_box  # noqa: E402
from featurize import load_scope, spectrum  # noqa: E402
from reconstruct import EXP_DIR, EXP_INDEX, FLAT_DIR, FLAT_IDX  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
try:
    import japanize_matplotlib  # noqa: F401,E402
except ImportError:
    pass

VARS = ("p", "w", "d")
C_EXP = "#c0392b"
C_SYN = "#b9b6ae"


def load_experiments(freq):
    """試験体の範囲に入る実験条件の公称寸法 [mm]、R_exp、本数。"""
    lo, hi, _ = specimen_box()
    Df = np.array([spectrum(*load_scope(os.path.join(FLAT_DIR, f"scope_{j}.csv")), freq) for j in FLAT_IDX])
    D_flat = Df.mean(0)
    rows = [r for r in csv.reader(open(EXP_INDEX, encoding="utf-8-sig", newline="")) if r and r[0].strip()][1:]
    out = []
    for r in rows:
        p, d, w = float(r[2]), float(r[3]), float(r[4])      # ex_index.csv の列順は pitch, depth, width
        nom = np.array([p, w, d])
        if not inside(nom[None], lo, hi)[0]:
            continue
        D = np.array([spectrum(*load_scope(os.path.join(EXP_DIR, f"scope_{i}.csv")), freq)
                      for i in range(int(r[0]), int(r[1]) + 1)
                      if os.path.isfile(os.path.join(EXP_DIR, f"scope_{i}.csv"))])
        out.append(dict(nom=nom, R=D.mean(0) / D_flat, n=len(D)))
    return out


def synthetic_reference(model, h_split):
    """同じモデルの合成データ（noisy）の深いきず: 最適化の |誤差|、MCMC の区間の幅と当たり。"""
    base = os.path.join(OUT_ROOT, model, "synthetic_test_spec")
    ref = {}
    fn = os.path.join(base, "results.csv")
    if os.path.isfile(fn):
        R = [r for r in csv.DictReader(open(fn, encoding="utf-8")) if r["case"] == "noisy"
             and float(r["h_true"]) >= h_split]
        T = np.array([[float(r["p_true"]), float(r["w_true"]), float(r["h_true"])] for r in R])
        E = np.array([[float(r["p_est"]), float(r["w_est"]), float(r["h_est"])] for r in R])
        ref["opt"] = (T, E)
    fn = os.path.join(base, "mcmc_noisy.csv")
    if os.path.isfile(fn):
        R = [r for r in csv.DictReader(open(fn, encoding="utf-8")) if float(r["d_true"]) >= h_split]
        if len(R) >= 60:          # 実行中で途中までしか無いときは使わない
            lo = np.array([[float(r[f"{v}_lo95"]) for v in VARS] for r in R])
            hi = np.array([[float(r[f"{v}_hi95"]) for v in VARS] for r in R])
            T = np.array([[float(r[f"{v}_true"]) for v in VARS] for r in R])
            ref["mcmc"] = (T, lo, hi)
    return ref


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--noise", default="lw")
    ap.add_argument("--n-start", type=int, default=50)
    ap.add_argument("--walkers", type=int, default=32)
    ap.add_argument("--steps", type=int, default=4000)
    ap.add_argument("--max-steps", type=int, default=24000)
    ap.add_argument("--no-mcmc", action="store_true")
    ap.add_argument("--h-split", type=float, default=0.07, help="合成データの「深いきず」の境目 [mm]")
    a = ap.parse_args()

    sf = Surrogate(a.model)
    obj = Objective(sf, load_noise(a.model, a.noise))
    out = os.path.join(OUT_ROOT, a.model, "experiment")
    os.makedirs(out, exist_ok=True)

    exps = load_experiments(sf.freq)
    T = np.array([e["nom"] for e in exps])
    C = sf.project(np.array([e["R"] for e in exps]))
    t0 = time.time()

    E, F, Ft, LO, HI = [], [], [], [], []
    for i, e in enumerate(exps):
        g = obj.multistart(C[i], n_start=a.n_start, seed=i)
        E.append(g[0]["P"]), F.append(g[0]["f"]), Ft.append(obj(T[i], C[i]))
        if not a.no_mcmc:
            from mcmc import run_one
            chain, acc, burn = run_one(obj, C[i], np.random.default_rng(3000 + i), a.walkers, a.steps,
                                       seed=i, max_steps=a.max_steps)
            q = np.percentile(chain[burn:].reshape(-1, 3), [2.5, 97.5], axis=0)
            LO.append(q[0]), HI.append(q[1])
        print(f"[{i+1}/{len(exps)}] 公称 {T[i]}  推定 {E[-1].round(3)}  f {F[-1]:.1f}（公称で {Ft[-1]:.1f}）"
              + ("" if a.no_mcmc else f"  95% p {LO[-1][0]:.2f}-{HI[-1][0]:.2f} w {LO[-1][1]:.2f}-{HI[-1][1]:.2f} "
                                      f"d {LO[-1][2]:.3f}-{HI[-1][2]:.3f}")
              + f"  （{time.time()-t0:.0f} s）", flush=True)
    E, F, Ft = np.array(E), np.array(F), np.array(Ft)
    has_ci = not a.no_mcmc
    LO, HI = (np.array(LO), np.array(HI)) if has_ci else (None, None)

    with open(os.path.join(out, "results.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["p_nom", "w_nom", "d_nom", "n_shots", "p_est", "w_est", "d_est", "f_est", "f_at_nominal"]
                   + ([f"{v}_{s}95" for v in VARS for s in ("lo", "hi")] if has_ci else []))
        for i, e in enumerate(exps):
            w.writerow([*T[i], e["n"], *np.round(E[i], 4), f"{F[i]:.3f}", f"{Ft[i]:.3f}"]
                       + ([round(x, 4) for k in range(3) for x in (LO[i, k], HI[i, k])] if has_ci else []))

    # ---- summary
    ref = synthetic_reference(a.model, a.h_split)
    err = np.abs(E - T)
    L = [f"モデル {a.model}  Σ_noise {a.noise}  Σ_surrogate あり",
         f"観測: 実験 {len(exps)} 条件（試験体の範囲、公称 d {sorted(set(T[:,2]))} mm）。真値は公称寸法",
         f"計算時間 {time.time()-t0:.0f} s", "",
         "---- 最適化（最尤）の |誤差| [mm] ----",
         "                          p                  w                  d",
         "                    中央値   最大      中央値   最大      中央値   最大"]
    row = lambda lab, e: f"  {lab:16s}" + "".join(f"  {np.median(e[:,k]):7.4f} {e[:,k].max():7.4f}  " for k in range(3))
    L.append(row("実験", err))
    if "opt" in ref:
        Ts, Es = ref["opt"]
        L.append(row(f"合成 深い {len(Ts)} 点", np.abs(Es - Ts)))
    L += ["", f"公称値の方が目的関数が小さい（探索の失敗）: {int((Ft < F - 1e-6).sum())}/{len(F)}",
          f"推定値での f の中央値 {np.median(F):.1f}、公称値での f の中央値 {np.median(Ft):.1f}"
          "（合成データなら f ≈ J + log det Σ 程度。大きいほど観測がモデルの予測から外れている）"]
    if has_ci:
        hit = (LO <= T) & (T <= HI)
        wid = HI - LO
        L += ["", "---- emcee の 95% 区間 ----",
              "                    当たり率 p     w     d   3つとも   区間の幅の中央値 p / w / d [mm]",
              f"  実験             {hit[:,0].mean():8.2f} {hit[:,1].mean():5.2f} {hit[:,2].mean():5.2f} "
              f"{hit.all(1).mean():6.2f}      {np.median(wid[:,0]):.3f} / {np.median(wid[:,1]):.3f} / {np.median(wid[:,2]):.3f}"]
        if "mcmc" in ref:
            Ts, lo_s, hi_s = ref["mcmc"]
            hs = (lo_s <= Ts) & (Ts <= hi_s)
            ws = hi_s - lo_s
            L.append(f"  合成 深い {len(Ts):2d} 点 {hs[:,0].mean():8.2f} {hs[:,1].mean():5.2f} {hs[:,2].mean():5.2f} "
                     f"{hs.all(1).mean():6.2f}      {np.median(ws[:,0]):.3f} / {np.median(ws[:,1]):.3f} / {np.median(ws[:,2]):.3f}")
        else:
            L.append("  （合成データの mcmc_noisy.csv がまだ無いか途中なので比較なし）")
    L += ["", "---- 条件ごと ----",
          "   公称 p  w    d    本数 |  推定 p     w      d     |   f 推定 / 公称"
          + ("  | 95% 区間 p, w, d" if has_ci else "")]
    for i, e in enumerate(exps):
        s = (f"  {T[i,0]:5.2f} {T[i,1]:4.2f} {T[i,2]:4.2f}  {e['n']:3d}  |  {E[i,0]:6.3f} {E[i,1]:6.3f} {E[i,2]:6.3f}  |"
             f"  {F[i]:7.1f} / {Ft[i]:7.1f}")
        if has_ci:
            s += "  | " + "  ".join(f"{LO[i,k]:.3f}-{HI[i,k]:.3f}{'' if LO[i,k] <= T[i,k] <= HI[i,k] else '×'}"
                                     for k in range(3))
        L.append(s)
    txt = "\n".join(L)
    open(os.path.join(out, "summary.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)

    # ---- parity
    fig, axes = plt.subplots(1, 3, figsize=(12, 4))
    for k, ax in enumerate(axes):
        if "opt" in ref:
            Ts, Es = ref["opt"]
            ax.scatter(Ts[:, k], Es[:, k], s=12, color=C_SYN, label=f"合成データ（深いきず {len(Ts)} 点）", zorder=1)
        yerr = np.abs(np.c_[LO[:, k], HI[:, k]].T - E[:, k]) if has_ci else None
        ax.errorbar(T[:, k], E[:, k], yerr=yerr, fmt="o", ms=5, color=C_EXP, ecolor=C_EXP, elinewidth=1,
                    capsize=2, label="実験 12 条件" + ("（95% 区間）" if has_ci else ""), zorder=3)
        lim = [sf.lo[k], sf.hi[k]]
        ax.plot(lim, lim, color="#3d3c39", lw=0.8, zorder=0)
        ax.set_xlim(lim), ax.set_ylim(lim)
        ax.set_xlabel(f"真値（実験は公称値） {VARS[k]} [mm]"), ax.set_ylabel(f"推定値 {VARS[k]} [mm]")
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "parity.png"), dpi=150)
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
