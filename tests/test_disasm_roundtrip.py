import os
import tempfile
import unittest

from pz80 import asm, disasm


class TestDisasm(unittest.TestCase):
    def setUp(self):
        """アセンブラと逆アセンブラを用意する。"""
        self.asm = asm.Asm()
        self.disasm = disasm.Disasm()

    def _assemble_and_disassemble(self, source, start_addr=0):
        """アセンブリソースをアセンブルし、そのバイト列を逆アセンブルした結果を返すヘルパー。

        Args:
            source (str): アセンブリソース。一時ファイルに書いて `Asm.exec()` に渡す。
            start_addr (int): 逆アセンブルを始めるアドレス。

        Returns:
            list[dict]: `Disasm.exec()` の戻り値。アセンブル結果が空なら空。
        """
        # 1. アセンブルする
        with tempfile.NamedTemporaryFile(
            mode="w+", delete=False, encoding="utf-8", suffix=".asm"
        ) as tmp:
            tmp.write(source)
            tmp_path = tmp.name

        try:
            asm_result = self.asm.exec(tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        # 2. メモリのイメージを作る
        # アセンブル結果のアドレスに合わせて置くため、64 KB のリストを用意する
        memory = [0] * 0x10000
        max_addr = 0

        # アセンブル結果をメモリに置く
        for line in asm_result:
            if "opcode" in line and line["opcode"]:
                addr = line["base"] + line["offset"]
                code = line["opcode"]
                for i, byte in enumerate(code):
                    if addr + i < 0x10000:
                        memory[addr + i] = byte

                current_end = addr + len(code)
                if current_end > max_addr:
                    max_addr = current_end

        if max_addr == 0:
            return []

        size = max_addr - start_addr

        # 3. 逆アセンブルする
        # `Disasm.exec()` は渡したデータを start_addr から置くため、
        # メモリ全体ではなく、start_addr からのデータを切り出して渡す
        binary_chunk = memory[start_addr : start_addr + size]
        disasm_result = self.disasm.exec(start_addr, binary_chunk, size)

        return disasm_result

    def test_basic_instructions(self):
        """NOP・LD A, 0x55・HALT を逆アセンブルできる。"""
        source = """
            ORG 0x1000
            NOP
            LD A, 0x55
            HALT
        """
        result = self._assemble_and_disassemble(source, 0x1000)

        # 結果を確かめる（逆アセンブルした文字列に含まれているか）
        # 逆アセンブラは、命令表の定義どおりオペランドを小文字で出力し、数値は 0xXX の形で書く
        asm_lines = [r["asm"] for r in result if "asm" in r]

        self.assertTrue(any("NOP" in line for line in asm_lines))
        # 命令表の定義: ["ld", "a", ",", "0x{0}"] -> "LD a, 0x55"
        self.assertTrue(any("LD a, 0x55" in line for line in asm_lines))
        self.assertTrue(any("HALT" in line for line in asm_lines))

    def test_relative_jump_label(self):
        """相対ジャンプの飛び先がラベル（L_xxxx）で表される。"""
        source = """
            ORG 0x3000
            JR TARGET
            NOP
TARGET:     LD B, 0x10
        """
        # 0x3000: JR 0x01（飛び先は 0x3003）、2 バイト
        # 0x3002: NOP
        # 0x3003: LD B, 0x10

        result = self._assemble_and_disassemble(source, 0x3000)

        # JR の飛び先が "JR L_3003" のようにラベルで表されているか確かめる
        jr_line = next((r for r in result if "JR" in r.get("asm", "")), None)
        self.assertIsNotNone(jr_line)
        self.assertIn("L_3003", jr_line["asm"])

    def test_ix_instruction(self):
        """IX を使う 4 バイトの命令を逆アセンブルできる。"""
        source = """
            ORG 0x3000
            LD (IX+5), 0xAA
        """
        result = self._assemble_and_disassemble(source, 0x3000)

        ix_line = next((r for r in result if "ix" in r.get("asm", "").lower()), None)
        self.assertIsNotNone(ix_line)
        # 期待: LD (ix+0x05), 0xAA
        # 命令表の定義: ["ld", "(", "ix", "+", "0x{0}", ")", ",", "0x{1}"]
        # disasm.py: replace(",", ", ") -> "LD (ix+0x05), 0xAA"
        self.assertIn("(ix+0x05), 0xAA", ix_line["asm"])


if __name__ == "__main__":
    unittest.main()
