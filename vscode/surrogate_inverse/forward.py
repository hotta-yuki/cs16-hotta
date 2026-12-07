"""順モデル: きず寸法 θ = (p, w, d) [mm] → 正規化スペクトル R(f)（学習済み GPR のサロゲート）。

    python vscode/surrogate_inverse/forward.py                  # 動作確認（既定モデルで 1 点予測）
    python vscode/surrogate_inverse/forward.py --model train_ph14_first180_refpeak_J17_invp_duty

逆推定（README 9）はこのクラスの predict() を何度も呼ぶ。中身は eval_specimen_range.py の
predict() と同じで、モデルは ../surrogate/tmp_output/gpr/<model>/ から読む（学習は train_gpr.py）。

    sf = Surrogate()
    R, sdRe, sdIm = sf.predict([[1.50, 0.25, 0.15]])   # R: 複素 (n, K)、sd: 実部・虚部の 1σ (n, K)
    sf.freq                                             # 周波数 [Hz] (K,)
"""

import argparse
import os
import sys

import joblib
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SURR = os.path.join(HERE, "..", "surrogate")
sys.path.insert(0, SURR)
sys.path.insert(0, os.path.join(HERE, "..", "simulation"))

from design_space import BOX_MM  # noqa: E402
from train_gpr import KEYS, normalize, to_R  # noqa: E402

# 2026-11-26 からの既定（200 点 = train 180 + adapt1 20）。弱点の角で σ が過小評価ぎみなのに注意
DEFAULT_MODEL = "train_ph14_adapt1_refpeak_J17_invp_duty"
SIM_DIR = os.path.join(SURR, "tmp_output")


def model_root(model, sim_dir=SIM_DIR):
    """gpr/<model>/ と features/ のある場所。既定の sim_dir に無ければ、その 1 段下
    （train_gpr.py --out-root で分けたもの。例 tmp_output/train400/）を探す。"""
    if os.path.isdir(os.path.join(sim_dir, "gpr", model)):
        return sim_dir
    hits = [os.path.join(sim_dir, d) for d in sorted(os.listdir(sim_dir))
            if os.path.isdir(os.path.join(sim_dir, d, "gpr", model))]
    if len(hits) != 1:
        raise SystemExit(f"モデル {model} が {sim_dir} に見つからない（候補 {len(hits)} 件）")
    return hits[0]


