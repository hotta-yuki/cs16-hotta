"""
plot_simdata.py — 条件ごとに波形と FFT を 1 枚ずつ描く（多周波数版）

`vscode/simulation/plot_simdata.py` の写し。変えたのは次の 4 点だけで、
補間 → 切り出し → FFT という処理の順序も使う関数も元のまま。

    1. 入力を周波数ごとに取る            config.existing_dirs(code)
    2. **出力を周波数ごとのフォルダに分ける**
           tmp_output/plots_f250/waveform/  ... 2.5 MHz の波形
           tmp_output/plots_f250/fft/       ... 2.5 MHz の FFT
    3. FFT の表示範囲を周波数に追従させる  config.analysis_band(code)
    4. 縦軸の固定範囲をその周波数のデータから決める
       （元は -1.5〜1.5 と 0〜0.06 の決め打ち。4.7 MHz 以外では入らない）

使い方:
    python plot_simdata.py                  2.5 / 4.7 / 10 MHz すべて
    python plot_simdata.py --freq 1000      10 MHz だけ
    python plot_simdata.py --freq 250 --limit 4    動作確認（先頭 4 条件だけ）
"""

import argparse
import glob
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

# config を先に読むと shared.py が project3 を sys.path に足すので、
# そのあとで signal_utils を import できる。順序を入れ替えてはいけない。
import config
from shared import naming

import signal_utils as su  # noqa: E402  project3_2026_09_17 の実体

SIM_SHAPE = naming.SIM_SHAPE


def collect_csv_files(code):
    """
    その周波数の波形 CSV を集める。

    元のスクリプトと同じく、改名前の旧命名 (sim_*.csv) も拾い、
    同名のファイルは先に見つかったほうを採る（4.7 MHz は sim/ と sim_csv/ に
    同名・同内容が 16 件ある）。
    """
    found = {}
    for d in config.existing_dirs(code):
        for pat in ("{}_cupy_*.csv".format(SIM_SHAPE.lower()), "sim_*.csv"):
            for path in glob.glob(os.path.join(d, pat)):
                found.setdefault(os.path.basename(path), path)
    return [found[k] for k in sorted(found)]


def process_one(csv_file):
    """1 条件ぶんの切り出し波形とスペクトルを返す。処理の順序は元のまま。"""
    df = pd.read_csv(csv_file, header=None)
    waveform = df.iloc[:, 0].values

    # ★ FFT の周波数軸も kiritori2 の left/right も exp_dt 刻みを前提にしている。
    # シミュレーションの生データは dt = 0.713 ns 刻みなので、先に実験の
    # サンプリング間隔へ補間しておく。これを飛ばして make_fftdata に exp_dt を
    # 渡すと、周波数軸が dt/exp_dt = 1.4257 倍に伸びる。
    # 順序は sourse_new_2.select_pitch_and_image() と同じ：補間 → 切り出し → FFT。
    waveform = su.interpolate_sim_one(waveform)
    sliced = su.kiritori2(waveform[config.search_offset:], config.left, config.right)
    fft_amp, freq = su.make_fftdata(sliced, config.exp_dt)
    return sliced, fft_amp, freq


def axis_limits(results, band):
    """
    その周波数の全条件を見て、縦軸の固定範囲を決める。

    元のスクリプトは -1.5〜1.5 / 0〜0.06 の決め打ちだった。これは 4.7 MHz の
    振幅に合わせた値で、他の周波数では振り切れるか潰れる。条件どうしを
    見比べられるように「周波数の中では固定、周波数をまたぐと変わる」にする。
    """
    wmax = max(float(np.max(np.abs(s))) for s, _, _ in results)
    fmax = 0.0
    for _, amp, freq in results:
        m = (freq >= band[0]) & (freq <= band[1])
        if m.any():
            fmax = max(fmax, float(np.max(amp[m])))
    return (-1.1 * wmax, 1.1 * wmax), (0.0, 1.1 * fmax)


