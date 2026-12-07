"""目的関数（plan.md 2 章）と、多点開始の最適化（3 章 1）。

    f(θ) = (ĉ(θ) − c_obs)ᵀ Σ(θ)⁻¹ (ĉ(θ) − c_obs) + log det Σ(θ),   Σ(θ) = Σ_noise + diag(σ_j(θ)²)

= −2 log p(c_obs | θ) − J log 2π。最小化は最尤推定（一様事前分布の下では MAP と同じ）。

探索は設計の箱 (p, w, d) で行う（L-BFGS-B の境界がそのまま箱になる）。目的関数に事前分布は
入っていないので、最小点は (p, r = w/p, h) に変数を替えても同じ。ベイズ推定（emcee）で
事前分布を r に置くときに初めて変数の選び方が効く。
"""

import numpy as np
from scipy.optimize import minimize
from scipy.stats import qmc


class Objective:
    def __init__(self, sf, Sn, use_surrogate_var=True, sigma_scale=1.0):
        # sigma_scale: GPR の σ を k 倍する（calib_sigma.py。1 なら従来どおり）
        self.sf, self.Sn, self.use_sv, self.k = sf, np.asarray(Sn), use_surrogate_var, float(sigma_scale)
        self.lo, self.hi = sf.lo, sf.hi

    def to_mm(self, U):
        return self.lo + np.atleast_2d(U) * (self.hi - self.lo)

    def batch(self, P_mm, c_obs):
        """θ を n 個まとめて評価する。f (n,), 二次形式 q (n,), log det (n,)。"""
        c, s = self.sf.coef(P_mm)
        r = c - c_obs
        S = np.broadcast_to(self.Sn, (len(r),) + self.Sn.shape).copy()
        if self.use_sv:
            idx = np.arange(self.Sn.shape[0])
            S[:, idx, idx] += (self.k * s) ** 2
        L = np.linalg.cholesky(S)
        y = np.linalg.solve(L, r[..., None])[..., 0]
        q = (y ** 2).sum(-1)
        ld = 2 * np.log(np.diagonal(L, axis1=1, axis2=2)).sum(-1)
        return q + ld, q, ld

    def __call__(self, P_mm, c_obs):
        return float(self.batch(np.atleast_2d(P_mm), c_obs)[0][0])

    def multistart(self, c_obs, n_start=50, seed=0, tol_u=0.05, n_screen=4000):
        """LHS の n_start 点から L-BFGS-B（正規化した [0,1]^3 の上で）。

        n_screen > 0 なら、先に LHS n_screen 点を一括評価し、目的関数の小さい n_start 点を初期値にする。
        LHS 50 点そのままでは、谷が細い（Σ_surrogate の log det で起伏が増える）ときに真値の谷を
        取りこぼすことがあった（test_spec 80 点の noiseless で 3 点）。

        返り値: 収束点を目的関数の小さい順に並べ、正規化空間で tol_u 以内のものを同じ解とまとめたリスト
        [{"P": (3,) mm, "f": float, "n": 収束した初期値の数}, ...]
        """
        if n_screen and n_screen > n_start:
            Us = qmc.LatinHypercube(d=3, seed=seed).random(n_screen)
            fs = np.concatenate([self.batch(self.to_mm(Us[i:i + 500]), c_obs)[0]
                                 for i in range(0, n_screen, 500)])
            U0 = Us[np.argsort(fs)[:n_start]]
        else:
            U0 = qmc.LatinHypercube(d=3, seed=seed).random(n_start)
        fun = lambda u: self(self.to_mm(u), c_obs)
        sols = []
        for u0 in U0:
            r = minimize(fun, u0, method="L-BFGS-B", bounds=[(0, 1)] * 3,
                         options=dict(maxiter=300, ftol=1e-10, gtol=1e-7))
            sols.append((r.fun, np.clip(r.x, 0, 1)))
        sols.sort(key=lambda t: t[0])
        groups = []
        for f, u in sols:
            for g in groups:
                if np.linalg.norm(g["u"] - u) < tol_u:
                    g["n"] += 1
                    break
            else:
                groups.append({"u": u, "f": f, "n": 1})
        for g in groups:
            g["P"] = self.to_mm(g["u"])[0]
        return groups
