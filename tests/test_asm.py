import pytest

from pz80 import _tokenizer
from pz80.asm import Asm, assemble, to_bytes
from pz80.z80 import Z80


@pytest.fixture
def asm_process(assembler):
    """アセンブルプロセスを実行するヘルパーフィクスチャ

    Args:
        assembler (Asm): `conftest.py` のフィクスチャ。

    Returns:
        callable: `_process(src_data, to_pass1=False)`。前処理と Pass 1（と Pass 2）
            を通したアセンブルリストを返す。
    """

    def _process(src_data, to_pass1=False):
        """ソース行を前処理し、Pass 1（`to_pass1` が False なら Pass 2 まで）を通す。

        Args:
            src_data (list[str]): ソースの行。
            to_pass1 (bool): True なら Pass 1 で止める（アドレス未解決のまま見る）。

        Returns:
            list[dict]: アセンブルリスト（`opcode` / `base` / `offset` などを持つ行）。
        """
        asm_list = assembler.preprocessor.pass0(src_data)
        assembler.preprocessor.equ(asm_list)
        assembler._pass1(asm_list)
        if not to_pass1:
            assembler._pass2(asm_list)
        return asm_list

    return _process


def test_tokenize_basic():
    """命令の行を、ニーモニック・オペランド・カンマのトークンに分ける。"""
    src = "ld a, 0x10"
    expected = ["ld", "a", ",", "0x10"]
    assert _tokenizer.tokenize(src) == expected


def test_tokenize_with_comment():
    """`;` 以降のコメントはトークンに含めない。"""
    src = "nop ; this is comment"
    expected = ["nop"]
    assert _tokenizer.tokenize(src) == expected


def test_asm2op_nop(assembler):
    """NOP は 0x00 になる。"""
    # nop -> 0x00
    item = {"line": 1, "asm": ["nop"]}
    op, _ = assembler.encoder.asm2op(item)
    assert op == [0x00]


def test_asm2op_ld_immediate(assembler):
    """LD b, 0x10 は 06 10 になる。"""
    # ld b, 0x10 -> 0x06 0x10
    item = {"line": 1, "asm": ["ld", "b", ",", "0x10"]}
    op, _ = assembler.encoder.asm2op(item)
    assert op == [0x06, 0x10]


