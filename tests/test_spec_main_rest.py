"""仕様準拠検証: プレフィックスの無い命令の残り（0x00-0x3F と 0xC0-0xFF）。

命令表を一次仕様と突き合わせる独立検証の第 3 ブロック。
0x40-0xBF（test_spec_main8 ビット.py）と合わせると、プレフィックスの無い命令をすべて検証できる。

**独立性について**: spec_model() は、YAML を見ずに、Zilog Z80 CPU User Manual の定義だけ
から作成している。オペランドは Zilog の記法（n は 8 ビットの即値、nn は 16 ビットの値、
e は相対変位）で表す。

**Adapter によるオペランドの置き換え**: pz80 はプレースホルダー `0x{0}` / `0x{1}{0}` を使い、
相対変位か即値かをトークンでは区別しない（`rel` フラグで区別する）。そのため、
    0x{1}{0} -> nn,   0x{0} -> （rel があれば）e /（無ければ）n
に置き換えてから比較する（設計書 §8 の正規化。表記の見た目の違いをそろえる）。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_entry  # noqa: E402

_R8 = ["b", "c", "d", "e", "h", "l", "(hl)", "a"]
_RR16 = ["bc", "de", "hl", "sp"]  # ビット 4〜5: inc/dec/ld rr,nn/add hl,rr
_QQ = ["bc", "de", "hl", "af"]  # push/pop
_CC = ["nz", "z", "nc", "c", "po", "pe", "p", "m"]  # 条件（ビット 3〜5）


def spec_model():
    """Zilog の定義から 0x00-0x3F と 0xC0-0xFF の {opcode: 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[int, str]: `{opcode: 正準表記}`。例: `{0x04: "inc b", 0x20: "jr nz, e"}`。
    """
    spec = {}

    # 8 ビットの inc/dec/ld r,n  （opcode は基準値 + r*8）
    for r in range(8):
        spec[0x04 + r * 8] = f"inc {_R8[r]}"
        spec[0x05 + r * 8] = f"dec {_R8[r]}"
        spec[0x06 + r * 8] = f"ld {_R8[r]}, n"

    # 16 ビットの inc/dec / ld rr,nn / add hl,rr  （ビット 4〜5）
    for p in range(4):
        spec[0x03 + p * 16] = f"inc {_RR16[p]}"
        spec[0x0B + p * 16] = f"dec {_RR16[p]}"
        spec[0x01 + p * 16] = f"ld {_RR16[p]}, nn"
        spec[0x09 + p * 16] = f"add hl, {_RR16[p]}"

    # jr cc, e  （cc 0-3）
    for cc in range(4):
        spec[0x20 + cc * 8] = f"jr {_CC[cc]}, e"

    # ret cc / jp cc,nn / call cc,nn  （cc 0-7）
    for cc in range(8):
        spec[0xC0 + cc * 8] = f"ret {_CC[cc]}"
        spec[0xC2 + cc * 8] = f"jp {_CC[cc]}, nn"
        spec[0xC4 + cc * 8] = f"call {_CC[cc]}, nn"

    # push / pop qq
    for p in range(4):
        spec[0xC5 + p * 16] = f"push {_QQ[p]}"
        spec[0xC1 + p * 16] = f"pop {_QQ[p]}"

    # rst vec  （0xC7 + t、t=0x00〜0x38）。pz80 と同じ 0xNN の形で書く
    for t in range(0x00, 0x40, 8):
        spec[0xC7 + t] = f"rst 0x{t:02X}"

    # 演算 a,n（Zilog の表記: add/adc/sbc では `a,` を書き、sub/and/xor/or/cp では省略する）
    for base, txt in [
        (0xC6, "add a, n"),
        (0xCE, "adc a, n"),
        (0xD6, "sub n"),
        (0xDE, "sbc a, n"),
        (0xE6, "and n"),
        (0xEE, "xor n"),
        (0xF6, "or n"),
        (0xFE, "cp n"),
    ]:
        spec[base] = txt

    # 個別に列挙する命令（Zilog）
    spec.update(
        {
            0x00: "nop",
            0x02: "ld (bc), a",
            0x07: "rlca",
            0x08: "ex af, af'",
            0x0A: "ld a, (bc)",
            0x0F: "rrca",
            0x10: "djnz e",
            0x12: "ld (de), a",
            0x17: "rla",
            0x18: "jr e",
            0x1A: "ld a, (de)",
            0x1F: "rra",
            0x22: "ld (nn), hl",
            0x27: "daa",
            0x2A: "ld hl, (nn)",
            0x2F: "cpl",
            0x32: "ld (nn), a",
            0x37: "scf",
            0x3A: "ld a, (nn)",
            0x3F: "ccf",
            0xC3: "jp nn",
            0xC9: "ret",
            0xCD: "call nn",
            0xD3: "out (n), a",
            0xD9: "exx",
            0xDB: "in a, (n)",
            0xE3: "ex (sp), hl",
            0xE9: "jp (hl)",
            0xEB: "ex de, hl",
            0xF3: "di",
            0xF9: "ld sp, hl",
            0xFB: "ei",
        }
    )
    return spec


def sut_model():
    """SUT から 0x00-0x3F と 0xC0-0xFF の 1 バイト命令を、正準表記にして取り出す（Adapter）。

    Returns:
        dict[int, str]: `{opcode: normalize_entry() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        if len(code) != 1:
            continue
        op = code[0]
        if op <= 0x3F or op >= 0xC0:
            sut[op] = normalize_entry(e)
    return sut


class TestSpecMainRest(unittest.TestCase):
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
