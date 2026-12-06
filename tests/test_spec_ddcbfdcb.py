"""仕様準拠検証: DDCB(IX)/FDCB(IY) プレフィックス（(ix+d) に対する CB 命令）。

命令表を一次仕様と突き合わせる独立検証の第 6 ブロック（最後）。
code=[0xDD,0xCB]+ext（または 0xFD,0xCB）の形。命令は ext（第 4 バイト）で見分ける
（第 3 バイトは変位 d）。

**独立性について**: build() は、YAML を見ずに、一次仕様だけから作成している。
    - 回転／シフト（`rlc (ix+d)` など）と bit/res/set: Zilog Z80 CPU User Manual
    - レジスタ形（`rlc (ix+d), b` など。結果を (ix+d) とレジスタの両方に格納する形）と
      sll: 非公式命令。Sean Young "The Undocumented Z80 Documented"。
      設計書 §15 の意図的な差異 DEV-1（名前のゆれ）のうち DDCB/FDCB の分は、
      `sll` を使うことで差異ではなくなった。

**対象外**: bit のレジスタ形（0x40-0x45、0x47 など）は、レジスタのフィールドが無視され、
`bit n, (ix+d)` と同じ命令になる。`alt_encoding` と同じ扱いで、pz80 では対象外にしている。
一次仕様でも、レジスタを指定しない `bit n, (ix+d)` だけを定義している（pz80 と一致する）。

ext の組み立て（下位 3 ビットがレジスタのフィールド。6 はレジスタ無し）:
    0x00-0x3F  回転／シフト : フィールド 0-5,7 はレジスタ形 `op (ix+d), r`、
                              6 は単純形 `op (ix+d)`
    0x46,0x4E,...,0x7E  bit n, (ix+d)   （フィールド 6 だけ）
    0x80-0xBF  res : レジスタ形と単純形
    0xC0-0xFF  set : 同上
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_entry  # noqa: E402

# ext の下位 3 ビット（レジスタのフィールド）。6 はレジスタ無し（単純形）
_REG = {0: "b", 1: "c", 2: "d", 3: "e", 4: "h", 5: "l", 7: "a"}


def build(X):
    """インデックスレジスタ X の {ext: 正準表記} を作る（YAML は見ない）。

    Args:
        X (str): インデックスレジスタの名前（`"ix"` / `"iy"`）。

    Returns:
        dict[int, str]: `{第 4 バイト: 正準表記}`。例: `{0x06: "rlc (ix+d)"}`。
    """
    s = {}

    # 回転／シフト: レジスタ形（フィールド 0-5,7）と単純形（フィールド 6）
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
        for slot, name in _REG.items():
            s[base + slot] = f"{mn} ({X}+d), {name}"
        s[base + 6] = f"{mn} ({X}+d)"

    # bit n, (ix+d)  （フィールド 6 だけ。レジスタ形は対象外）
    for n in range(8):
        s[0x40 + n * 8 + 6] = f"bit {n}, ({X}+d)"

    # res / set: レジスタ形（フィールド 0-5,7）と単純形（フィールド 6）
    for base, mn in [(0x80, "res"), (0xC0, "set")]:
        for n in range(8):
            for slot, name in _REG.items():
                s[base + n * 8 + slot] = f"{mn} {n}, ({X}+d), {name}"
            s[base + n * 8 + 6] = f"{mn} {n}, ({X}+d)"

    return s


def spec_model():
    """DDCB(ix)/FDCB(iy) の {(プレフィックス, ext): 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[tuple[int, int], str]: `{(0xDD | 0xFD, 第 4 バイト): 正準表記}`。
    """
    spec = {}
    for prefix, X in [(0xDD, "ix"), (0xFD, "iy")]:
        for ext, mn in build(X).items():
            spec[(prefix, ext)] = mn
    return spec


def sut_model():
    """SUT から DDCB/FDCB（code=[0xDD|0xFD, 0xCB]、ext 有り）を取り出す（Adapter）。

    Returns:
        dict[tuple[int, int], str]: `{(プレフィックス, ext): normalize_entry() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        ext = e.get("ext")
        if (
            len(code) == 2
            and ext is not None
            and code[0] in (0xDD, 0xFD)
            and code[1] == 0xCB
        ):
            sut[(code[0], ext)] = normalize_entry(e)
    return sut


def _fmt(key):
    """キーをエラーメッセージ用の 16 進表記にする。

    Args:
        key (tuple[int, int]): (プレフィックス, ext)。

    Returns:
        str: `"0xDD 0xCB 0x06"` の形。最後は ext で、変位 d のバイトは含めない。
    """
    prefix, ext = key
    return f"0x{prefix:02X} 0xCB 0x{ext:02X}"


class TestSpecDDCBFDCB(unittest.TestCase):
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
        """I2（健全性）: SUT の opcode はすべて仕様モデルにある（bit のレジスタ形を含まない）。"""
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
