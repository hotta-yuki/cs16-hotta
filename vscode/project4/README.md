# project4 — 他周波数（2.5 MHz / 10 MHz）でのシミュレーション

現行の **4.7 MHz** に対して、**2.5 MHz** と **10 MHz** を同じ形状格子で回し、
どの周波数なら (pitch, width, depth) が波形から分離できるかを調べる。

周波数を選んだ根拠と数字は Notion「他周波数でのシミュレーション」にまとめてある。
このディレクトリはそれを**実行するための道具一式**。

> 📝 このプロジェクトが変えるのは **送信周波数と出力先だけ**。
> 材料・メッシュ・探触子・時間刻み・きずの形状は `project3_2026_09_17` と同一で、
> そうでないと 4.7 MHz の既存 64 条件と比較できない。

---

## 1. プログラム一覧

### 実行するもの

| ファイル | 用途 | GPU |
| :--- | :--- | :--- |
| **`freq_report.py`** | 周波数を決めた根拠を数字で出す。波長・格子点数・2d/λS・回折次数・カットオフ・側壁反射・メッシュ・所要時間。**回す前に必ず読む。** | 不要 |
| **`loop_UT_sim.py`** | 周波数 × 形状格子をまとめて回す。`--plan` で計画だけ、`--stage1` で部分格子、`--freq` で周波数指定。計算ずみは飛ばすので途中で止めても再開できる。 | 要（`--plan` は不要） |
| **`UT_FlawVariation_Sim.py`** | 2D FDTD 本体。`run_simulation(width, pitch, depth, freq_code)`。単体実行すると 10 MHz で 1 条件だけ走る。 | 要 |
| **`plot_simdata.py`** | 条件ごとに波形と FFT を 1 枚ずつ描く。`vscode/simulation/plot_simdata.py` の写しで、**出力を周波数ごとのフォルダに分けた**もの。 | 不要 |
| **`plot_simdata_compare.py`** | 条件を重ね書きして比較する。`vscode/simulation/plot_simdata_compare.py` の写し。(A) 周波数ごとに pitch / width / depth の掃引を重ねる、(B) 同じ条件を 3 周波数で並べる、の 2 種類。 | 不要 |
| **`test_config_matches_project3.py`** | 定数・送信波・出力先が project3 と整合しているかの確認。**`config.py` を触ったら必ず実行。** | 不要 |

### 設定・共通モジュール（直接は実行しない）

| ファイル | 用途 |
| :--- | :--- |
| **`config.py`** | 物理定数・メッシュ・**周波数テーブル `FREQS`**・出力先・解析帯域・第1段階の部分格子 `STAGE1`。**値を変えるのはここだけ。** |
| **`simdata.csv`** | 形状の格子（width 4 × pitch 4 × depth 4 = 64 条件）。4.7 MHz の既存データと同じ水準。 |
| **`shared.py`** | きずの形状 `geometry.py` と命名規則 `naming.py` を `project3_2026_09_17` から借りる。**フォークしない**ことで形状がズレるのを防ぐ。 |

### 借りているもの（project3_2026_09_17 の実体）

| ファイル | なぜ借りるか |
| :--- | :--- |
| `geometry.py` | きずのマスクと自由境界カウント。離散化の癖（後述）まで含めて既存データと同じでなければ比較できない。 |
| `naming.py` | ファイル名の規則。**周波数を入れないまま維持する**（周波数はフォルダ名で分ける）。 |

---

## 2. 行うこと

### 手順 0 — 環境

```powershell
conda activate venv      # base には CuPy が入っていない（SETUP.md 2章）
cd C:\Users\cs16\cs16-hotta\lab\vscode\project4
```

### 手順 1 — 回す前の確認（GPU 不要）

```powershell
python test_config_matches_project3.py   # project3 と定数が一致しているか
python freq_report.py                    # 周波数ごとの数字
python loop_UT_sim.py --plan             # 件数と所要時間
python loop_UT_sim.py --plan --freq 470  # 既存 64 件が「計算ずみ」と出れば判定は正しい
```

最後の1行が重要。**4.7 MHz で「実行 64 件」と出たら、既存データを見つけられていない**ので
`config.existing_dirs()` を直してから先へ進む。逆に 2.5 / 10 MHz で「計算ずみ」が
0 件でないときは、出力先が 4.7 MHz と混ざっている。

### 手順 2 — 第1段階（36 件・約 4.4 時間）

```powershell
python loop_UT_sim.py --stage1
```

両端のピッチ（1.25 / 2.00 mm）× 幅 3 水準 × 深さ 3 水準を、2.5 MHz と 10 MHz で。

### 手順 3 — 作図

