"""入れ子サンプリング（dynesty）で事後分布を求め、mcmc.py（emcee）の結果と比べる（plan.md 4 章「多峰性」）。

    python vscode/surrogate_inverse/nested.py --limit 1        # 動作確認（浅いきずの先頭 1 点）
    python vscode/surrogate_inverse/nested.py                  # 浅いきず（d < 0.07 mm）15 点、noisy
    python vscode/surrogate_inverse/nested.py --all            # 80 点すべて
    python vscode/surrogate_inverse/nested.py --plot-only

なぜ（2026-12-06）
----------------
emcee（mcmc.py）では、浅いきずの事後分布が p 方向に離れた山（例 p 1.25 / 1.8 / 2.15 mm）に分かれ、
24000 歩でも 50τ に届かない点があった。ウォーカーが山の間を渡れていない可能性がある。
入れ子サンプリングは事前分布の箱全体に置いた点（live points）を尤度の低い順に入れ替えていくので、
離れた山も最初から見ており、山ごとの重みも正しく出やすい。

観測・尤度・事前分布は mcmc.py と同じ（noisy の観測は種 1000 + i、log L = −f/2、(p, w, d) の箱で一様）。
dynesty 3.2.0、bound = multi（複数の楕円で囲む）、sample = rwalk、nlive 500、dlogz 0.1。

出力（tmp_output/<model>/synthetic_test_spec/）
    nested_<case>.csv / .npz      点ごとの 95% 区間・当たり・評価回数（mcmc_<case>.csv と同じ列）
    nested_summary_<case>.txt     当たり率と 95% 区間の幅を emcee と並べたもの
    nested_vs_emcee_<case>.png    同じ点で emcee と dynesty のサンプルを並べた図（浅いきずの代表点）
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
import dynesty  # noqa: E402
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from mcmc import VARS  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from synthetic import plt  # noqa: E402
from train_gpr import load_set  # noqa: E402


def run_one(obj, c_obs, seed, nlive, dlogz):
    lo, hi = obj.lo, obj.hi
    loglike = lambda u: -0.5 * obj(lo + u * (hi - lo), c_obs)
    ns = dynesty.NestedSampler(loglike, lambda u: u, 3, nlive=nlive, bound="multi", sample="rwalk",
                               rstate=np.random.default_rng(seed))
    ns.run_nested(dlogz=dlogz, print_progress=False)
    res = ns.results
    s = lo + res.samples_equal(rstate=np.random.default_rng(seed + 1)) * (hi - lo)
    return s, int(np.sum(res.ncall)), float(res.logz[-1]), float(res.logzerr[-1])


def load_rows(path):
    return {r["name"]: r for r in csv.DictReader(open(path, encoding="utf-8"))}


def summary(out, case, rows, emc, h_split):
    names = [r["name"] for r in rows]
    T = np.array([[float(r[f"{k}_true"]) for k in VARS] for r in rows])
    get = lambda R, k, s: np.array([float(R[n][f"{k}_{s}"]) for n in names])
    N = {r["name"]: r for r in rows}
    L = ["dynesty（入れ子サンプリング）と emcee の比較（同じ点・同じ観測）", ""]
    groups = [("全体", np.ones(len(T), bool)), (f"d < {h_split:g} mm", T[:, 2] < h_split),
              (f"d ≥ {h_split:g} mm", T[:, 2] >= h_split)]
    for lab, R in (("dynesty", N), ("emcee", emc)):
        lo_ = np.stack([get(R, k, "lo95") for k in VARS], 1)
        hi_ = np.stack([get(R, k, "hi95") for k in VARS], 1)
        hit = (T >= lo_) & (T <= hi_)
        W = hi_ - lo_
        L.append(f"[{lab}]  当たり率 p / w / d / 3 つとも        95% 区間の幅の中央値 p / w / d [mm]")
        for g, m in groups:
            if m.sum() == 0:
                continue
            L.append(f"  {g:12s}（{m.sum():2d} 点）  " + " / ".join(f"{hit[m, k].mean():.3f}" for k in range(3))
                     + f" / {hit[m].all(1).mean():.3f}      "
                     + " / ".join(f"{np.median(W[m, k]):.4f}" for k in range(3)))
        L.append("")
    L.append("点ごと（真値、dynesty の 95% 区間 | emcee の 95% 区間）")
    for i, n in enumerate(names):
        L.append(f"  {n}  真 p {T[i,0]:.2f} w {T[i,1]:.2f} d {T[i,2]:.2f}  "
                 + "  ".join(f"{k} [{get(N, k, 'lo95')[i]:.2f}, {get(N, k, 'hi95')[i]:.2f}] | "
                             f"[{get(emc, k, 'lo95')[i]:.2f}, {get(emc, k, 'hi95')[i]:.2f}]" for k in VARS))
    txt = "\n".join(L)
    open(os.path.join(out, f"nested_summary_{case}.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


def compare_plot(out, case, name, S_dyn, S_emc, t, lo, hi):
    fig, axes = plt.subplots(2, 3, figsize=(12, 7.6))
    for row, (lab, S) in enumerate((("emcee", S_emc), ("dynesty", S_dyn))):
        for ax, (a, b) in zip(axes[row], [(0, 1), (0, 2), (1, 2)]):
            ax.scatter(S[:, a], S[:, b], s=2, alpha=0.25, color="#2a6fb0", rasterized=True)
            ax.plot(t[a], t[b], "r+", ms=14, mew=2.5, label="真値")
            ax.set_xlim(lo[a], hi[a]), ax.set_ylim(lo[b], hi[b])
            ax.set_xlabel(f"{VARS[a]} mm"), ax.set_ylabel(f"{VARS[b]} mm")
            ax.grid(alpha=0.3)
        axes[row, 0].set_title(f"{lab}（真値 p {t[0]:.2f}, w {t[1]:.2f}, d {t[2]:.2f} mm）", fontsize=10, loc="left")
        axes[row, 0].legend(fontsize=8, loc="upper right")
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"nested_vs_emcee_{case}.png"), dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--case", default="noisy", choices=["noisy", "noiseless"])
    ap.add_argument("--noise", default="lw")
    ap.add_argument("--nlive", type=int, default=500)
    ap.add_argument("--dlogz", type=float, default=0.1)
    ap.add_argument("--keep", type=int, default=2000)
    ap.add_argument("--h-split", type=float, default=0.07)
    ap.add_argument("--all", action="store_true", help="浅いきずだけでなく 80 点すべて")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--plot-only", action="store_true")
    a = ap.parse_args()

    sf = Surrogate(a.model)
    Sn = load_noise(a.model, a.noise)
    obj = Objective(sf, Sn)
    out = os.path.join(OUT_ROOT, a.model, "synthetic_test_spec")
    csv_path = os.path.join(out, f"nested_{a.case}.csv")
    npz_path = os.path.join(out, f"nested_{a.case}.npz")

    if not a.plot_only:
        fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
        t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
        la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
        names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
        c_true = sf.project(X)
        Ln = np.linalg.cholesky(Sn)
        if a.case == "noisy":   # synthetic.py・mcmc.py と同じ観測
            C = np.array([c + Ln @ np.random.default_rng(1000 + i).standard_normal(sf.J)
                          for i, c in enumerate(c_true)])
        else:
            C = c_true
        idx = list(range(len(C))) if a.all else [i for i in range(len(C)) if P_true[i, 2] < a.h_split]
        if a.limit:
            idx = idx[:a.limit]
        rows, S = [], []
        t0 = time.time()
        for n_done, i in enumerate(idx, 1):
            s, ncall, logz, logzerr = run_one(obj, C[i], 3000 + i, a.nlive, a.dlogz)
            q = np.percentile(s, [2.5, 50, 97.5], axis=0)
            row = {"name": names[i]}
            for k, v in enumerate(VARS):
                row.update({f"{v}_true": round(P_true[i, k], 5), f"{v}_med": round(q[1, k], 5),
                            f"{v}_lo95": round(q[0, k], 5), f"{v}_hi95": round(q[2, k], 5)})
            row.update({"ncall": ncall, "logz": round(logz, 3), "logzerr": round(logzerr, 3)})
            rows.append(row)
            rng = np.random.default_rng(i)
            S.append(s[rng.choice(len(s), a.keep, replace=len(s) < a.keep)])
            hit = all(row[f"{v}_lo95"] <= row[f"{v}_true"] <= row[f"{v}_hi95"] for v in VARS)
            print(f"[{n_done}/{len(idx)}] {names[i]}  d {P_true[i, 2]:.2f}  評価 {ncall}  当たり {'○' if hit else '×'}  "
                  f"幅 p {q[2,0]-q[0,0]:.3f} w {q[2,1]-q[0,1]:.3f} d {q[2,2]-q[0,2]:.3f}  （{time.time() - t0:.0f} s）",
                  flush=True)
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            wr.writeheader()
            wr.writerows(rows)
        np.savez_compressed(npz_path, names=np.array([r["name"] for r in rows]), samples=np.stack(S))

    rows = list(csv.DictReader(open(csv_path, encoding="utf-8")))
    emc = load_rows(os.path.join(out, f"mcmc_{a.case}.csv"))
    summary(out, a.case, rows, emc, a.h_split)

    # emcee の浅いきずの代表点（p の区間が最も広い点）と同じ点で並べる
    ez = np.load(os.path.join(out, f"mcmc_{a.case}.npz"))
    e_names = list(ez["names"])
    dz = np.load(npz_path)
    d_names = list(dz["names"])
    shallow = [n for n in d_names if float(emc[n]["d_true"]) < a.h_split]
    if shallow:
        pick = max(shallow, key=lambda n: float(emc[n]["p_hi95"]) - float(emc[n]["p_lo95"]))
        t = np.array([float(emc[pick][f"{k}_true"]) for k in VARS])
        compare_plot(out, a.case, pick, dz["samples"][d_names.index(pick)], ez["samples"][e_names.index(pick)],
                     t, obj.lo, obj.hi)
        print(f"比較図の点: {pick}")
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