@pytest.mark.parametrize(
    "instruction, expected_opcode",
    [
        (["ld", "a", ",", "h"], [0x7C]),
        (["ld", "b", ",", "e"], [0x43]),
        (["add", "a", ",", "l"], [0x85]),
        (["sub", "b"], [0x90]),
        (["inc", "de"], [0x13]),
        (["dec", "hl"], [0x2B]),
        (["ex", "de", ",", "hl"], [0xEB]),
        (["push", "af"], [0xF5]),
        (["pop", "ix"], [0xDD, 0xE1]),
        (["ret", "c"], [0xD8]),
        (["nop"], [0x00]),
    ],
)
def test_instructions_with_only_reserved_words(
    asm_process, instruction, expected_opcode
):
    """予約語だけでできた命令（レジスタ同士の転送など）をアセンブルできる。"""
    src = [{"line": 1, "asm": instruction}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == expected_opcode


def test_pass0_error_reserved_word(assembler):
    """予約語（レジスタ名など）をラベルにするとエラーになる。"""
    # 'a' はレジスタ名なので予約語
    src = [{"line": 1, "asm": ["a", ":"]}]

    with pytest.raises(ValueError, match="Reserved word"):
        assembler.preprocessor.pass0(src)


# Z80クラスから予約語の完全なリストを取得
cpu_instance = Z80()
all_reserved_words = cpu_instance.reserved


@pytest.mark.parametrize("reserved_word", all_reserved_words)
def test_pass0_error_for_all_reserved_words(assembler, reserved_word):
    """すべての予約語について、ラベルにするとエラーになる。"""
    src = [{"line": 1, "asm": [reserved_word, ":"]}]
    with pytest.raises(ValueError, match="Reserved word"):
        assembler.preprocessor.pass0(src)


def test_pass0_error_invalid_label_start(assembler):
    """数字で始まるラベルはエラーになる。"""
    src = [{"line": 1, "asm": ["1label", ":"]}]

    with pytest.raises(ValueError, match="Invalid label format"):
        assembler.preprocessor.pass0(src)


def test_full_assembly_process(assembler):
    """pass0・equ・Pass 1・Pass 2 を順に通すと、ラベルの参照がアドレスに置き換わる。"""
    # テスト用ソースコード構造
    # ORG 0x0100
    # LABEL:
    #   ld a, 0x10
    #   jp LABEL

    src_data = [
        {"line": 1, "asm": ["org", "0x0100"]},
        {"line": 2, "asm": ["LABEL", ":"]},
        {"line": 3, "asm": ["ld", "a", ",", "0x10"]},
        {"line": 4, "asm": ["jp", "LABEL"]},
    ]

    # 1. pass0: ラベル抽出と構造化
    asm_list = assembler.preprocessor.pass0(src_data)

    # pass0の結果検証
    # ORG行はpass0で処理されリストには残らないため、ラベル行, 命令行, 命令行 の3要素になる
    assert len(asm_list) == 3
    assert asm_list[0]["base"] == 0x100

    # 2. equ: 定数置換 (今回はなし)
    assembler.preprocessor.equ(asm_list)

    # 3. pass1: オペコード生成とアドレス仮決定
    assembler._pass1(asm_list)

    # pass1の結果検証
    # ld a, 0x10 -> 3E 10 (2バイト)
    assert asm_list[1]["opcode"] == [0x3E, 0x10]
    assert asm_list[1]["offset"] == 0

    # jp LABEL -> C3 00 00 (3バイト, アドレスはまだ仮の0000)
    assert asm_list[2]["opcode"] == [0xC3, 0x00, 0x00]
    # オフセットは前の命令(2bytes)の分だけ進んでいるはず
    assert asm_list[2]["offset"] == 2

    # 4. pass2: ラベルアドレス解決
    assembler._pass2(asm_list)

    # pass2の結果検証
    # pass2はリスト内の辞書を直接更新する
    # LABELのアドレスは 0x0100 (ORG) + 0 (offset) = 0x0100
    # jp 0x0100 -> C3 00 01 (リトルエンディアン)
    expected_opcode = [0xC3, 0x00, 0x01]
    assert asm_list[2]["opcode"] == expected_opcode


def test_tokenize_string_literal():
    """文字列リテラルは、中のカンマや空白も含めて 1 つのトークンになる。"""
    src = 'db "Hello, World!", 13, 10'
    expected = ["db", '"Hello, World!"', ",", "13", ",", "10"]
    assert _tokenizer.tokenize(src) == expected


def test_db_instruction_string(asm_process):
    """文字列の DB は、1 文字を 1 バイトとして出力する。"""
    src = [{"line": 1, "asm": ["org", "0x00"]}, {"line": 2, "asm": ["db", '"TEST"']}]
    asm_list = asm_process(src, to_pass1=True)

    # "TEST" -> 0x54, 0x45, 0x53, 0x54 に変換される
    expected_opcode = [0x54, 0x45, 0x53, 0x54]
    assert asm_list[0]["opcode"] == expected_opcode
    assert asm_list[0]["offset"] == 0
    assert len(asm_list[0]["opcode"]) == 4


def test_db_instruction_mixed(asm_process):
    """文字列と数値を混ぜた DB は、書いた順に出力する。"""
    src = [
        {"line": 1, "asm": ["org", "0x00"]},
        {"line": 2, "asm": ["db", '"A"', ",", "1", ",", "'B'", ",", "2"]},
    ]
    asm_list = asm_process(src, to_pass1=True)

    # "A", 1, 'B', 2 -> 0x41, 1, 0x42, 2 に変換される
    expected_opcode = [0x41, 1, 0x42, 2]
    assert asm_list[0]["opcode"] == expected_opcode
    assert asm_list[0]["offset"] == 0
    assert len(asm_list[0]["opcode"]) == 4


def test_dw_instruction_numeric(asm_process):
    """数値の DW は、値をリトルエンディアンの 2 バイトで出力する。"""
    src = [
        {"line": 1, "asm": ["org", "0x00"]},
        {"line": 2, "asm": ["dw", "0x1234", ",", "0x5678"]},
    ]
    asm_list = asm_process(src, to_pass1=True)

    # 0x1234 -> 34 12 (リトルエンディアン)
    # 0x5678 -> 78 56 (リトルエンディアン)
    expected_opcode = [0x34, 0x12, 0x78, 0x56]
    assert asm_list[0]["opcode"] == expected_opcode
    assert asm_list[0]["offset"] == 0
    assert len(asm_list[0]["opcode"]) == 4


def test_dw_instruction_label(asm_process):
    """ラベルの DW は、ラベルのアドレスを出力する。"""
    # ORG 0x1000 を設定
    # DATAラベルで dw 0x1234 を定義
    #       dw DATA
    src_data = [
        {"line": 1, "asm": ["org", "0x1000"]},
        {"line": 2, "asm": ["DATA", ":", "dw", "0x1234"]},
        {"line": 3, "asm": ["dw", "DATA"]},
    ]

    asm_list = asm_process(src_data)

    # 2行目: dw 0x1234 -> 34 12
    assert asm_list[1]["opcode"] == [0x34, 0x12]

    # 3行目: dw DATA -> 00 10 (0x1000 リトルエンディアン)
    assert asm_list[2]["opcode"] == [0x00, 0x10]


def test_dw_instruction_multiple_labels(asm_process):
    """DW に複数のラベルを並べると、それぞれのアドレスを出力する。"""
    # ORG 0x1000 を設定
    # L1: dw 0x1111
    # L2: dw 0x2222
    #     dw L1, L2
    src_data = [
        {"line": 1, "asm": ["org", "0x1000"]},
        {"line": 2, "asm": ["L1", ":", "dw", "0x1111"]},
        {"line": 3, "asm": ["L2", ":", "dw", "0x2222"]},
        {"line": 4, "asm": ["dw", "L1", ",", "L2"]},
    ]

    asm_list = asm_process(src_data)

    # 2行目: dw 0x1111 -> 11 11
    assert asm_list[1]["opcode"] == [0x11, 0x11]

    # 3行目: dw 0x2222 -> 22 22
    assert asm_list[3]["opcode"] == [0x22, 0x22]

    # 4行目: dw L1, L2
    # L1アドレス: 0x1000 -> 00 10
    # L2アドレス: 0x1000 + 2 = 0x1002 -> 02 10
    expected_opcode = [0x00, 0x10, 0x02, 0x10]
    assert asm_list[4]["opcode"] == expected_opcode


def test_undefined_label_in_instruction(asm_process):
    """命令のオペランドに未定義のラベルを書くとエラーになる。"""
    # ld a, UNDEFINED_LABEL
    src = [{"line": 1, "asm": ["ld", "a", ",", "UNDEFINED_LABEL"]}]

    with pytest.raises(ValueError, match="Undefined symbol"):
        asm_process(src, to_pass1=True)


def test_undefined_label_in_dw(asm_process):
    """DW に未定義のラベルを書くとエラーになる。"""
    # dw UNDEFINED_LABEL
    src = [{"line": 1, "asm": ["dw", "UNDEFINED_LABEL"]}]

    with pytest.raises(ValueError, match="Undefined label or invalid term"):
        asm_process(src)


def test_db_instruction_string_with_escape(asm_process):
    """DB の文字列の中のエスケープシーケンス（`\\n` など）は、対応するバイトになる。"""
    # "A\nB" は 0x41, 0x0A, 0x42 に変換される
    src = [{"line": 1, "asm": ["org", "0x00"]}, {"line": 2, "asm": ["db", '"A\\nB"']}]
    asm_list = asm_process(src, to_pass1=True)

    expected_opcode = [0x41, 0x0A, 0x42]
    assert asm_list[0]["opcode"] == expected_opcode
    assert asm_list[0]["offset"] == 0
    assert len(asm_list[0]["opcode"]) == 3


def test_tokenize_string_with_escaped_quote():
    """`\\"` を含む文字列リテラルは、1 つのトークンになる。"""
    src = r'db "He said \"Hello\""'
    expected = ["db", r'"He said \"Hello\""']
    assert _tokenizer.tokenize(src) == expected


def test_tokenize_string_with_escapes():
    """エスケープシーケンスを含む文字列リテラルは、そのままの形で 1 つのトークンになる。"""
    src = r'db "Line1\nLine2", "Tab\tSeparated", "Backslash\\"'
    expected = [
        "db",
        r'"Line1\nLine2"',
        ",",
        r'"Tab\tSeparated"',
        ",",
        r'"Backslash\\"',
    ]
    assert _tokenizer.tokenize(src) == expected


def test_char_literal_instruction(asm_process):
    """命令のオペランドに書いた文字リテラル（`'0'`）は、文字コードになる。"""
    # ld a, '0' は ld a, 0x30 と解釈され、3E 30 になる
    src = [{"line": 1, "asm": ["ld", "a", ",", "'0'"]}]

    asm_list = asm_process(src, to_pass1=True)

    expected_opcode = [0x3E, 0x30]
    assert asm_list[0]["opcode"] == expected_opcode


def test_char_literal_instruction_word(asm_process):
    """2 文字の文字リテラル（`'AB'`）は、16 ビットの値になる。"""
    # ld hl, 'AB' は ld hl, 0x4142 と解釈され、21 42 41 になる
    src = [{"line": 1, "asm": ["ld", "hl", ",", "'AB'"]}]

    asm_list = asm_process(src, to_pass1=True)

    expected_opcode = [0x21, 0x42, 0x41]
    assert asm_list[0]["opcode"] == expected_opcode


def test_dw_instruction_string_literal(asm_process):
    """DW の 1〜2 文字の文字列リテラルは、16 ビットの値として出力する。"""
    # dw 'A', 'AB' は 0x0041, 0x4142 と解釈され、41 00 42 41 になる
    src = [{"line": 1, "asm": ["dw", "'A'", ",", "'AB'"]}]

    asm_list = asm_process(src)

    expected_opcode = [0x41, 0x00, 0x42, 0x41]
    assert asm_list[0]["opcode"] == expected_opcode


def test_dw_instruction_long_string_literal_error(asm_process):
    """DW に 3 文字以上の文字列リテラルを書くとエラーになる。"""
    src = [{"line": 1, "asm": ["dw", '"ABC"']}]

    with pytest.raises(
        ValueError, match="String literal in DW must be 1 or 2 characters"
    ):
        asm_process(src, to_pass1=True)


def test_db_instruction_out_of_range_error(asm_process):
    """1 バイトに収まらない数値（256）の DB はエラーになる。"""
    src = [{"line": 1, "asm": ["db", "256"]}]

    with pytest.raises(ValueError, match="DB value out of byte range"):
        asm_process(src, to_pass1=True)


def test_bit_instruction(asm_process):
    """BIT 7, a は CB 7F になる。"""
    # bit 7, a は CB 7F になる
    src = [{"line": 1, "asm": ["bit", "7", ",", "a"]}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xCB, 0x7F]


def test_res_instruction(asm_process):
    """RES 3, (hl) は CB 9E になる。"""
    # res 3, (hl) は CB 9E になる
    src = [{"line": 1, "asm": ["res", "3", ",", "(", "hl", ")"]}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xCB, 0x9E]


def test_set_instruction(asm_process):
    """SET 1, c は CB C9 になる。"""
    # set 1, c は CB C9 になる
    src = [{"line": 1, "asm": ["set", "1", ",", "c"]}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xCB, 0xC9]


def test_bit_ix_instruction(asm_process):
    """BIT 0, (ix+10) は DD CB 0A 46 になる。"""
    # bit 0, (ix+10) は DD CB 0A 46 になる
    src = [{"line": 1, "asm": ["bit", "0", ",", "(", "ix", "+", "10", ")"]}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xDD, 0xCB, 0x0A, 0x46]


def test_set_iy_instruction_with_register(asm_process):
    """結果をレジスタにも格納する SET 0, (iy+10), b は FD CB 0A C0 になる。"""
    # set 0, (iy+10), b は FD CB 0A C0 になる
    src = [{"line": 1, "asm": ["set", "0", ",", "(", "iy", "+", "10", ")", ",", "b"]}]
    asm_list = asm_process(src, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xFD, 0xCB, 0x0A, 0xC0]


def test_jr_instruction_backward(asm_process):
    """後ろへ飛ぶ JR は、負の変位になる。"""
    # LABEL:
    #   nop
    #   jr LABEL
    #
    # Address:
    # 0000: 00 (nop)
    # 0001: 18 xx (jr)
    # jrオペランドのPCは0003。ターゲットは0000。オフセット = 0 - 3 = -3 (0xFD)
    src_data = [
        {"line": 1, "asm": ["org", "0x0000"]},
        {"line": 2, "asm": ["LABEL", ":"]},
        {"line": 3, "asm": ["nop"]},
        {"line": 4, "asm": ["jr", "LABEL"]},
    ]
    asm_list = asm_process(src_data)
    assert asm_list[2]["opcode"] == [0x18, 0xFD]


def test_equ_directive(asm_process):
    """EQU で定義した名前は、その値に置き換わる。"""
    src_data = [
        {"line": 1, "asm": ["VAL", ":", "equ", "0x10"]},
        {"line": 2, "asm": ["ld", "a", ",", "VAL"]},
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0x3E, 0x10]


def test_label_with_offset(asm_process):
    """ラベルに数を足した式（`LABEL+1`）をオペランドに書ける。"""
    src_data = [
        {"line": 1, "asm": ["org", "0x100"]},
        {"line": 2, "asm": ["LABEL", ":", "nop"]},
        {"line": 3, "asm": ["nop"]},
        {"line": 4, "asm": ["ld", "a", ",", "(", "LABEL", "+", "1", ")"]},
    ]
    asm_list = asm_process(src_data)
    # LABELは0x100。LABEL+1は0x101。
    # ld a, (0x0101) は 3A 01 01 になる
    assert asm_list[3]["opcode"] == [0x3A, 0x01, 0x01]


def test_expression_with_precedence(asm_process):
    """式の乗算は加算より先に計算する。"""
    src_data = [
        {"line": 1, "asm": ["VAL", ":", "equ", "10"]},
        {
            "line": 2,
            "asm": ["dw", "5", "+", "VAL", "*", "2"],
        },  # 式は 5 + 10 * 2 = 25 と評価される
    ]
    asm_list = asm_process(src_data)
    # dw 25 は 19 00 になる
    assert asm_list[0]["opcode"] == [0x19, 0x00]


def test_relative_jump_out_of_range(asm_process):
    """飛び先が JR の届く範囲の外にあるとエラーになる。"""
    # jr命令のジャンプ先が遠すぎる(-132バイト)ケース
    src_data = [{"line": 1, "asm": ["org", "0x00"]}, {"line": 2, "asm": ["LABEL", ":"]}]
    # 129個のnop命令を追加して距離を稼ぐ
    src_data.extend([{"line": i, "asm": ["nop"]} for i in range(3, 132)])
    src_data.append({"line": 132, "asm": ["jr", "LABEL"]})

    with pytest.raises(ValueError, match="Relative jump out of range"):
        asm_process(src_data)


def test_error_unknown_mnemonic(asm_process):
    """未知のニーモニックは 'Unknown mnemonic' エラーになる"""
    src_data = [{"line": 5, "asm": ["xyz", "a", ",", "b"]}]
    with pytest.raises(ValueError, match=r"Unknown mnemonic 'xyz' on line 5"):
        asm_process(src_data)


def test_error_invalid_operand_combination(asm_process):
    """既知のニーモニックでもオペランドが不正なら 'Invalid operand combination' エラーになる"""
    # ld a, bc は存在しない命令の組み合わせ
    src_data = [{"line": 3, "asm": ["ld", "a", ",", "bc"]}]
    with pytest.raises(
        ValueError, match=r"Invalid operand combination for 'ld' on line 3"
    ):
        asm_process(src_data)


def test_error_byte_out_of_range_includes_line(asm_process):
    """1 バイトに収まらない値のエラーメッセージに、行番号が含まれる。"""
    src_data = [{"line": 7, "asm": ["ld", "a", ",", "0x100"]}]
    with pytest.raises(ValueError, match=r"Byte value 256 out of range on line 7"):
        asm_process(src_data)


def test_rst_instruction(asm_process):
    """RST の飛び先は、opcode の中のビットになる（オペランドのバイトは無い）。"""
    src_data = [
        {"line": 1, "asm": ["rst", "0x00"]},
        {"line": 2, "asm": ["rst", "0x08"]},
        {"line": 3, "asm": ["rst", "0x10"]},
        {"line": 4, "asm": ["rst", "0x38"]},
    ]
    asm_list = asm_process(src_data)
    assert asm_list[0]["opcode"] == [0xC7]
    assert asm_list[1]["opcode"] == [0xCF]
    assert asm_list[2]["opcode"] == [0xD7]
    assert asm_list[3]["opcode"] == [0xFF]


def test_assemble_chunks_basic(assembler):
    """assemble_chunks で複数チャンクが連結アセンブルできる"""
    chunks = [
        ("preamble", ["    org 0x0100\n"]),
        ("main", ["    ld a, 0x42\n", "    ret\n"]),
    ]
    result = assembler.assemble_chunks(chunks)
    # opcode を持つ項目のバイト列を連結
    bytes_out = []
    for p in result:
        bytes_out.extend(p.get("opcode", []))
    assert bytes_out == [0x3E, 0x42, 0xC9]


def test_assemble_chunks_file_in_error_message(assembler):
    """assemble_chunks のエラーメッセージにチャンク名と行番号が含まれる"""
    chunks = [
        ("header.asm", ["    nop\n"]),
        ("main.asm", ["    ld a, 0x100\n"]),  # バイト範囲外
    ]
    with pytest.raises(ValueError, match=r"on line 1 in main\.asm"):
        assembler.assemble_chunks(chunks)


def test_assemble_lines_no_file_in_error_message(assembler):
    """assemble_lines は file=None なのでエラーメッセージにファイル名が含まれない"""
    with pytest.raises(ValueError, match=r"on line 1 \(") as exc_info:
        assembler.assemble_lines(["    ld a, 0x100\n"])
    assert " in " not in str(exc_info.value)


def test_assemble_lines_with_file_parameter(assembler):
    """assemble_lines に file パラメータを指定するとエラーメッセージに含まれる"""
    with pytest.raises(ValueError, match=r"on line 1 in custom\.asm"):
        assembler.assemble_lines(["    ld a, 0x100\n"], file="custom.asm")


def test_the_error_messages_quoted_in_the_guide_are_exact(assembler):
    """`guide/python-api.md` が載せているエラーメッセージと一字一句一致すること。

    あの例は**エラーになるのが正しい結果**なので、コード例を実行する検査の印
    （`<!-- check:run -->`）を付けられず、その検査の対象にならない。実際、
    `from pz80 import Asm` の書き漏れに長く気づかなかった。出力を確かめる検査は
    tests/ に置く方針なので、ここに置く。

    文面を変えるときは `guide/python-api.md` も直すこと。
    """
    quoted = {
        None: "Byte value 300 out of range on line 1 (expected -128 to 255)",
        "main_code": (
            "Byte value 300 out of range on line 1 in main_code (expected -128 to 255)"
        ),
    }
    for file, want in quoted.items():
        with pytest.raises(ValueError) as exc:
            assembler.assemble_lines(["ld a, 300"], file=file)
        assert str(exc.value) == want


def test_file_appears_in_result_records(assembler):
    """file は戻り値の各要素の "file" キーにも入る。

    エラーメッセージ用だけではなく、リスティングを組むときに入力行を
    引き当てるキーになる。
    """
    with_file = assembler.assemble_lines(["    NOP"], file="main_code")
    assert with_file[0]["file"] == "main_code"

    without = assembler.assemble_lines(["    NOP"])
    assert without[0]["file"] is None


def test_assemble_lines_equals_single_chunk(assembler):
    """assemble_lines(lines, file=X) は assemble_chunks([(X, lines)]) と等価"""
    lines = ["    ORG 0x100", "LBL:", "    JP LBL"]
    assert assembler.assemble_lines(lines, file="x") == assembler.assemble_chunks(
        [("x", lines)]
    )


def test_assemble_lines_calls_are_independent(assembler):
    """呼び出しごとに状態を持ち越さない（ORG もラベルも引き継がない）"""
    assembler.assemble_lines(["    ORG 0x8000", "    NOP"])
    result = assembler.assemble_lines(["    RET"])
    assert len(result) == 1
    assert result[0]["base"] + result[0]["offset"] == 0  # ORG 0x8000 は残らない


def test_im_instruction(asm_process):
    """IM のモードは、opcode の中のビットになる（オペランドのバイトは無い）。"""
    src_data = [
        {"line": 1, "asm": ["im", "0"]},
        {"line": 2, "asm": ["im", "1"]},
        {"line": 3, "asm": ["im", "2"]},
    ]
    asm_list = asm_process(src_data)
    assert asm_list[0]["opcode"] == [0xED, 0x46]
    assert asm_list[1]["opcode"] == [0xED, 0x56]
    assert asm_list[2]["opcode"] == [0xED, 0x5E]


def test_error_word_out_of_range_includes_line(asm_process):
    """16 ビットに収まらない値のエラーメッセージに、行番号が含まれる。"""
    src_data = [{"line": 12, "asm": ["ld", "hl", ",", "0x10000"]}]
    with pytest.raises(ValueError, match=r"Word value 65536 out of range on line 12"):
        asm_process(src_data)


def test_conditional_jump(asm_process):
    """条件付きの JP をアセンブルできる。"""
    src_data = [
        {"line": 1, "asm": ["org", "0x100"]},
        {"line": 2, "asm": ["LABEL", ":"]},
        {"line": 3, "asm": ["jp", "z", ",", "LABEL"]},
    ]
    asm_list = asm_process(src_data)
    # jp z, 0x0100 は CA 00 01 になる
    assert asm_list[1]["opcode"] == [0xCA, 0x00, 0x01]


def test_expression_with_subtraction(asm_process):
    """ラベル同士の引き算を式に書ける。"""
    src_data = [
        {"line": 1, "asm": ["org", "0x100"]},
        {"line": 2, "asm": ["L1", ":"]},
        {"line": 3, "asm": ["nop"]},
        {"line": 4, "asm": ["L2", ":"]},
        {
            "line": 5,
            "asm": ["dw", "L2", "-", "L1"],
        },  # 式は L2 (0x101) - L1 (0x100) = 1 と評価される
    ]
    asm_list = asm_process(src_data)
    # dw 1 は 01 00 になる
    assert asm_list[3]["opcode"] == [0x01, 0x00]


def test_expression_with_parentheses(asm_process):
    """式の括弧の中は先に計算する。"""
    src_data = [
        {"line": 1, "asm": ["VAL", ":", "equ", "10"]},
        {
            "line": 2,
            "asm": ["dw", "(", "VAL", "+", "5", ")", "*", "2"],
        },  # 式は (10 + 5) * 2 = 30 と評価される
    ]
    asm_list = asm_process(src_data)
    # dw 30 は 1E 00 になる
    assert asm_list[0]["opcode"] == [0x1E, 0x00]


def test_assemble_function_basic():
    """`assemble()` は、ソースの文字列からバイト列を作る。"""
    src = "ld a, 0x10"
    binary = assemble(src)
    assert binary == b"\x3e\x10"


def test_assemble_function_with_gap():
    """`assemble()` は、ORG で空いた所を 0 で埋める。"""
    src = """
    org 0x0000
    db 0xAA
    org 0x0002
    db 0xBB
    """
    binary = assemble(src)
    assert binary == b"\xaa\x00\xbb"


def test_assemble_function_with_equ():
    """`assemble()` のソースで EQU を使える。"""
    src = """
    VAL: EQU 0x20
    ld a, VAL
    """
    binary = assemble(src)
    assert binary == b"\x3e\x20"


def test_assemble_function_with_label_forward_ref():
    """`assemble()` で、後ろで定義するラベルを参照できる。"""
    # 0x0000: 18 01 (jr 0x0003 -> offset 1)
    # 0x0002: 00    (nop)
    # 0x0003: 76    (halt)
    src = """
        jr TARGET
        nop
    TARGET:
        halt
    """
    binary = assemble(src)
    assert binary == b"\x18\x01\x00\x76"


def test_assemble_function_with_label_backward_ref():
    """`assemble()` で、前で定義したラベルを参照できる。"""
    # 0x0000: 00    (nop)
    # 0x0001: 18 FD (jr 0x0000 -> offset -3 -> 0xFD)
    src = """
    START:
        nop
        jr START
    """
    binary = assemble(src)
    assert binary == b"\x00\x18\xfd"


# --- EQU の名前は大文字と小文字を区別しない ---


def test_equ_case_insensitive_usage(asm_process):
    """EQU で定義した名前を小文字で参照できる。"""
    src_data = [
        {"line": 1, "asm": ["PORT", ":", "equ", "0x10"]},
        {"line": 2, "asm": ["ld", "a", ",", "port"]},  # 小文字で参照
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0x3E, 0x10]


def test_equ_case_insensitive_mixed(asm_process):
    """EQU で定義した名前を、大文字と小文字を混ぜて参照できる。"""
    src_data = [
        {"line": 1, "asm": ["MaxVal", ":", "equ", "0xFF"]},
        {"line": 2, "asm": ["ld", "a", ",", "MAXVAL"]},  # 全大文字で参照
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0x3E, 0xFF]


def test_equ_duplicate_case_insensitive_error(asm_process):
    """大文字と小文字だけが違う名前を 2 回定義すると、重複としてエラーになる。"""
    src_data = [
        {"line": 1, "asm": ["CONST", ":", "equ", "10"]},
        {"line": 2, "asm": ["const", ":", "equ", "20"]},  # 同一シンボル（ケース違い）
    ]
    with pytest.raises(ValueError, match="Duplicate label definition"):
        asm_process(src_data, to_pass1=True)


# --- 変位と即値に、複数のトークンからなる式を書ける ---


def test_ld_ix_expression_displacement(asm_process):
    """LD (IX+式), n の変位に、複数のトークンからなる式を書ける。"""
    # LD (IX + 2*3), 0x05 -> LD (IX+6), 0x05 -> DD 36 06 05
    src_data = [
        {"line": 1, "asm": ["ld", "(", "ix", "+", "2", "*", "3", ")", ",", "0x05"]},
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xDD, 0x36, 0x06, 0x05]


def test_ld_iy_expression_both_operands(asm_process):
    """LD (IY+式), 式 の変位と即値の両方に、複数のトークンからなる式を書ける。"""
    # LD (IY + 1+1), 0x10+5 -> LD (IY+2), 21 -> FD 36 02 15
    src_data = [
        {
            "line": 1,
            "asm": ["ld", "(", "iy", "+", "1", "+", "1", ")", ",", "0x10", "+", "5"],
        },
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xFD, 0x36, 0x02, 0x15]


def test_ld_ix_equ_displacement(asm_process):
    """LD (IX+名前), n の変位に、EQU で定義した名前を書ける。"""
    # OFFSET: EQU 4 * 2   -> 8
    # LD (IX+OFFSET), 0x01 -> LD (IX+8), 0x01 -> DD 36 08 01
    src_data = [
        {"line": 1, "asm": ["OFFSET", ":", "equ", "4", "*", "2"]},
        {"line": 2, "asm": ["ld", "(", "ix", "+", "OFFSET", ")", ",", "0x01"]},
    ]
    asm_list = asm_process(src_data, to_pass1=True)
    assert asm_list[0]["opcode"] == [0xDD, 0x36, 0x08, 0x01]


# --- $ (current address) tests ---


def test_dollar_in_db(assembler):
    """`DB $` は、その行の現在のアドレスを出力する。"""
    result = assembler.assemble_lines(["org 0x0042\n", "db $\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x42]  # $=0x0042


def test_dollar_relative_jump(assembler):
    """`JR $` は自分自身へ飛ぶ（変位は -2）。"""
    result = assembler.assemble_lines(["org 0x0000\n", "jr $\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x18, 0xFE]  # JR -2 -> 0x18 0xFE


# --- END directive tests ---


def test_end_stops_assembly(assembler):
    """END より後の行はアセンブルしない。"""
    result = assembler.assemble_lines(
        ["org 0x0000\n", "nop\n", "end\n", "ld a, 0x01\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00]  # nop のみ


def test_end_at_start(assembler):
    """先頭に END があれば、何もアセンブルしない。"""
    result = assembler.assemble_lines(["org 0x0000\n", "end\n", "nop\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == []


@pytest.mark.parametrize(
    "src",
    [
        ["jp AFTER\n", "end\n", "AFTER: nop\n"],
        ["ld a, AFTER\n", "end\n", "AFTER: equ 5\n"],
    ],
)
def test_symbol_defined_after_end_is_undefined(assembler, src):
    """END より後ろのラベルと EQU は、無かったものとして扱う。

    以前は前処理が END の後ろも読んでいたので、ラベルの参照が黙って
    アドレス 0 になり、EQU は効いていた。
    """
    with pytest.raises(ValueError, match="Undefined symbol 'AFTER'"):
        assembler.assemble_lines(src)


@pytest.mark.parametrize(
    "after",
    [
        ["FIRST: nop\n"],  # 重複したラベル
        ["endif\n"],  # 対応する IF の無い ENDIF
        ["if 1\n"],  # 閉じていない IF
        ["org XYZ\n"],  # 読めない ORG
    ],
)
def test_errors_after_end_are_ignored(assembler, after):
    """END より後ろの行は、誤りがあってもエラーにしない。"""
    result = assembler.assemble_lines(["FIRST: nop\n", "end\n", *after])
    assert _opcodes(result) == [0x00]


def test_end_inside_if_needs_no_endif(assembler):
    """IF の中の END で止まったときは、IF が閉じていなくてもエラーにしない。"""
    result = assembler.assemble_lines(["if 1\n", "nop\n", "end\n", "endif\n"])
    assert _opcodes(result) == [0x00]


def test_end_in_inactive_block_does_not_stop(assembler):
    """条件が偽のブロックにある END では止まらない。"""
    result = assembler.assemble_lines(["if 0\n", "end\n", "endif\n", "halt\n"])
    assert _opcodes(result) == [0x76]


def test_label_on_the_end_line_is_defined(assembler):
    """END と同じ行のラベルは定義される。後ろの行は読まない。"""
    result = assembler.assemble_lines(
        ["org 0x0100\n", "jp LAST\n", "LAST: end\n", "nop\n"]
    )
    assert _opcodes(result) == [0xC3, 0x03, 0x01]  # jp 0x0103


def test_end_stops_the_following_chunks(assembler):
    """END の後ろのチャンクも、無かったものとして扱う。"""
    chunks = [("a.asm", ["jp AFTER\n", "end\n"]), ("b.asm", ["AFTER: nop\n"])]
    with pytest.raises(ValueError, match="Undefined symbol 'AFTER'"):
        assembler.assemble_chunks(chunks)


def test_rows_after_end_are_not_in_the_result(assembler):
    """END より後ろの EQU / ORG の行は、戻り値に入らない。"""
    result = assembler.assemble_lines(
        ["VAL: equ 1\n", "nop\n", "end\n", "VAL2: equ 2\n", "org 5\n"]
    )
    assert [item["line"] for item in result] == [1, 2]


# --- ラベルを含む式の値 ---


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("ld a, HERE - 0x1F0", [0x3E, 0x10]),
        ("ld a, (ix + HERE - 0x1F0)", [0xDD, 0x7E, 0x10]),
        ("ld (ix + HERE - 0x1FF), HERE - 0x1F0", [0xDD, 0x36, 0x01, 0x10]),
        ("ld a, 0x400 / HERE", [0x3E, 0x02]),
        ("ld a, 0x210 % HERE", [0x3E, 0x10]),
        ("ld a, 1 << HERE - 0x1FE", [0x3E, 0x04]),
        ("ld hl, 0x400 / HERE", [0x21, 0x02, 0x00]),
        ("db HERE - 0x1F0", [0x10]),
        ("db 0x400 / HERE", [0x02]),
        ("dw 0x210 % HERE", [0x10, 0x00]),
    ],
)
def test_expression_with_label_uses_the_real_address(assembler, line, expected):
    """ラベルを含む式は、アドレスが決まってから値を調べる。

    以前は Pass 1 がラベルを仮の 0 として計算し、その値で範囲とゼロ除算を
    調べていたので、正しい式がエラーになっていた。
    """
    result = assembler.assemble_lines(["org 0x0200\n", f"HERE: {line}\n"])
    assert _opcodes(result) == expected


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("ld a, HERE", "Byte value 512 out of range"),
        ("db HERE", "DB value out of byte range"),
        ("ld a, 1 / (HERE - 0x200)", "Division by zero in expression"),
        ("ld a, 1 % (HERE - 0x200)", "Division by zero in expression"),
        ("ld a, HERE + 1 / 0", "Division by zero in expression"),
        ("ld a, 1 << HERE - 0x201", "Negative shift count in expression"),
    ],
)
def test_expression_with_label_is_checked_in_pass2(assembler, line, message):
    """ラベルを含む式が本当に誤りなら、ファイル名と行番号付きのエラーになる。"""
    lines = ["org 0x0200\n", f"HERE: {line}\n"]
    with pytest.raises(ValueError, match=f"{message}.* on line 2 in main.asm"):
        assembler.assemble_lines(lines, file="main.asm")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("ld a, 5 / 0", "Division by zero in expression on line 1"),
        ("ld a, 5 % 0", "Division by zero in expression on line 1"),
        ("ld a, 1 << -1", "Negative shift count in expression on line 1"),
        ("ld a, 5 +", "Unexpected end of expression on line 1"),
        ("ld a, 'ABC'", "must be 1 or 2 characters on line 1"),
        ("db 5 % 0", "Invalid operand for DB on line 1"),
        ("dw 5 % 0", "Division by zero in expression on line 1"),
        ("dw 1 << -1", "Negative shift count in expression on line 1"),
        ("ds 5 % 0", "Invalid count expression for DS on line 1"),
        ("VAL: equ 5 % 0", "Invalid expression for EQU on line 1"),
        ("if 5 % 0", "Invalid IF condition on line 1"),
    ],
)
def test_expression_error_tells_the_reason_and_the_line(assembler, line, message):
    """式の誤りは、理由と行番号の付いたエラーになる。

    以前は `ld a, 5 / 0` が「`/` が未定義」になり、`%` のゼロ除算には行番号が
    無かった。
    """
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines([line + "\n"])


# --- EQU とラベルの綴りの重なり ---


@pytest.mark.parametrize(
    "src",
    [
        ["Speed: nop\n", "SPEED: equ 5\n", "jp Speed\n"],
        ["SPEED: equ 5\n", "Speed: nop\n", "jp Speed\n"],
        ["speed: equ 5\n", "Speed: nop\n", "jp Speed\n"],
    ],
)
def test_label_and_equ_differing_only_in_case_is_error(assembler, src):
    """大文字・小文字だけが違う EQU とラベルは、定義の順番によらず重複にする。

    EQU は大文字・小文字を区別しないので、どちらを指すかを決められない。以前は
    `jp Speed` が黙って JP 0x0005 になっていた。
    """
    with pytest.raises(ValueError, match="Duplicate label definition .* on line 2"):
        assembler.assemble_lines(src)


def test_define_and_label_differing_only_in_case_is_error(tmp_path, assembler):
    """`-D` で渡した名前とラベルが、大文字・小文字だけ違うときも重複にする。"""
    source = tmp_path / "main.asm"
    source.write_text("Debug: nop\n jp Debug\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate label definition 'Debug'"):
        assembler.exec(str(source), defines={"DEBUG": 1})


def test_labels_differing_only_in_case_are_distinct(assembler):
    """ラベルどうしは、大文字・小文字が違えば別のラベルになる。"""
    result = assembler.assemble_lines(
        ["Start: nop\n", "START: jp Start\n", "jp START\n"]
    )
    assert _opcodes(result) == [0x00, 0xC3, 0x00, 0x00, 0xC3, 0x01, 0x00]


# --- 64KB の終わり ---


@pytest.mark.parametrize("address", ["0x10000", "65536", "0x12345"])
def test_org_beyond_64k_is_an_error(assembler, address):
    """0xFFFF を超える ORG は、後ろに命令が無くてもエラーになる。"""
    with pytest.raises(ValueError, match="ORG address out of range .* on line 2"):
        assembler.assemble_lines(["nop\n", f"org {address}\n"])


@pytest.mark.parametrize(
    ("line", "size"),
    [
        ("ld a, 1", 2),
        ("db 1, 2", 2),
        ("dw 1", 2),
        ("ds 2", 2),
        ("ds 0x7FFFFFFFFFFFFFFF", 0x7FFFFFFFFFFFFFFF),  # バイト列を作る前に止まる
        ("align 0x20000", 0x10001),
    ],
)
def test_bytes_beyond_64k_are_an_error(assembler, line, size):
    """0xFFFF を超えてバイトを置く行は、エラーになる。"""
    message = f"Output goes past 0xFFFF on line 2: {size} bytes at 0xFFFF"
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(["org 0xFFFF\n", f"{line}\n"])


def test_bytes_after_the_last_address_are_an_error(assembler):
    """0xFFFF まで埋めた後に続く行も、エラーになる。"""
    message = "Output goes past 0xFFFF on line 3: 1 bytes at 0x10000"
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(["org 0xFFFF\n", "nop\n", "halt\n"])


@pytest.mark.parametrize("line", ["halt", "db 0x76", "ds 1, 0x76"])
def test_last_byte_of_64k_can_be_used(assembler, line):
    """0xFFFF ちょうどで終わる行は書ける。"""
    result = assembler.assemble_lines(["org 0xFFFF\n", f"{line}\n"])
    assert _opcodes(result) == [0x76]


def test_label_at_the_end_of_64k_can_be_used(assembler):
    """64KB の終わりに置いたラベル（0x10000）で、大きさを計算できる。

    バイトを出さない行（`ds 0` や、境界上の `align`）も、そこに書ける。
    """
    lines = ["org 0xFFF8\n", "TBL: ds 8, 0x76\n", "TBL_END:\n", "ds 0\n", "align 16\n"]
    result = assembler.assemble_lines([*lines, "org 0\n", "db TBL_END - TBL\n"])
    assert _opcodes(result) == [*([0x76] * 8), 8]


# --- 1 バイトに収まらない文字 ---


@pytest.mark.parametrize(
    "line", ['db "漢"', 'db "A漢B"', "db 'Aあ'", "dw 'Aあ'", "dw 'あA'", "ld hl, 'Aあ'"]
)
def test_character_that_does_not_fit_in_a_byte_is_an_error(assembler, line):
    """1 文字を 1 バイトに置く所に 0xFF を超える文字を書くと、エラーになる。

    以前の `db` は行番号の無いエラーになり、2 文字のリテラルは、隣の文字と
    混ざった値を黙って出していた。
    """
    message = "Character '[漢あ]' does not fit in a byte on line 1 in main.asm"
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines([f"{line}\n"], file="main.asm")


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('db "Aé"', [0x41, 0xE9]),
        ("dw 'Aé'", [0xE9, 0x41]),
        ("dw 'あ'", [0x42, 0x30]),  # 1 文字の dw は、文字コードを 2 バイトで出す
    ],
)
def test_characters_that_fit_are_accepted(assembler, line, expected):
    """0xFF までの文字と、2 バイトに収まる 1 文字の DW は書ける。"""
    assert _opcodes(assembler.assemble_lines([f"{line}\n"])) == expected


# --- 疑似命令の負数 ---


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("db -1", [0xFF]),
        ("db -128", [0x80]),
        ("db 255", [0xFF]),
        ("db 1 - 2, 3, -3", [0xFF, 0x03, 0xFD]),
        ("db HERE - 0x101", [0xFF]),  # 値は Pass 2 で決まる
        ("dw -1", [0xFF, 0xFF]),
        ("dw -2, 0x1234", [0xFE, 0xFF, 0x34, 0x12]),
        ("dw -32768", [0x00, 0x80]),
        ("dw 65535", [0xFF, 0xFF]),
        ("dw HERE - 0x102", [0xFE, 0xFF]),
        ("ds 3, -1", [0xFF, 0xFF, 0xFF]),
        ("ds 1, -128", [0x80]),
    ],
)
def test_directives_accept_negative_values(assembler, line, expected):
    """疑似命令の値は、命令のオペランドと同じように負数でも書ける（2 の補数になる）。"""
    result = assembler.assemble_lines(["org 0x0100\n", f"HERE: {line}\n"])
    assert _opcodes(result) == expected


