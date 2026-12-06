"""疑似命令 DB / DW / DS の処理（`DirectiveHandler`）のテスト。

アセンブラは 2 回に分けてソースを読む。Pass 1 では各行のバイト列を作り、値がまだ
分からないラベルの所には仮の値（0）を入れる。Pass 2 では、すべてのラベルの値が
決まったあとで、その仮の値を書き換える。
"""

from unittest.mock import Mock

import pytest

from pz80._directives import DirectiveHandler
from pz80.asm import Asm


@pytest.fixture
def handler():
    """`DirectiveHandler` を返すフィクスチャ。

    Returns:
        DirectiveHandler: 新しい `Asm` に結び付けたもの。
    """
    # DirectiveHandler は Asm のインスタンスを必要とするため、ここで生成します。
    # Pass 2 のテストでは、Asm のメソッドをモックします。
    asm_instance = Asm()
    return DirectiveHandler(asm_instance)


# --- process_db_pass1 のテスト ---


def test_db_numeric(handler):
    """数値の DB は、値を 1 バイトずつ出力する。"""
    item = {"line": 1, "asm": ["db", "10", ",", "0x20", ",", "255"]}
    assert handler.process_db_pass1(item) == [10, 0x20, 255]


def test_db_string(handler):
    """文字列の DB は、1 文字を 1 バイトとして出力する。"""
    item = {"line": 1, "asm": ["db", '"Hello"']}
    assert handler.process_db_pass1(item) == [
        ord("H"),
        ord("e"),
        ord("l"),
        ord("l"),
        ord("o"),
    ]


def test_db_mixed(handler):
    """数値と文字列を混ぜた DB は、書いた順に出力する。"""
    item = {"line": 1, "asm": ["db", '"A"', ",", "10", ",", "'B'"]}
    assert handler.process_db_pass1(item) == [ord("A"), 10, ord("B")]


def test_db_out_of_range_error(handler):
    """1 バイトに収まらない数値（256）の DB はエラーになる。"""
    item = {"line": 1, "asm": ["db", "256"]}
    with pytest.raises(ValueError, match="DB value out of byte range"):
        handler.process_db_pass1(item)


def test_db_invalid_operand_error(handler):
    """解釈できないオペランドの DB はエラーになる。"""
    item = {"line": 1, "asm": ["db", "INVALID"]}
    with pytest.raises(ValueError, match="Invalid operand for DB"):
        handler.process_db_pass1(item)


def test_db_invalid_string_literal_error(handler):
    """閉じていない文字列リテラルの DB はエラーになる。"""
    item = {"line": 1, "asm": ["db", "'invalid string"]}
    with pytest.raises(ValueError, match="Invalid string literal"):
        handler.process_db_pass1(item)


def test_db_expression_multiply(handler):
    """DB のオペランドに乗算の式を書ける。"""
    item = {"line": 1, "asm": ["db", "10", "*", "4"]}
    assert handler.process_db_pass1(item) == [40]


def test_db_expression_subtract(handler):
    """DB のオペランドに減算の式を書ける。"""
    item = {"line": 1, "asm": ["db", "0xFF", "-", "0xF0"]}
    assert handler.process_db_pass1(item) == [15]


def test_db_expression_mixed_operands(handler):
    """DB のオペランドに、式と数値と文字列を混ぜて書ける。"""
    item = {"line": 1, "asm": ["db", "10", "*", "4", ",", "0x01", ",", '"A"']}
    assert handler.process_db_pass1(item) == [40, 1, ord("A")]


def test_db_pass2_label_resolution(handler):
    """Pass 2 で、DB のラベルを値に置き換える。"""
    from unittest.mock import Mock

    handler.asm.encoder.evaluate_expression = Mock(return_value=(0x42, 1))

    p = {"line": 1, "asm": ["db", "MY_LABEL"], "opcode": [0x00]}
    address_map = {"MY_LABEL": 0x42}

    handler.process_db_pass2(p, address_map)

    call_args = handler.asm.encoder.evaluate_expression.call_args
    assert call_args.args[:4] == (p["asm"], 1, address_map, p["line"])
    assert p["opcode"] == [0x42]


def test_db_pass2_string_skipped(handler):
    """Pass 2 で、DB の文字列を飛ばし、その後ろのラベルを正しい位置に書き込む。"""
    from unittest.mock import Mock

    handler.asm.encoder.evaluate_expression = Mock(return_value=(0x10, 1))

    p = {
        "line": 1,
        "asm": ["db", '"AB"', ",", "MY_LABEL"],
        "opcode": [ord("A"), ord("B"), 0x00],
    }
    address_map = {"MY_LABEL": 0x10}

    handler.process_db_pass2(p, address_map)

    # 文字列の 2 バイトを飛ばした後の 3 バイト目（`opcode[2]`）が更新されている
    assert p["opcode"] == [ord("A"), ord("B"), 0x10]


# --- process_dw_pass1 のテスト ---


def test_dw_numeric(handler):
    """数値の DW は、値を 2 バイトずつ出力する。"""
    item = {"line": 1, "asm": ["dw", "0x1234", ",", "10"]}
    # リトルエンディアンで格納される
    assert handler.process_dw_pass1(item) == [0x34, 0x12, 0x0A, 0x00]


