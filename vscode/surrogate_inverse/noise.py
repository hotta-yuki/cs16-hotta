"""Σ_noise: 実験の繰り返し計測のばらつきを主成分係数の空間に射影した共分散（plan.md 4 章）。

    python vscode/surrogate_inverse/noise.py
    python vscode/surrogate_inverse/noise.py --model train_ph14_first180_refpeak_J17_invp_duty

ばらつきの取り方は reconstruct.experimental_noise_R の pair と同じ。条件ごとに
きず面 i（10〜20 本）と平滑面 j（6 本）の全組 R_ij = D_i / D_flat,j を作り、条件内の平均を引いた
残差 δR_ij を全 18 条件ぶん集める。逆推定で使う R_exp の不確かさに近いのはこちら。
平均に自分が入る分は sqrt(N/(N-1)) で補正する。

残差を係数に射影して δc（J 次元）とし、
    full : 標本共分散
    lw   : Ledoit–Wolf の縮小推定（逆推定の既定）
    diag : 対角だけ
を保存する。組の数（数百）は J = 17 より十分多いが、組は i や j を共有していて独立ではないので、
縮小推定を既定にする。

出力（vscode/surrogate_inverse/tmp_output/<model>/noise.npz, noise.txt）
"""

import argparse
import csv
import os
import sys

import numpy as np
from sklearn.covariance import LedoitWolf

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from forward import DEFAULT_MODEL, Surrogate  # noqa: E402  （../surrogate を path に入れる）
from featurize import load_scope, spectrum  # noqa: E402
from reconstruct import EXP_DIR, EXP_INDEX, FLAT_DIR, FLAT_IDX  # noqa: E402

OUT_ROOT = os.path.join(HERE, "tmp_output")


def residuals(freq):
    """全条件の δR_ij（補正済み）と、条件ごとの本数。"""
    Df = np.array([spectrum(*load_scope(os.path.join(FLAT_DIR, f"scope_{j}.csv")), freq) for j in FLAT_IDX])
    with open(EXP_INDEX, encoding="utf-8-sig", newline="") as fh:
        rows = [r for r in csv.reader(fh) if r and r[0].strip()][1:]
    out, groups = [], []
    for r in rows:
        D = np.array([spectrum(*load_scope(os.path.join(EXP_DIR, f"scope_{i}.csv")), freq)
                      for i in range(int(r[0]), int(r[1]) + 1)
                      if os.path.isfile(os.path.join(EXP_DIR, f"scope_{i}.csv"))])
        if len(D) < 2:
            continue
        Rp = (D[:, None, :] / Df[None, :, :]).reshape(-1, len(freq))
        dR = (Rp - Rp.mean(0)) * np.sqrt(len(Rp) / (len(Rp) - 1))
        out.append(dR)
        groups.append((r[2], r[4], r[3], len(D), len(Rp)))   # ex_index の列順は pitch, depth, width
    return np.concatenate(out), groups


def load(model=DEFAULT_MODEL, kind="lw"):
    z = np.load(os.path.join(OUT_ROOT, model, "noise.npz"))
    return z[kind]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    a = ap.parse_args()
    sf = Surrogate(a.model)
    dR, groups = residuals(sf.freq)
    dc = sf.project_delta(dR)
    full = dc.T @ dc / len(dc)
    lw = LedoitWolf(assume_centered=True).fit(dc)
    diag = np.diag(np.diag(full))

    # 比較用: 学習データの係数の広がりと、GPR の予測 σ（学習点の中心付近）
    fz = np.load(os.path.join(HERE, "..", "surrogate", "tmp_output", "features",
                              a.model.split("_J")[0], "features.npz"))
    c_tr = sf.project(fz["X"])
    rng = np.random.default_rng(0)                  # 学習点そのものでは σ ≈ 0 なので、箱の中のランダムな点で
    _, s_gp = sf.coef(sf.lo + rng.random((2000, 3)) * (sf.hi - sf.lo))

    out = os.path.join(OUT_ROOT, a.model)
    os.makedirs(out, exist_ok=True)
    np.savez(os.path.join(out, "noise.npz"), full=full, lw=lw.covariance_, diag=diag,
             shrinkage=lw.shrinkage_, n_pairs=len(dc))
    sd = np.sqrt(np.diag(full))
    L = [f"モデル {a.model}  J = {sf.J}",
         f"実験 {len(groups)} 条件、組 R_ij = D_i / D_flat,j の数 {len(dc)}（平滑面 {len(FLAT_IDX)} 本）",
         f"Ledoit–Wolf の縮小率 {lw.shrinkage_:.3f}",
         "",
         " j   σ_noise   σ_GPR(箱内ランダム2000点の中央値)   学習データの係数の標準偏差   σ_noise / 係数の広がり"]
    for j in range(sf.J):
        L.append(f"{j+1:2d}  {sd[j]:8.4f}   {np.median(s_gp[:, j]):8.4f}               "
                 f"{c_tr[:, j].std():8.4f}                  {sd[j] / c_tr[:, j].std():6.3f}")
    corr = full / np.outer(sd, sd)
    off = np.abs(corr[~np.eye(sf.J, dtype=bool)])
    L += ["", f"相関係数（非対角）の絶対値: 中央値 {np.median(off):.3f}、最大 {off.max():.3f}"]
    txt = "\n".join(L)
    open(os.path.join(out, "noise.txt"), "w", encoding="utf-8").write(txt + "\n")
    print(txt)


if __name__ == "__main__":
    main()
