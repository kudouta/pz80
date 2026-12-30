import pytest

from pz80._evaluator import ExpressionEvaluator
from pz80.z80 import Z80


@pytest.fixture
def reserved():
    """Z80 の予約語を返すフィクスチャ。

    Returns:
        set[str]: `Z80().reserved`。
    """
    return Z80().reserved


def evaluate_expression(
    tokens,
    reserved,
    address_map=None,
    defined_labels_pass1=None,
    line_num=1,
    current_address=None,
):
    """式のトークンを評価するヘルパー。

    アセンブラは、ソースを 2 回に分けて読む。Pass 1 ではラベルのアドレスを集め、
    Pass 2 では、集めたアドレスを使って値を決める。

    Args:
        tokens (list[str]): 式のトークン。
        reserved (set[str]): 予約語（`reserved` フィクスチャ）。
        address_map (dict | None): Pass 2 のラベルとアドレスの対応。None なら Pass 1。
        defined_labels_pass1 (set | None): Pass 1 で定義済みのラベル。
        line_num (int): エラーメッセージに含める行番号。
        current_address (int | None): `$`（その行の現在のアドレス）の値。

    Returns:
        int | None: 式の値。トークンが空なら None。
    """
    evaluator = ExpressionEvaluator(
        tokens,
        reserved,
        line_num,
        address_map,
        defined_labels_pass1,
        current_address=current_address,
    )
    return evaluator.evaluate()


# Basic tests
def test_simple_integer(reserved):
    assert evaluate_expression(["123"], reserved) == 123


def test_hex_integer(reserved):
    assert evaluate_expression(["0xFF"], reserved) == 255


def test_simple_addition(reserved):
    assert evaluate_expression(["10", "+", "5"], reserved) == 15


def test_simple_subtraction(reserved):
    assert evaluate_expression(["10", "-", "3"], reserved) == 7


def test_simple_multiplication(reserved):
    assert evaluate_expression(["10", "*", "3"], reserved) == 30


def test_simple_division(reserved):
    assert evaluate_expression(["10", "/", "2"], reserved) == 5


# Precedence and parentheses
def test_operator_precedence(reserved):
    assert evaluate_expression(["10", "+", "2", "*", "3"], reserved) == 16


def test_operator_precedence_2(reserved):
    assert evaluate_expression(["10", "*", "2", "+", "3"], reserved) == 23


def test_parentheses_override_precedence(reserved):
    assert evaluate_expression(["(", "10", "+", "2", ")", "*", "3"], reserved) == 36


def test_nested_parentheses(reserved):
    assert (
        evaluate_expression(
            ["(", "(", "1", "+", "1", ")", "*", "2", ")", "*", "3"], reserved
        )
        == 12
    )


# Unary operators
def test_unary_minus(reserved):
    assert evaluate_expression(["-", "10"], reserved) == -10


def test_unary_plus(reserved):
    assert evaluate_expression(["+", "10"], reserved) == 10


def test_unary_in_expression(reserved):
    assert evaluate_expression(["5", "*", "-", "2"], reserved) == -10


# Character literals
def test_single_char_literal(reserved):
    assert evaluate_expression(["'A'"], reserved) == 65


def test_double_char_literal(reserved):
    assert evaluate_expression(["'AB'"], reserved) == 0x4142


def test_double_quote_char_literal(reserved):
    assert evaluate_expression(['"C"'], reserved) == 67


# Label evaluation
def test_pass1_evaluation_with_defined_label(reserved):
    # Pass 1 では、定義済みのラベルは 0 として扱われる
    defined_labels = {"MY_LABEL"}
    assert (
        evaluate_expression(["MY_LABEL"], reserved, defined_labels_pass1=defined_labels)
        == 0
    )


@pytest.mark.parametrize(
    "tokens",
    [
        ["MY_LABEL", "+", "5"],
        ["MY_LABEL", "-", "0x1F0"],
        ["0x40", "/", "MY_LABEL"],
        ["0x40", "%", "MY_LABEL"],
        ["1", "<<", "MY_LABEL", "-", "1"],
    ],
)
def test_pass1_expression_with_label_is_a_placeholder(reserved, tokens):
    """ラベルを含む式は、Pass 1 では計算せずに仮の 0 を返す。"""
    assert evaluate_expression(tokens, reserved, defined_labels_pass1={"MY_LABEL"}) == 0