def test_align_accepts_negative_fill(assembler):
    """ALIGN の埋める値も負数で書ける。"""
    result = assembler.assemble_lines(["org 0x0101\n", "align 4, -2\n"])
    assert _opcodes(result) == [0xFE, 0xFE, 0xFE]


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("db -129", r"DB value out of byte range \(-128 to 255\)"),
        ("db 256", r"DB value out of byte range \(-128 to 255\)"),
        ("db HERE - 0x200", r"DB value out of byte range \(-128 to 255\)"),
        ("dw -32769", r"DW value out of word range \(-32768 to 65535\)"),
        ("dw 65536", r"DW value out of word range \(-32768 to 65535\)"),
        ("ds 2, -129", r"DS fill value out of byte range \(-128 to 255\)"),
        ("align 4, -129", r"ALIGN fill value out of byte range \(-128 to 255\)"),
    ],
)
def test_directive_range_errors_show_the_accepted_range(assembler, line, message):
    """範囲外の値のエラーは、書ける範囲を示す。"""
    with pytest.raises(ValueError, match=f"{message} on line 2"):
        assembler.assemble_lines(["org 0x0100\n", f"HERE: {line}\n"])


def test_ds_count_cannot_be_negative(assembler):
    """DS のバイト数は、値と違って負数にできない。"""
    with pytest.raises(ValueError, match="DS count must be a non-negative integer"):
        assembler.assemble_lines(["ds -1\n"])


