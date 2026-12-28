from unittest.mock import patch

import pytest

from pz80.disasm import Disasm, disassemble


@pytest.fixture
def disasm_exec(disassembler):
    """逆アセンブル実行を簡略化するヘルパーフィクスチャ

    Args:
        disassembler (Disasm): `conftest.py` のフィクスチャ。

    Returns:
        callable: `_exec(binary, start_addr=0x0000)`。逆アセンブルした行を返す。
    """

    def _exec(binary, start_addr=0x0000):
        """binary 全体を start_addr から逆アセンブルする。

        Args:
            binary (bytes | list[int]): 逆アセンブルするバイト列。
            start_addr (int): 先頭のアドレス。

        Returns:
            list[dict]: `Disasm.exec()` の戻り値。
        """
        return disassembler.exec(start_addr, binary, len(binary))

    return _exec


def test_disasm_nop(disasm_exec):
    """1 バイトの命令（NOP）を逆アセンブルできる。"""
    result = disasm_exec([0x00])

    # result[0] は ORG
    assert result[1]["opcode"] == [0x00]
    assert "nop" in result[1]["asm"].lower()


def test_disasm_ld_b_n(disasm_exec):
    """2 バイトの命令（LD b, n）を逆アセンブルできる。"""
    result = disasm_exec([0x06, 0x10])

    assert result[1]["opcode"] == [0x06, 0x10]
    assert "ld b, 0x10" == result[1]["asm"].lower()


def test_disasm_ld_bc_nn(disasm_exec):
    """3 バイトの命令（LD bc, nn）を逆アセンブルできる。"""
    result = disasm_exec([0x01, 0x34, 0x12])

    assert result[1]["opcode"] == [0x01, 0x34, 0x12]
    assert "ld bc, 0x1234" == result[1]["asm"].lower()


def test_disasm_ix_instruction(disasm_exec):
    """4 バイトの命令（LD ix, nn）を逆アセンブルできる。"""
    result = disasm_exec([0xDD, 0x21, 0x34, 0x12])

    assert result[1]["opcode"] == [0xDD, 0x21, 0x34, 0x12]
    assert "ld ix, 0x1234" == result[1]["asm"].lower()


def test_disasm_invalid_opcode(disasm_exec):
    """命令表に無いバイト列は、先頭の 1 バイトを db にして、次のバイトから読み直す。"""
    # ED FF（ED はプレフィックスだが、ED FF は命令表に無い）
    result = disasm_exec([0xED, 0xFF])

    # 1 バイト目の ED は db として出力される
    assert "db 0xED ; Invalid Opcode" in result[1]["asm"]
    assert result[1]["opcode"] == [0xED]

    # 2 バイト目の FF（rst 0x38）は次の命令として読まれる
    assert result[2]["opcode"] == [0xFF]
    assert "rst 0x38" in result[2]["asm"].lower()


def test_disasm_handle_3bytes_error_path(disassembler, disasm_exec):
    """`_handle_3bytes()` が None を返したら、1 バイトの命令として読み直す。"""
    # 3バイト長だが、typeもjmpも指定されていない定義を注入
    broken_key = (0x00, 0x00, 0x00)
    broken_value = {"code": [0x00, 0x00, 0x00], "bytes": 3, "asm": ["broken"]}

    binary = [0x00, 0x00, 0x00]

    with patch.dict(disassembler.cpu._op_map, {broken_key: broken_value}):
        # op2asm は定義を見つけるが、_handle_3bytes は None を返す
        # exec は 3 バイトでは一致せず、1 バイト（nop）として扱う
        result = disasm_exec(binary)

        # 最初の命令が nop（00）になる
        assert result[1]["opcode"] == [0x00]
        assert "nop" in result[1]["asm"].lower()


def test_disasm_jr_relative(disasm_exec):
    """相対ジャンプ（JR）の飛び先をラベルで表す。"""
    # jr 0x0100 (PC=0x0102からのオフセット-2) -> 18 FE
    result = disasm_exec([0x18, 0xFE], start_addr=0x0100)
    assert result[1]["opcode"] == [0x18, 0xFE]
    assert "jr l_0100" == result[1]["asm"].lower()


def test_disasm_cb_instruction(disasm_exec):
    """CB プレフィックスの命令（RLC b）を逆アセンブルできる。"""
    # rlc b -> CB 00
    result = disasm_exec([0xCB, 0x00])
    assert result[1]["opcode"] == [0xCB, 0x00]
    assert "rlc b" == result[1]["asm"].lower()


def test_disasm_ed_instruction(disasm_exec):
    """ED プレフィックスの命令（LDIR）を逆アセンブルできる。"""
    # ldir -> ED B0
    result = disasm_exec([0xED, 0xB0])
    assert result[1]["opcode"] == [0xED, 0xB0]
    assert "ldir" == result[1]["asm"].lower()


def test_disasm_ddcb_instruction(disasm_exec):
    """DDCB プレフィックスの命令（SET 0, (ix+d)）を逆アセンブルできる。"""
    # set 0, (ix+10) -> DD CB 0A C6
    result = disasm_exec([0xDD, 0xCB, 0x0A, 0xC6])
    assert result[1]["opcode"] == [0xDD, 0xCB, 0x0A, 0xC6]
    # 出力の形を確かめる（set 0, (ix+0x0a)）
    assert "set 0, (ix+0x0a)" == result[1]["asm"].lower()


def test_disasm_longest_match(disasm_exec):
    """2 バイトの命令（ED 70）を、1 バイトずつの 2 命令に分けずに読む（最長一致）。"""
    # ED 70 は IN (C) (2バイト) であり、
    # ED を db にして、70（LD (HL),B）を次の命令として読むのではないことを確かめる。
    result = disasm_exec([0xED, 0x70])

    # 結果は ORG と IN (C) の 2 行になる
    assert len(result) == 2
    assert result[1]["opcode"] == [0xED, 0x70]
    assert "in (c)" == result[1]["asm"].lower()


def test_disasm_truncated_instruction(disasm_exec):
    """バイト列の終わりで命令が途中までしか無ければ、先頭のバイトを db にする。"""
    # 01 34 は LD BC, nn (3バイト) の途中で切れている。
    # 01 は命令として読めないので db 0x01 になり、
    # 次の 34 (inc (hl)) が正しく逆アセンブルされることを確認する。
    result = disasm_exec([0x01, 0x34])

    # 結果は ORG、db、inc (hl) の 3 行になる
    assert len(result) == 3
    assert "db 0x01 ; Invalid Opcode" in result[1]["asm"]
    assert result[1]["opcode"] == [0x01]

    assert result[2]["opcode"] == [0x34]
    assert "inc (hl)" == result[2]["asm"].lower()


def test_disassemble_function_basic():
    """`disassemble()` は、バイト列から逆アセンブルした行を返す。"""
    data = b"\x3e\x10"  # ld a, 0x10
    lines = disassemble(data)
    assert any("ld a, 0x10" in line.lower() for line in lines)


def test_disassemble_function_label_resolution():
    """`disassemble()` は、飛び先にラベルを付け、参照をラベルで書く。"""
    # 0x1000: 18 FE  -> jr 0x1000 (自分自身へのジャンプ)
    data = b"\x18\xfe"
    lines = disassemble(data, start_address=0x1000)

    # ラベル定義 "L_1000:" が含まれているか
    assert any("l_1000:" in line.lower() for line in lines)
    # 命令でラベルが使用されているか "jr l_1000"
    assert any("jr l_1000" in line.lower() for line in lines)


def test_disassemble_function_data_regions():
    """`disassemble()` の data_regions に指定した範囲は、db として出力する。"""
    # 0x0000: ld a, 0x10 (2バイト)
    # 0x0002: 0xAA, 0xBB (データ領域)
    data = b"\x3e\x10\xaa\xbb"
    lines = disassemble(data, data_regions=[[0x0002, 0x0003]])

    # 命令の部分はふつうに逆アセンブルする
    assert any("ld a, 0x10" in line.lower() for line in lines)
    # データの範囲は db として出力する
    assert any("db 0xAA" in line for line in lines)
    assert any("db 0xBB" in line for line in lines)


def test_disassemble_data_regions_not_m1_decoded():
    """データ領域のバイトは M1 復号されず生バイトで db 出力される"""
    data = b"\x3e\x10\xaa\xbb"
    lines = disassemble(
        data, data_regions=[[0x0002, 0x0003]], m1_handler=lambda a, b: b ^ 0xFF
    )
    assert any("db 0xAA" in line for line in lines)
    assert any("db 0xBB" in line for line in lines)
    assert not any("db 0x55" in line for line in lines)
    assert not any("db 0x44" in line for line in lines)


