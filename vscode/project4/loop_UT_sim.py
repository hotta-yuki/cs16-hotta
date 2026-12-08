"""
loop_UT_sim.py — 周波数 x 形状の格子をまとめて回す

    python loop_UT_sim.py --plan            実行計画だけ表示して終わる（GPU 不要）
    python loop_UT_sim.py --stage1          第1段階の 18 条件 x 2 周波数 = 36 条件
    python loop_UT_sim.py                   全格子 64 条件 x 2 周波数 = 128 条件
    python loop_UT_sim.py --freq 1000       10 MHz だけ

計算ずみの条件は飛ばすので、途中で止めても続きから再開できる。
判定に見るフォルダは **周波数ごとに別** (config.existing_dirs)。4.7 MHz の
既存データを見てスキップしてしまわないように。
"""

import argparse
import itertools
import os
import time

import config
from shared import naming


def load_simdata(file_path):
    """
    simdata.csv からパラメータを読み込む。

    形式（project3 と同じ。セクション名の行のあとに値を並べる）:
        f_width
        val1
        val2
        f_pitch
        ...
    """
    params = {"f_width": [], "f_pitch": [], "f_depth": []}

    if not os.path.exists(file_path):
        print("Error: {} not found.".format(file_path))
        return params

    current_key = None
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line in params:
                current_key = line
            elif current_key:
                try:
                    params[current_key].append(float(line))
                except ValueError:
                    print("Warning: Could not parse value '{}' for {}".format(line, current_key))

    return params


def find_existing(code, filename):
    """その条件の CSV がすでにあればパスを返す。無ければ None。"""
    for d in config.existing_dirs(code):
        path = os.path.join(d, filename)
        if os.path.exists(path):
            return path
    return None


def build_jobs(params, freq_codes):
    """
    (freq_code, width, pitch, depth) の一覧を作る。

    Returns
    -------
    todo    : list  これから回す条件
    skipped : list  (条件, 既存ファイルのパス)
    invalid : list  幅 >= ピッチで成立しない条件
    """
    todo, skipped, invalid = [], [], []

    for code in freq_codes:
        for w, p, d in itertools.product(params["f_width"], params["f_pitch"], params["f_depth"]):
            # 幅がピッチ以上だと溝が繋がって周期構造にならない。geometry.isfree() の
            # mn_nf = int((f_pitch - f_width) / mesh_length) が 0 や負になり、
            # 「溝を彫った板」ではなく「薄くなった板」を計算してしまう。
            if w >= p:
                invalid.append((code, w, p, d))
                continue

            filename = naming.sim_csv_name(naming.SIM_SHAPE, p, w, d)
            found = find_existing(code, filename)
            if found:
                skipped.append(((code, w, p, d), found))
            else:
                todo.append((code, w, p, d))

    return todo, skipped, invalid


def print_plan(todo, skipped, invalid, freq_codes):
    """実行計画。回す前に必ずこれを見て、件数と時間を確かめる。"""
    print("=" * 70)
    print("実行計画")
    print("=" * 70)
    for code in freq_codes:
        n_todo = sum(1 for j in todo if j[0] == code)
        n_skip = sum(1 for j, _ in skipped if j[0] == code)
        hours = n_todo * config.MINUTES_PER_RUN / 60
        print("  {:>5.2f} MHz (code {:>4}) : 実行 {:>3} 件 / 計算ずみ {:>3} 件  "
              "約 {:>5.1f} 時間  -> {}".format(
                  config.freq_hz(code) / 1e6, code, n_todo, n_skip, hours,
                  config.sim_out_dir(code)))
    if invalid:
        print("  成立しない条件（幅 >= ピッチ）: {} 件はスキップ".format(len(invalid)))
    total_hours = len(todo) * config.MINUTES_PER_RUN / 60
    print("-" * 70)
    print("  合計 {} 件  約 {:.1f} 時間（1 条件 {} 分で換算）".format(
        len(todo), total_hours, config.MINUTES_PER_RUN))
    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="周波数 x 形状の格子で 2D FDTD を回す")
    parser.add_argument("--plan", action="store_true",
                        help="実行計画だけ表示して終わる（CuPy も GPU も要らない）")
    parser.add_argument("--stage1", action="store_true",
                        help="config.STAGE1 の部分格子だけ回す（1 周波数あたり 18 条件）")
    parser.add_argument("--freq", type=int, nargs="*", default=None, metavar="CODE",
                        help="回す周波数コード。既定は config.RUN_CODES = {}".format(config.RUN_CODES))
    args = parser.parse_args()

    freq_codes = args.freq if args.freq else config.RUN_CODES
    for code in freq_codes:
        config.freq_hz(code)   # 未登録ならここで落ちる

    if args.stage1:
        params = dict(config.STAGE1)
        print("第1段階の部分格子を使う（config.STAGE1）")
    else:
        params = load_simdata(config.SIMDATA_CSV)

    print("Parameters loaded:")
    print("  f_width: {}".format(params["f_width"]))
    print("  f_pitch: {}".format(params["f_pitch"]))
    print("  f_depth: {}".format(params["f_depth"]))
    print("  freq   : {}".format([config.freq_hz(c) / 1e6 for c in freq_codes]))

    todo, skipped, invalid = build_jobs(params, freq_codes)
    print_plan(todo, skipped, invalid, freq_codes)

    if args.plan:
        return

    if not todo:
        print("回すものがない。")
        return

    # CuPy はここで初めて import する。--plan を GPU の無い機械でも使えるように。
    import UT_FlawVariation_Sim

    total = len(todo)
    t0 = time.time()
    for i, (code, w, p, d) in enumerate(todo, start=1):
        elapsed = time.time() - t0
        remain = (elapsed / (i - 1) * (total - i + 1)) if i > 1 else total * config.MINUTES_PER_RUN * 60
        print("\n[{}/{}] {:.2f} MHz  残り約 {:.1f} 時間".format(
            i, total, config.freq_hz(code) / 1e6, remain / 3600))
        UT_FlawVariation_Sim.run_simulation(f_width=w, f_pitch=p, f_depth=d, freq_code=code)

    print("\n完了: {} 件 / {:.1f} 時間".format(total, (time.time() - t0) / 3600))


if __name__ == "__main__":
    main()
