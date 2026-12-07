"""予備の学習点（set = reserve）を設計の箱全体に LHS で振り、design.csv に追記する。

    python vscode/surrogate/add_reserve.py --dry-run
    python vscode/surrogate/add_reserve.py              # 200 点を追記
    python vscode/surrogate/run_design.py --set reserve

    # 2 回目（2026-12-07）。別の set 名・phase・seed で同じ箱にもう 200 点
    python vscode/surrogate/add_reserve.py --tag reserve2 --phase 10 --seed 20261207
    python vscode/surrogate/run_design.py --set reserve2

なぜ足すか（2026-12-06）
----------------------
ユーザーの依頼で「保険として」FDTD を多めに回しておく。使い道は未定（GPR の学習点の追加、
追加のテスト、逆推定の検証用の観測など）。どれに使っても困らないよう、学習と同じ設計の箱
（p 1.10-2.20, w 0.10-0.50, d 0.02-0.32 mm）全体で LHS を振る。

- 既存の全条件・計算済みの出力とは重ならない（add_test_spec.py と同じ除外）
- order は farthest-point 順なので、どこで止めても先頭 k 点がその点数なりに一様
- phase は 8（既存の最大は reuse の 9 だが reuse は計算しないので実害なし）
"""

import argparse
import csv
import os
import sys

import numpy as np
from scipy.stats import qmc

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from add_test_spec import KEYS, lhs_in_box  # noqa: E402
from design_space import BOX_CELLS, make_condition, realized_mm, rms_um  # noqa: E402
from make_lhs_design import existing_conditions  # noqa: E402
from order_design import farthest_point_order  # noqa: E402

TAG = "reserve"
PHASE = 8
N = 200
SEED = 20261206
MINUTES_PER_RUN = 8.4   # 溝ありの実測（sim-run-time）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--design", default=os.path.join(HERE, "design.csv"))
    ap.add_argument("--n", type=int, default=N)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--tag", default=TAG, help="design.csv の set 名")
    ap.add_argument("--phase", type=int, default=PHASE)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.design, encoding="utf-8")))
    if any(r["set"] == args.tag for r in rows):
        raise SystemExit(f"中止: {args.tag} の行が既にある（二重に追記しない）")
    if any(int(r["phase"]) == args.phase and r["set"] != args.tag for r in rows):
        raise SystemExit(f"中止: phase {args.phase} は別の set が使っている")
    fields = list(rows[0].keys())

    box = [BOX_CELLS[k] for k in KEYS]
    used = {tuple(int(r[k + "_cells"]) for k in KEYS) for r in rows if r[KEYS[0] + "_cells"]} \
        | existing_conditions()

    new, seen, attempt = [], set(used), 0
    while len(new) < args.n and attempt < 50:
        for cond in lhs_in_box(args.n if attempt == 0 else args.n - len(new), args.seed + attempt * 1000, box):
            if cond not in seen and len(new) < args.n:
                seen.add(cond)
                new.append(cond)
        attempt += 1

    add = []
    for c_p, c_w, c_d in new:
        p_m, w_m, d_m = make_condition(c_p, c_w, c_d)
        add.append({
            "set": args.tag, "shape": "Kukei", "label": "",
            "pitch_mm": realized_mm(c_p), "width_mm": realized_mm(c_w), "depth_mm": realized_mm(c_d),
            "pitch_cells": c_p, "width_cells": c_w, "depth_cells": c_d,
            "duty": round(c_w / c_p, 6), "rms_um": round(rms_um(c_p, c_w, c_d), 4),
            "pitch_m": repr(p_m), "width_m": repr(w_m), "depth_m": repr(d_m),
            "done": 0, "order": 0, "phase": args.phase,
        })
    for rank, idx in enumerate(farthest_point_order(add)):
        add[idx]["order"] = rank

    x = np.array([[r[k + "_cells"] for k in KEYS] for r in add], float)
    lo, hi = np.array(box, float).T
    u = (x - lo) / (hi - lo)
    print("設計の箱 [cells]: " + ", ".join(f"{k} {a}-{b}" for k, (a, b) in zip(KEYS, box)))
    print(f"{args.tag}: {len(add)} 点（seed {args.seed}、継ぎ足し {attempt - 1} 回）  discrepancy {qmc.discrepancy(u):.5f}")
    for k, col in zip(KEYS, x.T):
        print(f"  {k:5s} {col.min() / 100:.2f}-{col.max() / 100:.2f} mm  水準数 {len(set(col))}")
    print(f"計算時間の見積り: {len(add) * MINUTES_PER_RUN / 60:.1f} 時間（{MINUTES_PER_RUN} 分/件）")
    if args.dry_run:
        return
    with open(args.design, "a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=fields).writerows([{k: r.get(k, "") for k in fields} for r in add])
    print(f"追記: {args.design}")


if __name__ == "__main__":
    main()