def test_disassemble_function_data_regions_none():
    """data_regions=None の場合は通常通り逆アセンブル"""
    data = b"\x3e\x10"
    lines = disassemble(data, data_regions=None)
    assert any("ld a, 0x10" in line.lower() for line in lines)


def test_disassemble_function_label_addresses():
    """label_addresses で参照のないアドレスにラベルを強制付与"""
    # 0x0000: nop, 0x0001: nop（どこからも参照されない）
    data = b"\x00\x00"
    lines = disassemble(data, label_addresses=[0x0001])
    # 0x0001 にラベル L_0001: が付与される
    assert any("l_0001:" in line.lower() for line in lines)


def test_disassemble_function_label_addresses_entry_point():
    """label_addresses で参照のないエントリ(NMI相当)にラベルが付く"""
    # 0x0066 から開始、コード中に 0x0066 への参照はない
    data = b"\x00\x76"  # nop, halt
    lines = disassemble(data, start_address=0x0066, label_addresses=[0x0066])
    assert any("l_0066:" in line.lower() for line in lines)


# --- label_names（ラベルに名前を添える） ---
#
# アドレスは名前に残す（`L_0066@NMI`）。walk と _auto_entry がラベル名からアドレスを
# 読み戻しているため、アドレスを残さない形にはできない。


def test_label_names_applies_to_definition_and_reference():
    """名前は定義側と参照側の両方に、同じ綴りで出る"""
    # 0x1000: 18 FE -> jr 0x1000（自分自身へのジャンプ）
    lines = disassemble(b"\x18\xfe", start_address=0x1000, label_names={0x1000: "SELF"})
    assert any(line.strip() == "L_1000@SELF:" for line in lines)
    assert any("jr l_1000@self" in line.lower() for line in lines)


def test_label_names_applies_to_absolute_jump():
    """3バイト分岐（jmp）にも名前が付く"""
    # 0x0000: C3 00 00 -> jp 0x0000
    lines = disassemble(b"\xc3\x00\x00", label_names={0x0000: "RESET"})
    assert any(line.strip() == "L_0000@RESET:" for line in lines)
    assert any("jp l_0000@reset" in line.lower() for line in lines)


def test_label_names_forces_a_label_without_any_reference():
    """名前を付けたアドレスは、参照が無くてもラベルが付く

    `LD de, 0x0003` のようにジャンプ以外から指されるデータの先頭が対象。
    """
    # 0x0000: 11 03 00 -> ld de, 0x0003（ラベル参照にはならない）
    lines = disassemble(b"\x11\x03\x00\xaa", label_names={0x0003: "MSG"})
    assert any(line.strip() == "L_0003@MSG:" for line in lines)


def test_label_names_accepts_symbolic_keys():
    """キーには NMI のようなベクタ名も書ける"""
    lines = disassemble(b"\x00\x76", start_address=0x0066, label_names={"NMI": "NMI"})
    assert any(line.strip() == "L_0066@NMI:" for line in lines)


def test_label_names_absent_keeps_the_plain_form():
    """名前を指定しなければ従来どおり L_xxxx のまま（後方互換）"""
    lines = disassemble(b"\x18\xfe", start_address=0x1000)
    assert any(line.strip() == "L_1000:" for line in lines)
    assert not any("@" in line for line in lines)


def test_label_names_output_is_reassemblable():
    """名前付きラベルの出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    data = b"\xc3\x00\x00\x00\x76"
    lines = disassemble(data, label_names={0x0000: "RESET", 0x0004: "STOP"})
    result = Asm().assemble_lines(lines)
    assert to_bytes(result) == data


def test_label_names_allow_dots():
    """名前にドットを書ける

    `.` は pz80 のラベルとして合法（構造体レイアウトの `TASK.pos` が依存）。
    以前は接尾辞が `\\w+` だったため `Msg.Title.01` がドットで切れ、定義が
    `L_0A40@Msg:` になって参照と食い違い、再アセンブルできなかった。
    """
    from pz80 import to_bytes
    from pz80.asm import Asm

    # 0x0000: C3 04 00 -> jp 0x0004
    data = b"\xc3\x04\x00\x00\x76"
    lines = disassemble(data, label_names={0x0004: "Msg.Title.01"})
    assert any(line.strip() == "L_0004@Msg.Title.01:" for line in lines)
    assert any("jp l_0004@msg.title.01" in line.lower() for line in lines)
    assert to_bytes(Asm().assemble_lines(lines)) == data


def test_label_names_with_dots_in_word_operand():
    """16 ビットオペランドの置き換えでもドットが切れない"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    # 0x0000: 11 10 00 -> ld de, 0x0010
    data = b"\x11\x10\x00" + b"\x76" * 14
    lines = disassemble(data, label_names={0x0010: "Tbl.V2.A"})
    assert any("ld de, l_0010@tbl.v2.a" in line.lower() for line in lines)
    assert to_bytes(Asm().assemble_lines(lines)) == data


@pytest.mark.parametrize("name", ["A,B", "A(B)", "A B", "A+B", "", "A;B", 123, None])
def test_label_names_reject_unusable_names(name):
    """1 トークンに収まらない名前はエラーにする

    通してしまうと出力は一見正しく見えるのに再アセンブルできない状態になり、
    気づくのが遅れる。
    """
    with pytest.raises(ValueError, match="Invalid label name"):
        disassemble(b"\x00", label_names={0x0000: name})


def test_label_names_setter_resolves_symbolic_keys():
    """セッターがキーを int へ解決する"""
    d = Disasm()
    d.label_names = {"NMI": "VBLANK", "0x0010": "WORK", 0x20: "PLAIN"}
    assert d.label_names == {0x0066: "VBLANK", 0x0010: "WORK", 0x0020: "PLAIN"}


# --- equ（逆アセンブル範囲外の定数に名前を付ける） ---
#
# labels は「その行にラベルを貼る」機構なので、貼る行が無い RAM / I/O には
# 使えない。equ は EQU 定義を先頭に出し、参照側は裸の名前にする。


def test_labels_outside_the_image_are_rejected():
    """範囲外のアドレスに labels を付けたらエラー

    以前は黙って `LD hl, L_8000@ScratchRam` を出していたが、定義行を置く場所が
    無いため再アセンブルできなかった。
    """
    with pytest.raises(ValueError, match="use equ for RAM / I/O"):
        disassemble(b"\x21\x00\x80", label_names={0x8000: "ScratchRam"})


def test_equ_emits_a_definition_and_a_bare_name():
    """equ は先頭に EQU 行を出し、参照側は裸の名前になる"""
    # 0x0000: 21 00 80 -> ld hl, 0x8000
    lines = disassemble(b"\x21\x00\x80", equ_names={0x8000: "ScratchRam"})
    assert lines[0] == "ScratchRam: EQU 0x8000"
    assert any("ld hl, scratchram" in line.lower() for line in lines)
    # L_xxxx@ は付かない
    assert not any("l_8000" in line.lower() for line in lines)


