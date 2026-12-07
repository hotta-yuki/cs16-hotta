"""ベイズ推定（plan.md 4 章）: 事後分布からサンプルを引き、95% 信用区間と当たり率を出す。

    python vscode/surrogate_inverse/mcmc.py --limit 3          # 動作確認
    python vscode/surrogate_inverse/mcmc.py                    # test_spec 80 点、noisy
    python vscode/surrogate_inverse/mcmc.py --plot-only        # 結果の CSV / npz から図だけ作り直す

観測は synthetic.py と同じ（test_spec の FDTD 波形の係数 + ξ、ξ ~ N(0, Σ_noise)、種は 1000 + i）。

事後分布   log p(θ | c_obs) = −f(θ)/2 + 定数（f は objective.py、θ が設計の箱の外なら −∞）
事前分布   設計の箱 (p, w, d) で一様。plan.md 4 章は r = w/p に一様を置くとしているが、報告は (p, w, d)
           で書いているので、まずは (p, w, d) で一様にした（違いは「未解決」に記録する）
サンプラー emcee 3.1.6 の EnsembleSampler（既定の StretchMove, a = 2; Goodman & Weare 2010）。
           --sampler own は同じアルゴリズムを numpy で書いたもの（emcee が無い環境用。2026-12-06 に
           emcee 導入前に書き、80 点を回した。出力は mcmc_<case>_own.*）
初期位置   LHS 4000 点（multistart と同じ）を exp(−Δf/2) で重み付けして引き直し、少しずらす。
           最良解の近くだけに置くと、浅いきずで別の谷にある確率を取りこぼすため
収束       積分自己相関時間 τ（emcee.autocorr.integrated_time、窓 c = 5）。バーンインを除いた長さ ≥ 50τ を確認

出力（tmp_output/<model>/synthetic_test_spec/）
    mcmc_<case>.csv        点ごとの真値・事後中央値・95% 区間・当たり・τ・採択率
    mcmc_<case>.npz        間引いたサンプル（点ごと 2000 個）
    mcmc_summary_<case>.txt  当たり率（全体・深さ別）、τ と採択率
    ci_width_vs_<x>_<case>.png  95% 区間の幅 / 範囲の幅（横軸 真の p / w / d）
    corner_<case>.png      代表 2 点（深い・浅い）の事後分布
"""

import argparse
import csv
import os
import sys
import time
from types import SimpleNamespace

import numpy as np
from scipy.stats import qmc

try:
    import emcee
except ImportError:
    emcee = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from synthetic import plt  # noqa: E402
from train_gpr import load_set  # noqa: E402

VARS = ("p", "w", "d")


# ---------------------------------------------------------------- サンプラー
def stretch_sampler(log_prob, x0, n_steps, rng, a=2.0):
    """Goodman & Weare の stretch move（emcee の StretchMove と同じ、2 分割して並列更新）。

    log_prob: (m, d) -> (m,)。x0: (W, d)。返り値 chain (n_steps, W, d), 採択率 (W,)。
    """
    W, d = x0.shape
    x, lp = x0.copy(), log_prob(x0)
    chain = np.empty((n_steps, W, d))
    acc = np.zeros(W)
    half = np.arange(W) % 2
    for t in range(n_steps):
        for s in (0, 1):
            act, oth = np.where(half == s)[0], np.where(half != s)[0]
            z = ((a - 1) * rng.random(len(act)) + 1) ** 2 / a
            partner = x[rng.choice(oth, len(act))]
            y = partner + z[:, None] * (x[act] - partner)
            lpy = log_prob(y)
            ok = np.log(rng.random(len(act))) < (d - 1) * np.log(z) + lpy - lp[act]
            x[act[ok]], lp[act[ok]] = y[ok], lpy[ok]
            acc[act[ok]] += 1
        chain[t] = x
    return chain, acc / n_steps


def autocorr_time(chain, c=5.0):
    """積分自己相関時間（emcee.autocorr.integrated_time と同じ: ウォーカー平均の自己相関、Sokal の窓）。

    chain: (n, W, d) → τ (d,)
    """
    n = chain.shape[0]
    taus = []
    for k in range(chain.shape[2]):
        f = np.zeros(n)
        for w in range(chain.shape[1]):
            x = chain[:, w, k] - chain[:, w, k].mean()
            m = 1 << (2 * n - 1).bit_length()
            ac = np.fft.irfft(np.abs(np.fft.rfft(x, m)) ** 2)[:n]
            f += ac / ac[0] if ac[0] > 0 else 0
        f /= chain.shape[1]
        tau = 2 * np.cumsum(f) - 1
        win = np.arange(n) < c * tau
        M = np.argmin(win) if not win.all() else n - 1
        taus.append(tau[M])
    return np.array(taus)