```powershell
python plot_simdata.py                      # 3 周波数ぶん
python plot_simdata.py --freq 1000          # 10 MHz だけ
python plot_simdata.py --freq 250 --limit 4 # 動作確認（先頭 4 条件だけ）
```

`vscode/simulation/plot_simdata.py` の写し。処理の順序（補間 → 切り出し → FFT）も
使う関数（`signal_utils`）も元のまま。**出力は周波数ごとのフォルダに分ける**:

```text
tmp_output/
  plots_f250/waveform/   plots_f250/fft/      2.5 MHz
  plots_f470/waveform/   plots_f470/fft/      4.7 MHz
  plots_f1000/waveform/  plots_f1000/fft/     10 MHz
```

元から変えたのは 4 点だけ:

1. 入力を `config.existing_dirs(code)` から取る
2. 出力を周波数ごとのフォルダに分ける（元は `plots_simulation_waveform` / `_fft` の
   2 つだけで、周波数を変えると**同名のファイルを上書きする**）
3. FFT の表示範囲を `config.analysis_band(code)` に追従させる（元は 2–8 MHz 決め打ち）
4. 縦軸の固定範囲をその周波数の全条件から決める（元は -1.5〜1.5 と 0〜0.06 の
   決め打ちで、4.7 MHz 以外では振り切れるか潰れる）。**同じ周波数の中では固定**なので
   条件どうしは見比べられる。周波数をまたぐときは軸の値を確認すること

#### 比較図

```powershell
python plot_simdata_compare.py                  # (A) と (B) の両方
python plot_simdata_compare.py --only per-freq  # (A) だけ
python plot_simdata_compare.py --only cross     # (B) だけ
python plot_simdata_compare.py --all            # (A) を元どおり全条件の重ね書きに
```

**(A) 周波数ごと** — `tmp_output/plots_f<code>/compare/` に 6 枚。
pitch / width / depth の掃引それぞれを 4 水準重ね書き（他の 2 軸は
pitch 2.00 / width 0.40 / depth 0.20 mm で固定）。元のスクリプトはフォルダ内の
CSV を全部重ねていたが、64 条件だと凡例が 64 行になって読めないので軸ごとに分けた。
元の挙動が要るときは `--all`。

**(B) 周波数をまたぐ** — `tmp_output/plots_freq_compare/` に 8 枚。

| ファイル | 中身 |
| :--- | :--- |
| `<axis>_sweep_by_freq_waveform.png` / `_fft.png` | 掃引 1 本を 2.5 / 4.7 / 10 MHz の 3 パネルで並べる。**縦軸は周波数ごとに違う**（振幅の絶対値が変わるため）ので軸の値を見ること |
| `reference_condition_waveform.png` / `_fft.png` | 同一条件（pitch 2.00, width 0.40, depth 0.20 mm）を 3 周波数で重ね書き |

配色は dataviz の既定パレット。掃引の 4 水準は順序のある量なので青の単一色相ランプ、
周波数の 3 系列はカテゴリの先頭 3 スロット。どちらも `validate_palette.js` で検証ずみ。

> ⚠️ ここで描いているのは**生のスペクトル**で、送信パルスの包絡線が支配的。
> Wood 異常のディップを定量的に読むなら平滑面（きず無し）を基準にした
> 正規化スペクトルが要る。平滑面のデータは 4.7 MHz 分しか無いので、
> 2.5 / 10 MHz は 1 条件ずつ追加で回す必要がある（各 7.4 分）。

### 手順 4 — 判定

`analyze_identifiability.py` を 4.7 MHz と同じ設定で走らせ、**3 周波数を並べて**見る。

- 分解能 [mm] が **深さ 0.05 mm・幅 0.25 mm** を切るか
- 縮退ペアが減るか
- 実験の繰り返しノイズ床 **0.105 rad**（時間波形）・**0.054 rad**（スペクトル）と比べて
  条件間の差がそれを超えるか ← ただし下の注意を読むこと

### 手順 5 — 残りを埋める（92 件・約 11.4 時間）

```powershell
python loop_UT_sim.py            # 計算ずみは自動で飛ばす
```

### 手順 6 — 引き継ぎ

- `HANDOFF.md` に、図の実パスと単位つきの数値を置く（レポートの文章は Antigravity 担当）
- `tmp_output/sim_f250` と `sim_f1000` を `scripts/sync_data_repo.py` で `lab-data` に同期

---

## 3. 回す周波数とねらい