def test_equ_round_trips():
    """equ を使った出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    data = b"\x21\x00\x80\x3a\x00\xd0\x32\x00\xd0"
    lines = disassemble(
        data, equ_names={0x8000: "ScratchRam", 0xD000: {"r": "Status", "w": "Control"}}
    )
    assert to_bytes(Asm().assemble_lines(lines)) == data


def test_equ_picks_the_name_by_direction():
    """read と write で別の名前を選ぶ"""
    # 3A 00 D0 -> ld a, (0xD000)   読み
    # 32 00 D0 -> ld (0xD000), a   書き
    lines = disassemble(
        b"\x3a\x00\xd0\x32\x00\xd0",
        equ_names={0xD000: {"r": "Status", "w": "Control"}},
    )
    assert any("ld a, (status)" in line.lower() for line in lines)
    assert any("ld (control), a" in line.lower() for line in lines)
    # 同じ値の EQU が 2 行出る（pz80 は名前で重複を見るので合法）
    assert "Status: EQU 0xD000" in lines
    assert "Control: EQU 0xD000" in lines


def test_equ_falls_back_to_the_other_direction():
    """片方しか名前が無ければもう一方でもその名前を使う"""
    # 3A 01 B8 -> ld a, (0xB801) は読みだが、書き名しか無い
    lines = disassemble(b"\x3a\x01\xb8", equ_names={0xB801: {"w": "SndVolume"}})
    assert any("ld a, (sndvolume)" in line.lower() for line in lines)
    assert lines.count("SndVolume: EQU 0xB801") == 1


def test_equ_immediate_prefers_the_read_name():
    """即値（LD hl, nn）は読み書きが決まらないので、imm が無ければ r を先に見る"""
    lines = disassemble(b"\x21\x00\xd0", equ_names={0xD000: {"r": "Rd", "w": "Wr"}})
    assert any("ld hl, rd" in line.lower() for line in lines)


# 21 00 D0 -> ld hl, 0xD000    即値
# 3A 00 D0 -> ld a, (0xD000)   読み
# 32 00 D0 -> ld (0xD000), a   書き
_THREE_MODES = b"\x21\x00\xd0\x3a\x00\xd0\x32\x00\xd0"


def test_equ_immediate_uses_the_imm_name_when_given():
    """imm を書くと即値だけその名前になる（読み・書きは変わらない）

    アーケード基板では、読むと入力ポート・書くと出力ラッチというアドレスがある。
    `LD hl, nn` はその出力ラッチをまとめて初期化するループの先頭になりやすく、
    そこでは書き名が正しい。既定（r を先に見る）では外れるので指定できるようにした。
    """
    lines = disassemble(
        _THREE_MODES,
        equ_names={0xD000: {"r": "Status", "w": "Control", "imm": "Control"}},
    )
    lowered = [line.lower() for line in lines]
    assert any("ld hl, control" in line for line in lowered)
    assert any("ld a, (status)" in line for line in lowered)
    assert any("ld (control), a" in line for line in lowered)
    # imm は w と同じ名前なので定義行は増えない
    assert lines.count("Control: EQU 0xD000") == 1
    assert lines.count("Status: EQU 0xD000") == 1


def test_equ_without_imm_is_unchanged():
    """imm を書かない設定では出力が変わらない（互換性）"""
    without = disassemble(
        _THREE_MODES, equ_names={0xD000: {"r": "Status", "w": "Control"}}
    )
    assert any("ld hl, status" in line.lower() for line in without)
    assert any("ld a, (status)" in line.lower() for line in without)
    assert any("ld (control), a" in line.lower() for line in without)


def test_equ_imm_alone_covers_every_direction():
    """imm だけ書いた場合は 3 命令すべてで使われ、定義行は 1 行"""
    lines = disassemble(_THREE_MODES, equ_names={0xD000: {"imm": "X"}})
    lowered = [line.lower() for line in lines]
    assert any("ld hl, x" in line for line in lowered)
    assert any("ld a, (x)" in line for line in lowered)
    assert any("ld (x), a" in line for line in lowered)
    assert lines.count("X: EQU 0xD000") == 1


def test_equ_three_distinct_names_round_trip():
    """r / w / imm が全部違うとき 3 行出て、再アセンブルでバイトが一致する"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(
        _THREE_MODES, equ_names={0xD000: {"r": "Rd", "w": "Wr", "imm": "Imm"}}
    )
    lowered = [line.lower() for line in lines]
    assert any("ld hl, imm" in line for line in lowered)
    assert any("ld a, (rd)" in line for line in lowered)
    assert any("ld (wr), a" in line for line in lowered)
    for name in ("Rd", "Wr", "Imm"):
        assert lines.count(f"{name}: EQU 0xD000") == 1
    assert to_bytes(Asm().assemble_lines(lines)) == _THREE_MODES


def test_equ_takes_precedence_over_labels_for_operands():
    """同じアドレスに両方あるときオペランドは equ 側を使う"""
    data = b"\x21\x04\x00\x00\x76"
    lines = disassemble(
        data, label_names={0x0004: "AsLabel"}, equ_names={0x0004: "AsEqu"}
    )
    assert any("ld hl, asequ" in line.lower() for line in lines)


def test_word_mode_classifies_every_word_instruction():
    """命令表の word 命令すべてが読み・書き・即値のどれかに分類される

    分類を誤ると equ の読み名・書き名が入れ替わる。命令表を走査して、すべての命令を検査する。
    """
    from pz80.z80 import Z80

    counts = {"r": 0, "w": 0, "imm": 0}
    for entry in Z80()._codetbl:
        if entry.get("type") != "word" or entry.get("jmp"):
            continue
        mode = Disasm._word_mode(entry["asm"])
        counts[mode] += 1
        joined = "".join(entry["asm"])
        if mode == "w":
            # `ld` と `ld.alt`（ED 側の、同じ命令の別の符号化）の両方が来る
            assert joined.split("(", 1)[0] in ("ld", "ld.alt"), joined
            assert joined.startswith(f"{entry['asm'][0]}(0x{{1}}{{0}})"), joined
        elif mode == "r":
            assert "(0x{1}{0})" in joined, joined
        else:
            assert "(" not in joined, joined
    # 22 命令。読み書きが各 8 なのは `ld (nn),hl` / `ld hl,(nn)` に ED 側の
    # 同じ命令の別の符号化（ED63 / ED6B）があり、表に 2 エントリずつ載るため。
    # そちらのニーモニックは `ld.alt`（再アセンブルで元のバイト列に戻すため、表記を分けている）。
    assert counts == {"r": 8, "w": 8, "imm": 6}
    assert sum(counts.values()) == 22


@pytest.mark.parametrize(
    "spec",
    [
        {"x": "Bad"},  # 未知のキー
        {},  # 空の指定
        {"r": "A,B"},  # 使えない文字
        {"r": 123},  # 文字列でない
        123,  # dict でも文字列でもない
    ],
)
def test_equ_rejects_bad_specs(spec):
    """equ の値の検証"""
    with pytest.raises(ValueError, match="Invalid (equ|label name)"):
        Disasm().equ_names = {0x8000: spec}


def test_equ_accepts_symbolic_keys():
    """キーはシンボル名でもよい"""
    d = Disasm()
    d.equ_names = {"NMI": "VectorNmi"}
    assert d.equ_names == {0x0066: {"r": "VectorNmi", "w": "VectorNmi"}}


# --- 16 ビット即値の置き換え ---
#
# 分岐以外の word オペランドはアドレスとは限らない（LD bc, 0x0100 はカウンタの
# 初期値かもしれない）。置き換えるのは label_names で名前を付けたアドレスだけ。


def test_word_operand_substituted_for_named_address():
    """名前を付けたアドレスを指す LD rr, nn はラベルになる"""
    # 0x0000: 11 10 00 -> ld de, 0x0010
    data = b"\x11\x10\x00" + b"\x76" * 14
    lines = disassemble(data, label_names={0x0010: "MSG_TABLE"})
    assert any("ld de, l_0010@msg_table" in line.lower() for line in lines)


def test_word_operand_untouched_without_a_name():
    """名前を付けていないアドレスは数値のまま"""
    # 0x0000: 01 00 01 -> ld bc, 0x0100（0x0100 には名前を付けていない）
    data = b"\x01\x00\x01" + b"\x76" * 14
    lines = disassemble(data, label_names={0x0010: "MSG_TABLE"})
    assert any("ld bc, 0x0100" in line.lower() for line in lines)


# 0x0000: 01 20 00  ld bc, 0x0020   即値（定数のことがある）
# 0x0003: 3A 20 00  ld a, (0x0020)  間接参照（確実にアドレス）
# 0x0006: C3 20 00  jp 0x0020       分岐（確実にアドレス）
# 0x0020: C9        ret
_THREE_USES = bytes([0x01, 0x20, 0x00, 0x3A, 0x20, 0x00, 0xC3, 0x20, 0x00] + [0] * 23)
_THREE_USES += b"\xc9"


def test_label_imm_false_keeps_the_immediate_numeric():
    """`imm: False` のアドレスは即値の置き換えから外れる

    RST ベクタのような小さいアドレスに名前を付けると、同じ値の定数まで置き換わる。
    0x0020 は転送バイト数や構造体の間隔としてもよく使われる値である。
    """
    lines = disassemble(
        _THREE_USES, label_names={0x0020: {"name": "Rst20", "imm": False}}
    )
    lowered = [line.lower() for line in lines]
    assert any("ld bc, 0x0020" in line for line in lowered)
    # 間接参照と分岐はオペランドが確実にアドレスなので名前のまま
    assert any("ld a, (l_0020@rst20)" in line for line in lowered)
    assert any("jp l_0020@rst20" in line for line in lowered)


def test_label_imm_default_replaces_everything():
    """文字列だけで指定した場合は今までどおり 3 つとも置き換わる"""
    lines = disassemble(_THREE_USES, label_names={0x0020: "Rst20"})
    lowered = [line.lower() for line in lines]
    assert any("ld bc, l_0020@rst20" in line for line in lowered)
    assert any("ld a, (l_0020@rst20)" in line for line in lowered)
    assert any("jp l_0020@rst20" in line for line in lowered)


