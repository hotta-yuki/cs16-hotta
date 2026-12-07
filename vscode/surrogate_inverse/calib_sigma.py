"""GPR の σ の倍率 k を、箱全体のテスト 50 点（set test, phase 2 5）で決める。

    z_j = (c_FDTD,j − ĉ_j(θ)) / σ_j(θ)     （係数 j = 1..J、σ は GPR のノイズ項込み）

σ が正しければ z は平均 0・分散 1。k = sqrt(mean z²)（全係数・全点）を倍率とし、
逆推定では σ を k σ に置き換える（objective.Objective の sigma_scale）。

test_spec（逆推定の評価に使う 80 点）は k を決めるのに使わない。参考として z² の平均だけ表示する。

    python vscode/surrogate_inverse/calib_sigma.py --model train_ph1478_reserve_refpeak_J17_invp_duty
出力: tmp_output/<model>/calib_sigma.txt
"""
import argparse
import os
import sys
from types import SimpleNamespace

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from noise import OUT_ROOT  # noqa: E402
from noise import load as load_noise  # noqa: E402
from scipy.stats import norm  # noqa: E402
from train_gpr import load_set  # noqa: E402


def zscores(sf, fz, t_ref, sets, phase):
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=sets, phase=phase, sim_dir=SIM_DIR)
    names, P, X = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    c = sf.project(X)
    mu, s = sf.coef(P)
    return P, (c - mu) / s


def linear_coverage(sf, Sn, P, E, k, h=1e-4):
    """観測 c = ĉ(θ) + e + ξ（ξ ~ N(0, Σ_noise)）を、Σ_k = Σ_noise + k²σ² の重みで推定したときの
    95% 区間の当たり率（変数ごと、(n, 3)）。ĉ を真値のまわりで線形化し、log det の項は無視する。

    推定値の誤差 ~ N(δ, s0²)、δ = A e、s0² = diag(A Σ_noise Aᵀ)、A = (GᵀΣ_k⁻¹G)⁻¹ GᵀΣ_k⁻¹
    区間の半幅 1.96 sd、sd² = diag((GᵀΣ_k⁻¹G)⁻¹)
    """
    out = []
    for th, e in zip(P, E):
        G = np.stack([(sf.coef(th + h * np.eye(3)[i])[0][0] - sf.coef(th - h * np.eye(3)[i])[0][0]) / (2 * h)
                      for i in range(3)], 1)                       # (J, 3)
        s = sf.coef(th)[1][0]
        Si = np.linalg.inv(Sn + np.diag((k * s) ** 2))
        C = np.linalg.inv(G.T @ Si @ G)
        A = C @ G.T @ Si
        d, s0, sd = A @ e, np.sqrt(np.diag(A @ Sn @ A.T)), np.sqrt(np.diag(C))
        out.append(norm.cdf((1.96 * sd - d) / s0) - norm.cdf((-1.96 * sd - d) / s0))
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--noise", default="lw")
    ap.add_argument("--h-split", type=float, default=0.07)
    ap.add_argument("--k", type=float, nargs="+", default=[1.0, 1.5, 2.0, 3.0, 4.0])
    a = ap.parse_args()
    sf = Surrogate(a.model)
    fz = np.load(os.path.join(model_root(a.model), "features", a.model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None

    P, Z = zscores(sf, fz, t_ref, ["test"], [2, 5])
    k = float(np.sqrt((Z ** 2).mean()))
    kj = np.sqrt((Z ** 2).mean(0))
    cov = lambda Z, kk: float((np.abs(Z) <= 1.96 * kk).mean())
    Ps, Zs = zscores(sf, fz, t_ref, ["test_spec"], [6])

    lines = [f"モデル {a.model}",
             f"箱全体のテスト {len(P)} 点 × 係数 {sf.J} 個で決めた倍率 k = {k:.3f}（sqrt(mean z²)）",
             f"  z の中央値の絶対値 {np.median(np.abs(Z)):.3f}（正規分布なら 0.674）",
             f"  ±1.96σ に入った割合: そのまま {cov(Z, 1):.3f} → k 倍 {cov(Z, k):.3f}（理想 0.95）",
             "  係数ごとの sqrt(mean z²): " + " ".join(f"{v:.2f}" for v in kj),
             f"参考（k を決めるのには使わない）test_spec {len(Ps)} 点: sqrt(mean z²) = {np.sqrt((Zs ** 2).mean()):.3f}、"
             f"±1.96σ そのまま {cov(Zs, 1):.3f} → k 倍 {cov(Zs, k):.3f}"]
    # ---- 線形近似で、σ を k 倍したときの逆推定の当たり率を見積もる（深いきずのみ）----
    Sn = load_noise(a.model, a.noise)
    lines.append("")
    lines.append(f"線形近似の当たり率（d ≥ {a.h_split} mm、真値のまわりで ĉ を線形化。p, w, d それぞれ / 3 つとも）")
    for tag, sets, ph in (("箱全体のテスト", ["test"], [2, 5]), ("test_spec（参考）", ["test_spec"], [6])):
        la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=sets, phase=ph, sim_dir=SIM_DIR)
        _, Pt, Xt = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
        keep = Pt[:, 2] >= a.h_split
        Pt, E = Pt[keep], sf.project(Xt[keep]) - sf.coef(Pt[keep])[0]   # GPR の誤差 e（係数）
        for kk in a.k:
            cov = linear_coverage(sf, Sn, Pt, E, kk)
            lines.append(f"  {tag}（{len(Pt)} 点） k = {kk:.2f}: "
                         + " / ".join(f"{v:.3f}" for v in cov.mean(0)) + f" / {np.prod(cov, 1).mean():.3f}")

    out = os.path.join(OUT_ROOT, a.model)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "calib_sigma.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