def test_pass1_expression_with_label_still_checks_syntax_and_symbols(reserved):
    """値は計算しなくても、文法と未定義シンボルは Pass 1 で調べる。"""
    labels = {"MY_LABEL"}
    with pytest.raises(ValueError, match="Undefined symbol 'OTHER'"):
        evaluate_expression(
            ["MY_LABEL", "+", "OTHER"], reserved, defined_labels_pass1=labels
        )
    with pytest.raises(ValueError, match="Unexpected end of expression"):
        evaluate_expression(["MY_LABEL", "+"], reserved, defined_labels_pass1=labels)


def test_pass2_evaluation_with_defined_label(reserved):
    address_map = {"MY_LABEL": 0x1234}
    assert (
        evaluate_expression(["MY_LABEL"], reserved, address_map=address_map) == 0x1234
    )


def test_pass2_evaluation_with_expression(reserved):
    address_map = {"L1": 0x100, "L2": 0x200}
    assert (
        evaluate_expression(
            ["L1", "+", "L2", "-", "1"], reserved, address_map=address_map
        )
        == 0x100 + 0x200 - 1
    )


# Error handling
def test_error_division_by_zero(reserved):
    with pytest.raises(ValueError, match="Division by zero"):
        evaluate_expression(["10", "/", "0"], reserved)


def test_error_modulo_by_zero(reserved):
    """`%` の右辺が 0 のときも、`/` と同じエラーになる。"""
    with pytest.raises(ValueError, match="Division by zero in expression on line"):
        evaluate_expression(["10", "%", "0"], reserved)


@pytest.mark.parametrize("op", ["<<", ">>"])
def test_error_negative_shift(reserved, op):
    """シフトの右辺が負のときは、行番号付きのエラーになる。"""
    with pytest.raises(ValueError, match="Negative shift count in expression on line"):
        evaluate_expression(["1", op, "-", "1"], reserved)


def test_error_mismatched_parentheses(reserved):
    with pytest.raises(ValueError, match="Mismatched parentheses"):
        evaluate_expression(["(", "10", "+", "5"], reserved)


def test_error_pass1_undefined_label(reserved):
    defined_labels = {"SOME_LABEL"}
    with pytest.raises(ValueError, match="Undefined symbol 'UNDEFINED'"):
        evaluate_expression(
            ["UNDEFINED"], reserved, defined_labels_pass1=defined_labels
        )


def test_error_pass2_undefined_label(reserved):
    address_map = {"SOME_LABEL": 1}
    with pytest.raises(ValueError, match="Undefined label or invalid term 'UNDEFINED'"):
        evaluate_expression(["UNDEFINED"], reserved, address_map=address_map)


def test_error_reserved_word(reserved):
    with pytest.raises(ValueError, match="Reserved word 'ld'"):
        evaluate_expression(["ld"], reserved)


def test_error_long_char_literal(reserved):
    with pytest.raises(
        ValueError, match="String literal in expression must be 1 or 2 characters"
    ):
        evaluate_expression(["'ABC'"], reserved)


@pytest.mark.parametrize("token", ["''", '""'])
def test_error_empty_char_literal(reserved, token):
    """空の文字リテラルは、行番号付きの ValueError になる。

    以前は、引用符を含めた長さが 2 を超えるかだけを見ていた。そのため、空の文字リテラル
    では 1 文字目を読もうとして IndexError になり、CLI では行番号の無いエラーメッセージ
    だけが表示されていた。
    """
    with pytest.raises(
        ValueError,
        match="String literal in expression must be 1 or 2 characters on line 7",
    ):
        evaluate_expression([token], reserved, line_num=7)


# $ (current address) tests
def test_dollar_returns_current_address(reserved):
    assert evaluate_expression(["$"], reserved, current_address=0x1000) == 0x1000


def test_dollar_in_expression(reserved):
    assert (
        evaluate_expression(["$", "+", "2"], reserved, current_address=0x1000) == 0x1002
    )


def test_dollar_minus_label(reserved):
    address_map = {"START": 0x1000}
    assert (
        evaluate_expression(
            ["$", "-", "START"],
            reserved,
            address_map=address_map,
            current_address=0x1005,
        )
        == 5
    )


def test_dollar_no_address_error(reserved):
    with pytest.raises(ValueError, match="'\\$' used but current address is unknown"):
        evaluate_expression(["$"], reserved)


# Bitwise / shift / modulo operator tests
def test_bitwise_and(reserved):
    assert evaluate_expression(["0xFF", "&", "0x0F"], reserved) == 0x0F


def test_bitwise_or(reserved):
    assert evaluate_expression(["0xF0", "|", "0x0F"], reserved) == 0xFF


def test_bitwise_xor(reserved):
    assert evaluate_expression(["0xFF", "^", "0x0F"], reserved) == 0xF0


