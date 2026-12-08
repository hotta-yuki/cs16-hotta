"""
shared.py — project3_2026_09_17 の共通モジュールを借りてくる
=============================================================
このプロジェクトが変えるのは**送信周波数と出力先だけ**で、きずの形状も
ファイル名の規則も project3 とまったく同じでなければならない。
フォークして持ってくると片方だけ直したときに静かにズレるので、
形状 (geometry) と命名 (naming) は project3 の実体をそのまま import する。

geometry.py も naming.py も numpy 以外に依存していないので、
sys.path に足しても project4 側の config を食い違わせる心配はない。
**append であって insert ではない**ことが重要: insert にすると
project3/config.py がこちらの config.py を隠してしまう。
"""

import os
import sys

PROJECT4_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT3_DIR = os.path.abspath(os.path.join(PROJECT4_DIR, "..", "project3_2026_09_17"))

if not os.path.isdir(PROJECT3_DIR):
    raise RuntimeError(
        f"project3_2026_09_17 が見つからない: {PROJECT3_DIR}\n"
        "geometry.py / naming.py をそこから読む設計なので、"
        "ディレクトリを移動した場合は shared.py のパスを直すこと。"
    )

if PROJECT3_DIR not in sys.path:
    sys.path.append(PROJECT3_DIR)

import geometry  # noqa: E402  project3 の実体
import naming    # noqa: E402  project3 の実体

__all__ = ["geometry", "naming", "PROJECT3_DIR", "PROJECT4_DIR"]
