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
input_dirs = [dp.sim_csv_dir(), dp.sim_dir()]
output_dir = dp.resolve('plots/comparison_plots', must_exist=False)
os.makedirs(output_dir, exist_ok=True)

# 比較対象のCSVファイルを取得（ソートして順番を固定）
# 命名規則は AGENTS.md 7章。改名前の旧命名（sim_*.csv）も拾えるようにしておく。
# sim_csv/ と sim/ には同名・同内容のファイルが16件あるため、名前で重複を除く。
_found = {}
for _dir in input_dirs:
    for _pat in (f'{SIM_SHAPE.lower()}_cupy_*.csv', 'sim_*.csv'):
        for _path in glob.glob(os.path.join(_dir, _pat)):
            _found.setdefault(os.path.basename(_path), _path)
csv_files = [_found[k] for k in sorted(_found)]

if not csv_files:
    print(f"No simulation CSV files found in {input_dirs}")
    sys.exit()

# 初期パルスを避けるための検索開始オフセット
search_offset = 8000

# FFTのプロット範囲
fft_freq_min = 2000000
fft_freq_max = 10000000

# プロットの初期化
fig_wave, ax_wave = plt.subplots(figsize=(12, 6))
fig_fft, ax_fft = plt.subplots(figsize=(12, 6))

print(f"Found {len(csv_files)} files. Starting comparison plotting...")

for csv_file in csv_files:
    try:
        # ファイル名からラベルを作成
        # 例: kukei_cupy_pitch125_width15_depth20.csv -> pitch125_width15_depth20
        label = os.path.basename(csv_file).replace('.csv', '')
        for prefix in (f'{SIM_SHAPE.lower()}_cupy_', 'sim_'):
            if label.startswith(prefix):
                label = label[len(prefix):]
                break
        
        df = pd.read_csv(csv_file, header=None)
        waveform = df.iloc[:, 0].values
        
        # kiritori2 を用いたカット
        # sourse_new_2 の定数 (left, right) を使用
        # ★ FFT の周波数軸も kiritori2 の left/right も exp_dt 刻みを前提にしている。
        # シミュレーションの生データは dt = 0.713 ns 刻みなので、先に実験の
        # サンプリング間隔へ補間しておく。これを飛ばして make_fftdata に exp_dt を
        # 渡すと、周波数軸が dt/exp_dt = 1.4257 倍に伸びる。
        # 順序は sourse_new_2.select_pitch_and_image() と同じ：補間 → 切り出し → FFT。
        waveform = sn2.interpolate_sim_one(waveform)

        sliced_waveform = sn2.kiritori2(waveform[search_offset:], sn2.left, sn2.right)
            
        # 波形のプロット（重ね書き）
        # 切り出し窓の先頭を 0 とした相対時刻 [us]。kiritori2 はピーク中心で
        # 切るので絶対時刻は復元できない。
        x_axis = np.arange(len(sliced_waveform)) * sn2.exp_dt * 1e6
        ax_wave.plot(x_axis, sliced_waveform, label=label, alpha=0.7, linewidth=1)
        
        # FFTの計算とプロット（重ね書き）
        fft_amp, freq = sn2.make_fftdata(sliced_waveform, sn2.exp_dt)
        ax_fft.plot(freq, fft_amp, label=label, alpha=0.7, linewidth=1)
        
    except Exception as e:
        print(f"Error processing {csv_file}: {e}")

# 波形プロットの整形
ax_wave.set_title("Waveform Comparison")
ax_wave.set_xlabel("Time [us] (from cut start)")
ax_wave.set_ylabel("Amplitude")
ax_wave.grid(True)
# 凡例が多い場合は外側に配置
ax_wave.legend(bbox_to_anchor=(1.05, 1), loc='upper left', fontsize='x-small', ncol=2 if len(csv_files) > 15 else 1)
fig_wave.tight_layout()
fig_wave.savefig(os.path.join(output_dir, 'comparison_waveform.png'))

# FFTプロットの整形
ax_fft.set_title("FFT Comparison")
ax_fft.set_xlabel("Frequency [Hz]")
ax_fft.set_ylabel("Magnitude")
ax_fft.set_xlim(fft_freq_min, fft_freq_max)
ax_fft.grid(True)
ax_fft.legend(bbox_to_anchor=(1.05, 1), loc='upper left', fontsize='x-small', ncol=2 if len(csv_files) > 15 else 1)
fig_fft.tight_layout()
fig_fft.savefig(os.path.join(output_dir, 'comparison_fft.png'))

plt.close('all')
print(f"Comparison completed. Plots saved to: {output_dir}")
