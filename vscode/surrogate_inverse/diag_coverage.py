"""MCMC の当たり率が浅いきずで低い（0.60）理由を調べる（2026-12-06）。

    python vscode/surrogate_inverse/diag_coverage.py

mcmc.py の結果（mcmc_noisy.csv / .npz）を読み、次の 4 つを点ごとに出す。

1. 境界の影響: 等裾の 95% 区間（2.5–97.5%）は、真値が事前分布の箱の端にあると原理的に入らない。
   最高密度区間（HPD、1 変数ごと）なら端を含められるので、HPD での当たり率も出す
2. 偶然: 当たり率 95% のとき、15 点中 k 点以上外れる確率（二項分布）
3. Σ の大きさ: 真値での二次形式 q = (ĉ − c_obs)ᵀ Σ⁻¹ (ĉ − c_obs)。Σ が正しければ χ²(J) に従う
   （平均 J = 17、95% 点 27.6）。q が大きすぎれば Σ が小さすぎる。さらに観測のノイズを除いた
   GPR の誤差 (ĉ(θ_true) − c_true) を σ_surrogate で割った z も出す（|z| ≫ 1 なら σ の過小評価）
4. 偏り: 真値が事後分布の何 % 点にあるか（PIT）。0 や 1 に寄れば事後分布が一方向にずれている

出力: synthetic_test_spec/diag_coverage_noisy.txt と diag_pit_noisy.png
"""

import csv
import os
import sys
from types import SimpleNamespace

import numpy as np
from scipy.stats import binom, chi2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from mcmc import VARS  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from objective import Objective  # noqa: E402
from synthetic import plt  # noqa: E402
from train_gpr import load_set  # noqa: E402

H_SPLIT = 0.07


def hpd(x, mass=0.95):
    """1 変数の最高密度区間（サンプルを並べて、mass を含む最短の区間）。"""
    x = np.sort(x)
    n = len(x)
    k = int(np.ceil(mass * n))
    w = x[k - 1:] - x[:n - k + 1]
    i = int(np.argmin(w))
    return x[i], x[i + k - 1]