# ---------------------------------------------------------------- 1 点分
def run_one(obj, c_obs, rng, n_walkers, n_steps, n_screen=4000, seed=0, sampler="emcee",
            burn=1000, max_steps=24000):
    lo, hi = obj.lo, obj.hi
    to_mm = lambda U: lo + U * (hi - lo)

    def log_prob(U):
        out = np.full(len(U), -np.inf)
        ok = np.all((U >= 0) & (U <= 1), axis=1)
        if ok.any():
            out[ok] = -0.5 * obj.batch(to_mm(U[ok]), c_obs)[0]
        return out

    Us = qmc.LatinHypercube(d=3, seed=seed).random(n_screen)
    lp = np.concatenate([log_prob(Us[i:i + 500]) for i in range(0, n_screen, 500)])
    w = np.exp(lp - lp.max())
    idx = rng.choice(n_screen, n_walkers, p=w / w.sum())
    x0 = np.clip(Us[idx] + 0.005 * rng.standard_normal((n_walkers, 3)), 1e-6, 1 - 1e-6)
    if sampler == "emcee":
        # n_steps 回したあと、バーンイン（max(burn, 3τ)）を除いた長さが 50τ に届くまで
        # n_steps ずつ延ばす（max_steps まで）。浅いきずは τ が 200 を超え、4000 では足りない
        es = emcee.EnsembleSampler(n_walkers, 3, log_prob, vectorize=True)
        es._random = np.random.mtrand.RandomState(int(rng.integers(2**31)))   # 再現性のため
        state = es.run_mcmc(x0, n_steps, progress=False)
        while True:
            chain = es.get_chain()
            tau = emcee.autocorr.integrated_time(chain[burn:], c=5, quiet=True).max()
            b = max(burn, int(3 * tau))
            if len(chain) - b >= 50 * tau or len(chain) >= max_steps:
                break
            state = es.run_mcmc(state, n_steps, progress=False)
        acc = es.acceptance_fraction
    else:
        chain, acc = stretch_sampler(log_prob, x0, n_steps, rng)
        b = burn
    return to_mm(chain), acc, b


def thin_samples(chain, burn, n_keep, rng):
    s = chain[burn:].reshape(-1, 3)
    return s[rng.choice(len(s), min(n_keep, len(s)), replace=False)]


# ---------------------------------------------------------------- 図
def plot_ci_width(out, case, T, lo95, hi95, width, xvar):
    xi = VARS.index(xvar)
    W = (hi95 - lo95) / width
    xlim = (0, 0.3) if xi == 2 else (1.10, 2.20) if xi == 0 else (0.10, 0.50)
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
    for c, ax in enumerate(axes):
        ax.scatter(T[:, xi], W[:, c], s=16, color="#2a6fb0")
        ax.set_xlabel(f"真値 {xvar} mm"), ax.set_ylabel(f"95% 区間の幅 / 範囲の幅（{VARS[c]}）")
        ax.set_title(VARS[c], fontsize=10)
        ax.set_xlim(*xlim), ax.set_ylim(0, 1.05)
        ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"ci_width_vs_{xvar}_{case}.png"), dpi=150)
    plt.close(fig)


def plot_corner(out, case, picks, S, T, lo, hi):
    """picks: [(ラベル, i)]。行ごとに 1 点、(p,w), (p,d), (w,d) の散布図 + 真値。"""
    fig, axes = plt.subplots(len(picks), 3, figsize=(12, 3.8 * len(picks)), squeeze=False)
    for row, (lab, i) in enumerate(picks):
        for ax, (a, b) in zip(axes[row], [(0, 1), (0, 2), (1, 2)]):
            ax.scatter(S[i][:, a], S[i][:, b], s=2, alpha=0.25, color="#2a6fb0", rasterized=True)
            ax.plot(T[i, a], T[i, b], "r+", ms=14, mew=2.5, label="真値")
            ax.set_xlim(lo[a], hi[a]), ax.set_ylim(lo[b], hi[b])
            ax.set_xlabel(f"{VARS[a]} mm"), ax.set_ylabel(f"{VARS[b]} mm")
            ax.grid(alpha=0.3)
        axes[row, 0].set_title(f"{lab}（真値 p {T[i,0]:.2f}, w {T[i,1]:.2f}, d {T[i,2]:.2f} mm）",
                               fontsize=10, loc="left")
        axes[row, 0].legend(fontsize=8, loc="upper right")
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"corner_{case}.png"), dpi=150)
    plt.close(fig)


