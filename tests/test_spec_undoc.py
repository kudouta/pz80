"""仕様準拠検証 I5: 非公式命令の印（`undoc` フラグ）の検証。

命令表の独立検証のうち、I5（印の一致。spec_support.py の冒頭を参照）を扱う。

**独立性について**: undoc_keys() は、YAML を見ずに、Sean Young "The Undocumented Z80
Documented" だけから非公式命令の集合を列挙する。その集合が、pz80 が `undoc: True` を
付けた集合と一致するかを検査する。公式か非公式かは Zilog のマニュアルに載っているか
どうかで決まり、Sean Young の文書は載っていない命令をまとめている。分類の根拠を
一次仕様に置けるので、YAML とは別に列挙して比べられる。

以前、`in (c)`(ED70)/`out (c),0`(ED71) は非公式命令なのに `undoc` フラグが付いていなかった
（v0.4.12 で修正）。この印の誤りは I1/I2/I4 では検出できないので、ここで検査する。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import load_entries  # noqa: E402


def _key(entry):
    """opcode を一意に表すキー（code のバイト列のタプルと ext）を返す。

    Args:
        entry (dict): YAML の 1 エントリ。

    Returns:
        tuple[tuple[int, ...], int | None]: (code のタプル, ext)。
    """
    code = tuple(entry["code"])
    ext = entry.get("ext")
    return (code, ext)


def undoc_keys():
    """非公式命令（Sean Young）の opcode のキーの集合を列挙する（YAML は見ない）。

    Returns:
        set[tuple[tuple[int, ...], int | None]]: `_key()` と同じ形のキー。
    """
    keys = set()

    # CB: sll 0x30-0x37
    for op in range(0x30, 0x38):
        keys.add(((0xCB, op), None))

    for P in (0xDD, 0xFD):
        # ixh/ixl の inc/dec/ld n
        for op in (0x24, 0x25, 0x26, 0x2C, 0x2D, 0x2E):
            keys.add(((P, op), None))
        # レジスタ間の転送（一方が ixh/ixl）
        for op in (
            0x44,
            0x45,
            0x4C,
            0x4D,
            0x54,
            0x55,
            0x5C,
            0x5D,
            0x60,
            0x61,
            0x62,
            0x63,
            0x64,
            0x65,
            0x67,
            0x68,
            0x69,
            0x6A,
            0x6B,
            0x6C,
            0x6D,
            0x6F,
            0x7C,
            0x7D,
        ):
            keys.add(((P, op), None))
        # ixh/ixl との演算
        for op in (
            0x84,
            0x85,
            0x8C,
            0x8D,
            0x94,
            0x95,
            0x9C,
            0x9D,
            0xA4,
            0xA5,
            0xAC,
            0xAD,
            0xB4,
            0xB5,
            0xBC,
            0xBD,
        ):
            keys.add(((P, op), None))
        # DDCB/FDCB: 回転／シフトのレジスタ形（フィールド 0-5,7）と、sll の単純形（0x36）
        for base in (0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38):
            for slot in (0, 1, 2, 3, 4, 5, 7):
                keys.add(((P, 0xCB), base + slot))
        keys.add(((P, 0xCB), 0x36))
        # DDCB/FDCB: res/set のレジスタ形（フィールド 0-5,7）
        for base in (0x80, 0xC0):
            for n in range(8):
                for slot in (0, 1, 2, 3, 4, 5, 7):
                    keys.add(((P, 0xCB), base + n * 8 + slot))

    # ED: in (c) / out (c),0（非公式命令）
    keys.add(((0xED, 0x70), None))
    keys.add(((0xED, 0x71), None))

    return keys


def sut_undoc_keys():
    """pz80 が `undoc: True` を付けた opcode のキーの集合を返す。

    Returns:
        set[tuple[tuple[int, ...], int | None]]: `_key()` の形のキー。
    """
    return {_key(e) for e in load_entries() if e.get("undoc")}


class TestSpecUndoc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """仕様モデルと SUT の、非公式命令のキーの集合を用意する。"""
        cls.spec = undoc_keys()
        cls.sut = sut_undoc_keys()

    def test_no_missing_undoc(self):
        """一次仕様で非公式の命令には、pz80 の `undoc` フラグが付いている。"""
        missing = sorted(self.spec - self.sut)
        self.assertEqual(
            missing,
            [],
            "undoc フラグが付いていない: "
            + ", ".join(
                "".join(f"{b:02X}" for b in code)
                + (f" ext={ext:02X}" if ext is not None else "")
                for code, ext in missing
            ),
        )

    def test_no_extra_undoc(self):
        """pz80 が `undoc` を付けた命令は、すべて一次仕様でも非公式である。"""
        extra = sorted(self.sut - self.spec)
        self.assertEqual(
            extra,
            [],
            "公式命令に誤って undoc が付いている: "
            + ", ".join(
                "".join(f"{b:02X}" for b in code)
                + (f" ext={ext:02X}" if ext is not None else "")
                for code, ext in extra
            ),
        )


if __name__ == "__main__":
    unittest.main()