| 周波数 | コード | 出力先 | ねらい |
| :--- | :--- | :--- | :--- |
| 2.5 MHz | 250 | `tmp_output/sim_f250/` | **モード変換の単離とピッチ。** P の回折次数が全ピッチで 0 次のみ（カットオフ 2.87–4.58 MHz）になるので、非鏡面の散乱はすべてモード変換経由。S と Rayleigh のカットオフ 8 本が解析帯域 1.06–4.26 MHz に入り、ピッチを異常位置から直読できる |
| 4.7 MHz | 470 | `tmp_output/sim/`（既存は `sim_csv/`） | 既存。64 条件が計算ずみ |
| 10 MHz | 1000 | `tmp_output/sim_f1000/` | **深さと幅の分離。** 2d/λS = 0.63→1.25 で打ち消し点を跨ぐ。λP/2 = 0.287 mm が幅水準の間隔 0.25 mm とほぼ一致 |

**計算コストは 3 周波数とも同じ。** ステップ数 `4·x_length/cL/dt` = 19586 は領域と dt だけで
決まり、周波数に依存しない。1 条件 7.4 分。

---

## 4. 注意点

### ファイル名は変えない。周波数はフォルダ名で分ける

```text
tmp_output/
  sim_csv/                                   ← 4.7 MHz（既存。暗黙に f470）
    kukei_cupy_pitch200_width40_depth20.csv
  sim_f250/                                  ← 2.5 MHz
    kukei_cupy_pitch200_width40_depth20.csv
  sim_f1000/                                 ← 10 MHz
    kukei_cupy_pitch200_width40_depth20.csv
```

周波数コードは `naming.mm_code` と同じ「値 [MHz] × 100」。2.5 → `250`、10 → `1000`。
`sim_csv` を `sim_f470` に改名するのは見送る（`data_paths.py` ほか 6 ファイルと
`lab-data` まで波及するため）。

### メッシュは 10 µm から変えない

2.5 MHz は λS あたり 128 点あるので粗くしたくなるが、溝の離散化が壊れる。
`freq_report.py` の 6 節で 10 µm と 20 µm を比べられる。

### 解析帯域は周波数比でスケールする

`sourse_new_2.py` の `extract_frequency_band(..., 2e6, 8e6)` は 4.7 MHz 決め打ち。
`config.analysis_band(code)` が 2.5 MHz → 1.06–4.26 MHz、10 MHz → 4.26–17.0 MHz を返すので、
解析側はこれを使う。

### 2.5 MHz では側壁反射が受信窓に入る

S の 1 次が 40°（pitch 2.00 mm）〜58°（1.50 mm）で飛び、横ずれが 16.6–32.5 mm。
領域の側壁は中心から 20 mm しかない。下降 P + 斜め S の到達が 11.6 µs で、
受信窓 13.96 µs の内側。**窓の後半を解析に使うなら、場のスナップショットで
側壁反射が混じっていないか先に確認する。** 詳細は `freq_report.py` の 5 節。

### ノイズ床 0.105 rad をそのまま流用しない

4.7 MHz の繰り返し測定から出た値。位置ずれ感度は λ に比例するので 10 MHz では悪化し、
2.5 MHz では緩くなる。周波数ごとに取り直すまでは「4.7 MHz での基準」と断って使う。

### 帯域幅は周波数と別のつまみ

`config.wn = 2.5`（送信バーストの波数）は周波数と独立に変えられる。
二重モード変換の時間分離が目的なら、周波数を上げるより `wn` を 1.5 に縮めるほうが安い。

---

## 5. 既知の問題（数値に影響するので触る前に読むこと）

1. **公称寸法どおりに刻めていない**（10 µm でも）
   `geometry.flaw_mesh_counts` の `int()` は切り捨てで、`0.15e-3 / 1.0e-5` は
   浮動小数点では 14.9999… になる。結果:

   | 公称 | 離散点数 | 実際の形状 |
   | :--- | ---: | ---: |
   | 幅 0.15 mm | 14 | 0.140 mm |
   | 幅 0.60 mm | 59 | 0.590 mm |
   | 深さ 0.125 mm | 12 | 0.120 mm |
   | 深さ 0.15 mm | 14 | 0.140 mm |

   ファイル名の `depth12.5` は**公称値**であって、計算している形状は 0.120 mm。
   `nx = 1999` と同じ事情（`project3/config.py` の ★要判断★）。
   既存の 4.7 MHz データも全部この条件なので、**直すと過去と比較できなくなる**。
   いまは再現を優先してそのままにしてある。逆推定で「深さ 0.125 mm」と書くときは
   実体が 0.120 mm であることを踏まえること。

2. **`nx = 1999`, `nz = 3999`**
   `dx = 1.0005e-5` で `mesh_length` と 0.05% ズレ、`dt` も同じだけズレる。
   詳細は `project3_2026_09_17/README.md` の「既知の問題」1。

3. **きずの本数の数え方が 2 通りある**
   pitch 1.25 mm でマスクと応力ゼロ化が 31 本 / 32 本に割れる。
   `geometry.groove_ranges(domain_length=...)` で既存の挙動を再現している。
   同 README の「既知の問題」2。
