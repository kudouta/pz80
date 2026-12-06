"""仕様準拠検証: CB プレフィックス（0xCB 0x00-0xFF、256 命令）。

命令表を一次仕様と突き合わせる独立検証の第 2 ブロック。

**独立性について**: spec_model() は、YAML を見ずに、一次仕様だけから作成している。
    - 回転／シフト（rlc/rrc/rl/rr/sla/sra/srl）と bit/res/set: Zilog Z80 CPU User Manual
    - sll（0x30-0x37）: 非公式命令。Sean Young "The Undocumented Z80 Documented" の
      名前 `sll` を使う。設計書 §15 の意図的な差異 DEV-1（名前のゆれ。sll/sli/sl1）は、
      この名前を使うことで差異ではなくなった。

第 2 バイトの組み立て（ooo は回転／シフトの種類、nnn はビットの番号、rrr はレジスタ）:
    0x00-0x3F  回転／シフト : 00 ooo rrr   → 第 2 バイト = 種類ごとの基準値 + r
    0x40-0x7F  bit n, r     : 01 nnn rrr   → 第 2 バイト = 0x40 + n*8 + r
    0x80-0xBF  res n, r     : 10 nnn rrr
    0xC0-0xFF  set n, r     : 11 nnn rrr
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_tokens  # noqa: E402

_REG = ["b", "c", "d", "e", "h", "l", "(hl)", "a"]


def spec_model():
    """CB プレフィックスの {opcode（第 2 バイト）: 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[int, str]: 256 件。例: `{0x00: "rlc b", 0x46: "bit 0, (hl)"}`。
    """
    spec = {}
    rot = [
        (0x00, "rlc"),
        (0x08, "rrc"),
        (0x10, "rl"),
        (0x18, "rr"),
        (0x20, "sla"),
        (0x28, "sra"),
        (0x30, "sll"),
        (0x38, "srl"),
    ]
    for base, mn in rot:
        for r in range(8):
            spec[base | r] = f"{mn} {_REG[r]}"

    for base, mn in [(0x40, "bit"), (0x80, "res"), (0xC0, "set")]:
        for n in range(8):
            for r in range(8):
                spec[base | (n << 3) | r] = f"{mn} {n}, {_REG[r]}"
    return spec


def sut_model():
    """SUT から CB（code=[0xCB, 0xNN]、ext 無し）を、第 2 バイトをキーにして取り出す（Adapter）。

    Returns:
        dict[int, str]: `{第 2 バイト: normalize_tokens() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        if len(code) == 2 and code[0] == 0xCB and e.get("ext") is None:
            sut[code[1]] = normalize_tokens(e["asm"])
    return sut


class TestSpecCB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """仕様モデルと SUT を突き合わせた結果（missing / extra / mismatch）を持つ。"""
        cls.missing, cls.extra, cls.mismatch = diff(spec_model(), sut_model())

    def test_completeness(self):
        """I1: 仕様の全 256 opcode が SUT に存在する。"""
        self.assertEqual(
            self.missing, [], f"SUT に欠落: {[hex(o) for o in self.missing]}"
        )

    def test_soundness(self):
        """I2（健全性）: SUT の opcode はすべて仕様モデルにある。"""
        self.assertEqual(
            self.extra, [], f"仕様モデルに無い余剰: {[hex(o) for o in self.extra]}"
        )

    def test_mnemonic_matches(self):
        """I4（正準表記の一致）: 両方にある opcode の正準表記が一致する。"""
        self.assertEqual(
            self.mismatch,
            [],
            "\n".join(
                f"  0xCB 0x{op:02X}  仕様='{sp}'  実際='{su}'"
                for op, sp, su in self.mismatch
            ),
        )


if __name__ == "__main__":
    unittest.main()
