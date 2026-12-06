"""仕様準拠検証: ED プレフィックス（0xED 0x40-0xBB のうち、仕様モデルに入れる命令）。

命令表を一次仕様と突き合わせる独立検証の第 4 ブロック。ED には例外が多い。

**独立性について**: spec_model() は、YAML を見ずに、一次仕様だけから作成している。
    - 公式命令（in/out (c)、sbc/adc hl,rr、ld (nn),rr、neg/retn/reti/im/rrd/rld、
      転送・検索・入出力を繰り返す ldi〜otdr など）: Zilog Z80 CPU User Manual
    - in (c)（0x70）/ out (c),0（0x71）: 非公式命令。Sean Young "The Undocumented Z80
      Documented" の、NMOS 版の Z80 での表記を使う。設計書 §15 の意図的な差異
      DEV-2/DEV-3 は、この表記を使うことで差異ではなくなった。

**仕様モデルに入れない範囲（重要）**: ED の非公式命令のうち 20 件は、仕様モデルに入れない。
入れない理由が 2 通りあるので、設計書 §16 に SCOPE-1 / SCOPE-2 として分けて記録している。
§16 の記録と pz80 の命令表が食い違っていないかは、設計書を読む別のテストで検査している
（そのテストは公開していない）。

    SCOPE-1  同じ命令に対応する opcode が複数あるもの 18 件。デコーダが無視するビットの
             違いによる。neg の 0x4C/0x54/0x5C/0x64/0x6C/0x74/0x7C、
             retn の 0x55/0x5D/0x65/0x6D/0x75/0x7D、im の 0x4E/0x66/0x6E（IM 0）・
             0x76（IM 1）・0x7E（IM 2）
    SCOPE-2  命令が割り当てられていない opcode 2 件。0x77/0x7F。**0x00 の nop とは別物**
             （2 バイトで、8 T ステートかかり、R レジスタが 2 増える）。何もしないだけで、
             同じ命令ではない

Sean Young の文書の §3.4 が挙げる ED の非公式命令は 22 件で、そのうち 0x70/0x71 は
仕様モデルに入れている（DEV-2/DEV-3）。残る 20 件が上の 2 つである。

**これらは仕様モデルに無いため、欠落（I1 網羅性）としては扱わない。** ただし pz80 の表に
誤って加えると、余剰（I2 健全性）として失敗する。正準表記の一致（I4）も、両方にある命令に
ついては検査する。

0x63/0x6B（0x22/0x2A と同じ命令の別の符号化）は別の話で、**仕様モデルに入れている**
（下の ALLOWED_DEVIATIONS のコメントを参照）。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from spec_support import diff, load_entries, normalize_entry  # noqa: E402

# in r,(c) / out (c),r の 3 ビットのレジスタのフィールド（6 はレジスタ無し）
_R7 = {0: "b", 1: "c", 2: "d", 3: "e", 4: "h", 5: "l", 7: "a"}
_RR = ["bc", "de", "hl", "sp"]  # ビット 4〜5


def spec_model():
    """ED プレフィックスの {opcode（第 2 バイト）: 正準表記} を作る（YAML は見ない）。

    Returns:
        dict[int, str]: `{第 2 バイト: 正準表記}`。例: `{0x44: "neg"}`。
    """
    spec = {}

    # in r,(c) / out (c),r
    for r, name in _R7.items():
        spec[0x40 + r * 8] = f"in {name}, (c)"
        spec[0x41 + r * 8] = f"out (c), {name}"

    # 非公式命令（Sean Young。NMOS 版の表記）: in (c) / out (c),0
    spec[0x70] = "in (c)"
    spec[0x71] = "out (c), 0"

    # sbc/adc hl,rr、ld (nn),rr、ld rr,(nn)  （hl を含む。ED63/ED6B は 0x22/0x2A と同じ
    # 命令の別の符号化だが、Zilog のマニュアルに載っているので含める）
    for p in range(4):
        spec[0x42 + p * 16] = f"sbc hl, {_RR[p]}"
        spec[0x4A + p * 16] = f"adc hl, {_RR[p]}"
        spec[0x43 + p * 16] = f"ld (nn), {_RR[p]}"
        spec[0x4B + p * 16] = f"ld {_RR[p]}, (nn)"

    # 個別に列挙する命令（Zilog）
    spec.update(
        {
            0x44: "neg",
            0x45: "retn",
            0x4D: "reti",
            0x46: "im 0",
            0x56: "im 1",
            0x5E: "im 2",
            0x47: "ld i, a",
            0x4F: "ld r, a",
            0x57: "ld a, i",
            0x5F: "ld a, r",
            0x67: "rrd",
            0x6F: "rld",
        }
    )

    # 転送・検索・入出力を繰り返す命令（Zilog）
    spec.update(
        {
            0xA0: "ldi",
            0xA1: "cpi",
            0xA2: "ini",
            0xA3: "outi",
            0xA8: "ldd",
            0xA9: "cpd",
            0xAA: "ind",
            0xAB: "outd",
            0xB0: "ldir",
            0xB1: "cpir",
            0xB2: "inir",
            0xB3: "otir",
            0xB8: "lddr",
            0xB9: "cpdr",
            0xBA: "indr",
            0xBB: "otdr",
        }
    )
    return spec


def sut_model():
    """SUT から ED（code=[0xED, 0xNN]）を、第 2 バイトをキーにして取り出す（Adapter）。

    Returns:
        dict[int, str]: `{第 2 バイト: normalize_entry() の文字列}`。
    """
    sut = {}
    for e in load_entries():
        code = e.get("code") or []
        if len(code) == 2 and code[0] == 0xED and e.get("ext") is None:
            sut[code[1]] = normalize_entry(e)
    return sut


# 設計書 §15 の意図的な差異（差異を認める決まりは §9）。ここに載せた差異だけを認める。
#
# DEV-4: ED63 / ED6B は 0x22 / 0x2A と同じ命令の別の符号化だが、pz80 は表記を分けて
# `ld.alt` と書く。分けないと、アセンブラが表記から opcode を引く索引で、後から登録した
# ED 側が選ばれ、**通常の `ld (nn), hl` まで 4 バイトの ED 形式で出力される**（実際に
# そうなっていた）。表記を分けると、逆アセンブルして再アセンブルしたときに元のバイト列に
# 戻る（v0.4.45 で直した）。
ALLOWED_DEVIATIONS = {
    0x63: ("ld (nn), hl", "ld.alt (nn), hl", "DEV-4"),
    0x6B: ("ld hl, (nn)", "ld.alt hl, (nn)", "DEV-4"),
}


class TestSpecED(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """仕様モデルと SUT を突き合わせた結果（missing / extra / mismatch）を持つ。"""
        cls.missing, cls.extra, cls.mismatch = diff(spec_model(), sut_model())

    def test_completeness(self):
        """I1（網羅性）: 仕様モデル（公式命令と in (c)/out (c),0）のすべての opcode が SUT にある。"""
        self.assertEqual(
            self.missing, [], f"SUT に欠落: {[hex(o) for o in self.missing]}"
        )

    def test_soundness(self):
        """I2（健全性）: SUT の ED の opcode はすべて仕様モデルにある（SCOPE-1/2 を含まない）。"""
        self.assertEqual(
            self.extra, [], f"仕様モデルに無い余剰: {[hex(o) for o in self.extra]}"
        )

    def test_allowed_deviations_are_still_present(self):
        """ALLOWED_DEVIATIONS（§15 の差異のリスト）に載せた差異が、実際にある。

        I4 の検査と合わせて両方向から確かめ、リストが古くなって実態と合わなく
        なるのを防ぐ。差異が解消されたのにリストに残っていると、同じ所に次の誤りが
        入ったとき、リストがそれを隠してしまう。載せた差異は**実際になければならない**。
        """
        actual = {op: (sp, su) for op, sp, su in self.mismatch}
        for op, (spec_m, sut_m, dev_id) in ALLOWED_DEVIATIONS.items():
            self.assertIn(
                op,
                actual,
                f"{dev_id}: 0xED 0x{op:02X} の差異が無くなった（リストから外す）",
            )
            self.assertEqual(actual[op], (spec_m, sut_m), f"{dev_id} の内容が変わった")

    def test_mnemonic_matches(self):
        """I4（正準表記の一致）: 両方にある opcode の正準表記が一致する（§15 の差異を除く）。

        **リストに無い不一致は失敗にする**。ALLOWED_DEVIATIONS に載っていない差異は、
        似た形でも認めない（設計書 §9 の決まり）。
        """
        unlisted = [
            (op, sp, su)
            for op, sp, su in self.mismatch
            if ALLOWED_DEVIATIONS.get(op, (None, None, None))[:2] != (sp, su)
        ]
        self.assertEqual(
            unlisted,
            [],
            "\n".join(
                f"  0xED 0x{op:02X}  仕様='{sp}'  実際='{su}'"
                for op, sp, su in unlisted
            ),
        )


if __name__ == "__main__":
    unittest.main()
