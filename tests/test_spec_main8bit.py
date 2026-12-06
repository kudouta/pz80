"""仕様準拠検証: プレフィックスの無い 0x40-0xBF（レジスタ間の転送と 8 ビット演算）。

命令表を一次仕様と突き合わせる独立検証の第 1 ブロック（ブロックの意味は
spec_support.py の冒頭）。

**独立性について**: spec_model() は、YAML を見ずに、Zilog Z80 CPU User Manual の
定義（opcode の組み立て方と正準表記）だけから作成している。

対象（すべて 1 バイト命令）:
    0x40-0x7F  ld r, r'   （0x76 は halt）
    0x80-0xBF  add/adc/sub/sbc/and/xor/or/cp
Zilog の表記: add/adc/sbc ではオペランドに `a,` を書き、sub/and/xor/or/cp では省略する。
    pz80 の DD プレフィックスの sbc は、以前 `a,` を省いていた（v0.4.11 で修正）
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_tokens  # noqa: E402

# 3 ビットのレジスタのフィールド（Zilog の定義）。6 は (hl)
_REG = ["b", "c", "d", "e", "h", "l", "(hl)", "a"]


def spec_model():
    """Zilog の定義から 0x40-0xBF の {opcode: 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[int, str]: 128 件。例: `{0x41: "ld b, c", 0x76: "halt", 0x80: "add a, b"}`。
    """
    spec = {}
    for d in range(8):
        for s in range(8):
            op = 0x40 | (d << 3) | s
            spec[op] = "halt" if op == 0x76 else f"ld {_REG[d]}, {_REG[s]}"

    alu = [
        (0x80, "add a, "),
        (0x88, "adc a, "),
        (0x90, "sub "),
        (0x98, "sbc a, "),
        (0xA0, "and "),
        (0xA8, "xor "),
        (0xB0, "or "),
        (0xB8, "cp "),
    ]
    for base, prefix in alu:
        for s in range(8):
            spec[base | s] = prefix + _REG[s]
    return spec


def sut_model():
    """SUT から 0x40-0xBF の 1 バイト命令を、正準表記にして取り出す（Adapter）。

    Returns:
        dict[int, str]: `{オペコード: normalize_tokens() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        if len(code) == 1 and 0x40 <= code[0] <= 0xBF:
            sut[code[0]] = normalize_tokens(e["asm"])
    return sut


class TestSpecMain8bit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """仕様モデルと SUT を突き合わせた結果（missing / extra / mismatch）を持つ。"""
        cls.missing, cls.extra, cls.mismatch = diff(spec_model(), sut_model())

    def test_completeness(self):
        """I1（網羅性）: 仕様モデルのすべての opcode が SUT にある。"""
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
                f"  0x{op:02X}  仕様='{sp}'  実際='{su}'"
                for op, sp, su in self.mismatch
            ),
        )


if __name__ == "__main__":
    unittest.main()