def test_bitwise_not(reserved):
    assert evaluate_expression(["~", "0x00"], reserved) == -1


def test_bitwise_not_masked(reserved):
    # ~0x0F & 0xFF = 0xF0
    assert evaluate_expression(["~", "0x0F", "&", "0xFF"], reserved) == 0xF0


def test_modulo(reserved):
    assert evaluate_expression(["10", "%", "3"], reserved) == 1


def test_shift_left(reserved):
    assert evaluate_expression(["1", "<<", "4"], reserved) == 16


def test_shift_right(reserved):
    assert evaluate_expression(["0x80", ">>", "4"], reserved) == 8


def test_operator_precedence_and_over_or(reserved):
    # 0x0F | 0xF0 & 0x3C  ->  0x0F | 0x30  ->  0x3F
    assert evaluate_expression(["0x0F", "|", "0xF0", "&", "0x3C"], reserved) == 0x3F


def test_operator_precedence_add_over_shift(reserved):
    # C 言語と同じく、シフトは加算より優先順位が低い  ->  1 + 1 << 3 = (1+1) << 3 = 16
    assert evaluate_expression(["1", "+", "1", "<<", "3"], reserved) == 16


def test_operator_precedence_shift_parenthesized(reserved):
    # 括弧で順序を指定する: 1 + (1 << 3) = 1 + 8 = 9
    assert evaluate_expression(["1", "+", "(", "1", "<<", "3", ")"], reserved) == 9


def test_complex_expression(reserved):
    # (0x100 - 1) & ~0x0F  -> 0xFF & 0xFFFFF...F0 -> 0xF0
    assert (
        evaluate_expression(["(", "0x100", "-", "1", ")", "&", "~", "0x0F"], reserved)
        == 0xF0
    )


# --- 比較演算子・論理演算子 ---


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (["4", ">", "2"], 1),
        (["2", ">", "4"], 0),
        (["4", ">=", "4"], 1),
        (["4", "<", "2"], 0),
        (["2", "<=", "2"], 1),
        (["4", "==", "4"], 1),
        (["4", "!=", "4"], 0),
        (["4", "!=", "2"], 1),
    ],
)
def test_comparison_operators(reserved, tokens, expected):
    """比較演算子は 0 か 1 を返す"""
    assert evaluate_expression(tokens, reserved) == expected


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (["1", "&&", "1"], 1),
        (["1", "&&", "0"], 0),
        (["0", "||", "1"], 1),
        (["0", "||", "0"], 0),
        (["5", "&&", "3"], 1),  # 0 以外は真、結果は 1 に正規化される
    ],
)
def test_logical_operators(reserved, tokens, expected):
    """論理演算子は 0 か 1 を返す"""
    assert evaluate_expression(tokens, reserved) == expected


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (["!", "0"], 1),
        (["!", "1"], 0),
        (["!", "5"], 0),
        (["~", "0"], -1),  # ビット否定は別物
    ],
)
def test_unary_not(reserved, tokens, expected):
    """単項 ! は論理否定、~ はビット否定"""
    assert evaluate_expression(tokens, reserved) == expected


@pytest.mark.parametrize(
    ("tokens", "expected", "reason"),
    [
        (["1", "|", "0", "==", "0"], 1, "== は | より優先順位が高い -> 1|(0==0)"),
        (["2", "+", "3", ">", "4"], 1, "+ は > より優先順位が高い -> (2+3)>4"),
        (["1", "<<", "2", "==", "4"], 1, "<< は == より優先順位が高い -> (1<<2)==4"),
        (["1", "&&", "0", "||", "1"], 1, "&& は || より優先順位が高い -> (1&&0)||1"),
        (["3", ">", "2", "&&", "2", ">", "1"], 1, "> は && より優先順位が高い"),
        (["1", "|", "2", "&", "3"], 3, "& は | より優先順位が高い -> 1|(2&3)"),
        (["1", "==", "1", "&", "1"], 1, "== は & より優先順位が高い -> (1==1)&1"),
    ],
)
def test_c_operator_precedence(reserved, tokens, expected, reason):
    """演算子は C 言語と同じ優先順位で解釈される。"""
    assert evaluate_expression(tokens, reserved) == expected, reason


def test_comparison_with_labels(reserved):
    """比較演算子はラベル値にも使える（END は疑似命令の予約語なので使わない）"""
    address_map = {"START": 0x1000, "FINISH": 0x2000}
    assert evaluate_expression(["FINISH", ">", "START"], reserved, address_map) == 1
    assert (
        evaluate_expression(
            ["FINISH", "-", "START", "==", "0x1000"], reserved, address_map
        )
        == 1
    )
