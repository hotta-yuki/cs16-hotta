"""
freq_report.py - 周波数を決めた根拠を数字で出す（GPU 不要）

    python freq_report.py

回す前と、結果を読むときの両方で使う。Notion「他周波数でのシミュレーション」に
貼った表はこのスクリプトの出力そのもの。定数を変えたらここを回し直して、
ドキュメントの数字も入れ替えること。
"""

import sys

import numpy as np

import config

# cp932 のコンソールでも途中で落ちないようにする（表に使う記号が一部 cp932 に無い）
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

PITCHES = [1.25e-3, 1.50e-3, 1.75e-3, 2.00e-3]
DEPTHS = [0.10e-3, 0.125e-3, 0.15e-3, 0.20e-3]
WIDTHS = [0.15e-3, 0.40e-3, 0.60e-3, 0.80e-3]
CODES = [250, 470, 1000]

WIDTH_LEVEL_STEP = 0.25e-3   # 実験の幅水準の間隔 [m]
DEPTH_LEVEL_STEP = 0.05e-3   # 実験の深さ水準の間隔 [m]


def line(ch="-", n=78):
    print(ch * n)


def section(title):
    print()
    line("=")
    print(title)
    line("=")


def report_basic():
    section("1. 基本量")
    print("  cL = {:.1f} m/s   cT = {:.1f} m/s   cR = {:.1f} m/s".format(
        config.cl, config.ct, config.cR))
    print("  nx = {}  nz = {}  dx = {:.4e} m  dt = {:.4e} s".format(
        config.nx, config.nz, config.dx, config.dt))
    print("  ステップ数 = {}  （領域と dt だけで決まる。周波数に依存しない）".format(
        config.total_steps()))
    print()
    print("  {:>8} {:>9} {:>9} {:>8} {:>8} {:>10} {:>16}".format(
        "f[MHz]", "λP[mm]", "λS[mm]", "pt/λS", "N[mm]", "パルス[us]", "帯域[MHz]"))
    for code in CODES:
        f = config.freq_hz(code)
        lp, ls, _ = config.wavelengths(code)
        lo, hi = config.analysis_band(code)
        pulse = config.wn / f * 1e6
        print("  {:>8.2f} {:>9.3f} {:>9.3f} {:>8.0f} {:>8.1f} {:>10.2f} {:>16}".format(
            f / 1e6, lp * 1e3, ls * 1e3,
            config.points_per_shear_wavelength(code),
            config.near_field(code) * 1e3, pulse,
            "{:.2f}-{:.2f}".format(lo / 1e6, hi / 1e6)))
    print()
    print("  pt/λS は 2 次精度スタッガード格子の目安 20 点以上が必要。")
    print("  N は近距離音場限界。底面（きずのある面）は x_length = {:.0f} mm。".format(
        config.x_length * 1e3))


def report_depth_sensitivity():
    section("2. 深さの感度 - 溝底と溝肩の往復行路差 2d の位相")
    print("  2d/λS が 0.5 を跨ぐと打ち消しの点を通るので、深さが応答に一対一で乗る。")
    print()
    header = "  {:>8}".format("f[MHz]") + "".join("{:>12}".format("d={:.3f}".format(d * 1e3)) for d in DEPTHS)
    print(header)
    for code in CODES:
        _, ls, _ = config.wavelengths(code)
        row = "  {:>8.2f}".format(config.freq_hz(code) / 1e6)
        row += "".join("{:>12.2f}".format(2 * d / ls) for d in DEPTHS)
        print(row)
    print()
    print("  深さ水準の間隔 {:.3f} mm に対する λS/4 の一致周波数:".format(DEPTH_LEVEL_STEP * 1e3))
    for d in DEPTHS:
        print("    d = {:.3f} mm -> P: {:.1f} MHz   S: {:.1f} MHz".format(
            d * 1e3, config.cl / (4 * d) / 1e6, config.ct / (4 * d) / 1e6))


def report_width_resolution():
    section("3. 幅の分解能 - λP/2 と実験の幅水準の間隔")
    print("  幅水準の間隔 = {:.2f} mm。λP/2 がこれより粗い周波数では原理的に刻めない。".format(
        WIDTH_LEVEL_STEP * 1e3))
    print()
    for code in CODES:
        lp, _, _ = config.wavelengths(code)
        ratio = (lp / 2) / WIDTH_LEVEL_STEP
        mark = "OK" if ratio <= 1.2 else "粗い"
        print("  {:>6.2f} MHz : λP/2 = {:.3f} mm  （水準間隔の {:.1f} 倍） {}".format(
            config.freq_hz(code) / 1e6, lp / 2 * 1e3, ratio, mark))