def test_dw_char_literals(handler):
    """文字リテラルの DW は、1〜2 文字を 16 ビットの値として出力する。"""
    item = {"line": 1, "asm": ["dw", "'A'", ",", "'BC'"]}
    # 'A' -> 0x0041 -> 41 00
    # 'BC' -> 'B' * 256 + 'C' -> 43 42
    assert handler.process_dw_pass1(item) == [0x41, 0x00, 0x43, 0x42]


def test_dw_label(handler):
    """ラベルの DW は、Pass 1 では 2 バイトの仮の値を出力する。"""
    item = {"line": 1, "asm": ["dw", "MY_LABEL"]}
    # Pass 1 では 2 バイトの仮の値（0）が入る
    assert handler.process_dw_pass1(item) == [0x00, 0x00]


def test_dw_expression(handler):
    """式の DW は、Pass 1 では 2 バイトの仮の値を出力する。"""
    item = {"line": 1, "asm": ["dw", "MY_LABEL", "+", "1"]}
    # Pass 1 では 2 バイトの仮の値（0）が入る
    assert handler.process_dw_pass1(item) == [0x00, 0x00]


def test_dw_mixed(handler):
    """数値・ラベル・文字リテラルを混ぜた DW は、それぞれを 2 バイトで出力する。"""
    item = {"line": 1, "asm": ["dw", "0x1111", ",", "MY_LABEL", ",", "'C'"]}
    assert handler.process_dw_pass1(item) == [0x11, 0x11, 0x00, 0x00, 0x43, 0x00]


def test_dw_out_of_range_error(handler):
    """16 ビットに収まらない数値（65536）の DW はエラーになる。"""
    item = {"line": 1, "asm": ["dw", "65536"]}
    with pytest.raises(ValueError, match="DW value out of word range"):
        handler.process_dw_pass1(item)


def test_dw_long_string_literal_error(handler):
    """3 文字以上の文字列リテラルの DW はエラーになる。"""
    item = {"line": 1, "asm": ["dw", "'ABC'"]}
    with pytest.raises(
        ValueError, match="String literal in DW must be 1 or 2 characters"
    ):
        handler.process_dw_pass1(item)


# --- process_dw_pass2 のテスト ---


def test_dw_pass2_label_resolution(handler):
    """Pass 2 で、DW のラベルを値に置き換える。"""
    # 式の評価（`evaluate_expression`）をモックにする
    handler.asm.encoder.evaluate_expression = Mock(return_value=(0x1234, 1))

    p = {
        "line": 1,
        "asm": ["dw", "MY_LABEL"],
        "opcode": [0x00, 0x00],  # Pass 1 で入れた仮の値
    }
    address_map = {"MY_LABEL": 0x1234}

    handler.process_dw_pass2(p, address_map)

    call_args = handler.asm.encoder.evaluate_expression.call_args
    assert call_args.args[:4] == (p["asm"], 1, address_map, p["line"])

    # バイト列（`opcode`）が正しく更新されたか確かめる（リトルエンディアン）
    assert p["opcode"] == [0x34, 0x12]


def test_dw_pass2_undefined_label_error(handler):
    """Pass 2 で、DW のラベルが定義されていなければエラーになる。"""
    handler.asm.encoder.evaluate_expression = Mock(return_value=(None, 0))

    p = {"line": 1, "asm": ["dw", "UNDEFINED"], "opcode": [0x00, 0x00]}
    address_map = {}

    with pytest.raises(ValueError, match="Undefined label or invalid expression"):
        handler.process_dw_pass2(p, address_map)


# --- process_ds_pass1 のテスト ---


def test_ds_basic(handler):
    """DS は、指定したバイト数を 0 で埋める。"""
    item = {"line": 1, "asm": ["ds", "4"], "base": 0x100, "offset": 0}
    assert handler.process_ds_pass1(item) == [0, 0, 0, 0]


def test_ds_with_fill(handler):
    """DS は、2 つ目のオペランドで埋める値を指定できる。"""
    item = {"line": 1, "asm": ["ds", "3", ",", "0xFF"], "base": 0x100, "offset": 0}
    assert handler.process_ds_pass1(item) == [0xFF, 0xFF, 0xFF]


def test_ds_zero_count(handler):
    """DS のバイト数が 0 なら、何も出力しない。"""
    item = {"line": 1, "asm": ["ds", "0"], "base": 0x100, "offset": 0}
    assert handler.process_ds_pass1(item) == []


def test_ds_no_operand_error(handler):
    """オペランドの無い DS はエラーになる。"""
    item = {"line": 1, "asm": ["ds"], "base": 0x100, "offset": 0}
    with pytest.raises(ValueError, match="DS requires at least one operand"):
        handler.process_ds_pass1(item)


def test_ds_fill_out_of_range_error(handler):
    """DS の埋める値が 1 バイトに収まらない（256）ならエラーになる。"""
    item = {"line": 1, "asm": ["ds", "4", ",", "256"], "base": 0x100, "offset": 0}
    with pytest.raises(ValueError, match="DS fill value out of byte range"):
        handler.process_ds_pass1(item)