def make_plots_and_summary(out, case, rows, S, lo, hi, h_split, meta):
    T = np.array([[float(r[f"{k}_true"]) for k in VARS] for r in rows])
    med = np.array([[float(r[f"{k}_med"]) for k in VARS] for r in rows])
    L95 = np.array([[float(r[f"{k}_lo95"]) for k in VARS] for r in rows])
    H95 = np.array([[float(r[f"{k}_hi95"]) for k in VARS] for r in rows])
    hit = (T >= L95) & (T <= H95)
    tau = np.array([float(r["tau_max"]) for r in rows])
    acc = np.array([float(r["acc"]) for r in rows])
    n_eff_len = np.array([float(r["len_over_tau"]) for r in rows])
    width = hi - lo
    for xv in VARS:
        plot_ci_width(out, case, T, L95, H95, width, xv)

    sh = T[:, 2] < h_split
    W = (H95 - L95)
    deep_i = np.where(~sh)[0]
    shallow_i = np.where(sh)[0]
    picks = [("深いきず（区間の幅が中央値の点）",
              int(deep_i[np.argsort(W[deep_i].sum(1) / width.sum())[len(deep_i) // 2]]))]
    if len(shallow_i):
        picks.append(("浅いきず（p の区間が最も広い点）", int(shallow_i[np.argmax(W[shallow_i, 0])])))
    plot_corner(out, case, picks, S, T, lo, hi)

    L = [meta, ""]
    L.append("当たり率（真値が 95% 信用区間に入った割合）   p      w      d     3 つとも")
    for lab, m in (("全体", np.ones(len(T), bool)), (f"d < {h_split:g} mm", sh), (f"d ≥ {h_split:g} mm", ~sh)):
        h = hit[m]
        L.append(f"  {lab:12s}（{m.sum():2d} 点）              "
                 + "  ".join(f"{h[:, k].mean():.3f}" for k in range(3)) + f"   {h.all(1).mean():.3f}")
    L.append("")
    L.append("95% 区間の幅 [mm] の中央値                 p       w       d")
    for lab, m in (("全体", np.ones(len(T), bool)), (f"d < {h_split:g} mm", sh), (f"d ≥ {h_split:g} mm", ~sh)):
        L.append(f"  {lab:12s}（{m.sum():2d} 点）              "
                 + "  ".join(f"{np.median(W[m, k]):.4f}" for k in range(3)))
    L.append("")
    e = np.abs(med - T)
    L.append("事後中央値の |誤差| 中央値 [mm]            p       w       d")
    for lab, m in (("全体", np.ones(len(T), bool)), (f"d < {h_split:g} mm", sh), (f"d ≥ {h_split:g} mm", ~sh)):
        L.append(f"  {lab:12s}（{m.sum():2d} 点）              "
                 + "  ".join(f"{np.median(e[m, k]):.4f}" for k in range(3)))
    L.append("")
    L.append(f"収束: τ の最大 中央値 {np.median(tau):.1f}・最大 {tau.max():.1f} ステップ、"
             f"（バーンイン後の長さ / τ）の最小 {n_eff_len.min():.1f}（50 以上が目安、下回る点 {(n_eff_len < 50).sum()}）")
    L.append(f"採択率: 中央値 {np.median(acc):.3f}、範囲 {acc.min():.3f}-{acc.max():.3f}（0.2-0.5 が目安）")
    L.append("外れた点（3 つのどれかが区間の外）: " + ", ".join(
        f"{rows[i]['name']}(d {T[i,2]:.2f}: " + "".join(VARS[k] for k in range(3) if not hit[i, k]) + ")"
        for i in np.where(~hit.all(1))[0]))
    L.append("代表点: " + "; ".join(f"{lab} = {rows[i]['name']}" for lab, i in picks))
    txt = "\n".join(L)
    open(os.path.join(out, f"mcmc_summary_{case}.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--case", default="noisy", choices=["noisy", "noiseless"])
    ap.add_argument("--noise", default="lw")
    ap.add_argument("--walkers", type=int, default=32)
    ap.add_argument("--steps", type=int, default=4000)
    ap.add_argument("--burn", type=int, default=1000, help="バーンインの最小（実際は max(これ, 3τ)）")
    ap.add_argument("--max-steps", type=int, default=24000, help="50τ に届かなくても止める上限（emcee のみ）")
    ap.add_argument("--keep", type=int, default=2000, help="点ごとに保存するサンプル数")
    ap.add_argument("--h-split", type=float, default=0.07)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--sigma-scale", type=float, default=1.0, help="GPR の σ の倍率 k（calib_sigma.py）。1 以外は出力に _k<k> が付く")
    ap.add_argument("--min-d", type=float, default=None, help="真の d がこれ以上の点だけ（観測の乱数は 80 点のときと同じ）")
    ap.add_argument("--plot-only", action="store_true")
    ap.add_argument("--sampler", default="emcee", choices=["emcee", "own"],
                    help="own は emcee と同じ stretch move の自作版（出力に _own が付く）")
    a = ap.parse_args()
    if a.sampler == "emcee" and emcee is None:
        raise SystemExit("emcee が無い。pip install emcee するか --sampler own を使う")
    suf = "" if a.sampler == "emcee" else "_own"
    if a.sigma_scale != 1.0:
        suf += f"_k{a.sigma_scale:g}"
    if a.min_d is not None:
        suf += f"_dmin{a.min_d:g}"

    sf = Surrogate(a.model)
    Sn = load_noise(a.model, a.noise)
    obj = Objective(sf, Sn, sigma_scale=a.sigma_scale)
    out = os.path.join(OUT_ROOT, a.model, "synthetic_test_spec")
    os.makedirs(out, exist_ok=True)
    csv_path = os.path.join(out, f"mcmc_{a.case}{suf}.csv")
    npz_path = os.path.join(out, f"mcmc_{a.case}{suf}.npz")
    meta = (f"モデル {a.model}  Σ_noise {a.noise}  Σ_surrogate あり（σ × {a.sigma_scale:g}）  観測 {a.case}  事前分布 (p, w, d) の箱で一様\n"
            f"{'emcee ' + emcee.__version__ if a.sampler == 'emcee' else '自作'} stretch move: ウォーカー {a.walkers}、{a.steps} ステップから 50τ に届くまで {a.steps} ずつ延長（上限 {a.max_steps}）、"
            f"バーンイン max({a.burn}, 3τ)")

    if not a.plot_only:
        fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
        t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
        la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
        names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
        c_true = sf.project(X)
        Ln = np.linalg.cholesky(Sn)
        if a.case == "noisy":   # synthetic.py と同じ観測
            C = np.array([c + Ln @ np.random.default_rng(1000 + i).standard_normal(sf.J)
                          for i, c in enumerate(c_true)])
        else:
            C = c_true
        idx = [i for i in range(len(C)) if a.min_d is None or P_true[i, 2] >= a.min_d]
        idx = idx[:a.limit] if a.limit else idx
        n = len(idx)
        rows, S = [], []
        t0 = time.time()
        for j, i in enumerate(idx):
            rng = np.random.default_rng(2000 + i)
            chain, acc, burn = run_one(obj, C[i], rng, a.walkers, a.steps, seed=i, sampler=a.sampler,
                                       burn=a.burn, max_steps=a.max_steps)
            post = chain[burn:]
            tau = (emcee.autocorr.integrated_time(post, c=5, quiet=True) if a.sampler == "emcee"
                   else autocorr_time(post))
            s = post.reshape(-1, 3)
            q = np.percentile(s, [2.5, 50, 97.5], axis=0)
            row = {"name": names[i]}
            for k, v in enumerate(VARS):
                row.update({f"{v}_true": round(P_true[i, k], 5), f"{v}_med": round(q[1, k], 5),
                            f"{v}_lo95": round(q[0, k], 5), f"{v}_hi95": round(q[2, k], 5)})
            row.update({"tau_max": round(tau.max(), 2), "len_over_tau": round(len(post) / tau.max(), 1),
                        "acc": round(acc.mean(), 4), "steps": len(chain), "burn": burn})
            rows.append(row)
            S.append(thin_samples(chain, burn, a.keep, rng))
            hit = all(row[f"{v}_lo95"] <= row[f"{v}_true"] <= row[f"{v}_hi95"] for v in VARS)
            print(f"[{j + 1}/{n}] {names[i]}  d {P_true[i, 2]:.2f}  τ {tau.max():.0f}  採択 {acc.mean():.2f}  "
                  f"{len(chain)} 歩  当たり {'○' if hit else '×'}  幅 p {q[2,0]-q[0,0]:.3f} w {q[2,1]-q[0,1]:.3f} d {q[2,2]-q[0,2]:.3f}"
                  f"  （{time.time() - t0:.0f} s）", flush=True)
        with open(csv_path, "w", encoding="utf-8", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            wr.writeheader()
            wr.writerows(rows)
        np.savez_compressed(npz_path, names=np.array([r["name"] for r in rows]), samples=np.stack(S))

    rows = list(csv.DictReader(open(csv_path, encoding="utf-8")))
    S = np.load(npz_path)["samples"]
    make_plots_and_summary(out, a.case + suf, rows, S, obj.lo, obj.hi, a.h_split, meta)
    print(f"出力: {out}")


if __name__ == "__main__":
    main()