def test_label_imm_false_still_labels_the_definition():
    """`imm: False` でもそのアドレスの行にはラベルが付く"""
    lines = disassemble(
        _THREE_USES, label_names={0x0020: {"name": "Rst20", "imm": False}}
    )
    assert any(line.startswith("L_0020@Rst20:") for line in lines)


def test_label_imm_false_output_is_reassemblable():
    """`imm: False` の出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(
        _THREE_USES, label_names={0x0020: {"name": "Rst20", "imm": False}}
    )
    assert to_bytes(Asm().assemble_lines(lines)) == _THREE_USES


@pytest.mark.parametrize(
    "spec",
    [
        {"name": "X", "bad": 1},  # 未知のキー
        {"imm": False},  # name が無い
        {"name": "X", "imm": "False"},  # imm が bool でない
        {"name": "A,B"},  # 使えない名前
    ],
)
def test_label_names_reject_bad_dict_specs(spec):
    """labels の辞書指定の検証"""
    with pytest.raises(ValueError, match="Invalid label"):
        Disasm().label_names = {0x0020: spec}


def test_raw_operand_targets_one_instruction():
    """`raw_operand` はその命令のオペランドだけ数値のまま出す

    同じ値が、ある場所ではアドレス・別の場所では定数、という混在を潰すためのもの。
    """
    d = Disasm()
    d.label_names = {0x0020: "Rst20"}
    d.raw_operand = [0x0000]  # 先頭の ld bc, 0x0020 だけ
    rows = d.exec(0, list(_THREE_USES), len(_THREE_USES))
    asm = [r.get("asm", "").lower() for r in rows]
    assert any("ld bc, 0x0020" in a for a in asm)
    # ほかの命令は置き換わったまま
    assert any("ld a, (l_0020@rst20)" in a for a in asm)
    assert any("jp l_0020@rst20" in a for a in asm)


def test_raw_operand_also_suppresses_equ():
    """`raw_operand` は equ の名前にも当てはまる（数値のまま出す）。"""
    # 3A 00 80 -> ld a, (0x8000)。equ で名前を付けてあるが数値のまま出す
    d = Disasm()
    d.equ_names = {0x8000: "ScratchRam"}
    d.raw_operand = [0x0000]
    rows = d.exec(0, [0x3A, 0x00, 0x80], 3)
    assert any("ld a, (0x8000)" in r.get("asm", "").lower() for r in rows)


# --- comments（出力へコメントを出す） ---
#
# labels も equ もアドレスに名前を付ける機構なので、`LD a, 0x05` の 0x05 のような
# 「アドレスではない値」には注釈できない。出力へ手で書き足しても作り直すと消える。

# 0x0000 3E 05     LD a, 0x05
# 0x0002 CD 09 00  CALL 0x0009
# 0x0005 C9        RET
# 0x0006 02 40 03  データ（db 3 バイト）
# 0x0009 C9        RET
_CMT_ROM = bytes([0x3E, 0x05, 0xCD, 0x09, 0x00, 0xC9, 0x02, 0x40, 0x03, 0xC9])
_CMT_DATA = [[0x0006, 0x0008]]


def test_comment_string_goes_to_the_end_of_the_line():
    """文字列だけ書くと行末に出る"""
    lines = disassemble(_CMT_ROM, comments={0x0000: "曲 5"})
    assert any(line.strip() == "LD a, 0x05 ; 曲 5" for line in lines)


def test_comment_block_goes_before_the_label():
    """block はその行の前に出る。ラベルがあればラベル行より前

    「ここから何が始まるか」の見出しとして使うため。
    """
    lines = disassemble(
        _CMT_ROM,
        label_names={0x0009: "PlayMusic"},
        comments={0x0009: {"block": "曲を鳴らす処理\n毎フレーム呼ぶ"}},
    )
    i = lines.index("; 曲を鳴らす処理")
    assert lines[i + 1] == "; 毎フレーム呼ぶ"
    assert lines[i + 2] == "L_0009@PlayMusic:"


def test_comment_line_and_block_together():
    """line と block は同時に書ける"""
    lines = disassemble(
        _CMT_ROM, comments={0x0000: {"line": "行末", "block": "前置き"}}
    )
    i = lines.index("; 前置き")
    assert lines[i + 1].strip() == "LD a, 0x05 ; 行末"


def test_comment_keeps_the_char_annotation_on_data_lines():
    """データ行の `; [文字]` は落とさず並べる（文字列データで役に立つ）"""
    lines = disassemble(_CMT_ROM, data_regions=_CMT_DATA, comments={0x0006: "テンポ"})
    assert any(line.strip() == "db 0x02 ; [.] ; テンポ" for line in lines)


def test_comment_output_is_reassemblable():
    """コメント付きの出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(
        _CMT_ROM,
        label_names={0x0009: "PlayMusic"},
        data_regions=_CMT_DATA,
        comments={
            0x0000: "曲 5",
            0x0006: {"line": "テンポ", "block": "MusicTbl"},
            0x0009: {"block": "曲を鳴らす処理"},
        },
    )
    assert to_bytes(Asm().assemble_lines(lines)) == _CMT_ROM


@pytest.mark.parametrize(
    ("addr", "want"),
    [
        (0x0001, "inside the instruction at 0x0000"),
        (0x0003, "inside the instruction at 0x0002"),
        (0x0004, "inside the instruction at 0x0002"),
    ],
)
def test_comment_inside_an_instruction_is_an_error(addr, want):
    """命令の途中を指したら止める。文面に直すべきアドレスを出す

    警告ではなく `ValueError`。`labels` の範囲外検査と同じ扱いにしてある。
    同じ種類の間違いなのに機構で扱いが変わると、どちらの規則だったかを毎回
    思い出す必要が出てくる。設定ファイルは作り直して試すので止まってもすぐ直せる。
    """
    with pytest.raises(ValueError, match=want):
        disassemble(_CMT_ROM, comments={addr: "x"})


def test_comment_outside_the_range_is_an_error():
    """逆アセンブル範囲の外を指したら止める"""
    with pytest.raises(ValueError, match="comment outside the disassembled range"):
        disassemble(_CMT_ROM, comments={0x8000: "x"})


@pytest.mark.parametrize(
    "spec",
    [
        {"note": "x"},  # 未知のキー
        {},  # 空の指定
        {"line": "a\nb"},  # 行末コメントに改行
        {"line": ""},  # 空文字列
        {"block": "   "},  # 空白だけ
        123,  # 文字列でも dict でもない
    ],
)
def test_comments_reject_bad_specs(spec):
    """comments の値の検証"""
    with pytest.raises(ValueError, match="Invalid comment"):
        Disasm().comments = {0x0000: spec}


def test_comments_accepts_symbolic_keys():
    """キーはシンボル名でもよい"""
    d = Disasm()
    d.comments = {"NMI": "vblank"}
    assert d.comments == {0x0066: {"line": "vblank"}}


# --- data の fmt / per_line（表を dw で、長いバイト列をまとめて出す） ---
#
# 全バイトが `db` だと、表の中のポインタにラベル名が付かない。
#
# 0x0000 CD 10 00  CALL 0x0010   ← 音符の途中を指す参照（ラベルは走査後に見つかる）
# 0x0003 C9        RET
# 0x0004 表: (テンポ, ポインタ, 未使用) × 2
#        02 0C 00 00 / 03 00 83 01
# 0x000C 音符 10 バイト 01..0A
_FMT_ROM = bytes(
    [0xCD, 0x10, 0x00, 0xC9]
    + [0x02, 0x0C, 0x00, 0x00, 0x03, 0x00, 0x83, 0x01]
    + list(range(1, 11))
)
_FMT_TABLE = {"range": [0x0004, 0x000B], "fmt": "b w b"}
_FMT_NOTES = {"range": [0x000C, 0x0015], "fmt": "b", "per_line": 4}


def _fmt_lines(**kw):
    """`_FMT_ROM` を逆アセンブルした行（前後の空白を落とす）

    Args:
        **kw: `disassemble()` へ渡す引数。`data_regions` を省くと
            `[_FMT_TABLE, _FMT_NOTES]` になる。

    Returns:
        list[str]: 出力の各行。
    """
    kw.setdefault("data_regions", [_FMT_TABLE, _FMT_NOTES])
    return [line.strip() for line in disassemble(_FMT_ROM, **kw)]


def test_fmt_w_uses_the_label_name():
    """`w` の値が labels のアドレスなら名前になる。`b` は今までどおり文字注釈付き"""
    lines = _fmt_lines(label_names={0x000C: "Notes"})
    i = lines.index("db 0x02 ; [.]")
    assert lines[i + 1] == "dw L_000C@Notes"
    assert lines[i + 2] == "db 0x00 ; [.]"


