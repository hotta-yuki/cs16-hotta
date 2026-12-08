"""
test_config_matches_project3.py — project3 と定数が一致しているか確かめる

project4 は送信周波数と出力先だけを変えたフォーク。材料・メッシュ・探触子・
時間刻みが 1 つでもズレると、4.7 MHz の既存 64 条件と比較できなくなる。
**config.py を触ったら必ずこれを実行すること。** CuPy も GPU も要らない。

    python test_config_matches_project3.py
"""

import importlib.util
import sys

import config
from shared import PROJECT3_DIR

# project3 の config を「config3」という別名で明示的に読む。
# ふつうに import config と書くと project4 側の config.py が当たってしまう。
_spec = importlib.util.spec_from_file_location("config3", PROJECT3_DIR + "/config.py")
config3 = importlib.util.module_from_spec(_spec)
sys.modules["config3"] = config3
_spec.loader.exec_module(config3)


# 一致していなければならない定数
SHARED_CONSTANTS = [
    "x_length", "z_length", "mesh_length", "nx", "nz", "dx", "dz",
    "rho", "E", "G", "V", "cl", "ct", "c11", "c13", "c55",
    "dt", "wn", "probe_d",
    # project3 の signal_utils.py がこちらの config から読む値。
    # ズレると補間・切り出し・FFT の条件が既存データと変わる。
    "fft_N", "exp_dt", "thin", "thick", "left", "right", "search_offset",
]


def main():
    failures = []

    for name in SHARED_CONSTANTS:
        mine = getattr(config, name)
        theirs = getattr(config3, name)
        if mine != theirs:
            failures.append("  {}: project4={!r}  project3={!r}".format(name, mine, theirs))

    # 4.7 MHz を指定したときは project3 とまったく同じ送信波になること
    import numpy as np

    sys.path.append(PROJECT3_DIR)
    base = config.source_wave(config.BASE_CODE)
    # project3 の make_source_wave は UT_FlawVariation_Sim 側にあり CuPy を import して
    # しまうので、ここでは式を直接たどって同じものを作る（config3 の定数だけを使う）。
    n3 = int(config3.wn * config3.steps_per_period)
    theirs = np.zeros(n3)
    for ms in range(n3):
        env = (1 - np.cos(2 * np.pi * config3.f_freq * config3.dt * ms / config3.wn)) / 2
        theirs[ms] = env * np.sin(2 * np.pi * config3.f_freq * config3.dt * ms)

    if len(base) != len(theirs):
        failures.append("  送信波の長さ: project4={}  project3={}".format(len(base), len(theirs)))
    elif not np.allclose(base, theirs, rtol=0, atol=0):
        failures.append("  送信波の値が一致しない（最大差 {:.3e}）".format(
            float(np.max(np.abs(base - theirs)))))

    # 周波数コードの往復
    for code, f_hz in config.FREQS.items():
        if config.freq_code(f_hz) != code:
            failures.append("  freq_code({}) = {} （{} のはず）".format(
                f_hz, config.freq_code(f_hz), code))

    # 新しい周波数の出力先が 4.7 MHz と混ざっていないこと
    base_dirs = set(config.existing_dirs(config.BASE_CODE))
    for code in config.RUN_CODES:
        if code == config.BASE_CODE:
            continue
        overlap = base_dirs & set(config.existing_dirs(code))
        if overlap:
            failures.append("  周波数 {} の参照先が 4.7 MHz と重なっている: {}".format(code, overlap))

    if failures:
        print("NG — project3 と食い違っている:")
        print("\n".join(failures))
        return 1

    print("OK — 定数・送信波・出力先はすべて project3 と整合している")
    print("   nx={} nz={} dx={:.6e} dt={:.6e} steps={}".format(
        config.nx, config.nz, config.dx, config.dt, config.total_steps()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
