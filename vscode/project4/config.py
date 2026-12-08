"""
config.py — 多周波数掃引の設定（2D）
=============================================================
project3_2026_09_17 との違いは **送信周波数が定数ではなく引数** になったことだけ。
材料・メッシュ・探触子・時間刻みは project3 と同じ値でなければならない
（違うと 4.7 MHz の既存 64 条件と比較できなくなる）。
一致は test_config_matches_project3.py が検証する。**触ったら必ず実行すること。**

【値を変えるとき】
    回す周波数         → RUN_CODES
    形状の格子         → simdata.csv
    第1段階の部分格子  → STAGE1
"""

import os

import numpy as np

from shared import PROJECT4_DIR, naming

# =============================================================================
# 解析対象の形状
# =============================================================================
target_shape = naming.SIM_SHAPE

# =============================================================================
# 計算領域・メッシュ（project3 と同一。変えないこと）
# =============================================================================
x_length = 0.02          # x方向（深さ方向）の長さ [m]
z_length = 0.04          # z方向（表面に沿う方向）の長さ [m]
mesh_length = 1.0e-5     # 空間メッシュ間隔 [m]

# int() は切り捨て。0.02 / 1.0e-5 は浮動小数点では 1999.9999... なので nx は 1999。
# project3/config.py の ★要判断★ と同じ事情で、既存データと揃えるためこのままにする。
nx = int(x_length / mesh_length)   # → 1999
nz = int(z_length / mesh_length)   # → 3999

dx = x_length / nx
dz = z_length / nz

# =============================================================================
# 材料定数（鉄鋼）
# =============================================================================
rho = 7840               # 密度 [kg/m^3]
E   = 206 * 1e9          # ヤング率 [Pa]
G   = 80 * 1e9           # せん断弾性率 [Pa]
V   = 0.27               # ポアソン比

cl = np.sqrt(E / rho * (1 - V) / (1 + V) / (1 - 2 * V))   # P波 [m/s]
ct = np.sqrt(G / rho)                                     # S波 [m/s]
cR = ct * (0.87 + 1.12 * V) / (1 + V)                     # Rayleigh波（近似式）[m/s]

c11 = E * (1 - V) / (1 + V) / (1 - 2 * V)
c13 = E * V       / (1 + V) / (1 - 2 * V)
c55 = (c11 - c13) / 2

# =============================================================================
# 時間刻み・送信バースト
# =============================================================================
dt = dx / cl / np.sqrt(6)   # 安定条件から決まる。周波数には依存しない
wn = 2.5                    # 送信バーストの波数（帯域幅のつまみ。周波数とは独立）

# =============================================================================
# 探触子
# =============================================================================
probe_d = 0.007          # 開口幅 [m]

# =============================================================================
# FFT・波形切り出し（project3 と同一。変えないこと）
# =============================================================================
# project3 の signal_utils.py は `from config import cl, dt, exp_dt, fft_N, left, right`
# と書いてある。shared.py は sys.path に **append** するので、signal_utils が
# import する config はこのファイルになる。したがってここに同じ名前で同じ値が
# 無いと落ちるか、違う値で解析してしまう。一致は test_config_matches_project3.py が見る。
fft_N  = 2 ** 14           # ゼロパディング後の総点数 (16384点)
exp_dt = 0.0005E-06        # 実験のサンプリング間隔 [s] (= 0.5 ns)

thin  = int(2 ** 9)        # kiritori2 の切り出し幅（薄いほう, 512点）
thick = int(2 ** 10)       # 同（厚いほう, 1024点）
left  = thick              # ピーク左側に含める点数
right = thick * 3          # ピーク右側に含める点数

# シミュレーション波形の先頭スキップ点数（入射パルスを避ける）。
# 補間後（exp_dt 刻み）の点数なので 8000 点 = 4.0 us。底面エコー（往復 6.98 us）より前。
search_offset = 8000

# =============================================================================
# 周波数
# =============================================================================
# コードは naming.mm_code と同じ「値 [MHz] x 100」。2.5 MHz -> 250。
FREQS = {
    250:  2.5e6,    # ねらい: モード変換の単離とピッチ（P の回折次数が全ピッチで 0 次のみ）
    470:  4.7e6,    # 既存。64 条件が tmp_output/sim_csv に計算ずみ
    1000: 10.0e6,   # ねらい: 深さと幅の分離（2d/λS が λS/2 の打ち消し点を跨ぐ）
}

BASE_CODE = 470          # 既存データの周波数
RUN_CODES = [250, 1000]  # このプロジェクトで回す周波数

# 基準の解析帯域。4.7 MHz に対する 2-8 MHz を周波数比でスケールする
BAND_REF_CODE = 470
BAND_REF_LO = 2.0e6
BAND_REF_HI = 8.0e6

# 1 条件あたりの実測実行時間 [分]。見積り表示に使う（README 参照）
MINUTES_PER_RUN = 7.4


def freq_code(f_hz):
    """送信周波数 [Hz] をファイル／フォルダ用のコードに変換する。2.5e6 -> 250。"""
    return naming.mm_code(f_hz / 1e6)


def freq_hz(code):
    """コードから送信周波数 [Hz] を引く。未登録なら素直に落とす。"""
    if code not in FREQS:
        raise KeyError("未登録の周波数コード: {}（既知: {}）".format(code, sorted(FREQS)))
    return FREQS[code]