def test_fmt_w_without_a_name_is_numeric():
    """名前の無い値は数値のまま。警告も出さない

    表の中には名前を付けていないアドレス（スタックのアドレスなど）が普通にある。
    """
    d = Disasm()
    d.datamap = [_FMT_TABLE]
    rows = d.exec(0, list(_FMT_ROM), len(_FMT_ROM))
    assert any(r.get("asm") == "dw 0x8300" for r in rows)
    assert d.warnings == []


def test_fmt_w_uses_the_equ_name_first():
    """`equ` の名前が `labels` より先。命令の 16 ビットオペランドと同じ順"""
    lines = _fmt_lines(
        label_names={0x000C: "Notes"}, equ_names={0x000C: {"imm": "NotesPtr"}}
    )
    assert "dw NotesPtr" in lines


def test_fmt_w_ignores_label_imm_false():
    """`labels` の `imm: False` は dw に効かない

    あれは `LD rr, nn` の即値が定数かもしれない場合の指定。表の中の dw はアドレスそのもの。
    """
    lines = _fmt_lines(label_names={0x000C: {"name": "Notes", "imm": False}})
    assert "dw L_000C@Notes" in lines


def test_fmt_w_only():
    """`fmt: "w"` だけなら dw の並び"""
    lines = _fmt_lines(data_regions=[{"range": [0x0004, 0x000B], "fmt": "w"}])
    assert lines[lines.index("RET") + 1 :][:4] == [
        "dw 0x0C02",
        "dw 0x0000",
        "dw 0x0003",
        "dw 0x0183",
    ]


def test_fmt_remainder_is_db_with_a_warning():
    """割り切れない残りは db で出して警告する（止めない）"""
    d = Disasm()
    d.datamap = [{"range": [0x0004, 0x000C], "fmt": "b w b"}]  # 9 バイト
    rows = d.exec(0, list(_FMT_ROM), len(_FMT_ROM))
    last = next(r for r in rows if r.get("address") == 0x000C)
    assert last["asm"] == "db 0x01 ; [.]"
    assert d.warnings == [
        'data fmt "b w b" does not fit 0x0004-0x000C: 1 trailing byte emitted as db'
    ]


def test_fmt_remainder_is_db_even_where_a_w_would_fit():
    """残りの先頭が `w` の位置でも、型を当てずに db にする

    `w b`（3 バイト）で 5 バイトの範囲なら、残り 2 バイトは `w` 1 つに収まる。
    それでも当てないのは、表の終端の見積もりがずれている疑いがある箇所で
    途中まで型を当てると、ずれが出力から読み取れなくなるため。
    """
    d = Disasm()
    d.datamap = [{"range": [0x0004, 0x0008], "fmt": "w b"}]
    rows = d.exec(0, list(_FMT_ROM), len(_FMT_ROM))
    asm = [r["asm"] for r in rows if 0x0004 <= r.get("address", -1) <= 0x0008]
    assert asm == ["dw 0x0C02", "db 0x00 ; [.]", "db 0x00 ; [.]", "db 0x03 ; [.]"]
    assert "2 trailing bytes emitted as db" in d.warnings[0]


def test_fmt_warnings_are_reset_per_exec():
    """警告は exec ごとに作り直す。前の呼び出しの分が残らない"""
    d = Disasm()
    d.datamap = [{"range": [0x0004, 0x000C], "fmt": "b w b"}]
    d.exec(0, list(_FMT_ROM), len(_FMT_ROM))
    d.datamap = [_FMT_TABLE]
    d.exec(0, list(_FMT_ROM), len(_FMT_ROM))
    assert d.warnings == []


def test_fmt_w_cut_by_the_image_end_is_db_with_a_warning():
    """イメージの末尾で 2 バイト読めない `w` は db にして警告する"""
    d = Disasm()
    d.datamap = [{"range": [0x0014, 0x0015], "fmt": "w"}]
    rows = d.exec(0, list(_FMT_ROM[:0x15]), 0x15)  # 0x0014 で終わる
    assert rows[-1]["asm"] == "db 0x09 ; [.]"
    assert any("needs 2 bytes" in w for w in d.warnings)


def test_per_line_joins_db_without_the_char_annotation():
    """per_line でまとめる。まとめた行に `; [文字]` は出さない。端数は短い行になる"""
    lines = _fmt_lines(data_regions=[{"range": [0x0004, 0x000B], "per_line": 3}])
    i = lines.index("RET")
    assert lines[i + 1 : i + 4] == [
        "db 0x02, 0x0C, 0x00",
        "db 0x00, 0x03, 0x00",
        "db 0x83, 0x01",
    ]


def test_per_line_with_fmt_joins_only_db():
    """fmt と一緒に書ける。まとめるのは db だけで、dw は 1 行ずつ"""
    lines = _fmt_lines(
        data_regions=[_FMT_TABLE | {"per_line": 4}],
        label_names={0x000C: "Notes"},
    )
    i = lines.index("RET")
    assert lines[i + 1 : i + 6] == [
        "db 0x02",
        "dw L_000C@Notes",
        "db 0x00, 0x03",
        "dw 0x8300",
        "db 0x01",
    ]


def test_per_line_breaks_at_a_discovered_label():
    """参照から見つかったラベルで行を切る

    `CALL 0x0010` の参照は走査が終わるまで分からない。まとめを走査の中で
    やると、ラベルが 1 行の途中に埋もれて `EQU` に回ってしまう。
    """
    lines = _fmt_lines()
    i = lines.index("L_0010:")
    assert lines[i - 1] == "db 0x01, 0x02, 0x03, 0x04"
    assert lines[i + 1] == "db 0x05, 0x06, 0x07, 0x08"
    assert lines[i + 2] == "db 0x09, 0x0A"
    assert not any("EQU" in line for line in lines)


def test_per_line_breaks_at_a_comment():
    """コメントのアドレスで行を切り、そこから新しい行を始める"""
    lines = _fmt_lines(comments={0x000E: "ここで切る"})
    i = lines.index("db 0x01, 0x02")
    assert lines[i + 1] == "db 0x03, 0x04 ; ここで切る"


def test_comment_on_the_high_byte_of_dw_is_an_error():
    """dw の上位バイトを指したら止める。文面は「命令」ではなく dw と言う"""
    with pytest.raises(ValueError, match="inside the dw at 0x0005"):
        _fmt_lines(comments={0x0006: "x"})


