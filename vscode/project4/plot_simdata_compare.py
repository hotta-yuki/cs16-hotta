"""
plot_simdata_compare.py — 条件を重ね書きして比較する（多周波数版）

`vscode/simulation/plot_simdata_compare.py` の写し。処理の順序
（補間 → 切り出し → FFT）も使う関数も元のまま。比較を 2 種類に分けた。

**(A) 周波数ごとの比較** — pitch / width / depth の掃引それぞれを重ね書きする。
出力は周波数ごとのフォルダ:

    tmp_output/plots_f250/compare/pitch_sweep_waveform.png
                                 /pitch_sweep_fft.png
                                 /width_sweep_*.png
                                 /depth_sweep_*.png

元のスクリプトはフォルダ内の CSV を**全部**重ねていた。64 条件だと凡例が
64 行になって読めないので、軸ごとの掃引に分けて 4 本ずつにしてある
（他の 2 軸は基準値で固定。`--all` を付ければ元どおり全部重ねる）。

**(B) 周波数をまたぐ比較** — 同じ条件を 2.5 / 4.7 / 10 MHz で並べる。
1 つの周波数に属さない図なので別フォルダ:

    tmp_output/plots_freq_compare/<axis>_sweep_by_freq_waveform.png   周波数ごとに1枚ずつ並べる
                                 /reference_condition_waveform.png   同一条件を3周波数で重ね書き
                                 /(同名の _fft.png)

使い方:
    python plot_simdata_compare.py                  (A) と (B) の両方
    python plot_simdata_compare.py --only per-freq  (A) だけ
    python plot_simdata_compare.py --only cross     (B) だけ
    python plot_simdata_compare.py --all            (A) を元どおり全条件の重ね書きにする
"""

import argparse
import glob
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import config
from plot_simdata import SIM_SHAPE, process_one
from shared import naming

# ---------------------------------------------------------------- 配色
# dataviz の既定パレット。validate_palette.js で検証ずみ。
#   掃引の 4 水準は**順序のある量**なので青の単一色相ランプ（薄→濃）
#   周波数の 3 系列はカテゴリの先頭 3 スロット（--pairs all で PASS）
RAMP_BLUE = ["#86b6ef", "#3987e5", "#256abf", "#0d366b"]
CAT = {250: "#2a78d6", 470: "#eb6834", 1000: "#1baf7a"}

PITCHES = [1.25e-3, 1.50e-3, 1.75e-3, 2.00e-3]
WIDTHS = [0.15e-3, 0.40e-3, 0.60e-3, 0.80e-3]
DEPTHS = [0.10e-3, 0.125e-3, 0.15e-3, 0.20e-3]

# 掃引していない軸を固定する値
REF = {"pitch": 2.00e-3, "width": 0.40e-3, "depth": 0.20e-3}

# 軸名 -> (水準, ラベルの書式, その軸を動かしたときの条件の作り方)
SWEEPS = {
    "pitch": (PITCHES, "p = {:.2f} mm", lambda v: (v, REF["width"], REF["depth"])),
    "width": (WIDTHS, "w = {:.2f} mm", lambda v: (REF["pitch"], v, REF["depth"])),
    "depth": (DEPTHS, "d = {:.3f} mm", lambda v: (REF["pitch"], REF["width"], v)),
}


def sweep_title(axis):
    """掃引の図に付ける「何を固定したか」の説明。"""
    fixed = [k for k in ("pitch", "width", "depth") if k != axis]
    return ", ".join("{} {:.2f} mm".format(k, REF[k] * 1e3) for k in fixed)


def csv_for(code, pitch, width, depth):
    """その条件の CSV を config.existing_dirs() から探す。"""
    filename = naming.sim_csv_name(SIM_SHAPE, pitch, width, depth)
    for d in config.existing_dirs(code):
        path = os.path.join(d, filename)
        if os.path.exists(path):
            return path
    return None


def load_sweep(code, axis):
    """
    掃引 1 本ぶんを読む。

    Returns
    -------
    list of (ラベル, 切り出し波形, スペクトル, 周波数軸)  読めなかった水準は飛ばす
    """
    levels, fmt, pick = SWEEPS[axis]
    out = []
    for v in levels:
        path = csv_for(code, *pick(v))
        if path is None:
            continue
        try:
            sliced, amp, freq = process_one(path)
        except Exception as e:
            print("    Error processing {}: {}".format(os.path.basename(path), e))
            continue
        out.append((fmt.format(v * 1e3), sliced, amp, freq))
    return out