def report_orders():
    section("4. 回折次数 - 伝搬できる最大次数（0 なら鏡面反射だけ）")
    print("  垂直入射の格子方程式 sinθ = m λ / p。")
    print()
    for code in CODES:
        print("  {:.2f} MHz".format(config.freq_hz(code) / 1e6))
        for p in PITCHES:
            orders = config.diffraction_orders(code, p)
            angles = []
            for name, c in (("P", config.cl), ("S", config.ct), ("R", config.cR)):
                lam = c / config.freq_hz(code)
                m = orders[name]
                angles.append("{}:{}次{}".format(
                    name, m,
                    "({:.0f}deg)".format(np.degrees(np.arcsin(min(1.0, m * lam / p)))) if m else ""))
            print("    pitch {:.2f} mm -> {}".format(p * 1e3, "  ".join(angles)))
        print()
    print("  カットオフ（1 次が立ち上がる周波数 f = c / p）[MHz]:")
    print("    {:>12} {:>8} {:>8} {:>8}".format("pitch[mm]", "P", "S", "R"))
    for p in PITCHES:
        cut = config.cutoff_frequencies(p)
        print("    {:>12.2f} {:>8.2f} {:>8.2f} {:>8.2f}".format(
            p * 1e3, cut["P"] / 1e6, cut["S"] / 1e6, cut["R"] / 1e6))


def report_sidewall():
    section("5. 側壁反射 - モード変換波が領域の端に届くか")
    print("  底面で 1 次に回折した S 波が側壁（中央から {:.0f} mm）に届いて戻ると、".format(
        config.z_length / 2 * 1e3))
    print("  受信窓の後半に偽の信号が乗る。")
    print("  受信窓 = {:.2f} us（{} ステップ）".format(
        config.total_steps() * config.dt * 1e6, config.total_steps()))
    print()
    half_width = config.z_length / 2
    for code in CODES:
        _, ls, _ = config.wavelengths(code)
        print("  {:.2f} MHz".format(config.freq_hz(code) / 1e6))
        for p in PITCHES:
            if ls / p > 1.0:
                print("    pitch {:.2f} mm -> S の 1 次が立たない".format(p * 1e3))
                continue
            th = np.arcsin(ls / p)
            lateral = config.x_length * np.tan(th)
            t_arrive = (config.x_length / config.cl
                        + config.x_length / np.cos(th) / config.ct)
            warn = "  <-- 受信窓に入る" if (lateral >= half_width * 0.8
                                            or t_arrive <= config.total_steps() * config.dt) else ""
            print("    pitch {:.2f} mm -> {:.1f} deg  横ずれ {:.1f} mm  到達 {:.2f} us{}".format(
                p * 1e3, np.degrees(th), lateral * 1e3, t_arrive * 1e6, warn))
        print()


def report_mesh():
    section("6. メッシュを粗くしてはいけない理由")
    print("  低い周波数では λS あたりの点数に余裕があるので粗くしたくなるが、")
    print("  溝の離散化（geometry.flaw_mesh_counts の int() 切り捨て）が壊れる。")
    print()
    print("  ★現行の 10 um でもすでに公称寸法どおりには刻めていない★")
    print("    幅 0.15 mm は 14 点 = 0.140 mm、深さ 0.125 mm は 12 点 = 0.120 mm。")
    print("    0.15/1e-5 が浮動小数点では 14.999... になるため（nx=1999 と同じ事情）。")
    print("    ファイル名の depth12.5 は公称値であって、計算している形状は 0.120 mm。")
    print("    20 um にするとこのズレがさらに広がる。下の表で両方を比べること。")
    print()
    for mesh in (config.mesh_length, 2 * config.mesh_length):
        print("  mesh = {:.0f} um".format(mesh * 1e6))
        for w in WIDTHS:
            n = int(w / mesh)
            print("    幅 {:.3f} mm -> {:>3} 点 = {:.3f} mm".format(w * 1e3, n, n * mesh * 1e3))
        for d in DEPTHS:
            n = int(d / mesh)
            print("    深さ {:.3f} mm -> {:>3} 点 = {:.3f} mm".format(d * 1e3, n, n * mesh * 1e3))
        print()


def report_plan():
    section("7. 実行の規模")
    n_grid = len(WIDTHS) * len(PITCHES) * len(DEPTHS)
    n_stage1 = (len(config.STAGE1["f_width"]) * len(config.STAGE1["f_pitch"])
                * len(config.STAGE1["f_depth"]))
    per = config.MINUTES_PER_RUN
    print("  1 条件 {} 分".format(per))
    print("  第1段階 : {} 条件 x {} 周波数 = {:>3} 件  約 {:.1f} 時間".format(
        n_stage1, len(config.RUN_CODES), n_stage1 * len(config.RUN_CODES),
        n_stage1 * len(config.RUN_CODES) * per / 60))
    print("  全格子   : {} 条件 x {} 周波数 = {:>3} 件  約 {:.1f} 時間".format(
        n_grid, len(config.RUN_CODES), n_grid * len(config.RUN_CODES),
        n_grid * len(config.RUN_CODES) * per / 60))


def main():
    report_basic()
    report_depth_sensitivity()
    report_width_resolution()
    report_orders()
    report_sidewall()
    report_mesh()
    report_plan()
    print()


if __name__ == "__main__":
    main()