def test_fmt_output_is_reassemblable():
    """fmt / per_line / コメント / ラベルを混ぜても再アセンブルで一致する"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(
        _FMT_ROM,
        data_regions=[_FMT_TABLE, _FMT_NOTES],
        label_names={0x000C: "Notes"},
        equ_names={0x8300: "Stack"},
        comments={0x0004: {"block": "MusicTbl"}, 0x0012: "sustain"},
    )
    assert "    dw Stack" in lines
    assert to_bytes(Asm().assemble_lines(lines)) == _FMT_ROM


def test_datamap_keeps_the_range_shape():
    """`datamap` は今までどおり `[[開始, 終了], ...]` を返す（範囲だけ見る呼び出し側向け）"""
    d = Disasm()
    d.datamap = [(0x0000, 0x0001), _FMT_TABLE]
    assert d.datamap == [[0x0000, 0x0001], [0x0004, 0x000B]]


@pytest.mark.parametrize(
    ("entry", "want"),
    [
        ({"range": [0, 1], "note": 1}, "Invalid data keys"),
        ({"fmt": "b"}, 'needs "range"'),
        ({"range": [0, 1], "fmt": "b x"}, "Invalid data fmt"),
        ({"range": [0, 1], "fmt": "bw"}, "Invalid data fmt"),  # 空白で区切る
        ({"range": [0, 1], "fmt": ""}, "Invalid data fmt"),
        ({"range": [0, 1], "fmt": 1}, "Invalid data fmt"),
        ({"range": [0, 1], "per_line": 0}, "Invalid data per_line"),
        ({"range": [0, 1], "per_line": True}, "Invalid data per_line"),
        ({"range": [0, 1], "per_line": "8"}, "Invalid data per_line"),
        ({"range": [0]}, "Invalid data range"),
        ([0, "1"], "Invalid data range"),
    ],
)
def test_datamap_rejects_bad_entries(entry, want):
    """data の要素の検証"""
    with pytest.raises(ValueError, match=want):
        Disasm().datamap = [entry]


# --- labels / equ の comment（説明を出力へ出す） ---
#
# ルーチンや RAM の説明を labels / equ の Python コメントに書くと出力に出ない。
# comments に同じアドレスをもう一度書くのは二度書きになるので、値の dict に持たせる。
#
# 0x0000 3E 01     LD a, 0x01
# 0x0002 CD 06 00  CALL 0x0006
# 0x0005 C9        RET
# 0x0006 3A 00 C0  LD a, (0xC000)
# 0x0009 32 01 C0  LD (0xC001), a
# 0x000C C9        RET
_DOC_ROM = bytes(
    [0x3E, 0x01, 0xCD, 0x06, 0x00, 0xC9, 0x3A, 0x00, 0xC0, 0x32, 0x01, 0xC0, 0xC9]
)


def test_label_comment_goes_before_the_label():
    """labels の comment はラベル行の前に出る。改行ごとに 1 行、字下げは残す"""
    lines = disassemble(
        _DOC_ROM,
        label_names={0x0006: {"name": "PlaySound", "comment": "効果音\n  A=番号"}},
    )
    i = lines.index("L_0006@PlaySound:")
    assert lines[i - 2 : i] == ["; 効果音", ";   A=番号"]


def test_label_comment_follows_the_comments_block():
    """同じアドレスでは comments の block → labels の comment → ラベル行

    block を節の見出しに使っている設定があるため（依頼元の指定）。
    """
    lines = disassemble(
        _DOC_ROM,
        label_names={0x0006: {"name": "PlaySound", "comment": "説明"}},
        comments={0x0006: {"block": "見出し", "line": "行末"}},
    )
    i = lines.index("L_0006@PlaySound:")
    assert lines[i - 2 : i + 2] == [
        "; 見出し",
        "; 説明",
        "L_0006@PlaySound:",
        "    LD a, (0xC000) ; 行末",
    ]


def test_label_comment_works_with_imm_and_symbolic_keys():
    """imm と一緒に書ける。キーはシンボル名でもよい"""
    d = Disasm()
    d.label_names = {
        "RST1": {"name": "Rst08", "imm": False, "comment": "説明"},
    }
    assert d.label_names == {0x0008: "Rst08"}
    assert d.label_no_imm == {0x0008}
    assert d.label_comments == {0x0008: "説明"}


def test_label_comment_on_an_instruction_middle_goes_before_the_equ_row():
    """命令の途中を指すラベルは EQU 行になる。説明はその EQU 行の前に出る"""
    lines = disassemble(
        _DOC_ROM, label_names={0x0001: {"name": "Mid", "comment": "途中"}}
    )
    i = lines.index("L_0001@Mid: EQU 0x0001")
    assert lines[i - 1] == "; 途中"


@pytest.mark.parametrize("comment", ["", "   ", 123, None])
def test_label_comment_rejects_empty_values(comment):
    """空・空白だけ・文字列でない comment はエラー（comments と同じ）"""
    with pytest.raises(ValueError, match="Invalid label comment"):
        Disasm().label_names = {0x0006: {"name": "X", "comment": comment}}


def test_equ_name_alone_equals_the_string_form():
    """{"name": X} は文字列の X と同じ出力になる"""
    as_name = disassemble(_DOC_ROM, equ_names={0xC000: {"name": "Port"}})
    as_str = disassemble(_DOC_ROM, equ_names={0xC000: "Port"})
    assert as_name == as_str


def test_equ_name_fills_the_directions_not_written():
    """name は r / w / imm のうち個別に指定しなかったものに使う名前。即値も埋めるので r を借りない"""
    d = Disasm()
    d.equ_names = {
        0xC000: {"name": "Port", "w": "Latch"},
        0xC001: {"name": "Flags", "r": "Status"},
    }
    assert d.equ_names[0xC000] == {"r": "Port", "w": "Latch", "imm": "Port"}
    assert d.equ_names[0xC001] == {"r": "Status", "w": "Flags", "imm": "Flags"}


def test_equ_comment_single_line_goes_to_the_end_of_the_first_row():
    """1 行の説明は最初の EQU 行の末尾だけに付く（読み → 書き → 即値の順）"""
    lines = disassemble(
        _DOC_ROM,
        equ_names={0xC000: {"r": "KeyIn", "w": "IntOn", "comment": "I/O ポート"}},
    )
    assert lines[:2] == ["KeyIn: EQU 0xC000 ; I/O ポート", "IntOn: EQU 0xC000"]


def test_equ_comment_multi_line_goes_before_the_first_row():
    """複数行の説明は最初の EQU 行の前に出る"""
    lines = disassemble(
        _DOC_ROM, equ_names={0xC001: {"name": "Flags", "comment": "bit0=A\nbit1=B"}}
    )
    assert lines[:3] == ["; bit0=A", "; bit1=B", "Flags: EQU 0xC001"]


def test_equ_name_containing_comment_is_not_a_comment():
    """名前に `comment` という文字列を含んでいても、説明とは扱わない"""
    d = Disasm()
    d.equ_names = {0xC000: "Xcomment"}
    assert d.equ_comments == {}
    assert disassemble(_DOC_ROM, equ_names={0xC000: "Xcomment"})[0] == (
        "Xcomment: EQU 0xC000"
    )


@pytest.mark.parametrize(
    ("spec", "want"),
    [
        ({"comment": "説明だけ"}, "needs a name"),
        ({"name": "X", "comment": ""}, "Invalid equ comment"),
        ({"name": "X", "comment": "  "}, "Invalid equ comment"),
        ({"name": "X", "note": "?"}, "Invalid equ keys"),
        ({"name": "A,B"}, "Invalid label name"),
    ],
)
def test_equ_comment_and_name_are_validated(spec, want):
    """name / comment の検証"""
    with pytest.raises(ValueError, match=want):
        Disasm().equ_names = {0xC000: spec}


def test_label_and_equ_comments_are_reassemblable():
    """説明を付けた出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(
        _DOC_ROM,
        label_names={
            0x0006: {"name": "PlaySound", "comment": "効果音\n  A=番号"},
            0x0001: {"name": "Mid", "comment": "途中"},
        },
        comments={0x0006: {"block": "見出し"}},
        equ_names={
            0xC000: {"name": "Port", "w": "Latch", "comment": "I/O ポート"},
            0xC001: {"name": "Flags", "comment": "bit0=A\nbit1=B"},
        },
    )
    assert to_bytes(Asm().assemble_lines(lines)) == _DOC_ROM


def test_word_operand_substituted_in_indirect_form():
    """間接参照 LD a, (nn) も置き換わる"""
    # 0x0000: 3A 10 00 -> ld a, (0x0010)
    data = b"\x3a\x10\x00" + b"\x76" * 14
    lines = disassemble(data, label_names={0x0010: "PORT"})
    assert any("ld a, (l_0010@port)" in line.lower() for line in lines)


def test_word_operand_substituted_in_four_byte_form():
    """4 バイトの命令（LD ix, nn）のオペランドも置き換わる。"""
    # 0x0000: DD 21 10 00 -> ld ix, 0x0010
    data = b"\xdd\x21\x10\x00" + b"\x76" * 13
    lines = disassemble(data, label_names={0x0010: "WORK"})
    assert any("ld ix, l_0010@work" in line.lower() for line in lines)


def test_word_operand_not_substituted_for_label_addresses():
    """label_addresses（entry 由来）は置き換え対象にしない

    名前が無いうえ、entry にありがちな 0x0000 まで巻き込むと
    `LD hl, 0` のような定数まで置き換わってしまう。
    """
    # 0x0000: 21 00 00 -> ld hl, 0x0000（HL のクリア）
    lines = disassemble(b"\x21\x00\x00", label_addresses=[0x0000])
    assert any("ld hl, 0x0000" in line.lower() for line in lines)
    # ラベル自体は付く
    assert any(line.strip() == "L_0000:" for line in lines)


def test_word_operand_displacement_is_not_an_address():
    """`ld (ix+d), n` の d と n は置き換え対象外（byte 型）"""
    data = b"\xdd\x36\x05\xaa" + b"\x76" * 0xAC
    lines = disassemble(data, label_names={0x05: "X", 0xAA: "Y"})
    assert any("ld (ix+0x05), 0xaa" in line.lower() for line in lines)