# =============================================================================
# パス
# =============================================================================
REPO_ROOT = os.path.abspath(os.path.join(PROJECT4_DIR, "..", ".."))   # .../lab

TMP_OUTPUT_DIR = os.path.join(REPO_ROOT, "tmp_output")
DATA_SIM_DIR   = os.path.join(REPO_ROOT, "data", "simdata_out")
SIMDATA_CSV    = os.path.join(PROJECT4_DIR, "simdata.csv")


def sim_out_dir(code):
    """
    その周波数の波形 CSV を書き出すフォルダ。

    ファイル名の規則は project3 と同じまま（kukei_cupy_pitch..._width..._depth....csv）で、
    **周波数はフォルダ名で分ける**。4.7 MHz だけは従来どおり tmp_output/sim を使う
    （既存の出力がそこと sim_csv に入っているため）。
    """
    if code == BASE_CODE:
        return os.path.join(TMP_OUTPUT_DIR, "sim")
    return os.path.join(TMP_OUTPUT_DIR, "sim_f{}".format(code))


def existing_dirs(code):
    """
    「もう計算ずみか」を判定するときに見るフォルダの一覧。

    4.7 MHz は過去の出力が sim / sim_csv / data/simdata_out に散っているので全部見る。
    新しい周波数は自分のフォルダだけ。**ここを 4.7 MHz と共有してはいけない。**
    共有すると 4.7 MHz の結果を見つけて「計算ずみ」と誤判定し、1 条件も回らない。
    """
    dirs = [sim_out_dir(code)]
    if code == BASE_CODE:
        dirs += [os.path.join(TMP_OUTPUT_DIR, "sim_csv"), DATA_SIM_DIR]
    return dirs


# =============================================================================
# 周波数から決まる量
# =============================================================================
def total_steps():
    """計算ステップ数。領域と dt だけで決まり、**周波数には依存しない**（どれも 19595）。"""
    return int(4 * x_length / cl / dt)


def steps_per_period(code):
    """1 周期あたりの離散点数。"""
    return (1 / freq_hz(code)) / dt


def source_wave(code):
    """
    送信バースト波形。ハン窓をかけた wn 周期ぶんの正弦波。

    project3 の make_source_wave() と同じ式で、f_freq だけ引数から取る。
    """
    f = freq_hz(code)
    n = int(wn * steps_per_period(code))
    wave = np.zeros(n, dtype=float)
    for ms in range(n):
        envelope = (1 - np.cos(2 * np.pi * f * dt * ms / wn)) / 2
        carrier = np.sin(2 * np.pi * f * dt * ms)
        wave[ms] = envelope * carrier
    return wave


def probe_range():
    """探触子が占める z 方向のインデックス範囲 [sz_l, sz_r)。領域の中央。"""
    sz = int(nz / 2)
    half = int(probe_d / mesh_length / 2)
    return sz - half, sz + half


def wavelengths(code):
    """(λP, λS, λR) [m]。"""
    f = freq_hz(code)
    return cl / f, ct / f, cR / f


def analysis_band(code):
    """
    正規化スペクトルを取る帯域 [Hz]。4.7 MHz の 2-8 MHz を周波数比でスケールする。

    2.5 MHz -> 1.06-4.26 MHz
    10  MHz -> 4.26-17.0 MHz
    """
    scale = freq_hz(code) / freq_hz(BAND_REF_CODE)
    return BAND_REF_LO * scale, BAND_REF_HI * scale


def near_field(code):
    """近距離音場限界 N = D^2 / (4 λP) [m]。底面は x_length = 20 mm にある。"""
    lam_p, _, _ = wavelengths(code)
    return probe_d ** 2 / (4 * lam_p)


def diffraction_orders(code, pitch_m):
    """
    ピッチ pitch_m の周期構造で伝搬できる回折次数の最大値を波種ごとに返す。

    垂直入射の格子方程式 sinθ = m λ / p から、m λ / p <= 1 を満たす最大の m。
    0 なら鏡面反射しか出て行けない。
    """
    f = freq_hz(code)
    return {name: int(pitch_m / (c / f)) for name, c in (("P", cl), ("S", ct), ("R", cR))}


def cutoff_frequencies(pitch_m, n_order=1):
    """ピッチ pitch_m で n 次が立ち上がる周波数 f = n c / p [Hz]（Rayleigh 異常の位置）。"""
    return {name: n_order * c / pitch_m for name, c in (("P", cl), ("S", ct), ("R", cR))}


def points_per_shear_wavelength(code):
    """λS あたりの格子点数。2 次精度スタッガード格子の目安は 20 点以上。"""
    _, lam_s, _ = wavelengths(code)
    return lam_s / dx


# =============================================================================
# 第1段階の部分格子（README「行うこと」の手順 2）
# =============================================================================
# ピッチは両端、幅と深さは 3 水準。1 周波数あたり 2 x 3 x 3 = 18 条件。
STAGE1 = {
    "f_width": [0.15e-3, 0.40e-3, 0.80e-3],
    "f_pitch": [1.25e-3, 2.00e-3],
    "f_depth": [0.10e-3, 0.15e-3, 0.20e-3],
}