# --- DS directive tests ---


def test_ds_basic_assembly(assembler):
    """DS は、指定したバイト数を 0 で埋める。"""
    result = assembler.assemble_lines(["org 0x0000\n", "ds 4\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0, 0, 0, 0]


def test_ds_with_fill_assembly(assembler):
    """DS は、2 つ目のオペランドで埋める値を指定できる。"""
    result = assembler.assemble_lines(["org 0x0000\n", "ds 3, 0xFF\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xFF, 0xFF, 0xFF]


def test_ds_advances_address_for_labels(assembler):
    """DS の後ろのラベルは、DS の分だけ進んだアドレスになる。"""
    result = assembler.assemble_lines(["org 0x0100\n", "ds 4\n", "AFTER:\n", "nop\n"])
    label_addr = next(
        (
            item["base"] + item["offset"]
            for item in result
            if item.get("label") == "AFTER"
        ),
        None,
    )
    assert label_addr == 0x0104


# --- ALIGN ---


@pytest.mark.parametrize(
    ("org", "boundary", "expected"),
    [
        (0x0100, 16, 0),  # 既に境界上 -> 0 バイト
        (0x0101, 16, 15),
        (0x0103, 16, 13),
        (0x010F, 16, 1),
        (0x0101, 1, 0),  # ALIGN 1 は常に何もしない
        (0x02F0, 0x100, 16),
        (0x0001, 2, 1),
    ],
)
def test_align_pads_to_boundary(assembler, org, boundary, expected):
    """ALIGN は現在アドレスから次の境界までを埋める"""
    result = assembler.assemble_lines([f"org 0x{org:04X}\n", f"align {boundary}\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0] * expected


def test_align_with_fill(assembler):
    """ALIGN の 2 つ目のオペランドは DS と同じ fill 値"""
    result = assembler.assemble_lines(["org 0x0101\n", "align 8, 0xFF\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xFF] * 7


def test_align_advances_address_for_labels(assembler):
    """ALIGN 直後のラベルは境界アドレスになる"""
    src = ["org 0x0100\n", "nop\n", "align 16\n", "TBL:\n", "nop\n"]
    result = assembler.assemble_lines(src)
    label_addr = next(
        item["base"] + item["offset"] for item in result if item.get("label") == "TBL"
    )
    assert label_addr == 0x0110


def test_align_boundary_can_be_an_expression(assembler):
    """境界は定義済み EQU を含む式で書ける"""
    src = ["N: equ 8\n", "org 0x0101\n", "align N * 2\n"]
    result = assembler.assemble_lines(src)
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0] * 15


def test_align_uses_absolute_address_not_org_offset(assembler):
    """境界は ORG からの相対ではなく絶対アドレスに対して取る"""
    result = assembler.assemble_lines(["org 0x0108\n", "align 16\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0] * 8


def test_align_matches_the_ds_idiom(assembler):
    """`ds 16 - ($ & 0x0F)` と同じ結果になる（README が示していた書き方）"""
    # halt (0x76) は詰め物の 0x00 と見分けがつくので、
    # 「どこまでが命令でどこからが詰め物か」がそのまま読める。
    src = ["org 0x0100\n", "halt\n", "halt\n", "halt\n"]
    by_align = assembler.assemble_lines([*src, "align 16\n"])
    by_ds = assembler.assemble_lines([*src, "ds 16 - ($ & 0x0F)\n"])
    expected = [0x76, 0x76, 0x76, *([0] * 13)]
    assert _opcodes(by_align) == expected
    assert _opcodes(by_ds) == expected


def test_align_in_inactive_block_has_no_effect(assembler):
    """無効ブロック内の ALIGN は効かない"""
    src = ["org 0x0100\n", "nop\n", "if 0\n", "align 16\n", "endif\n", "halt\n"]
    result = assembler.assemble_lines(src)
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0x76]


def test_align_without_org_starts_from_zero(assembler):
    """ORG 未指定でも アドレス 0 基準で揃う"""
    result = assembler.assemble_lines(["nop\n", "align 4\n", "halt\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0, 0, 0, 0x76]


@pytest.mark.parametrize(
    ("src", "message"),
    [
        (["align 10\n"], "ALIGN boundary must be a power of 2"),
        (["align 24\n"], "ALIGN boundary must be a power of 2"),
        (["align 0\n"], "ALIGN boundary must be a positive integer"),
        (["align -8\n"], "ALIGN boundary must be a positive integer"),
        (["align 8, 256\n"], "ALIGN fill value out of byte range"),
        (["align\n"], "ALIGN requires at least one operand"),
    ],
)
def test_align_errors(assembler, src, message):
    """ALIGN のオペランドエラー"""
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(["org 0x0101\n", *src])


def test_align_is_a_reserved_word(assembler):
    """ALIGN はラベル名に使えない"""
    with pytest.raises(ValueError, match="Reserved word"):
        assembler.assemble_lines(["align: nop\n"])


# --- DS / ALIGN はラベルを参照できない ---
#
# サイズがそれ以降のアドレスを動かすため、値は Pass 1 で確定していなければ
# ならない。以前は素通しして仮アドレス 0 で評価しており、`ds LATER` が
# エラーも警告も無しに 0 バイトを出していた。


@pytest.mark.parametrize(
    ("src", "message"),
    [
        # 前方参照
        (["ds SIZE\n", "SIZE: nop\n"], "DS count cannot reference a label"),
        # 後方参照も同じ。Pass 1 の評価器はアドレスが確定済みでも仮値 0 を返す
        (["SIZE: nop\n", "ds SIZE\n"], "DS count cannot reference a label"),
        # 式の途中でも見つける
        (["ds SIZE * 2\n", "SIZE: nop\n"], "DS count cannot reference a label"),
        (["ds 4, SIZE\n", "SIZE: nop\n"], "DS fill cannot reference a label"),
        (["align SIZE\n", "SIZE: nop\n"], "ALIGN boundary cannot reference a label"),
        (["align 8, SIZE\n", "SIZE: nop\n"], "ALIGN fill cannot reference a label"),
    ],
)
def test_ds_and_align_reject_label_operands(assembler, src, message):
    """DS / ALIGN のオペランドにラベルを書いたらエラーになる"""
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(["org 0x0101\n", *src])


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        # EQU は前処理で値へ置換済みなので通る
        (["N: equ 4\n", "org 0x0100\n", "ds N\n"], [0] * 4),
        (["N: equ 3\n", "V: equ 0xFF\n", "org 0x0100\n", "ds N, V\n"], [0xFF] * 3),
        # $ はラベルではない
        (["org 0x0103\n", "ds 16 - ($ & 0x0F)\n"], [0] * 13),
        (["N: equ 8\n", "org 0x010D\n", "align N * 2\n"], [0] * 3),
    ],
)
def test_ds_and_align_still_accept_constants(assembler, src, expected):
    """定数式と $ は従来どおり使える（ラベル検査で巻き込まない）"""
    assert _opcodes(assembler.assemble_lines(src)) == expected


def test_db_and_dw_still_accept_labels(assembler):
    """DB / DW は Pass 2 で評価し直すのでラベルを書ける"""
    result = assembler.assemble_lines(["org 0x0100\n", "dw TARGET\n", "TARGET: nop\n"])
    assert _opcodes(result) == [0x02, 0x01, 0x00]


# --- ORG 未指定時のベースアドレス ---


def test_label_resolves_from_zero_without_org(assembler):
    """ORG 未指定でもラベルは アドレス 0 基準で解決される。

    以前は未確定を表す -1 で初期化しており、それがそのままアドレスとして
    使われて `jp loop` が JP 0xFFFF になっていた。
    """
    result = assembler.assemble_lines(["loop:\n", "nop\n", "jp loop\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0xC3, 0x00, 0x00]  # nop / jp 0x0000


def test_label_base_is_zero_without_org(assembler):
    """ORG 未指定時の base は 0（負のセンチネルが残らない）"""
    result = assembler.assemble_lines(["start:\n", "nop\n"])
    assert all(item.get("base", 0) >= 0 for item in result)
    label = next(item for item in result if item.get("label") == "start")
    assert label["base"] + label["offset"] == 0x0000


def test_dollar_resolves_from_zero_without_org(assembler):
    """ORG 未指定でも $ は アドレス 0 基準で解決される"""
    result = assembler.assemble_lines(["nop\n", "db $\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0x01]  # nop / db 0x0001


def test_org_still_overrides_default_base(assembler):
    """ORG を書けば従来どおりそのアドレスが使われる"""
    result = assembler.assemble_lines(["org 0x0100\n", "loop:\n", "jp loop\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xC3, 0x00, 0x01]  # jp 0x0100


# --- 直前と同じアドレスの ORG ---


def test_org_to_the_same_address_restarts_there(assembler):
    """直前と同じアドレスの ORG でも、そのアドレスへ戻る。

    以前はアドレスが変わったかどうかだけを見ていたので 2 つ目の ORG が効かず、
    HERE が 0x0101 になっていた。
    """
    result = assembler.assemble_lines(
        ["org 0x0100\n", "nop\n", "org 0x0100\n", "HERE: dw HERE\n"]
    )
    label = next(item for item in result if item.get("label") == "HERE")
    assert label["base"] + label["offset"] == 0x0100
    assert _opcodes(result) == [0x00, 0x00, 0x01]  # nop / dw 0x0100


def test_org_zero_restarts_after_code_without_org(assembler):
    """ORG の無い先頭（アドレス 0 から）の後に ORG 0 を書いても、0 へ戻る。"""
    result = assembler.assemble_lines(["nop\n", "org 0\n", "HERE: nop\n"])
    label = next(item for item in result if item.get("label") == "HERE")
    assert label["base"] + label["offset"] == 0x0000


def test_org_to_the_same_address_overwrites_the_bytes():
    """戻った先に書いたバイトは、前に置いたバイトを上書きする。"""
    assert assemble("org 0\ndb 1, 2\norg 0\ndb 3\n") == b"\x03\x02"


def test_org_to_the_same_address_across_chunks(assembler):
    """ORG が別のチャンクにあっても、同じアドレスへ戻る。"""
    result = assembler.assemble_chunks(
        [
            ("first.asm", ["org 0x0100\n", "nop\n"]),
            ("second.asm", ["org 0x0100\n", "HERE: nop\n"]),
        ]
    )
    label = next(item for item in result if item.get("label") == "HERE")
    assert label["base"] + label["offset"] == 0x0100


def test_skipped_org_does_not_restart(assembler):
    """条件が偽のブロックにある ORG では戻らない。"""
    result = assembler.assemble_lines(
        ["org 0x0100\n", "nop\n", "if 0\n", "org 0x0100\n", "endif\n", "HERE: nop\n"]
    )
    label = next(item for item in result if item.get("label") == "HERE")
    assert label["base"] + label["offset"] == 0x0101


# --- _pass0 の行種別判定 ---


@pytest.mark.parametrize(
    ("tokens", "expected"),
    [
        (["org", "0x0100"], "org"),
        (["VAL", ":", "equ", "0x10"], "equ"),
        (["LOOP", ":"], "label"),
        (["LOOP", ":", "nop"], "label+opcode"),
        (["nop"], "instruction"),
        (["end"], "end"),
        (["LAST", ":", "end"], "label+end"),
        # `end:` もラベル定義の形なので、予約語チェックで弾かせる。
        (["end", ":"], "label"),
        (["ld", "a", ",", "0x10"], "instruction"),
        # `org:` はラベル定義の形なので ORG 疑似命令として扱わない。
        # ラベルとして扱い、予約語チェックで弾かせる。
        (["org", ":"], "label"),
        (["org", ":", "nop"], "label+opcode"),
    ],
)
def test_classify_line(assembler, tokens, expected):
    """行種別の判定が単体で成立する"""
    assert assembler.preprocessor._classify_line(tokens) == expected


def test_org_directive_survives_reserved_word_check(assembler):
    """ORG が予約語になっても ORG 疑似命令自体は動く。

    以前は ORG 行を判定したあとも同じフローを流れ続け、ラベル用の
    予約語チェックを通過していた。`org` が予約語に入っていなかったから
    たまたま動いていただけで、予約語リストを正すと壊れる状態だった。
    """
    assert "org" in assembler.cpu.reserved
    result = assembler.assemble_lines(["org 0x0100\n", "loop:\n", "jp loop\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xC3, 0x00, 0x01]


def test_equ_directive_survives_reserved_word_check(assembler):
    """EQU が予約語になっても EQU 疑似命令自体は動く"""
    assert "equ" in assembler.cpu.reserved
    result = assembler.assemble_lines(["VAL: equ 5\n", "ld a, VAL\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x05]


@pytest.mark.parametrize(
    "src",
    [
        ["org:\n", "nop\n"],
        ["org: nop\n"],
        ["equ:\n", "nop\n"],
        ["equ: nop\n"],
        ["equ: equ 5\n"],
    ],
)
def test_pseudo_op_names_rejected_as_labels(assembler, src):
    """org / equ をラベル名に使うと予約語として弾かれる。

    以前は使えてしまい、しかも行の形で挙動が変わっていた
    （`org:` だけ "Invalid address format for ORG" という無関係な
    エラーになっていた）。
    """
    with pytest.raises(ValueError, match="Reserved word"):
        assembler.assemble_lines(src)


# --- 条件アセンブル (IF / ELSE / ENDIF) ---


def test_if_true_branch(assembler):
    """条件が真なら IF ブロックが採用される"""
    result = assembler.assemble_lines(
        ["N: equ 1\n", "if N\n", "ld a, 1\n", "else\n", "ld a, 2\n", "endif\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x01]


def test_if_false_takes_else(assembler):
    """条件が偽なら ELSE ブロックが採用される"""
    result = assembler.assemble_lines(
        ["N: equ 0\n", "if N\n", "ld a, 1\n", "else\n", "ld a, 2\n", "endif\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x02]


def test_if_false_without_else_emits_nothing(assembler):
    """ELSE が無く条件が偽ならブロックごと消える"""
    result = assembler.assemble_lines(
        ["N: equ 0\n", "if N\n", "ld a, 1\n", "endif\n", "nop\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00]


def test_nested_if(assembler):
    """ネストした IF が正しく解決される"""
    src = [
        "FOO: equ 1\n",
        "BAR: equ 0\n",
        "if FOO\n",
        "if BAR\n",
        "ld a, 1\n",
        "else\n",
        "ld a, 2\n",
        "endif\n",
        "endif\n",
    ]
    result = assembler.assemble_lines(src)
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x02]


def test_nested_if_inside_inactive_block_is_skipped(assembler):
    """親が無効なら内側の枝は一切採用されない（ELSE も含む）"""
    src = [
        "FOO: equ 0\n",
        "if FOO\n",
        "if 1\n",
        "ld a, 1\n",
        "else\n",
        "ld a, 2\n",
        "endif\n",
        "else\n",
        "ld a, 9\n",
        "endif\n",
    ]
    result = assembler.assemble_lines(src)
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x09]


def test_label_in_inactive_block_is_not_defined(assembler):
    """無効ブロック内のラベルは定義されない"""
    with pytest.raises(ValueError, match="Undefined symbol 'LBL'"):
        assembler.assemble_lines(["if 0\n", "LBL: nop\n", "endif\n", "jp LBL\n"])


def test_org_in_inactive_block_has_no_effect(assembler):
    """無効ブロック内の ORG は効かない"""
    result = assembler.assemble_lines(
        ["if 0\n", "org 0x0100\n", "endif\n", "LBL: nop\n", "jp LBL\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0xC3, 0x00, 0x00]  # LBL は 0x0000


def test_undefined_symbol_in_condition_is_error(assembler):
    """条件式の未定義シンボルはエラー（IFDEF は用意しない方針）"""
    with pytest.raises(ValueError, match="Invalid IF condition"):
        assembler.assemble_lines(["if UNDEF\n", "nop\n", "endif\n"])


def test_undefined_symbol_in_dead_branch_is_ignored(assembler):
    """到達しない枝の条件式は評価しない"""
    result = assembler.assemble_lines(
        ["if 0\n", "if UNDEF\n", "nop\n", "endif\n", "endif\n"]
    )
    assert [item for item in result if "opcode" in item] == []


@pytest.mark.parametrize(
    ("src", "message"),
    [
        (["if 1\n", "nop\n"], "Unterminated IF"),
        (["endif\n"], "ENDIF without matching IF"),
        (["else\n"], "ELSE without matching IF"),
        (["if 1\n", "else\n", "else\n", "endif\n"], "Duplicate ELSE"),
        (["if\n", "endif\n"], "IF requires a condition"),
        (["elseif 1\n", "endif\n"], "ELSEIF without matching IF"),
        (
            ["if 0\n", "else\n", "elseif 1\n", "endif\n"],
            "ELSEIF after ELSE",
        ),
        (["if 0\n", "elseif\n", "endif\n"], "ELSEIF requires a condition"),
    ],
)
def test_conditional_errors(assembler, src, message):
    """条件アセンブルの構造エラー"""
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(src)


def _opcodes(result):
    """アセンブル結果からバイト列を取り出します。

    Args:
        result (list[dict]): `assemble_lines()` などの戻り値。

    Returns:
        list[int]: `opcode` を持つ行のバイトを、行の順に並べたもの。
    """
    return [b for item in result if "opcode" in item for b in item["opcode"]]


@pytest.mark.parametrize(
    ("ver", "expected"),
    [
        (1, [0x3E, 0x01]),  # IF が真   -> 1 本目
        (2, [0x3E, 0x02]),  # ELSEIF が真 -> 2 本目
        (3, [0x3E, 0x03]),  # 2 つ目の ELSEIF が真
        (9, [0x3E, 0x09]),  # どれも偽   -> ELSE
    ],
)
def test_elseif_selects_exactly_one_branch(assembler, ver, expected):
    """IF / ELSEIF / ELSE の連鎖から採用されるのは 1 枝だけ"""
    src = [
        f"VER: equ {ver}\n",
        "if VER == 1\n",
        "ld a, 1\n",
        "elseif VER == 2\n",
        "ld a, 2\n",
        "elseif VER == 3\n",
        "ld a, 3\n",
        "else\n",
        "ld a, 9\n",
        "endif\n",
    ]
    assert _opcodes(assembler.assemble_lines(src)) == expected


def test_elseif_takes_the_first_true_branch_only(assembler):
    """条件が真の ELSEIF が複数あっても、採用されるのは最初の 1 つ"""
    src = [
        "if 0\n",
        "ld a, 1\n",
        "elseif 1\n",
        "ld a, 2\n",
        "elseif 1\n",
        "ld a, 3\n",
        "endif\n",
    ]
    assert _opcodes(assembler.assemble_lines(src)) == [0x3E, 0x02]


def test_elseif_without_else_can_emit_nothing(assembler):
    """ELSE が無く、どの条件も偽なら 1 バイトも出ない"""
    src = ["if 0\n", "ld a, 1\n", "elseif 0\n", "ld a, 2\n", "endif\n"]
    assert _opcodes(assembler.assemble_lines(src)) == []


def test_elseif_is_case_insensitive(assembler):
    """ELSEIF も他の疑似命令と同じく大小文字を区別しない"""
    src = ["IF 0\n", "ld a, 1\n", "ElseIf 1\n", "ld a, 2\n", "EndIf\n"]
    assert _opcodes(assembler.assemble_lines(src)) == [0x3E, 0x02]


def test_nested_elseif(assembler):
    """内側の ELSEIF 連鎖は外側の連鎖と独立に解決される"""
    src = [
        "if 1\n",
        "if 0\n",
        "ld a, 1\n",
        "elseif 1\n",
        "ld a, 2\n",
        "endif\n",
        "elseif 1\n",  # 外側は既に採用済みなので効かない
        "ld a, 3\n",
        "endif\n",
    ]
    assert _opcodes(assembler.assemble_lines(src)) == [0x3E, 0x02]


def test_elseif_inside_inactive_block_is_skipped(assembler):
    """親が無効なら内側の ELSEIF 枝も一切採用されない"""
    src = [
        "if 0\n",
        "if 0\n",
        "ld a, 1\n",
        "elseif 1\n",
        "ld a, 2\n",
        "endif\n",
        "else\n",
        "ld a, 9\n",
        "endif\n",
    ]
    assert _opcodes(assembler.assemble_lines(src)) == [0x3E, 0x09]


def test_undefined_symbol_in_dead_elseif_is_ignored(assembler):
    """採用済みの枝より後ろの ELSEIF は条件式を評価しない"""
    src = ["if 1\n", "ld a, 1\n", "elseif UNDEF\n", "ld a, 2\n", "endif\n"]
    assert _opcodes(assembler.assemble_lines(src)) == [0x3E, 0x01]


def test_undefined_symbol_in_reachable_elseif_is_error(assembler):
    """到達する ELSEIF の未定義シンボルはエラー。IF と同じ扱い"""
    with pytest.raises(ValueError, match="Invalid ELSEIF condition"):
        assembler.assemble_lines(["if 0\n", "elseif UNDEF\n", "nop\n", "endif\n"])


def test_elseif_is_a_reserved_word(assembler):
    """ELSEIF はラベル名に使えない（IF / ELSE / ENDIF と同じ）"""
    with pytest.raises(ValueError, match="Reserved word"):
        assembler.assemble_lines(["elseif: nop\n"])


def test_elseif_is_recorded_as_consumed(assembler):
    """ELSEIF 行は kind='elseif' として consumed に残る"""
    src = ["if 0\n", "ld a, 1\n", "elseif 1\n", "ld a, 2\n", "endif\n"]
    result = assembler.assemble_lines(src)
    kinds = [item["kind"] for item in result if "kind" in item]
    assert kinds == ["if", "skipped", "elseif", "endif"]


def test_defines_are_prepended_as_equ(assembler, tmp_path):
    """exec(defines=...) は EQU 行の前置と同じ扱いになる"""
    src = tmp_path / "v.asm"
    src.write_text("if DEBUG\nld a, 0x11\nelse\nld a, 0x22\nendif\n", encoding="utf-8")

    on = assembler.exec(str(src), defines={"DEBUG": 1})
    assert [b for i in on if "opcode" in i for b in i["opcode"]] == [0x3E, 0x11]

    off = Asm().exec(str(src), defines={"DEBUG": 0})
    assert [b for i in off if "opcode" in i for b in i["opcode"]] == [0x3E, 0x22]


# --- 比較演算子・論理演算子のトークン化 ---


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("db A>4", ["db", "A", ">", "4"]),
        ("db A<4", ["db", "A", "<", "4"]),
        ("db A>=4", ["db", "A", ">=", "4"]),
        ("db A<=4", ["db", "A", "<=", "4"]),
        ("db A==4", ["db", "A", "==", "4"]),
        ("db A!=4", ["db", "A", "!=", "4"]),
        # 2文字演算子が1文字分離で壊れないこと（この回帰が本丸）
        ("db A<<2", ["db", "A", "<<", "2"]),
        ("db A>>2", ["db", "A", ">>", "2"]),
        ("db A&&B", ["db", "A", "&&", "B"]),
        ("db A||B", ["db", "A", "||", "B"]),
        ("db A&B", ["db", "A", "&", "B"]),
        ("db A|B", ["db", "A", "|", "B"]),
        ("db !A", ["db", "!", "A"]),
        (
            "db (A>1)&&(B<2)",
            ["db", "(", "A", ">", "1", ")", "&&", "(", "B", "<", "2", ")"],
        ),
    ],
)
def test_tokenize_operators(src, expected):
    """空白なしでも演算子が正しく分離される"""
    assert _tokenizer.tokenize(src) == expected


@pytest.mark.parametrize(
    "src",
    ['db "A>B"', "db 'A<B'", "db '>'"],
)
def test_tokenize_operators_inside_literals(src):
    """文字列・文字リテラル内の演算子は分離されない"""
    tokens = _tokenizer.tokenize(src)
    assert len(tokens) == 2
    assert tokens[1] == src.split(" ", 1)[1]


def test_tokenize_operator_in_comment():
    """コメント内の演算子は無視される"""
    assert _tokenizer.tokenize("db 1 ; A>B && C") == ["db", "1"]


def test_if_with_comparison(assembler):
    """条件アセンブルで比較演算子が使える"""
    result = assembler.assemble_lines(
        ["VAL: equ 8\n", "if VAL == 8\n", "ld a, 1\n", "else\n", "ld a, 2\n", "endif\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x01]


def test_if_with_logical_operators(assembler):
    """条件アセンブルで && / || / ! が使える"""
    src = [
        "FOO: equ 8\n",
        "BAR: equ 0\n",
        "if FOO > 4 && !BAR\n",
        "ld a, 1\n",
        "endif\n",
        "if BAR || FOO == 8\n",
        "ld a, 2\n",
        "endif\n",
    ]
    result = assembler.assemble_lines(src)
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 0x01, 0x3E, 0x02]


# --- EQU の後方参照と範囲 ---


def test_equ_backward_reference(assembler):
    """EQU は既に定義済みの EQU 定数を参照できる"""
    result = assembler.assemble_lines(
        [
            "WIDTH: equ 8\n",
            "HEIGHT: equ 8\n",
            "AREA: equ WIDTH * HEIGHT\n",
            "ld a, AREA\n",
        ]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 64]


def test_equ_multi_level_reference(assembler):
    """多段の後方参照も解決される"""
    result = assembler.assemble_lines(
        ["FOO: equ 2\n", "BAR: equ FOO + 1\n", "BAZ: equ BAR * FOO\n", "ld a, BAZ\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 6]


def test_equ_reference_is_case_insensitive(assembler):
    """EQU シンボルの参照は大文字小文字を区別しない"""
    result = assembler.assemble_lines(
        ["FOO: equ 2\n", "BAR: equ foo + 1\n", "ld a, BAR\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 3]


def test_equ_with_comparison(assembler):
    """EQU の右辺に比較演算子を書ける"""
    result = assembler.assemble_lines(
        ["FOO: equ 8\n", "BAR: equ FOO > 4\n", "ld a, BAR\n"]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x3E, 1]


def test_equ_forward_reference_is_error(assembler):
    """前方参照はエラー。

    EQU の値は ds / db のサイズに影響し、それがアドレスに影響するため、
    前方参照を許すと値とアドレスが相互依存しうる。
    """
    with pytest.raises(ValueError, match="Invalid expression for EQU"):
        assembler.assemble_lines(["AREA: equ WIDTH * 2\n", "WIDTH: equ 8\n"])


def test_equ_self_reference_is_error(assembler):
    """自己参照はエラー（評価時点でまだ未定義）"""
    with pytest.raises(ValueError, match="Invalid expression for EQU"):
        assembler.assemble_lines(["VAL: equ VAL + 1\n"])


def test_equ_accepts_max_word(assembler):
    """0xFFFF は有効。

    以前は範囲チェックが `value >= 0xFFFF` で、「0-65535 の範囲外」と
    言いながら 65535 を弾いていた。
    """
    result = assembler.assemble_lines(["V: equ 0xFFFF\n", "ld hl, V\n"])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x21, 0xFF, 0xFF]


def test_equ_rejects_over_max_word(assembler):
    """0x10000 は範囲外"""
    with pytest.raises(ValueError, match="out of range"):
        assembler.assemble_lines(["V: equ 0x10000\n"])


# --- assemble_chunks の連結セマンティクスと識別子 ---


def test_chunks_are_concatenated_in_order(assembler):
    """チャンクはリストの順に上から連結される"""
    result = assembler.assemble_chunks(
        [("a", ["db 0xAA\n"]), ("b", ["db 0xBB\n"]), ("c", ["db 0xCC\n"])]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xAA, 0xBB, 0xCC]


def test_chunks_share_org_state(assembler):
    """ORG のベースアドレスはチャンクを跨いで継続する"""
    result = assembler.assemble_chunks(
        [("a", ["org 0x1000\n"]), ("b", ["LBL: nop\n", "jp LBL\n"])]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0xC3, 0x00, 0x10]  # jp 0x1000


def test_chunks_share_symbols(assembler):
    """後のチャンクから前のチャンクのラベル・EQU を参照できる"""
    result = assembler.assemble_chunks(
        [("a", ["VAL: equ 0x42\n", "TOP: nop\n"]), ("b", ["ld a, VAL\n", "jp TOP\n"])]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x00, 0x3E, 0x42, 0xC3, 0x00, 0x00]


def test_if_can_span_chunks(assembler):
    """条件アセンブルのネスト状態はチャンクを跨げる"""
    result = assembler.assemble_chunks(
        [("a", ["if 1\n", "db 0x11\n"]), ("b", ["db 0x22\n", "endif\n"])]
    )
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0x11, 0x22]


def test_line_numbers_restart_per_chunk(assembler):
    """行番号はチャンクごとに 1 から振られる"""
    result = assembler.assemble_chunks(
        [("first", ["nop\n", "nop\n"]), ("second", ["nop\n"])]
    )
    located = [(item["file"], item["line"]) for item in result if "opcode" in item]
    assert located == [("first", 1), ("first", 2), ("second", 1)]


def test_duplicate_chunk_names_are_disambiguated(assembler):
    """識別子が重複したら 2 つ目以降に連番が付く。

    行番号がチャンクごとに 1 から振り直されるため、識別子が重複すると
    エラー位置を特定できなくなる。同じファイルを 2 回取り込む使い方は
    妨げたくないので、拒否ではなく連番で区別する。
    """
    chunks = [("m.asm", ["nop\n"]), ("m.asm", ["nop\n"]), ("m.asm", ["ld a, 300\n"])]
    with pytest.raises(ValueError, match=r"line 1 in m\.asm#3"):
        assembler.assemble_chunks(chunks)


def test_unique_chunk_names_get_no_suffix(assembler):
    """重複していなければ連番は付かない"""
    with pytest.raises(ValueError, match=r"line 1 in b\.asm"):
        assembler.assemble_chunks([("a.asm", ["nop\n"]), ("b.asm", ["ld a, 300\n"])])


@pytest.mark.parametrize("bad", [123, ("a", "b"), ["x"], 3.14])
def test_chunk_name_must_be_str_or_none(assembler, bad):
    """識別子は文字列か None 以外を受け付けない"""
    with pytest.raises(ValueError, match="must be a string or None"):
        assembler.assemble_chunks([(bad, ["nop\n"])])


@pytest.mark.parametrize("name", [None, ""])
def test_chunk_name_none_or_empty_omits_location(assembler, name):
    """None と空文字は識別子なしとして扱われる"""
    with pytest.raises(ValueError, match=r"on line 1 \("):
        assembler.assemble_chunks([(name, ["ld a, 300\n"])])


def test_chunk_lines_must_not_be_a_single_string(assembler):
    """行リストに 1 本の文字列を渡したら専用のエラーになる。

    そのまま通すと 1 文字ずつイテレートされ、"Unknown mnemonic 'P'" のような
    原因の読み取れないエラーになる。
    """
    src = "PLAYER: EQU 0xC000\n    nop\n"
    with pytest.raises(ValueError, match="not a single string") as excinfo:
        assembler.assemble_chunks([("def", src)])
    assert "'def'" in str(excinfo.value)  # どのチャンクが原因か分かる
    assert "splitlines()" in str(excinfo.value)


def test_chunk_lines_must_be_iterable(assembler):
    """行リストが iterable ですらない場合もエラーになる"""
    with pytest.raises(ValueError, match="must be an iterable of lines") as excinfo:
        assembler.assemble_chunks([("main.asm", None)])
    assert "'main.asm'" in str(excinfo.value)


def test_chunk_lines_accept_non_list_iterable(assembler):
    """タプルなど list 以外の iterable は行の並びとして通す"""
    result = assembler.assemble_chunks([("a", ("db 0xAA\n", "db 0xBB\n"))])
    opcodes = [b for item in result if "opcode" in item for b in item["opcode"]]
    assert opcodes == [0xAA, 0xBB]


def _kinds(result):
    """結果を (識別子, 行番号, 種別) の並びに畳む。種別は kind / label / code。

    Args:
        result (list[dict]): `assemble_chunks()` などの戻り値。

    Returns:
        list[tuple[str, int, str]]: 行ごとの (ソース識別子, 行番号, 種別)。
            `kind` を持つ行はその値、ラベル行は `"label"`、それ以外は `"code"`。
    """
    return [
        (
            item["file"],
            item["line"],
            item.get("kind", "label" if "label" in item else "code"),
        )
        for item in result
    ]


def test_consumed_lines_appear_in_result(assembler):
    """EQU / ORG / IF / ELSE / ENDIF と条件で捨てられた行も結果に並ぶ"""
    result = assembler.assemble_chunks(
        [
            ("def", ["V: EQU 5", "NOSC: EQU 1"]),
            (
                "m.asm",
                [
                    "    ORG 0x8000",
                    "LBL:",
                    "    LD A,V",
                    "    IF NOSC",
                    "    NOP",
                    "    ELSE",
                    "    HALT",
                    "    ENDIF",
                    "    RET",
                ],
            ),
        ]
    )
    assert _kinds(result) == [
        ("def", 1, "equ"),
        ("def", 2, "equ"),
        ("m.asm", 1, "org"),
        ("m.asm", 2, "label"),
        ("m.asm", 3, "code"),
        ("m.asm", 4, "if"),
        ("m.asm", 5, "code"),
        ("m.asm", 6, "else"),
        ("m.asm", 7, "skipped"),  # 条件が偽で外れた行だけ skipped になる
        ("m.asm", 8, "endif"),
        ("m.asm", 9, "code"),
    ]


def test_consumed_lines_keep_original_tokens(assembler):
    """消費された行は元のトークン列を保持する（EQU 置換前）"""
    result = assembler.assemble_chunks([("d", ["WIDTH: EQU 8"])])
    assert len(result) == 1
    assert result[0]["kind"] == "equ"
    assert result[0]["asm"] == ["WIDTH", ":", "EQU", "8"]


def test_consumed_lines_do_not_affect_opcodes(assembler):
    """消費行の追加はオペコード列に影響しない"""
    lines = [
        "    ORG 0x100",
        "    IF 1",
        "    LD A,1",
        "    ELSE",
        "    LD A,2",
        "    ENDIF",
    ]
    result = assembler.assemble_lines(lines)
    assert [b for item in result if item.get("opcode") for b in item["opcode"]] == [
        0x3E,
        0x01,
    ]


def test_skipped_distinguishes_from_directive(assembler):
    """条件が偽の枝は skipped、制御行は if/else/endif として区別できる"""
    result = assembler.assemble_chunks([("m", ["    IF 0", "    NOP", "    ENDIF"])])
    assert [item.get("kind") for item in result] == ["if", "skipped", "endif"]


def test_consumed_lines_have_no_address(assembler):
    """消費行はアドレスを占有しないので base/offset を持たない。

    Pass 1 を通らないため offset が確定せず、持たせると base + offset が
    実際の位置とずれた値になる。
    """
    result = assembler.assemble_chunks(
        [("m", ["    ORG 0x8000", "    NOP", "    IF 0", "    HALT", "    ENDIF"])]
    )
    for item in result:
        if "kind" in item:
            assert "base" not in item, item
            assert "offset" not in item, item
            assert "opcode" not in item, item
        else:
            assert "base" in item and "offset" in item, item


def test_result_is_not_a_memory_image(assembler):
    """戻り値は行の並びで、ORG の隙間は行として存在しない。

    opcode を単純連結すると隙間が詰まる。README に載せている
    「アドレスをキーにメモリイメージを組む」手順が正しいことを、このテストで保証する。
    """
    result = assembler.assemble_chunks(
        [
            ("a", ["    ORG 0x0000", "    DB 0x11, 0x22"]),
            ("b", ["    ORG 0x0008", "    DB 0x33"]),
        ]
    )

    naive = [b for item in result if item.get("opcode") for b in item["opcode"]]
    assert naive == [0x11, 0x22, 0x33]  # 隙間が失われている

    memory = {}
    for item in result:
        addr = item.get("base", 0) + item.get("offset", 0)
        for i, byte in enumerate(item.get("opcode", [])):
            memory[addr + i] = byte
    lo, hi = min(memory), max(memory)
    data = bytearray(hi - lo + 1)
    for addr, byte in memory.items():
        data[addr - lo] = byte

    assert bytes(data) == b"\x11\x22\x00\x00\x00\x00\x00\x00\x33"
    assert bytes(data) == to_bytes(result)
    assert bytes(data) == assemble(
        "    ORG 0x0000\n    DB 0x11, 0x22\n    ORG 0x0008\n    DB 0x33\n"
    )


CHUNKS_WITH_GAP = [
    ("a", ["    ORG 0x0000", "    DB 0x11, 0x22"]),
    ("b", ["    ORG 0x0008", "    DB 0x33"]),
]
BYTES_WITH_GAP = b"\x11\x22\x00\x00\x00\x00\x00\x00\x33"


def test_assemble_accepts_chunks():
    """assemble() はチャンクリストも受け付け、文字列版と同じバイト列を返す"""
    from_source = assemble(
        "    ORG 0x0000\n    DB 0x11, 0x22\n    ORG 0x0008\n    DB 0x33\n"
    )
    assert assemble(CHUNKS_WITH_GAP) == from_source == BYTES_WITH_GAP


def test_assemble_rejects_bare_line_list():
    """行リストを直接渡したらチャンクの形として弾く。

    assemble() が 2 形式を受けるようになったため、行リストを渡す間違いが
    起こりやすい。アンパックの TypeError にせず原因を述べる。
    """
    with pytest.raises(ValueError, match=r"\(identifier, lines\) pair"):
        assemble(["    NOP", "    RET"])


@pytest.mark.parametrize("bad", [[("a",)], [("a", "b", "c")]])
def test_assemble_chunks_rejects_wrong_arity(assembler, bad):
    """チャンクが 2 要素の組でなければエラーになる"""
    with pytest.raises(ValueError, match=r"\(identifier, lines\) pair"):
        assembler.assemble_chunks(bad)


def test_to_bytes_empty_result_is_empty_bytes(assembler):
    """出力バイトが 1 つも無ければ空の bytes"""
    assert to_bytes(assembler.assemble_chunks([("d", ["V: EQU 5"])])) == b""


# --- トークナイザを走査方式に移したときに変わった挙動 ---


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ('db "a"b', ["db", '"a"', "b"]),
        ("db 'a'b'", ["db", "'a'", "b'"]),
    ],
)
def test_tokenize_keeps_text_after_string(src, expected):
    """文字列の直後に続く語を捨てない。

    置換方式は復元が前方一致だったため、プレースホルダーの後ろに続く文字を
    無言で捨てていた。不正な入力だが、字句解析器が入力を失うべきではない。
    """
    assert _tokenizer.tokenize(src) == expected


@pytest.mark.parametrize(
    "src",
    [
        "db __STRING_LITERAL_0__",
        "ld a,__OPERATOR_0__",
        'db "x", __STRING_LITERAL_0__',
    ],
)
def test_tokenize_placeholder_spelling_is_ordinary_text(src):
    """旧実装のプレースホルダーと同じ綴りをただの語として扱う。

    置換方式では IndexError になるか、別のトークンに化けていた。
    """
    tokens = _tokenizer.tokenize(src)
    assert "__STRING_LITERAL_0__" in tokens or "__OPERATOR_0__" in tokens


def test_two_char_op_chars_are_word_boundaries():
    """2文字演算子に使う文字はすべて語の境界になる。

    そうでないと word が `A==4` を丸ごと飲み込み op2 に到達しない。
    `=` は単独では演算子でないため SINGLE_CHAR_TOKENS から漏れていた。
    """
    assert set("".join(_tokenizer.TWO_CHAR_OPS)) <= set(_tokenizer.DELIMITERS)
    assert _tokenizer.tokenize("db A==4") == ["db", "A", "==", "4"]
    assert _tokenizer.tokenize("db A=4") == ["db", "A", "=", "4"]


@pytest.mark.parametrize("src", ["", "   ", "; only comment", "\t\n"])
def test_tokenize_empty_results(src):
    """空行・空白のみ・コメントのみは空リストになる"""
    assert _tokenizer.tokenize(src) == []


# --- Pass 1 と Pass 2 の範囲エラーが同じ形式であること ---


def test_pass2_range_error_uses_same_format_as_pass1(assembler):
    """ラベル解決で範囲外になった場合も Pass 1 と同じ文言になる。

    以前は Pass 2 だけ "Byte value out of range: 512 on line 2" という
    別形式で、期待範囲の記載も無かった。Encoder.check_range に寄せて統一した。
    """
    with pytest.raises(
        ValueError, match=r"Byte value 256 out of range .*expected -128 to 255"
    ):
        assembler.assemble_lines(["    ld a, 256"])

    with pytest.raises(
        ValueError, match=r"Byte value 512 out of range .*expected -128 to 255"
    ):
        assembler.assemble_lines(
            ["    ORG 0", "    ld a, LBL", "    ORG 0x200", "LBL:"]
        )


def test_relative_jump_message_unchanged(assembler):
    """相対ジャンプは変位の計算が別物なので専用メッセージのまま"""
    lines = ["    ORG 0", "LBL:"] + ["    nop"] * 129 + ["    jr LBL"]
    with pytest.raises(ValueError, match=r"Relative jump out of range \(-\d+\)"):
        assembler.assemble_lines(lines)


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        # 0x0002 から 0x0000 をまたいで後ろへ: 0xFFF0 - 0x0004 = -20
        ("org 0x0002\nT: equ 0xFFF0\n jr T\n", [0x18, 0xEC]),
        # 0xFFF0 から 0xFFFF をまたいで前へ: 0x0010 - 0xFFF2 = +30
        ("org 0xFFF0\nT: equ 0x0010\n jr T\n", [0x18, 0x1E]),
        ("org 0x0000\nT: equ 0xFFFE\n djnz T\n", [0x10, 0xFC]),
        # 境界: またいで -128 と +127
        ("org 0x0001\nT: equ 0xFF83\n jr nz, T\n", [0x20, 0x80]),
        ("org 0xFFF0\nT: equ 0x0071\n jr c, T\n", [0x38, 0x7F]),
    ],
)
def test_relative_jump_wraps_around_64k(src, expected):
    """相対分岐の飛び先は 64KB で回り込む（PC は 16 ビット、という CPU の一般論）。

    以前は飛び先と次の命令の単純な差を -128〜127 と比べていたので、0x0000 の近くで
    後ろへ飛ぶ `JR` を範囲外にしていた。逆アセンブラは飛び先を `L_FFF0` のように
    回り込んだアドレスで書くので、逆アセンブルした結果を再アセンブルできなかった
    （実 ROM の 14 セットで起きた）。
    """
    assert list(assemble(src))[-2:] == expected


@pytest.mark.parametrize(
    ("src", "distance"),
    [
        # またいでも 274 離れている: 0xFF00 - 0x0012 = -274
        ("org 0x0010\nT: equ 0xFF00\n jr T\n", "-274"),
        # 境界の外: またいで +128
        ("org 0xFFE0\nT: equ 0x0062\n jr T\n", "128"),
    ],
)
def test_relative_jump_out_of_range_after_wrapping(src, distance):
    """回り込んでも届かない飛び先は今までどおり範囲外。文面は回り込んだ後の距離"""
    with pytest.raises(
        ValueError, match=rf"Relative jump out of range \({distance}\) on line 3"
    ):
        assemble(src)


def test_relative_jump_across_zero_round_trips():
    """0x0000 をまたぐ `JR` を逆アセンブルして組み直すと、元のバイト列に戻る"""
    from pz80.disasm import disassemble

    rom = bytes([0x00, 0x00, 0x18, 0xEC])  # NOP / NOP / JR 0xFFF0
    lines = disassemble(rom, 0)
    assert "JR L_FFF0" in [line.strip() for line in lines]
    assert bytes(assemble("\n".join(lines))) == rom


@pytest.mark.parametrize(
    ("src", "message"),
    [
        (["    ds UNDEF"], "Invalid count expression for DS"),
        (["    ds 4, UNDEF"], "Invalid fill expression for DS"),
        (["    db UNDEF"], "Invalid operand for DB"),
    ],
)
def test_pass1_operand_error_messages(assembler, src, message):
    """_eval_pass1_operand へ集約してもメッセージは呼び出し側ごとに保つ"""
    with pytest.raises(ValueError, match=message):
        assembler.assemble_lines(src)


# --- labelmap の型 ---


def test_labelmap_values_are_all_int(assembler):
    """labelmap の value は equ / label とも int で揃う。

    以前は equ が文字列（評価後の10進、'49154'）、label が int だった。
    値をトークン列へ埋めるときに str() を掛けるので保持側は int でよい。
    """
    assembler.assemble_lines(
        ["V: EQU 5", "W: EQU 0xC002", "    ORG 0x8000", "START:", "    JP START"]
    )
    entries = {m["symbol"]: m for m in assembler.labelmap}

    for m in assembler.labelmap:
        assert isinstance(m["value"], int), m

    assert entries["V"]["value"] == 5
    assert entries["W"]["value"] == 0xC002
    assert entries["START"]["value"] == 0x8000  # Pass 2 が確定アドレスを書く


def test_labelmap_equ_still_substitutes_correctly(assembler):
    """int 化しても EQU の置換結果は変わらない"""
    result = assembler.assemble_lines(["V: EQU 0x42", "    ORG 0", "    LD A,V"])
    assert to_bytes(result) == b"\x3e\x42"


def test_labelmap_equ_backward_reference_still_works(assembler):
    """EQU 右辺での後方参照（_resolve_equ_symbols 経由）も int 化の影響を受けない"""
    # H / A などはレジスタ名で予約語なので使えない
    assembler.assemble_lines(
        ["WIDTH: EQU 8", "HEIGHT: EQU 8", "AREA: EQU WIDTH * HEIGHT"]
    )
    entries = {m["symbol"]: m["value"] for m in assembler.labelmap}
    assert entries["AREA"] == 64
    assert isinstance(entries["AREA"], int)


def test_equ_is_case_insensitive_but_label_is_not(assembler):
    """EQU は大小文字を区別せず、ラベルは区別する。

    EQU シンボルは大文字へ正規化して labelmap に入る（ニーモニックに合わせた）。
    ラベルはソースに書かれたままなので Start と START は別物になる。
    """
    result = assembler.assemble_lines(["Val: EQU 5", "    ORG 0", "    LD A,VAL"])
    assert to_bytes(result) == b"\x3e\x05"
    assert [m["symbol"] for m in assembler.labelmap] == ["VAL"]

    with pytest.raises(ValueError, match="Undefined symbol 'START'"):
        assembler.assemble_lines(["    ORG 0", "Start:", "    JP START"])

    # 別ラベルなので両方定義できる（重複エラーにならない）
    assembler.assemble_lines(["    ORG 0", "Start:", "START:", "    NOP"])
    assert {m["symbol"] for m in assembler.labelmap} == {"Start", "START"}