def test_word_operand_substitution_is_reassemblable():
    """置き換えた出力はそのまま再アセンブルできる"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    # ld de, 0x0010 / ld a, (0x0010) / ld ix, 0x0010 / halt...
    data = b"\x11\x10\x00\x3a\x10\x00\xdd\x21\x10\x00" + b"\x76" * 7
    lines = disassemble(data, label_names={0x0010: "MSG_TABLE"})
    assert to_bytes(Asm().assemble_lines(lines)) == data


def test_label_names_only_the_named_address_changes():
    """名前を付けていないアドレスの綴りは変わらない"""
    # 0x0000: C3 04 00 -> jp 0x0004 / 0x0004: C3 00 00 -> jp 0x0000
    data = b"\xc3\x04\x00\x00\xc3\x00\x00"
    lines = disassemble(data, label_names={0x0004: "NAMED"})
    assert any("jp l_0004@named" in line.lower() for line in lines)
    assert any("jp l_0000" in line.lower() for line in lines)
    assert not any("l_0000@" in line.lower() for line in lines)


def test_disassemble_function_label_addresses_none():
    """label_addresses=None の場合はラベル強制付与なし"""
    data = b"\x00\x00"
    lines = disassemble(data, label_addresses=None)
    assert not any("l_0001:" in line.lower() for line in lines)


def test_disassemble_function_label_addresses_symbol():
    """label_addresses にシンボル名 (NMI) を指定できる"""
    data = b"\x00\x76"  # nop, halt
    lines = disassemble(data, start_address=0x0066, label_addresses=["NMI"])
    assert any("l_0066:" in line.lower() for line in lines)


def test_disassemble_function_label_addresses_mixed():
    """label_addresses で整数とシンボル名を混在指定できる"""
    data = b"\x00\x00"
    lines = disassemble(data, label_addresses=[0x0001, "RESET"])
    assert any("l_0001:" in line.lower() for line in lines)
    assert any("l_0000:" in line.lower() for line in lines)


def test_disassemble_function_strmap():
    """strmap でキャラクターコード表を変更できる"""
    custom = tuple("Z" for _ in range(256))
    data = b"\x41"
    lines = disassemble(data, data_regions=[[0x0000, 0x0000]], strmap=custom)
    assert any("[Z]" in line for line in lines)


def test_disassemble_function_strmap_none():
    """strmap=None の場合は標準テーブル（ASCII）を使用"""
    data = b"\x41"
    lines = disassemble(data, data_regions=[[0x0000, 0x0000]], strmap=None)
    assert any("[A]" in line for line in lines)


# ---------------------------------------------------------------------------
# M1ハンドラーのテスト
# ---------------------------------------------------------------------------


class TestM1Handler:
    """on_m1 デコレーターと、M1 サイクル（命令を読むサイクル）での復号のテスト。"""

    def test_m1_handler_assignment(self):
        """m1_handler への直接代入でハンドラーが登録される"""
        d = Disasm()

        def decrypt(address, byte):
            """全ビットを反転する M1 ハンドラー（テスト用）。

            Args:
                address (int): 読み出すアドレス（使わない）。
                byte (int): ROM のバイト。

            Returns:
                int: `byte ^ 0xFF`。
            """
            return byte ^ 0xFF

        d.m1_handler = decrypt
        assert d.m1_handler is decrypt

    def test_disassemble_with_m1_handler(self):
        """disassemble() の m1_handler 引数でM1復号できる"""

        def decrypt(address, byte):
            """全ビットを反転する M1 ハンドラー（テスト用）。

            Args:
                address (int): 読み出すアドレス（使わない）。
                byte (int): ROM のバイト。

            Returns:
                int: `byte ^ 0xFF`。
            """
            return byte ^ 0xFF

        # 0xFF XOR 0xFF = 0x00 (NOP)
        lines = disassemble(b"\xff", m1_handler=decrypt)
        assert any("nop" in line.lower() for line in lines)

    def test_no_m1_handler_unchanged(self):
        """m1_handler 未設定時は通常通り逆アセンブル"""
        d = Disasm()
        result = d.exec(0x0000, [0x00, 0x76], 2)  # NOP, HALT
        assert result[1]["asm"].lower() == "nop"
        assert result[2]["asm"].lower() == "halt"

    def test_m1_applied_to_opcode_byte(self):
        """M1ハンドラーがオペコードバイト(バイト0)に適用される"""
        d = Disasm()
        # 0x00 XOR 0xFF = 0xFF (RST 0x38)
        # 暗号化ROM: [0xFF] → M1復号後: [0x00] (NOP)
        d.m1_handler = lambda address, byte: byte ^ 0xFF

        result = d.exec(0x0000, [0xFF], 1)
        assert result[1]["asm"].lower() == "nop"

    def test_m1_applied_to_prefix_byte(self):
        """M1ハンドラーがプレフィックスバイト(バイト1)にも適用される"""
        d = Disasm()
        # 暗号化ROM: [enc(CB), enc(00)] → M1復号後: [0xCB, 0x00] (RLC B)
        # XOR 0x01 で暗号化した例: enc(CB)=CA, enc(00)=01
        d.m1_handler = lambda address, byte: byte ^ 0x01

        # CB XOR 01 = CA, 00 XOR 01 = 01 → 暗号化バイト列
        result = d.exec(0x0000, [0xCA, 0x01], 2)
        assert result[1]["asm"].lower() == "rlc b"
        assert result[1]["opcode"] == [0xCB, 0x00]

    def test_m1_not_applied_to_operand_byte(self):
        """オペランドバイト(即値)にはM1ハンドラーが適用されない"""
        d = Disasm()
        # LD B, n (06 nn): バイト0(06)はM1、バイト1(nn)はオペランドでM1なし
        # XOR 0x01 で暗号化: enc(06)=07, nnはそのまま(0x42)
        d.m1_handler = lambda address, byte: byte ^ 0x01

        result = d.exec(0x0000, [0x07, 0x42], 2)
        assert result[1]["asm"].lower() == "ld b, 0x42"
        assert result[1]["opcode"] == [0x06, 0x42]

    def test_m1_ddcb_only_bytes_0_1_decoded(self):
        """DDCB命令: M1対象はバイト0,1のみ。バイト2(displacement)・バイト3(op)は対象外"""
        d = Disasm()
        # SET 0, (IX+0x0A) -> DD CB 0A C6
        # XOR 0x01 で暗号化: バイト0,1のみ変換、バイト2,3はそのまま
        # enc: DD^01=DC, CB^01=CA, 0A(変換なし), C6(変換なし)
        d.m1_handler = lambda address, byte: byte ^ 0x01

        result = d.exec(0x0000, [0xDC, 0xCA, 0x0A, 0xC6], 4)
        assert result[1]["asm"].lower() == "set 0, (ix+0x0a)"
        assert result[1]["opcode"] == [0xDD, 0xCB, 0x0A, 0xC6]

    def test_m1_address_dependent(self):
        """M1ハンドラーがアドレスを正しく受け取る"""
        d = Disasm()
        calls = []

        def record(address, byte):
            """受け取ったアドレスを `calls` に記録し、バイトはそのまま返す M1 ハンドラー。

            Args:
                address (int): 読み出すアドレス。
                byte (int): ROM のバイト。

            Returns:
                int: byte そのもの。
            """
            calls.append(address)
            return byte

        d.m1_handler = record

        # NOP NOP: アドレス 0x0100, 0x0101
        d.exec(0x0100, [0x00, 0x00], 2)
        assert 0x0100 in calls
        assert 0x0101 in calls

    def test_convtable_decrypt(self):
        """アドレスで鍵の表を引く方式の復号を、M1 ハンドラーとして書ける。"""
        # アドレスの下位 3 ビットで XOR の鍵を選ぶ、汎用の表の方式
        key_table = [0x55, 0xAA, 0x0F, 0xF0, 0x33, 0xCC, 0x3C, 0xC3]

        def table_decrypt(address, byte):
            """アドレスの下位 3 ビットで選んだキーと XOR する M1 ハンドラー。

            Args:
                address (int): 読み出すアドレス。
                byte (int): ROM のバイト。

            Returns:
                int: `byte ^ key_table[address & 7]`。
            """
            return byte ^ key_table[address & 7]

        # アドレス0x0000 でのNOP(0x00): 暗号化バイト = 0x00 ^ key_table[0] = 0x55
        encrypted_nop = 0x00 ^ key_table[0]  # 0x55
        d = Disasm()
        d.m1_handler = table_decrypt
        result = d.exec(0x0000, [encrypted_nop], 1)
        assert result[1]["asm"].lower() == "nop"


# --- bins の隙間 (valid_ranges) -------------------------------------------
#
# bins で複数ファイルを別々のアドレスに置くと、どのファイルも置かれていないアドレスが
# できる。イメージ上は 0x00 なので、指定しないと nop の列として出る。walk は
# 同じ隙間を最初から除外していたため、同じ config で両者の見え方が違っていた。

# 0x0000-0x0003 と 0x0010-0x0013 に実体、0x0004-0x000F（12 バイト）が隙間
GAPPED = bytes([0xC3, 0x10, 0x00, 0x76]) + bytes(12) + bytes([0x3E, 0x30, 0xC9, 0x00])
GAPS = [[0x0000, 0x0003], [0x0010, 0x0013]]


def test_valid_ranges_drops_the_gap():
    """隙間のアドレスは行として出てこない"""
    d = Disasm()
    d.valid_ranges = GAPS
    addrs = {p["address"] for p in d.exec(0, list(GAPPED), len(GAPPED))}
    assert addrs == {0x0000, 0x0003, 0x0010, 0x0012, 0x0013}


def test_without_valid_ranges_the_gap_is_disassembled():
    """指定しなければ従来どおり隙間も nop として読む（既定は変えていない）"""
    lines = disassemble(GAPPED)
    assert sum(1 for line in lines if line.strip().lower() == "nop") == 13


def test_valid_ranges_emits_an_org_per_segment():
    """区間ごとに org を出し直す（出さないと後続が隙間の分だけ詰まる）"""
    lines = disassemble(GAPPED, valid_ranges=GAPS)
    assert [line for line in lines if line.startswith("org")] == [
        "org 0x0000",
        "org 0x0010",
    ]


def test_valid_ranges_round_trips():
    """隙間を除いた出力を組み直すと元のイメージに戻る

    org で飛ばした分はアセンブラが 0x00 で埋めるため、隙間の中身が 0x00 で
    ある限りバイト単位で一致する（bins の隙間はまさにその形）。
    """
    from pz80 import to_bytes
    from pz80.asm import Asm

    lines = disassemble(GAPPED, valid_ranges=GAPS)
    assert to_bytes(Asm().assemble_lines(lines)) == GAPPED


def test_valid_ranges_does_not_decode_across_a_gap():
    """区間の終端で命令の復号を止める

    隙間の手前に 3 バイト命令の頭が来ると、指定しなければ実在しないバイトを
    2 つ飲み込んだ命令ができてしまう。
    """
    # 0x0002 に C3（JP nn）。実体は 0x0002 までで、0x0003-0x0004 は隙間。
    data = bytes([0x00, 0x00, 0xC3, 0x34, 0x12])
    d = Disasm()
    d.valid_ranges = [[0x0000, 0x0002]]
    rows = [p for p in d.exec(0, list(data), len(data)) if p.get("opcode")]
    assert rows[-1]["address"] == 0x0002
    assert rows[-1]["opcode"] == [0xC3]  # JP にはならない
    assert "db 0xC3" in rows[-1]["asm"]


def test_valid_ranges_merges_overlapping_and_adjacent():
    """重なりと隣接はまとめる（続きのファイルの境目で org を切らない）"""
    d = Disasm()
    d.valid_ranges = [[0x0010, 0x001F], [0x0000, 0x0003], [0x0004, 0x000F]]
    assert d.valid_ranges == [[0x0000, 0x001F]]


def test_valid_ranges_none_restores_the_whole_image():
    """None に戻すと全域走査に戻る"""
    d = Disasm()
    d.valid_ranges = GAPS
    d.valid_ranges = None
    assert d.valid_ranges is None
    addrs = {p["address"] for p in d.exec(0, list(GAPPED), len(GAPPED))}
    # 隙間の 0x0004-0x000F は 0x00 なので、1 バイトずつ NOP として読む
    gap = set(range(0x0004, 0x0010))
    assert addrs == {0x0000, 0x0003} | gap | {0x0010, 0x0012, 0x0013}


@pytest.mark.parametrize(
    ("ranges", "message"),
    [
        ([[0x0100, 0x0000]], "start=0x0100 > end=0x0000"),
        ([[-1, 0x0010]], "outside the Z80 address space"),
        ([[0x0000, 0x10000]], "outside the Z80 address space"),
        ([[0x0000]], r"use \[start, end\]"),
        ([0x0000], r"use \[start, end\]"),
        ([], "use None to disassemble the whole image"),
    ],
)
def test_valid_ranges_rejects_bad_input(ranges, message):
    """範囲の指定ミスは設定した時点で落とす"""
    d = Disasm()
    with pytest.raises(ValueError, match=message):
        d.valid_ranges = ranges


def test_valid_ranges_with_no_overlap_is_rejected():
    """走査範囲と一切重ならない指定は空の出力になるので落とす"""
    d = Disasm()
    d.valid_ranges = [[0x8000, 0x8FFF]]
    with pytest.raises(ValueError, match="nothing to disassemble"):
        d.exec(0, list(GAPPED), len(GAPPED))


def test_labels_in_a_gap_are_rejected():
    """隙間のアドレスに labels を付けたらエラー

    範囲外と同じで、ラベルを貼る行が無い。エラーメッセージには実際に走査する
    区間が並ぶので、隙間のアドレスを指したことが分かる。
    """
    d = Disasm()
    d.valid_ranges = GAPS
    d.label_names = {0x0005: "InTheGap"}
    with pytest.raises(ValueError, match="0x0000-0x0003, 0x0010-0x0013"):
        d.exec(0, list(GAPPED), len(GAPPED))


# --- アドレス空間の終わり (0xFFFF) まで届くイメージ -----------------------------


@pytest.mark.parametrize("start", [0x0000, 0xF000, 0xFFFF])
def test_image_reaching_the_last_address_round_trips(start):
    """0xFFFF まで届くイメージも逆アセンブルでき、組み直すと元に戻る

    以前は大きさの比較が 1 つずれていて、0xFFFF に届くと 1 行も出なかった。
    """
    from pz80 import to_bytes
    from pz80.asm import Asm

    # 最後の 1 バイトだけ HALT (0x76)、残りは NOP
    data = bytes(0x10000 - start - 1) + b"\x76"
    lines = disassemble(data, start_address=start)
    assert lines[-1].strip() == "HALT"
    assert to_bytes(Asm().assemble_lines(lines))[-len(data) :] == data


def test_instruction_cut_off_at_the_last_address_becomes_db():
    """0xFFFF で途切れた命令は、続きを読まずに db で出す"""
    # 0xFFFE: C3 00 -> JP nn の 3 バイト目が無い
    lines = disassemble(b"\xc3\x00", start_address=0xFFFE)
    assert any("db 0xC3" in line for line in lines)


# --- 行の無いアドレスを指す参照 ------------------------------------------------
#
# `JP L_8000` のように行の無いアドレスを指す参照は前からあった（RAM へ飛ぶもの、
# 命令の途中を指すもの、そして valid_ranges の隙間を指すもの）。参照だけ出て
# 定義が無いので Undefined symbol で再アセンブルできなかった。


def test_reference_outside_the_image_gets_an_equ():
    """イメージ外へ飛ぶ参照に EQU の定義が付く"""
    # C3 00 80 -> JP 0x8000（イメージは 4 バイトしかない）
    lines = disassemble(b"\xc3\x00\x80\x76")
    assert "L_8000: EQU 0x8000" in lines
    assert any("JP L_8000" in line for line in lines)


def test_reference_outside_the_image_round_trips():
    """その出力はそのまま再アセンブルできる（以前は Undefined symbol）"""
    from pz80 import to_bytes
    from pz80.asm import Asm

    data = b"\xc3\x00\x80\x76"
    assert to_bytes(Asm().assemble_lines(disassemble(data))) == data


def test_reference_into_a_gap_gets_an_equ():
    """隙間を指す参照にも EQU が付く"""
    # 0x0000: JP 0x0005（0x0004-0x000F は隙間）
    data = bytes([0xC3, 0x05, 0x00, 0x76]) + bytes(12) + bytes([0x3E, 0x30, 0xC9, 0x00])
    lines = disassemble(data, valid_ranges=GAPS)
    assert "L_0005: EQU 0x0005" in lines


def test_reference_to_an_instruction_middle_gets_an_equ():
    """命令の途中を指す参照にも EQU が付く

    linear sweep が決めた境界に乗らない分岐先。walk 側はこれを
    `sweep_from()` で読み直すが、逆アセンブラの出力は 1 通りしか持てない。
    """
    # 0x0000: JP 0x0004 / 0x0003: C3 3E 30 (JP 0x303E) が 0x0004 を飲み込む
    data = bytes([0xC3, 0x04, 0x00, 0xC3, 0x3E, 0x30, 0x76])
    lines = disassemble(data)
    assert "L_0004: EQU 0x0004" in lines


def test_equ_names_and_a_dangling_label_can_share_an_address():
    """equ で名前を付けたアドレスへ JP しても両方の定義が出る

    値の同じ EQU を別名で定義できるので衝突しない（重複検査は名前に対して行う）。
    """
    from pz80 import to_bytes
    from pz80.asm import Asm

    data = b"\xc3\x00\x80\x76"
    lines = disassemble(data, equ_names={0x8000: "ScratchRam"})
    assert "ScratchRam: EQU 0x8000" in lines
    assert "L_8000: EQU 0x8000" in lines
    assert to_bytes(Asm().assemble_lines(lines)) == data
