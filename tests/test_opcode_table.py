"""
命令表（z80_opcodes.yaml）の全エントリについて、エントリから作ったバイト列を pz80 の
逆アセンブラで逆アセンブルできるか検証する。バイト列は、`code` の後ろにプレースホルダーの
テスト値を足して作る。
"""

import unittest
from pathlib import Path

import yaml

from pz80.disasm import Disasm

YAML_PATH = Path(__file__).parent.parent / "src" / "pz80" / "z80_opcodes.yaml"

TEST_BYTE = 0x42  # {0} に入れるテスト値
TEST_BYTE2 = 0x05  # {1} に入れるテスト値（2 つ目のオペランドのバイト）
TEST_WORD = 0x1234  # {1}{0} に入れるテスト値（下位バイト 0x34、上位バイト 0x12）


def build_test_bytes(entry):
    """YAML のエントリから、テスト用のバイト列を作る。

    Args:
        entry (dict): YAML の 1 エントリ。

    Returns:
        list[int]: opcode の後ろに、プレースホルダーに合わせたテスト値を足したもの。
            `0x{0}` には `TEST_BYTE`（8 ビット）、`0x{1}` には `TEST_BYTE2`、`0x{1}{0}` には
            `TEST_WORD`（16 ビット。下位バイトが先）を入れる。DDCB/FDCB の形では、
            変位 d に `TEST_BYTE` を入れ、その後ろに `ext` を置く。
    """
    code = list(entry["code"])
    asm_str = " ".join(str(t) for t in entry["asm"])

    if entry.get("ext") is not None:
        ext = entry["ext"]
        return code + [TEST_BYTE, ext]

    if "0x{1}{0}" in asm_str:
        return code + [TEST_WORD & 0xFF, (TEST_WORD >> 8) & 0xFF]

    if "0x{1}" in asm_str:
        return code + [TEST_BYTE, TEST_BYTE2]

    if "0x{0}" in asm_str:
        return code + [TEST_BYTE]

    return code


class TestOpcodeTableDisasm(unittest.TestCase):
    """z80_opcodes.yaml の全エントリについて、逆アセンブルできること、ニーモニックが
    `asm` と一致すること、再アセンブルすると元のバイト列に戻ることを検証する。
    """

    @classmethod
    def setUpClass(cls):
        """YAML を読み、`code` を持つエントリと逆アセンブラを用意する。"""
        with open(YAML_PATH, encoding="utf-8") as f:
            cls.entries = yaml.safe_load(f)
        cls.disasm = Disasm()
        cls.valid = [e for e in cls.entries if e.get("code")]

    def test_all_entries_recognized(self):
        """全エントリで op2asm() が None 以外を返す（命令として認識される）。"""
        failures = []

        for entry in self.valid:
            test_bytes = build_test_bytes(entry)
            result = self.disasm.op2asm(0, test_bytes)

            if result is None:
                failures.append(
                    f"  {' '.join(str(t) for t in entry['asm'])}"
                    f"  code={entry['code']}"
                    f"  bytes={[hex(b) for b in test_bytes]}"
                )

        if failures:
            self.fail(
                f"{len(failures)} エントリが逆アセンブルに失敗:\n"
                + "\n".join(failures[:20])
                + ("\n  ..." if len(failures) > 20 else "")
            )

    def test_all_entries_mnemonic_matches(self):
        """全エントリのニーモニック（asm の先頭のトークン）が YAML と一致する。"""
        failures = []

        for entry in self.valid:
            test_bytes = build_test_bytes(entry)
            result = self.disasm.op2asm(0, test_bytes)

            if result is None:
                continue  # test_all_entries_recognized で検出している

            expected = entry["asm"][0].upper()
            actual = result.split()[0].upper()

            if expected != actual:
                failures.append(
                    f"  {' '.join(str(t) for t in entry['asm'])}"
                    f"  期待={expected}  実際={actual}"
                )

        if failures:
            self.fail(
                f"{len(failures)} エントリでニーモニック不一致:\n"
                + "\n".join(failures[:20])
                + ("\n  ..." if len(failures) > 20 else "")
            )

    def test_all_entries_round_trip_to_the_same_bytes(self):
        """全エントリを、逆アセンブルして再アセンブルすると、元のバイト列に戻る。

        **手で選んだ例では足りない**。`ld (nn), hl` には表に 2 つの符号化
        （`0x22` と `ED 63`）があり、アセンブラが命令の表記から符号化を引く索引
        （表記がキーで、符号化が値）では、後から登録した ED 側が選ばれていた。そのため、逆アセンブルした結果を再アセンブルすると 1 バイト
        長くなっていた。この不具合は、この向き（バイト列 → 文字列 → バイト列）で
        なければ検出できない。

        逆の向き（アセンブル → 逆アセンブル）では、検出できない。どちらの符号化を
        選んでも同じ文字列に戻るので、文字列としては一致してしまう。

        逆アセンブラは飛び先にラベル `L_xxxx` を付ける。飛び先が与えたバイト列の範囲外に
        あると、ラベルを定義する行が無いので、`EQU` 疑似命令の定義が自動で付く。そのため、
        2 バイトのバイト列の外を指す `JR` でも再アセンブルできる。
        """
        from pz80 import to_bytes
        from pz80.asm import Asm
        from pz80.disasm import disassemble

        failures = []
        for entry in self.valid:
            data = bytes(build_test_bytes(entry))
            lines = disassemble(data)
            try:
                got = to_bytes(Asm().assemble_lines(lines))
            except Exception as e:  # noqa: BLE001 — 失敗理由をまとめて報告する
                failures.append(f"  {data.hex(' ')}  再アセンブルできない: {e}")
                continue
            if got != data:
                body = [ln.strip() for ln in lines if not ln.startswith("org")]
                failures.append(f"  {data.hex(' ')}  -> {body} -> {got.hex(' ')}")

        if failures:
            self.fail(
                f"{len(failures)} / {len(self.valid)} エントリで往復が一致しない:\n"
                + "\n".join(failures[:20])
                + ("\n  ..." if len(failures) > 20 else "")
            )


if __name__ == "__main__":
    unittest.main()
