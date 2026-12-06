"""Python で構造体レイアウトを定義する例の回帰テスト。

`tests/fixtures/struct_layout.py` の `Struct` が生成した `EQU` 行を
`assemble_chunks()` に渡し、シンボルが期待どおりのアドレスに解決されることを確かめる。

**トークナイザの 2 つの挙動に依存している**ため、このテストで保証する。

* `SYMBOL.member` の `.` が識別子の一部として残ること
* `SYMBOL[2].member` の `[` `]` が区切り文字でないこと
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from struct_layout import BYTE, POINT, TASK, WORD, Struct  # noqa: E402

from pz80 import Asm, to_bytes  # noqa: E402


@pytest.fixture
def layout_chunk():
    """レイアウト定義のチャンク。

    Returns:
        tuple[str, list[str]]: (`"layout.def"`, `TASK.equ()` が作る EQU 行)。
    """
    return ("layout.def", TASK.equ())


def assemble(layout_chunk, source):
    """レイアウト定義と本体を連結してアセンブルする。

    Args:
        layout_chunk (tuple[str, list[str]]): `layout_chunk` フィクスチャ。
        source (str): 本体（`main.asm`）のソース。

    Returns:
        list[dict]: `Asm.assemble_chunks()` の戻り値。
    """
    return Asm().assemble_chunks([layout_chunk, ("main.asm", source.splitlines())])


def test_sizeof_accounts_for_nested_struct():
    """`sizeof` が、入れ子を展開したサイズになる。"""
    assert POINT.sizeof == 4
    assert TASK.sizeof == 4 + 2 + 1 + 1


def test_offsets_of_nested_members():
    """ドット区切りのパスで、入れ子のメンバのオフセットを取得できる。"""
    assert TASK.ofs("pos") == 0
    assert TASK.ofs("pos.x") == 0
    assert TASK.ofs("pos.y") == 2
    assert TASK.ofs("handler") == 4
    assert TASK.ofs("state") == 7


def test_member_address_resolves(layout_chunk):
    """SYMBOL.member が、メンバの絶対アドレスに解決される。"""
    result = assemble(layout_chunk, "    ORG 0x8000\n    LD HL,TASK.handler")
    assert to_bytes(result) == bytes([0x21, 0x04, 0xC0])  # 0xC004


def test_indexed_member_address_resolves(layout_chunk):
    """SYMBOL[i].member が i 番目の要素のメンバに解決される。

    `[` `]` が区切り文字でないため 1 トークンとして扱われることに依存する。
    """
    result = assemble(layout_chunk, "    ORG 0x8000\n    LD HL,(TASK[2].handler)")
    expected = 0xC000 + 2 * TASK.sizeof + TASK.ofs("handler")
    assert expected == 0xC014
    # 0x2A が通常の符号化である。以前はここに [0xED, 0x6B, ...] と書いてあり、
    # ED を前に付けた 4 バイトの符号化を期待値にしていたため、アセンブラがそちらを
    # 選ぶ不具合を**見逃していた**。
    assert to_bytes(result) == bytes([0x2A, expected & 0xFF, expected >> 8])


def test_offset_symbol_usable_as_index_displacement(layout_chunk):
    """SYMBOL.member.ofs を (IX+d) の変位として使える。"""
    result = assemble(
        layout_chunk,
        "    ORG 0x8000\n    LD IX,TASK[1]\n    LD L,(IX+TASK.pos.y.ofs)",
    )
    assert to_bytes(result) == bytes(
        [0xDD, 0x21, 0x08, 0xC0, 0xDD, 0x6E, 0x02]  # TASK[1]=0xC008, IX+2
    )


def test_sizeof_symbol_usable_in_expression(layout_chunk):
    """SYMBOL.sizeof を式の中で使える。"""
    result = assemble(layout_chunk, "    ORG 0x8000\n    LD DE,TASK + TASK.sizeof * 3")
    expected = 0xC000 + TASK.sizeof * 3
    assert to_bytes(result) == bytes([0x11, expected & 0xFF, expected >> 8])


def test_unindexed_name_is_alias_of_element_zero(layout_chunk):
    """添字なしの SYMBOL は、0 番目の要素と同じアドレスになる。"""
    a = assemble(layout_chunk, "    ORG 0x8000\n    LD HL,TASK.pos.y")
    b = assemble(layout_chunk, "    ORG 0x8000\n    LD HL,TASK[0].pos.y")
    assert to_bytes(a) == to_bytes(b)


def test_rom_instance_bytes(layout_chunk):
    """`data()` が、ROM の中に置くデータを、構造体の並び順どおりに生成する。"""
    rom = TASK.data(
        {"pos": {"x": 0x0110, "y": 0x0220}, "handler": 0x8100, "timer": 3, "state": 1}
    )
    result = Asm().assemble_chunks([layout_chunk, ("table.dat", ["    ORG 0"] + rom)])
    assert to_bytes(result) == bytes([0x10, 0x01, 0x20, 0x02, 0x00, 0x81, 0x03, 0x01])
    assert len(to_bytes(result)) == TASK.sizeof


def test_offsets_only_when_base_is_none():
    """base を渡さなければ、オフセットだけを生成する。"""
    lines = Struct("S", [("a", BYTE), ("b", WORD)]).equ()
    assert lines == ["S.sizeof: EQU 3", "S.a.ofs: EQU 0", "S.b.ofs: EQU 1"]


def test_generated_symbols_land_in_labelmap(layout_chunk):
    """生成した EQU がシンボル表に入る（使う人がシンボル表で確認できる）。"""
    asm = Asm()
    asm.assemble_chunks([layout_chunk, ("main.asm", ["    NOP"])])
    symbols = {m["symbol"]: m["value"] for m in asm.labelmap}

    # EQU のシンボルは大文字にそろえられる
    assert symbols["TASK.SIZEOF"] == TASK.sizeof
    assert symbols["TASK[3].STATE"] == 0xC000 + 3 * TASK.sizeof + TASK.ofs("state")
    assert all(isinstance(v, int) for v in symbols.values())
