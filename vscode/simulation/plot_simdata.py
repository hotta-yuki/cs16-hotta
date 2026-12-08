import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import glob
import os
import sys

# sourse_new_2のインポート
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import sourse_new_2 as sn2
import data_paths as dp
from naming import SIM_SHAPE

# 入力は data_paths に解決させる。本体リポジトリ内の作業コピー（tmp_output/）と
# 隣の lab-data/ のどちらに在っても拾える。詳細は AGENTS.md 11章。
# 直書きの相対パスにしてはいけない。出力先ディレクトリ名は同期の都合で変わる。
input_dirs = [dp.sim_csv_dir(), dp.sim_dir()]
output_dir_waveform = dp.resolve("plots/plots_simulation_waveform", must_exist=False)
output_dir_fft = dp.resolve("plots/plots_simulation_fft", must_exist=False)

os.makedirs(output_dir_waveform, exist_ok=True)
os.makedirs(output_dir_fft, exist_ok=True)

# 命名規則は AGENTS.md 7章。改名前の旧命名（sim_*.csv）も拾えるようにしておく。
# sim_csv/ と sim/ には同名・同内容のファイルが16件あるため、名前で重複を除く。
_found = {}
for _dir in input_dirs:
    for _pat in (f'{SIM_SHAPE.lower()}_cupy_*.csv', 'sim_*.csv'):
        for _path in glob.glob(os.path.join(_dir, _pat)):
            _found.setdefault(os.path.basename(_path), _path)
csv_files = [_found[k] for k in sorted(_found)]

# 初期パルスを避けるための検索開始オフセット。
# 補間後（exp_dt 刻み）の点数なので 8000 点 = 4.0 us。底面エコー（往復 6.98 us）より前。
search_offset = 8000

# FFTのプロット範囲（2MHzから8MHz）
fft_freq_min = 2000000
fft_freq_max = 8000000

# 縦軸の固定範囲
waveform_ylim_min = -1.5
waveform_ylim_max = 1.5
fft_ylim_min = 0
fft_ylim_max = 0.06

for csv_file in csv_files:
    try:
        df = pd.read_csv(csv_file, header=None)
        waveform = df.iloc[:, 0].values

        # ★ FFT の周波数軸も kiritori2 の left/right も exp_dt 刻みを前提にしている。
        # シミュレーションの生データは dt = 0.713 ns 刻みなので、先に実験の
        # サンプリング間隔へ補間しておく。これを飛ばして make_fftdata に exp_dt を
        # 渡すと、周波数軸が dt/exp_dt = 1.4257 倍に伸びる（真の 4.62 MHz が
        # 6.59 MHz の位置に描かれる）。
        # 順序は sourse_new_2.select_pitch_and_image() と同じ：補間 → 切り出し → FFT。
        waveform = sn2.interpolate_sim_one(waveform)

        # kiritori2 を用いたカット
        # sourse_new_2 の定数 (left, right) を使用
        sliced_waveform = sn2.kiritori2(waveform[search_offset:], sn2.left, sn2.right)

        # 波形のプロット（時間対電圧）
        plt.figure(figsize=(8, 4))
        # 切り出し窓の先頭を 0 とした相対時刻。kiritori2 はピーク中心で切るので
        # 絶対時刻は復元できない。
        x_axis = np.arange(len(sliced_waveform)) * sn2.exp_dt * 1e6
        plt.plot(x_axis, sliced_waveform)
        plt.title(f"{os.path.basename(csv_file)} - Waveform")
        plt.xlabel('Time [us] (from cut start)')
        plt.ylabel('Amplitude')
        plt.ylim(waveform_ylim_min, waveform_ylim_max)
        plt.grid(True)

        waveform_output_filename = os.path.basename(csv_file).replace('.csv', '_waveform.png')
        plt.tight_layout()
        plt.savefig(os.path.join(output_dir_waveform, waveform_output_filename))
        plt.close()

        # FFTのプロット
        plt.figure(figsize=(8, 4))
        fft_amp, freq = sn2.make_fftdata(sliced_waveform, sn2.exp_dt)
        plt.plot(freq, fft_amp)
        plt.title(f"{os.path.basename(csv_file)} - FFT")
        plt.xlabel('Frequency [Hz]')
        plt.ylabel('Magnitude')
        plt.xlim(fft_freq_min, fft_freq_max)
        plt.ylim(fft_ylim_min, fft_ylim_max)
        plt.grid(True)

        fft_output_filename = os.path.basename(csv_file).replace('.csv', '_fft.png')
        plt.tight_layout()
        plt.savefig(os.path.join(output_dir_fft, fft_output_filename))
        plt.close()

    except Exception as e:
        print(f"Error processing {csv_file}: {e}")

print(f"Processed {len(csv_files)} files. Waveform plots saved to {output_dir_waveform}. FFT plots saved to {output_dir_fft}.")