def style(ax, xlabel, ylabel, title):
    ax.set_title(title, fontsize=11, loc="left")
    ax.set_xlabel(xlabel, fontsize=10)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.grid(True, color="#d8d7d2", linewidth=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def save(fig, out_dir, name):
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, name)
    fig.savefig(path, dpi=130, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("    saved: {}".format(os.path.join(os.path.basename(out_dir), name)))


# ================================================================ (A) 周波数ごと
def compare_within_frequency(code):
    """その周波数の中で、pitch / width / depth の掃引を重ね書きする。"""
    f_mhz = config.freq_hz(code) / 1e6
    band = config.analysis_band(code)
    out_dir = os.path.join(config.TMP_OUTPUT_DIR, "plots_f{}".format(code), "compare")

    for axis in ("pitch", "width", "depth"):
        data = load_sweep(code, axis)
        if not data:
            print("    {} 掃引: 条件が読めない".format(axis))
            continue

        # --- 波形 ---
        fig, ax = plt.subplots(figsize=(9, 4.5))
        for i, (label, sliced, _, _) in enumerate(data):
            # 切り出し窓の先頭を 0 とした相対時刻。kiritori2 はピーク中心で切るので
            # 絶対時刻は復元できない。
            x = np.arange(len(sliced)) * config.exp_dt * 1e6
            ax.plot(x, sliced, label=label, color=RAMP_BLUE[i % len(RAMP_BLUE)],
                    linewidth=1.3)
        style(ax, "Time [us] (from cut start)", "Amplitude",
              "{:.2f} MHz   {} sweep   ({} fixed)".format(f_mhz, axis, sweep_title(axis)))
        ax.legend(frameon=False, fontsize=9, ncol=len(data),
                  loc="upper center", bbox_to_anchor=(0.5, -0.17))
        save(fig, out_dir, "{}_sweep_waveform.png".format(axis))

        # --- FFT ---
        fig, ax = plt.subplots(figsize=(9, 4.5))
        for i, (label, _, amp, freq) in enumerate(data):
            ax.plot(freq, amp, label=label, color=RAMP_BLUE[i % len(RAMP_BLUE)],
                    linewidth=1.3)
        ax.set_xlim(band[0], band[1])
        style(ax, "Frequency [Hz]", "Magnitude",
              "{:.2f} MHz   {} sweep   ({} fixed)".format(f_mhz, axis, sweep_title(axis)))
        ax.legend(frameon=False, fontsize=9, ncol=len(data),
                  loc="upper center", bbox_to_anchor=(0.5, -0.17))
        save(fig, out_dir, "{}_sweep_fft.png".format(axis))


def compare_all_in_one(code):
    """元のスクリプトと同じ挙動。フォルダ内の CSV を全部 1 枚に重ねる。"""
    f_mhz = config.freq_hz(code) / 1e6
    band = config.analysis_band(code)
    out_dir = os.path.join(config.TMP_OUTPUT_DIR, "plots_f{}".format(code), "compare")

    found = {}
    for d in config.existing_dirs(code):
        for pat in ("{}_cupy_*.csv".format(SIM_SHAPE.lower()), "sim_*.csv"):
            for path in glob.glob(os.path.join(d, pat)):
                found.setdefault(os.path.basename(path), path)
    csv_files = [found[k] for k in sorted(found)]
    if not csv_files:
        return

    fig_w, ax_w = plt.subplots(figsize=(12, 6))
    fig_f, ax_f = plt.subplots(figsize=(12, 6))
    for csv_file in csv_files:
        label = os.path.basename(csv_file).replace(".csv", "")
        for prefix in ("{}_cupy_".format(SIM_SHAPE.lower()), "sim_"):
            if label.startswith(prefix):
                label = label[len(prefix):]
                break
        try:
            sliced, amp, freq = process_one(csv_file)
        except Exception as e:
            print("    Error processing {}: {}".format(os.path.basename(csv_file), e))
            continue
        x = np.arange(len(sliced)) * config.exp_dt * 1e6
        ax_w.plot(x, sliced, label=label, alpha=0.7, linewidth=1)
        ax_f.plot(freq, amp, label=label, alpha=0.7, linewidth=1)

    ncol = 2 if len(csv_files) > 15 else 1
    style(ax_w, "Time [us] (from cut start)", "Amplitude",
          "{:.2f} MHz   Waveform Comparison ({} conditions)".format(f_mhz, len(csv_files)))
    ax_w.legend(bbox_to_anchor=(1.02, 1), loc="upper left", fontsize="x-small", ncol=ncol)
    save(fig_w, out_dir, "comparison_waveform.png")

    ax_f.set_xlim(band[0], band[1])
    style(ax_f, "Frequency [Hz]", "Magnitude",
          "{:.2f} MHz   FFT Comparison ({} conditions)".format(f_mhz, len(csv_files)))
    ax_f.legend(bbox_to_anchor=(1.02, 1), loc="upper left", fontsize="x-small", ncol=ncol)
    save(fig_f, out_dir, "comparison_fft.png")


# ================================================================ (B) 周波数をまたぐ
def compare_across_frequencies(codes):
    """
    同じ条件を周波数で比べる。2 種類作る。

    1. 掃引ごとに、周波数を横に並べた図（同じ掃引が周波数でどう変わるか）
    2. 基準条件 1 つを 3 周波数で重ね書きした図（パルス長と帯域の違いがそのまま見える）
    """
    out_dir = os.path.join(config.TMP_OUTPUT_DIR, "plots_freq_compare")

    # --- 1. 掃引 x 周波数のパネル ---
    for axis in ("pitch", "width", "depth"):
        per_code = {c: load_sweep(c, axis) for c in codes}
        per_code = {c: v for c, v in per_code.items() if v}
        if not per_code:
            continue
        order = [c for c in codes if c in per_code]

        for kind in ("waveform", "fft"):
            fig, axs = plt.subplots(1, len(order), figsize=(5.2 * len(order), 4.4),
                                    squeeze=False)
            for ax, code in zip(axs[0], order):
                band = config.analysis_band(code)
                for i, (label, sliced, amp, freq) in enumerate(per_code[code]):
                    col = RAMP_BLUE[i % len(RAMP_BLUE)]
                    if kind == "waveform":
                        x = np.arange(len(sliced)) * config.exp_dt * 1e6
                        ax.plot(x, sliced, label=label, color=col, linewidth=1.3)
                    else:
                        ax.plot(freq / 1e6, amp, label=label, color=col, linewidth=1.3)
                if kind == "fft":
                    ax.set_xlim(band[0] / 1e6, band[1] / 1e6)
                style(ax,
                      "Time [us] (from cut start)" if kind == "waveform" else "Frequency [MHz]",
                      "Amplitude" if kind == "waveform" else "Magnitude",
                      "{:.2f} MHz".format(config.freq_hz(code) / 1e6))
                # ncol は水準の数にする。2 にすると matplotlib が列優先で詰めるため
                # 凡例が 0.100 / 0.150 の次に 0.125 / 0.200 と並び、順序ランプの
                # 意味が読めなくなる。
                ax.legend(frameon=False, fontsize=8.5, ncol=len(per_code[code]),
                          loc="upper center", bbox_to_anchor=(0.5, -0.18))
            # 縦軸は周波数ごとに違う（振幅の絶対値が周波数で変わるため）。
            # 読むときは軸の値を見ること。
            fig.suptitle("{} sweep across frequencies   ({} fixed)".format(
                axis, sweep_title(axis)), fontsize=12, x=0.01, ha="left")
            fig.tight_layout(rect=(0, 0, 1, 0.94))
            save(fig, out_dir, "{}_sweep_by_freq_{}.png".format(axis, kind))

    # --- 2. 基準条件を 3 周波数で重ね書き ---
    cond = (REF["pitch"], REF["width"], REF["depth"])
    loaded = []
    for code in codes:
        path = csv_for(code, *cond)
        if path is None:
            continue
        try:
            loaded.append((code,) + process_one(path))
        except Exception as e:
            print("    Error processing {}: {}".format(os.path.basename(path), e))
    if not loaded:
        return

    title = "pitch {:.2f} mm, width {:.2f} mm, depth {:.2f} mm".format(
        cond[0] * 1e3, cond[1] * 1e3, cond[2] * 1e3)

    fig, ax = plt.subplots(figsize=(9, 4.5))
    for code, sliced, _, _ in loaded:
        x = np.arange(len(sliced)) * config.exp_dt * 1e6
        ax.plot(x, sliced, color=CAT[code], linewidth=1.4,
                label="{:.2f} MHz".format(config.freq_hz(code) / 1e6))
    style(ax, "Time [us] (from cut start)", "Amplitude",
          "Same condition at three frequencies   ({})".format(title))
    ax.legend(frameon=False, fontsize=9, ncol=len(loaded),
              loc="upper center", bbox_to_anchor=(0.5, -0.17))
    save(fig, out_dir, "reference_condition_waveform.png")

    fig, ax = plt.subplots(figsize=(9, 4.5))
    for code, _, amp, freq in loaded:
        ax.plot(freq / 1e6, amp, color=CAT[code], linewidth=1.4,
                label="{:.2f} MHz".format(config.freq_hz(code) / 1e6))
    ax.set_xlim(0, max(config.analysis_band(c)[1] for c, _, _, _ in loaded) / 1e6)
    style(ax, "Frequency [MHz]", "Magnitude",
          "Same condition at three frequencies   ({})".format(title))
    ax.legend(frameon=False, fontsize=9, ncol=len(loaded),
              loc="upper center", bbox_to_anchor=(0.5, -0.17))
    save(fig, out_dir, "reference_condition_fft.png")


def main():
    ap = argparse.ArgumentParser(description="条件を重ね書きして比較する（多周波数版）")
    ap.add_argument("--freq", type=int, nargs="*", default=[250, 470, 1000], metavar="CODE")
    ap.add_argument("--only", choices=("per-freq", "cross"), default=None,
                    help="片方だけ作る。既定は両方")
    ap.add_argument("--all", action="store_true",
                    help="(A) を元どおり全条件の重ね書きにする")
    args = ap.parse_args()

    if args.only != "cross":
        for code in args.freq:
            print("\n(A) {:.2f} MHz".format(config.freq_hz(code) / 1e6))
            if args.all:
                compare_all_in_one(code)
            else:
                compare_within_frequency(code)

    if args.only != "per-freq":
        print("\n(B) 周波数をまたぐ比較")
        compare_across_frequencies(args.freq)


if __name__ == "__main__":
    main()
