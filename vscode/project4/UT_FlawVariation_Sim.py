##########################################################################
#  多周波数版 2D FDTD — 送信周波数を引数で受け取る
#
#  FDTD の時間発展は project3_2026_09_17/UT_FlawVariation_Sim.py と同一。
#  変えたのは次の 2 点だけ:
#      1. 送信バーストを config.source_wave(freq_code) から作る
#      2. 出力先を config.sim_out_dir(freq_code) にする（周波数ごとのフォルダ）
#  きずの形状は project3 の geometry.py をそのまま使う（shared.py 経由）。
##########################################################################

import os

import numpy as np
import cupy as cp

import config
from shared import geometry, naming


def run_simulation(f_width, f_pitch, f_depth, freq_code):
    """
    1 条件を走らせ、探触子位置の波形 CSV を書き出す。

    Parameters
    ----------
    f_width, f_pitch, f_depth : float
        溝の幅・ピッチ・深さ [m]。
    freq_code : int
        送信周波数のコード（config.FREQS のキー）。250 = 2.5 MHz、1000 = 10 MHz。
        **既定値は置かない。** 周波数を書き忘れたまま回して、どの周波数の結果か
        分からない CSV ができるのが一番まずい。

    Returns
    -------
    str  書き出した CSV のパス
    """
    f_hz = config.freq_hz(freq_code)
    print("Running simulation: freq={:.2f} MHz, pitch={}, depth={}, width={}".format(
        f_hz / 1e6, f_pitch, f_depth, f_width))

    nx, nz = config.nx, config.nz
    dt, dx, dz = config.dt, config.dx, config.dz
    rho = config.rho
    c11, c13, c55 = config.c11, config.c13, config.c55
    mesh_length = config.mesh_length

    wave4 = config.source_wave(freq_code)
    sz_l, sz_r = config.probe_range()
    t_max = config.total_steps()

    # きずの深さの離散点数と、各きずが占める z 範囲
    _, _, _, mn_d = geometry.flaw_mesh_counts(f_width, f_pitch, f_depth, mesh_length)

    # ★このループ内の応力ゼロ化は、昔から isfree とは違う領域長で本数を数えていた
    #   （ループ = z_length、isfree = nz * mesh_length）。pitch 1.25mm では
    #   ループのほうが 1 本多い。既存の出力 CSV と同じ結果を保つため、
    #   ここでもその昔の数え方をそのまま渡す。
    #   詳しくは project3 の geometry.groove_ranges の domain_length の説明を読むこと。
    grooves = geometry.groove_ranges(nz, f_width, f_pitch, mesh_length,
                                     domain_length=config.z_length)

    #  =======FDTD本体=======
    # 　T1,T3は垂直応力 T5はせん断応力　Ux,Uzは固体粒子速度
    T1 = cp.zeros((nx + 1, nz), dtype=float)
    T3 = cp.zeros((nx + 1, nz), dtype=float)
    T5 = cp.zeros((nx, nz + 1), dtype=float)
    Ux = cp.zeros((nx, nz), dtype=float)
    Uz = cp.zeros((nx + 1, nz + 1), dtype=float)

    dtx = dt / dx
    dtz = dt / dz

    wave = np.zeros(t_max)
    T13_isfree, T5_isfree = geometry.isfree(nx, nz, f_width, f_pitch, f_depth, mesh_length)
    Ux_free_count, Uz_free_count = geometry.around_free(T13_isfree, T5_isfree, nx, nz)

    # cupy用に変換
    Ux_free_count_cp = cp.asarray(Ux_free_count)
    Uz_free_count_cp = cp.asarray(Uz_free_count)

    def zero_stress_in_grooves():
        """きず部分の応力境界条件。時間ループ内で 2 回使う。"""
        for start, end in grooves:
            T5[nx - mn_d:nx, start:end] = 0
            T1[nx - mn_d:nx + 1, start:end - 1] = 0
            T3[nx - mn_d:nx + 1, start:end - 1] = 0

    def update_uz_boundary():
        """横粒子速度の境界条件。時間ループ内で 3 回使う。"""
        Uz[1:nx, 0] = Uz[1:nx, 0] - (4 / rho) * dtx * (T3[1:nx, 0])
        Uz[1:nx, nz] = Uz[1:nx, nz] - (4 / rho) * dtx * (-1 * T3[1:nx, nz - 1])
        Uz[nx, 1:nz] = Uz[nx, 1:nz] - (4 / rho) * dtx * (-1 * T5[nx - 1, 1:nz])

    for t in range(t_max):
        #  入射波
        if t < int(len(wave4)):
            T1[0, sz_l:sz_r] = wave4[t]

        if t >= int(len(wave4)):
            Uz[0, sz_l:sz_r] = 0
            Ux[0, sz_l:sz_r] = 0
            T1[0, 0:nz] = 0
            T5[0, 0:nz] = 0

        #  応力の境界条件
        T5[0:nx, 0] = 0
        T5[0:nx, nz] = 0
        T3[0, 0:nz] = 0
        T1[nx, 0:nz] = 0
        T3[nx, 0:nz] = 0
        T1[0, 0] = 0
        T3[0, 0] = 0
        T5[0, 0] = 0

        update_uz_boundary()
        zero_stress_in_grooves()
        update_uz_boundary()

        #  応力の更新
        T1[1:nx, 0:nz] = T1[1:nx, 0:nz] - dtx * ((c11 * (Ux[1:nx, 0:nz] - Ux[0:nx - 1, 0:nz]))
                                                    + (c13 * (Uz[1:nx, 1:nz + 1] - Uz[1:nx, 0:nz])))

        T3[1:nx, 0:nz] = T3[1:nx, 0:nz] - dtx * ((c13 * (Ux[1:nx, 0:nz] - Ux[0:nx - 1, 0:nz]))
                                                    + (c11 * (Uz[1:nx, 1:nz + 1] - Uz[1:nx, 0:nz])))

        T5[0:nx, 1:nz] = T5[0:nx, 1:nz] - dtx * c55 * (Ux[0:nx, 1:nz] - Ux[0:nx, 0:nz - 1]
                                                        + Uz[1:nx + 1, 1:nz] - Uz[0:nx, 1:nz])

        zero_stress_in_grooves()
        update_uz_boundary()

        #  粒子速度の更新
        # 自由境界に接するノードと接しないノードを組み合わせて粒子速度を更新
        Ux[0:nx, 0:nz] = cp.where(Ux_free_count_cp[0:nx, 0:nz] < 4,
                                    Ux[0:nx, 0:nz] - (4 / rho / (4 - Ux_free_count_cp[0:nx, 0:nz])) * dtx
                                    * (T1[1:nx + 1, 0:nz] - T1[0:nx, 0:nz]
                                        + T5[0:nx, 1: nz + 1] - T5[0:nx, 0: nz]), 0)

        Uz[1:nx, 1:nz] = cp.where(Uz_free_count_cp[1:nx, 1:nz] < 4,
                                    Uz[1:nx, 1:nz] - (4 / rho / (4 - Uz_free_count_cp[1:nx, 1:nz])) * dtz
                                    * (T3[1:nx, 1:nz] - T3[1:nx, 0:nz - 1]
                                        + T5[1:nx, 1:nz] - T5[0:nx - 1, 1:nz]), 0)
        # cp.cuda.Device().synchronize() # ループ毎の同期は重いので外すか検討
        if t > 0:
            wave[t] = cp.mean(T1[1, sz_l:sz_r])

    wave_cpu = cp.asnumpy(wave)

    # 保存先は周波数ごとのフォルダ。ファイル名の規則は project3 と同じまま。
    out_dir = config.sim_out_dir(freq_code)
    os.makedirs(out_dir, exist_ok=True)

    name = os.path.join(out_dir, naming.sim_csv_name(naming.SIM_SHAPE, f_pitch, f_width, f_depth))
    np.savetxt(name, wave_cpu, delimiter=',')
    print("Saved: {}".format(name))
    return name


if __name__ == "__main__":
    # テスト用実行（10 MHz で 1 条件）
    run_simulation(0.15e-3, 2.00e-3, 0.20e-3, freq_code=1000)