class Surrogate:
    def __init__(self, model=DEFAULT_MODEL, sim_dir=SIM_DIR):
        root = model_root(model, sim_dir)   # 波形の場所（sim_dir）とは別のことがある
        mdir = os.path.join(root, "gpr", model)
        mz = np.load(os.path.join(mdir, "model.npz"))
        jb = joblib.load(os.path.join(mdir, "model.joblib"))
        self.models, self.kind, self.J = jb["models"], jb["inputs"], jb["J"]
        train = model.split("_J")[0]
        fz = np.load(os.path.join(root, "features", train, "features.npz"))
        self.freq = fz["freq"]
        self.X_ref = fz["X_ref"]          # 平滑面の D（eps_D の重み）
        self.K = len(self.freq)
        self.mean, self.V = mz["pca_mean"], mz["pca_components"]
        if not np.allclose(self.mean, fz["pca_mean"]):
            raise SystemExit("model.npz と features.npz の PCA が一致しない")
        self.lo = np.array([BOX_MM[k][0] for k in KEYS])   # 設計の箱 [mm]（この外は外挿）
        self.hi = np.array([BOX_MM[k][1] for k in KEYS])
        self.name = model

    def predict(self, P_mm, return_std=True):
        """P_mm: (n, 3) の (p, w, d) [mm]。R (n, K) 複素と、実部・虚部の標準偏差 (n, K)。"""
        U = normalize(np.atleast_2d(P_mm), self.kind)
        out = [m.predict(U, return_std=True) for m in self.models]
        Z = np.stack([a for a, _ in out], 1)
        R = to_R(self.mean + Z @ self.V, self.K)
        if not return_std:
            return R
        S = np.stack([b for _, b in out], 1)
        sd = np.sqrt((S ** 2) @ (self.V ** 2))   # 成分間の相関は無視（eval_specimen_range と同じ近似）
        return R, sd[:, :self.K], sd[:, self.K:]

    # ---------------- 係数空間（逆推定はこちらで行う） ----------------
    def project(self, X):
        """特徴量 X = [Re R, Im R]（(n, 2K)、または複素 R (n, K)）→ 主成分係数 c (n, J)。"""
        X = np.atleast_2d(X)
        if np.iscomplexobj(X):
            X = np.concatenate([X.real, X.imag], axis=-1)
        return (X - self.mean) @ self.V.T

    def project_delta(self, dX):
        """ばらつき（平均を引いた差分）を係数に射影する。平均 ȳ は引かない。"""
        dX = np.atleast_2d(dX)
        if np.iscomplexobj(dX):
            dX = np.concatenate([dX.real, dX.imag], axis=-1)
        return dX @ self.V.T

    def _fast(self):
        """sklearn を通さずに 17 本の GPR をまとめて予測するための定数（Matérn 5/2 + White）。"""
        if hasattr(self, "_Xtr"):
            return
        m0 = self.models[0].model
        self._Xtr = m0.X_train_
        self._ell = np.stack([m.ell for m in self.models])           # (J, 3)
        self._sf2 = np.array([m.sf2 for m in self.models])
        self._sn2 = np.array([m.sn2 for m in self.models])
        self._alpha = np.stack([m.model.alpha_ for m in self.models])  # (J, N)
        self._Linv = np.stack([np.linalg.inv(m.model.L_) for m in self.models])  # (J, N, N)
        self._ym = np.array([m.y_mean for m in self.models])
        self._ys = np.array([m.y_std for m in self.models])
        for m in self.models:
            if not np.allclose(m.model.X_train_, self._Xtr):
                raise SystemExit("成分ごとに学習点が違う（まとめて予測できない）")

    def coef(self, P_mm, include_noise=True):
        """θ (n, 3) [mm] → 係数の予測平均 c (n, J) と標準偏差 σ (n, J)。

        include_noise=True は GPR のノイズ項 sn2 を含む（sklearn の predict と同じ）。
        """
        self._fast()
        U = normalize(np.atleast_2d(P_mm), self.kind)                  # (n, 3)
        D = (U[None, :, None, :] - self._Xtr[None, None, :, :]) / self._ell[:, None, None, :]
        r = np.sqrt((D ** 2).sum(-1))                                  # (J, n, N)
        s5r = np.sqrt(5.0) * r
        Ks = self._sf2[:, None, None] * (1 + s5r + s5r ** 2 / 3) * np.exp(-s5r)
        mu = np.einsum("jnk,jk->jn", Ks, self._alpha)
        v = np.einsum("jab,jnb->jna", self._Linv, Ks)
        var = self._sf2[:, None] - (v ** 2).sum(-1)
        if include_noise:
            var = var + self._sn2[:, None]
        var = np.clip(var, 1e-300, None)
        return (mu * self._ys[:, None] + self._ym[:, None]).T, (np.sqrt(var) * self._ys[:, None]).T


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--p", type=float, default=1.50)
    ap.add_argument("--w", type=float, default=0.25)
    ap.add_argument("--d", type=float, default=0.15)
    a = ap.parse_args()
    sf = Surrogate(a.model)
    R, sdRe, sdIm = sf.predict([[a.p, a.w, a.d]])
    print(f"モデル {sf.name}（入力 {sf.kind}、J = {sf.J}、K = {sf.K} 周波数 "
          f"{sf.freq[0]/1e6:.2f}-{sf.freq[-1]/1e6:.2f} MHz）")
    print("設計の箱 [mm]: " + ", ".join(f"{k} {l:.2f}-{h:.2f}" for k, l, h in zip("pwd", sf.lo, sf.hi)))
    print(f"θ = (p {a.p}, w {a.w}, d {a.d}) mm → |R| 平均 {np.abs(R).mean():.4f}、"
          f"σ(Re) 中央値 {np.median(sdRe):.4f}、σ(Im) 中央値 {np.median(sdIm):.4f}")

    # 速い版 coef() が sklearn の予測と一致するか（ランダムな 200 点）
    rng = np.random.default_rng(0)
    P = sf.lo + rng.random((200, 3)) * (sf.hi - sf.lo)
    c, s = sf.coef(P)
    U = normalize(P, sf.kind)
    ref = [m.predict(U, return_std=True) for m in sf.models]
    c0 = np.stack([x for x, _ in ref], 1)
    s0 = np.stack([y for _, y in ref], 1)
    print(f"coef() と sklearn の差: 平均 最大 {np.abs(c - c0).max():.2e}、σ 最大 {np.abs(s - s0).max():.2e}"
          f"（係数の大きさ {np.abs(c0).max():.2e}）")


if __name__ == "__main__":
    main()
