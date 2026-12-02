# サロゲートによるきず形状の逆推定

`vscode/surrogate/` で作った GPR サロゲート（README の手順 1–8）を使い、**実験波形の正規化スペクトル
R_exp(f) から矩形きずのピッチ p・幅 w・深さ d を推定する**（`surrogate/README.md` の手順 9）。

- 順モデル: θ = (p, w, d) [mm] → R(f)（2.00–7.75 MHz、K = 116 点の複素数）と予測の σ
- 逆推定: 主成分係数空間で、Σ = Σ_noise + Σ_surrogate(θ) のマハラノビス距離 + log det Σ を最小化（最尤）し、
  emcee で事後分布を出す（ベイズ推定）
- 定式化・検証手順・実装の順番は [plan.md](plan.md)

## 前提（ここでは作らないもの）

| もの | 場所 | 作るスクリプト |
| --- | --- | --- |
| 学習済み GPR | `../surrogate/tmp_output/gpr/<model>/model.joblib`, `model.npz` | `surrogate/train_gpr.py` |
| PCA・周波数軸・平滑面 D | `../surrogate/tmp_output/features/<train>/features.npz` | `surrogate/featurize.py` |
| 実験の R_exp | `vscode/simulation/data/ex_data/`, `ex_flat/`, `ex_index.csv` から計算 | `surrogate/exp_normalized_spectrum.py` と同じ手順 |

既定モデルは `train_ph14_adapt1_refpeak_J17_invp_duty`（200 点、2026-11-26 から）。
旧 180 点は `--model train_ph14_first180_refpeak_J17_invp_duty`。

## ファイル

| ファイル | 中身 |
| --- | --- |
| `forward.py` | 順モデル `Surrogate`。学習済みモデルを読み、`predict(P_mm)` で R と σ を返す |
| `plan.md` | 逆推定の進め方・評価方法・注意点 |

## 使い方

```
conda activate venv
python vscode/surrogate_inverse/forward.py                       # 動作確認（p 1.50 / w 0.25 / d 0.15 mm）
python vscode/surrogate_inverse/forward.py --p 1.25 --w 0.40 --d 0.20
```

```python
from forward import Surrogate
sf = Surrogate()
R, sdRe, sdIm = sf.predict([[1.50, 0.25, 0.15]])   # R: (1, 116) 複素
```

出力は `vscode/surrogate_inverse/tmp_output/` に置く（`.gitignore` の `tmp_output/` で git から外れる）。
