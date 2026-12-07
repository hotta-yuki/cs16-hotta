"""浅いきずの p, w の情報が、PCA で捨てた成分に残っているかを調べる（2026-12-06）。

    python vscode/surrogate_inverse/diag_pca_info.py

問い: 浅いきずだけで主成分を取り直し、今の 17 成分に足せば、浅いきずも高精度になるか。

主成分の取り直しは基底を替えるだけで、特徴量 X（232 次元 = 116 周波数の Re, Im）に無い情報は
増えない。だから「X の全 232 次元を使ったときに、浅いきずどうしがノイズに対してどれだけ見分け
られるか」が、どんな主成分の取り方をしても超えられない上限になる。

FDTD 波形（学習 200 点 + test_spec 80 点）のうち d < 0.07 mm の点の組で、深さが近い
（|Δd| ≤ 0.01 mm）のに p か w が違う組について、ノイズで割った距離（マハラノビス距離）を比べる。
    D17   : 今の 17 主成分の係数で（Σ_noise は noise.py と同じ LW）
    Dfull : 232 次元すべてで（実験の繰り返しの残差 δR から LW で共分散）
    Dres  : 17 成分で捨てた残り（232 − 17 次元）だけで
距離 D の 2 乗は、その 2 つの形を観測 1 回で見分けるときの「信号 / ノイズ」の 2 乗にあたる。
D ≲ 2 なら 95% の範囲で区別できない。

注意: 実験と FDTD のずれ（モデル誤差）は入れていない。小さいノイズの次元ほど距離が大きく出るので、
Dfull は楽観的な上限。
"""

import os
import sys
from types import SimpleNamespace

import numpy as np
from sklearn.covariance import LedoitWolf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, SIM_DIR, SURR, Surrogate, model_root  # noqa: E402
from noise import OUT_ROOT, residuals  # noqa: E402
from noise import load as load_noise  # noqa: E402
from train_gpr import load_set  # noqa: E402


def mahal2(D, S):
    L = np.linalg.cholesky(S)
    y = np.linalg.solve(L, D.T)
    return (y ** 2).sum(0)


def main():
    model = DEFAULT_MODEL
    sf = Surrogate(model)
    fz = np.load(os.path.join(model_root(model), "features", model.split("_J")[0], "features.npz"))
    t_ref = float(fz["t_ref"]) if "t_ref" in fz.files and np.isfinite(fz["t_ref"]) else None
    la = SimpleNamespace(design=os.path.join(SURR, "design.csv"), set=["test_spec"], phase=[6], sim_dir=SIM_DIR)
    _, P_te, X_te = load_set(la, fz, sf.freq, sf.X_ref, t_ref)
    P = np.concatenate([fz["params_mm"], P_te])
    X = np.concatenate([fz["X"], X_te])

    dR, _ = residuals(sf.freq)
    dX = np.concatenate([dR.real, dR.imag], axis=1)            # 実験ノイズ（232 次元）
    S_full = LedoitWolf(assume_centered=True).fit(dX).covariance_
    V = sf.V                                                   # (17, 232)
    S17 = load_noise(model, "lw")
    # 捨てた側の基底（V の直交補空間）
    Q, _ = np.linalg.qr(np.concatenate([V.T, np.eye(V.shape[1])], axis=1))
    Vres = Q[:, V.shape[0]:V.shape[1]].T                       # (215, 232)
    S_res = Vres @ S_full @ Vres.T

    # ノイズの全分散のうち 17 成分の部分空間に入る割合（参考）
    tot = np.trace(S_full)
    in17 = np.trace(V @ S_full @ V.T)

    out_lines = [f"モデル {model}  特徴量 {X.shape[1]} 次元、実験ノイズの組 {len(dX)}",
                 f"実験ノイズの全分散のうち 17 主成分の部分空間に入る割合 {in17 / tot:.3f}",
                 ""]
    for lab, lo, hi in (("浅い d < 0.07 mm", 0.0, 0.07), ("深い 0.15 ≤ d ≤ 0.25 mm（比較）", 0.15, 0.25)):
        m = (P[:, 2] >= lo - 1e-9) & (P[:, 2] < hi + (1e-9 if hi == 0.25 else -1e-9))
        Pm, Xm = P[m], X[m]
        i, j = np.triu_indices(len(Pm), 1)
        dd = np.abs(Pm[i, 2] - Pm[j, 2])
        dp = np.abs(Pm[i, 0] - Pm[j, 0])
        dw = np.abs(Pm[i, 1] - Pm[j, 1])
        k = (dd <= 0.01 + 1e-9) & ((dp >= 0.1) | (dw >= 0.05))
        i, j = i[k], j[k]
        D = Xm[i] - Xm[j]
        d17 = np.sqrt(mahal2(D @ V.T, S17))
        dfull = np.sqrt(mahal2(D, S_full))
        dres = np.sqrt(mahal2(D @ Vres.T, S_res))
        e17 = ((D @ V.T) ** 2).sum(1) / (D ** 2).sum(1)
        out_lines += [f"[{lab}]  点 {m.sum()}、深さが近く（|Δd| ≤ 0.01 mm）p か w が違う組 {len(D)}",
                      f"  違い ΔX のエネルギーのうち 17 主成分に入る割合  中央値 {np.median(e17):.3f}",
                      f"  ノイズで割った距離 D（中央値 / 90% 点）",
                      f"    17 主成分だけ        {np.median(d17):6.2f} / {np.percentile(d17, 90):6.2f}",
                      f"    捨てた残り（215 次元） {np.median(dres):6.2f} / {np.percentile(dres, 90):6.2f}",
                      f"    232 次元すべて（上限） {np.median(dfull):6.2f} / {np.percentile(dfull, 90):6.2f}",
                      f"  D < 2（区別できない）の組の割合  17 成分 {(d17 < 2).mean():.2f}  すべて {(dfull < 2).mean():.2f}",
                      ""]
    txt = "\n".join(out_lines)
    out = os.path.join(OUT_ROOT, model, "synthetic_test_spec")
    open(os.path.join(out, "diag_pca_info.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
