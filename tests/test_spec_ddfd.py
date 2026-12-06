"""仕様準拠検証: DD(IX)/FD(IY) プレフィックス（DDCB/FDCB を除く）。

命令表を一次仕様と突き合わせる独立検証の第 5 ブロック。

**独立性について**: build() は、YAML を見ずに、一次仕様だけから作成している。
    - IX/IY の公式命令（add/inc/dec/ld/push/pop/ex/jp、(ix+d) への転送と演算など）: Zilog
    - ixh/ixl の非公式命令（inc/dec/ld、レジスタ間の転送、演算）: Sean Young
      "The Undocumented Z80 Documented"

IX と IY の動作は完全に対称なので、build(X, XH, XL) を ix と iy の両方に使って、
IX 側と IY 側の仕様モデルを作る（対称性は test_ddfd_symmetry.py で別に検査する。
このテストは一次仕様と一致するかを検査する）。

Zilog の表記: add/adc/sbc ではオペランドに `a,` を書き、sub/and/xor/or/cp では省略する。
(ix+d) や ixh/ixl を使う形でも同じ。pz80 の DD プレフィックスの sbc は、以前 `a,` を
省いていた。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_entry  # noqa: E402


def build(X, XH, XL):
    """インデックスレジスタ X（xh=XH, xl=XL）の {opcode（第 2 バイト）: 正準表記} を作る。

    Args:
        X (str): インデックスレジスタの名前（`"ix"` / `"iy"`）。
        XH (str): 上位 8 ビットの名前（`"ixh"` / `"iyh"`）。
        XL (str): 下位 8 ビットの名前（`"ixl"` / `"iyl"`）。

    Returns:
        dict[int, str]: `{第 2 バイト: 正準表記}`。例: `{0x09: "add ix, bc"}`。
    """
    s = {}

    # 16 ビットの演算・転送、スタック、分岐（Zilog）
    s[0x09] = f"add {X}, bc"
    s[0x19] = f"add {X}, de"
    s[0x21] = f"ld {X}, nn"
    s[0x22] = f"ld (nn), {X}"
    s[0x23] = f"inc {X}"
    s[0x29] = f"add {X}, {X}"
    s[0x2A] = f"ld {X}, (nn)"
    s[0x2B] = f"dec {X}"
    s[0x39] = f"add {X}, sp"
    s[0xE1] = f"pop {X}"
    s[0xE3] = f"ex (sp), {X}"
    s[0xE5] = f"push {X}"
    s[0xE9] = f"jp ({X})"
    s[0xF9] = f"ld sp, {X}"

    # ixh/ixl の inc/dec/ld n（非公式命令。Sean Young）
    s[0x24] = f"inc {XH}"
    s[0x25] = f"dec {XH}"
    s[0x26] = f"ld {XH}, n"
    s[0x2C] = f"inc {XL}"
    s[0x2D] = f"dec {XL}"
    s[0x2E] = f"ld {XL}, n"

    # (ix+d) の inc/dec/ld n（Zilog）
    s[0x34] = f"inc ({X}+d)"
    s[0x35] = f"dec ({X}+d)"
    s[0x36] = f"ld ({X}+d), n"

    # ld r, (ix+d) と ld (ix+d), r  （r は b,c,d,e,h,l,a。レジスタのフィールドの 0-5 と 7）
    r_ld = {0: "b", 1: "c", 2: "d", 3: "e", 4: "h", 5: "l", 7: "a"}
    for slot, name in r_ld.items():
        s[0x46 + slot * 8] = f"ld {name}, ({X}+d)"
        s[0x70 + slot] = f"ld ({X}+d), {name}"

    # (ix+d) との演算（Zilog。`a,` を書くかどうかは冒頭の docstring のとおり）
    for base, txt in [
        (0x86, "add a, "),
        (0x8E, "adc a, "),
        (0x96, "sub "),
        (0x9E, "sbc a, "),
        (0xA6, "and "),
        (0xAE, "xor "),
        (0xB6, "or "),
        (0xBE, "cp "),
    ]:
        s[base] = txt + f"({X}+d)"

    # ixh/ixl との演算（非公式命令。Sean Young）
    for base, txt in [
        (0x84, "add a, "),
        (0x8C, "adc a, "),
        (0x94, "sub "),
        (0x9C, "sbc a, "),
        (0xA4, "and "),
        (0xAC, "xor "),
        (0xB4, "or "),
        (0xBC, "cp "),
    ]:
        s[base] = txt + XH
        s[base + 1] = txt + XL

    # レジスタ間の転送（非公式命令）: どちらか一方が xh/xl
    src8 = {0: "b", 1: "c", 2: "d", 3: "e", 4: XH, 5: XL, 7: "a"}
    for slot, name in src8.items():  # dest = xh (0x60|s), xl (0x68|s)
        s[0x60 + slot] = f"ld {XH}, {name}"
        s[0x68 + slot] = f"ld {XL}, {name}"
    dst5 = {0: "b", 1: "c", 2: "d", 3: "e", 7: "a"}
    for dslot, dname in dst5.items():  # dest = b,c,d,e,a / source = xh,xl
        s[0x40 | (dslot << 3) | 4] = f"ld {dname}, {XH}"
        s[0x40 | (dslot << 3) | 5] = f"ld {dname}, {XL}"

    return s


def spec_model():
    """DD(ix)/FD(iy) の両方の {(プレフィックス, opcode): 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[tuple[int, int], str]: `{(0xDD | 0xFD, 第 2 バイト): 正準表記}`。
    """
    spec = {}
    for prefix, X, XH, XL in [(0xDD, "ix", "ixh", "ixl"), (0xFD, "iy", "iyh", "iyl")]:
        for op, mn in build(X, XH, XL).items():
            spec[(prefix, op)] = mn
    return spec


def sut_model():
    """SUT から DD/FD（code=[0xDD|0xFD, 0xNN]、ext 無し）を取り出す（Adapter）。

    Returns:
        dict[tuple[int, int], str]: `{(プレフィックス, 第 2 バイト): normalize_entry() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        if len(code) == 2 and e.get("ext") is None and code[0] in (0xDD, 0xFD):
            sut[(code[0], code[1])] = normalize_entry(e)
    return sut


def _fmt(key):
    """キーをエラーメッセージ用の 16 進表記にする。

    Args:
        key (tuple[int, int]): (プレフィックス, 第 2 バイト)。

    Returns:
        str: `"0xDD 0x09"` の形。
    """
    prefix, op = key
    return f"0x{prefix:02X} 0x{op:02X}"


class TestSpecDDFD(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """仕様モデルと SUT を突き合わせた結果（missing / extra / mismatch）を持つ。"""
        cls.missing, cls.extra, cls.mismatch = diff(spec_model(), sut_model())

    def test_completeness(self):
        """I1（網羅性）: 仕様モデルのすべての opcode が SUT にある。"""
        self.assertEqual(
            self.missing, [], "SUT に欠落: " + ", ".join(_fmt(k) for k in self.missing)
        )

    def test_soundness(self):
        """I2（健全性）: SUT の opcode はすべて仕様モデルにある。"""
        self.assertEqual(
            self.extra,
            [],
            "仕様モデルに無い余剰: " + ", ".join(_fmt(k) for k in self.extra),
        )

    def test_mnemonic_matches(self):
        """I4（正準表記の一致）: 両方にある opcode の正準表記が一致する。"""
        self.assertEqual(
            self.mismatch,
            [],
            "\n".join(
                f"  {_fmt(k)}  仕様='{sp}'  実際='{su}'" for k, sp, su in self.mismatch
            ),
        )


if __name__ == "__main__":
    unittest.main()
