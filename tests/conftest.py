"""pytest の共通設定。リポジトリの直下にある `.pz80-test.env` から実 ROM の場所を読む。

テストモジュールは import するときに環境変数を読む。conftest.py はテストモジュールより
先に読み込まれるため、ここで環境変数を設定する。既に設定されている値は上書きしない。
`.pz80-test.env` が無ければ何もしない（CI や ROM を持たない環境では、実 ROM のテストは
スキップされる）。

**実 ROM のテストの設定（`rom_cases.py`）が無くても動く。** 公開リポジトリには
テストの一部だけを入れていて、実 ROM のテストとその設定は入っていない。公開リポジトリでは
設定ファイルを読まず、pytest の冒頭にも何も表示しない。conftest.py を 2 つの版に分けずに
済むよう、`rom_cases.py` の有無で処理を分ける。
"""

import os
import sys
from pathlib import Path

import pytest

# src ディレクトリを `sys.path` に追加する（パッケージをインストールしていない開発環境用）
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
sys.path.insert(0, str(Path(__file__).parent))

from pz80.asm import Asm  # noqa: E402
from pz80.disasm import Disasm  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# 実 ROM のテストの設定。公開リポジトリには無い（冒頭の docstring を参照）
_HAS_ROM_CASES = (Path(__file__).parent / "rom_cases.py").is_file()
if _HAS_ROM_CASES:
    from rom_cases import ANALYSIS_ENV_VAR, ENV_FILE, ENV_VAR, load_env_file

    _FROM_FILE = load_env_file(ROOT / ENV_FILE, os.environ)


def pytest_report_header(config):
    """実 ROM のテストが読む場所を、pytest の冒頭に表示する。

    表示するのは、ROM のキャッシュの場所と、解析資料（ROM ごとの設定ファイルなど）の
    場所の 2 行。それぞれ、`.pz80-test.env` と環境変数のどちらから読んだかを添える。

    Args:
        config (pytest.Config): pytest の設定（使わない）。

    Returns:
        list[str]: 表示する 2 行。`rom_cases.py` が無ければ空のリスト。
    """
    if not _HAS_ROM_CASES:
        return []
    lines = []
    for name in (ENV_VAR, ANALYSIS_ENV_VAR):
        value = os.environ.get(name)
        if value is None:
            lines.append(f"{name}: (not set)")
        else:
            where = ENV_FILE if name in _FROM_FILE else "environment"
            lines.append(f"{name}: {value}  (from {where})")
    return lines


@pytest.fixture
def assembler():
    """新しい `Asm` を返すフィクスチャ。

    Returns:
        Asm: テストごとに新しく作ったアセンブラ。
    """
    return Asm()


@pytest.fixture
def disassembler():
    """新しい `Disasm` を返すフィクスチャ。

    Returns:
        Disasm: テストごとに新しく作った逆アセンブラ。
    """
    return Disasm()