def plot_frequency(code, limit=None):
    f_mhz = config.freq_hz(code) / 1e6
    band = config.analysis_band(code)

    # 出力は周波数ごとに分ける。元は plots_simulation_waveform / _fft の 2 つだけで、
    # 周波数を変えると同名のファイルを上書きしてしまう。
    base = os.path.join(config.TMP_OUTPUT_DIR, "plots_f{}".format(code))
    out_wave = os.path.join(base, "waveform")
    out_fft = os.path.join(base, "fft")
    os.makedirs(out_wave, exist_ok=True)
    os.makedirs(out_fft, exist_ok=True)

    csv_files = collect_csv_files(code)
    if limit:
        csv_files = csv_files[:limit]
    if not csv_files:
        print("  CSV が見つからない。飛ばす。")
        return 0

    results, names, errors = [], [], []
    for csv_file in csv_files:
        try:
            results.append(process_one(csv_file))
            names.append(os.path.basename(csv_file))
        except Exception as e:
            errors.append("{}: {}".format(os.path.basename(csv_file), e))

    if not results:
        print("  1 件も処理できなかった。")
        for e in errors:
            print("    " + e)
        return 0

    wave_ylim, fft_ylim = axis_limits(results, band)

    for name, (sliced, fft_amp, freq) in zip(names, results):
        # --- 波形 ---
        plt.figure(figsize=(8, 4))
        # 切り出し窓の先頭を 0 とした相対時刻。kiritori2 はピーク中心で切るので
        # 絶対時刻は復元できない。
        x_axis = np.arange(len(sliced)) * config.exp_dt * 1e6
        plt.plot(x_axis, sliced, color="#2a78d6", linewidth=1.2)
        plt.title("{}  -  Waveform  ({:.2f} MHz)".format(name, f_mhz))
        plt.xlabel("Time [us] (from cut start)")
        plt.ylabel("Amplitude")
        plt.ylim(*wave_ylim)
        plt.grid(True, color="#d8d7d2", linewidth=0.6)
        plt.tight_layout()
        plt.savefig(os.path.join(out_wave, name.replace(".csv", "_waveform.png")), dpi=120)
        plt.close()

        # --- FFT ---
        plt.figure(figsize=(8, 4))
        plt.plot(freq, fft_amp, color="#2a78d6", linewidth=1.2)
        plt.title("{}  -  FFT  ({:.2f} MHz)".format(name, f_mhz))
        plt.xlabel("Frequency [Hz]")
        plt.ylabel("Magnitude")
        plt.xlim(band[0], band[1])
        plt.ylim(*fft_ylim)
        plt.grid(True, color="#d8d7d2", linewidth=0.6)
        plt.tight_layout()
        plt.savefig(os.path.join(out_fft, name.replace(".csv", "_fft.png")), dpi=120)
        plt.close()

    print("  {} 件  帯域 {:.2f}-{:.2f} MHz  振幅 {:.3g}  FFT {:.3g}".format(
        len(results), band[0] / 1e6, band[1] / 1e6, wave_ylim[1], fft_ylim[1]))
    print("    waveform -> {}".format(out_wave))
    print("    fft      -> {}".format(out_fft))
    for e in errors:
        print("    Error processing " + e)
    return len(results)


def main():
    ap = argparse.ArgumentParser(
        description="条件ごとに波形と FFT を描く。出力は周波数ごとのフォルダ。")
    ap.add_argument("--freq", type=int, nargs="*", default=[250, 470, 1000], metavar="CODE")
    ap.add_argument("--limit", type=int, default=None,
                    help="先頭 N 条件だけ処理する（動作確認用）")
    args = ap.parse_args()

    total = 0
    for code in args.freq:
        print("\n{:.2f} MHz".format(config.freq_hz(code) / 1e6))
        total += plot_frequency(code, args.limit)
    print("\nProcessed {} files.".format(total))


if __name__ == "__main__":
    main()