def main():
    model = DEFAULT_MODEL
    out = os.path.join(OUT_ROOT, model, "synthetic_test_spec")
    rows = list(csv.DictReader(open(os.path.join(out, "mcmc_noisy.csv"), encoding="utf-8")))
    z = np.load(os.path.join(out, "mcmc_noisy.npz"))
    S, s_names = z["samples"], list(z["names"])

    sf = Surrogate(model)
    Sn = load_noise(model, "lw")
    obj = Objective(sf, Sn)
    fz = np.load(os.path.join(model_root(model), "features", model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
    names, P_true, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    c_true = sf.project(X)
    Ln = np.linalg.cholesky(Sn)
    C = np.array([c + Ln @ np.random.default_rng(1000 + i).standard_normal(sf.J) for i, c in enumerate(c_true)])
    assert [r["name"] for r in rows] == list(names) == s_names

    J = sf.J
    T = P_true
    sh = T[:, 2] < H_SPLIT
    lo95 = np.array([[float(r[f"{k}_lo95"]) for k in VARS] for r in rows])
    hi95 = np.array([[float(r[f"{k}_hi95"]) for k in VARS] for r in rows])
    hit_eq = (T >= lo95) & (T <= hi95)
    H = np.array([[hpd(S[i][:, k]) for k in range(3)] for i in range(len(T))])   # (n, 3, 2)
    hit_hpd = (T >= H[:, :, 0]) & (T <= H[:, :, 1])
    pit = np.array([[np.mean(S[i][:, k] < T[i, k]) for k in range(3)] for i in range(len(T))])

    _, q_true, _ = obj.batch(T, C[0])  # placeholder to get shapes
    q_true = np.array([obj.batch(T[i:i + 1], C[i])[1][0] for i in range(len(T))])
    q_free = np.array([obj.batch(T[i:i + 1], c_true[i])[1][0] for i in range(len(T))])   # ノイズを入れない観測
    c_hat, s_hat = sf.coef(T)
    zsur = (c_true - c_hat) / s_hat          # GPR の誤差 / σ_surrogate
    # ノイズ込みの Σ に対して、GPR の誤差がどれだけ効いているか: (ĉ − c_true)ᵀ Σ⁻¹ (ĉ − c_true)
    L = [f"モデル {model}  観測 noisy（mcmc.py と同じ）  J = {J}", ""]

    L.append("1. 境界の影響（等裾 2.5–97.5% と、最高密度区間 HPD の当たり率。3 つとも）")
    for lab, m in (("d < 0.07", sh), ("d ≥ 0.07", ~sh), ("全体", np.ones(len(T), bool))):
        L.append(f"  {lab:9s}（{m.sum():2d} 点） 等裾 {hit_eq[m].all(1).mean():.3f}  HPD {hit_hpd[m].all(1).mean():.3f}   "
                 f"変数ごと HPD p {hit_hpd[m, 0].mean():.3f} w {hit_hpd[m, 1].mean():.3f} d {hit_hpd[m, 2].mean():.3f}")
    L.append("")

    n_sh = int(sh.sum())
    k_eq = int((~hit_eq[sh].all(1)).sum())
    k_hpd = int((~hit_hpd[sh].all(1)).sum())
    L.append("2. 偶然で説明できるか（各変数が 95% で当たるなら、3 つとも当たる確率は約 0.95³ ≈ 0.857 とみなす）")
    for lab, k in (("等裾", k_eq), ("HPD", k_hpd)):
        p1 = binom.sf(k - 1, n_sh, 0.05)
        p3 = binom.sf(k - 1, n_sh, 1 - 0.95 ** 3)
        L.append(f"  {lab}: 浅い {n_sh} 点中 {k} 点外れ。k 点以上外れる確率  1 変数の 5% 基準 {p1:.3f} / 3 変数の 14.3% 基準 {p3:.3f}")
    L.append("")

    q95 = chi2.ppf(0.95, J)
    L.append(f"3. Σ の大きさ（真値での q。正しければ χ²({J}): 平均 {J}、95% 点 {q95:.1f}）")
    for lab, m in (("d < 0.07", sh), ("d ≥ 0.07", ~sh)):
        L.append(f"  {lab:9s} q（noisy 観測）中央値 {np.median(q_true[m]):6.1f}  平均 {q_true[m].mean():6.1f}  "
                 f"95% 点超え {(q_true[m] > q95).sum():2d}/{m.sum()}   "
                 f"q（ノイズなし観測 = GPR の誤差だけ）中央値 {np.median(q_free[m]):5.1f}   "
                 f"|z_GPR| 中央値 {np.median(np.abs(zsur[m])):.2f}・最大 {np.abs(zsur[m]).max():.1f}")
    L.append("  （q がノイズなしで小さければ GPR の誤差は Σ に比べて小さく、Σ の過小評価は原因ではない）")
    L.append("")

    L.append("4. 偏り（真値が事後分布の何 % 点にあるか = PIT。浅いきず）")
    L.append("    点                                         真 p    w     d      PIT p   w     d    外れ(等裾/HPD)")
    for i in np.where(sh)[0]:
        L.append(f"  {names[i]:42s} {T[i,0]:.2f} {T[i,1]:.2f} {T[i,2]:.2f}   "
                 + "  ".join(f"{pit[i,k]:.3f}" for k in range(3))
                 + f"   {''.join(VARS[k] for k in range(3) if not hit_eq[i,k]) or '-':3s}/"
                 f"{''.join(VARS[k] for k in range(3) if not hit_hpd[i,k]) or '-'}")
    L.append(f"  浅いきずの PIT の平均  p {pit[sh,0].mean():.3f}  w {pit[sh,1].mean():.3f}  d {pit[sh,2].mean():.3f}"
             "（偏りがなければ 0.5）")
    L.append(f"  深いきずの PIT の平均  p {pit[~sh,0].mean():.3f}  w {pit[~sh,1].mean():.3f}  d {pit[~sh,2].mean():.3f}")
    # p の事後分布のうち、真値より大きい側の割合と、真の p との関係
    r = np.corrcoef(T[sh, 0], pit[sh, 0])[0, 1]
    L.append(f"  浅いきずで 真の p と PIT p の相関 {r:+.2f}（負なら、真の p が小さいほど事後分布が大きい側に寄る）")
    txt = "\n".join(L)
    open(os.path.join(out, "diag_coverage_noisy.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)

    fig, axes = plt.subplots(1, 3, figsize=(12, 3.9))
    for k, ax in enumerate(axes):
        ax.scatter(T[~sh, k], pit[~sh, k], s=16, color="#9a9893", label="深い（d が 0.07 以上）")
        ax.scatter(T[sh, k], pit[sh, k], s=22, color="#2a6fb0", label="浅い（d < 0.07）")
        ax.axhspan(0.025, 0.975, color="#2a6fb0", alpha=0.06)
        ax.set_xlabel(f"真値 {VARS[k]} mm"), ax.set_ylabel(f"真値が事後分布の何 % 点か（{VARS[k]}）")
        ax.set_ylim(-0.02, 1.02)
        ax.grid(alpha=0.3)
    axes[0].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "diag_pit_noisy.png"), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
