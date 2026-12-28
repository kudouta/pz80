import ast
import io
import os
import re
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from pz80.__main__ import (
    command_asm,
    command_disasm,
    output_default,
    parse_defines,
    resolve_config,
)


class TestOutputDefaultAlignment(unittest.TestCase):
    """ラベル桁の整列（output_default）。

    以前は桁幅が `5` のベタ書きで、逆アセンブラが出す `L_xxxx:` の 7 文字を
    常に下回っていたため、ラベルのある行だけニーモニックが 1 桁右へずれていた。
    """

    @staticmethod
    def _mnemonic_columns(dis):
        """output_default の出力で、`NOP` が始まる桁を行ごとに返す。

        Args:
            dis (list[dict]): 逆アセンブルした行。

        Returns:
            list[int]: `NOP` を含む行での、`NOP` の位置（0 始まり）。
        """
        buf = io.StringIO()
        with patch("sys.stdout", buf):
            output_default(dis, False)
        return [ln.index("NOP") for ln in buf.getvalue().splitlines() if "NOP" in ln]

    def test_labeled_and_unlabeled_lines_align(self):
        """ラベルの有無でニーモニックの開始桁が変わらない"""
        dis = [
            {"address": 0, "opcode": [0x00], "asm": "NOP", "label": "L_0000:"},
            {"address": 1, "opcode": [0x00], "asm": "NOP"},
        ]
        cols = self._mnemonic_columns(dis)
        self.assertEqual(len(cols), 2)
        self.assertEqual(cols[0], cols[1])

    def test_long_label_widens_every_line(self):
        """名前付きの長いラベルがあっても全行が揃う"""
        dis = [
            {
                "address": 0,
                "opcode": [0x00],
                "asm": "NOP",
                "label": "L_0000@VERY_LONG_NAME:",
            },
            {"address": 1, "opcode": [0x00], "asm": "NOP"},
        ]
        cols = self._mnemonic_columns(dis)
        self.assertEqual(cols[0], cols[1])

    def test_no_labels_at_all(self):
        """ラベルが 1 つも無くても例外にならない（max の default=0）。"""
        dis = [{"address": 0, "opcode": [0x00], "asm": "NOP"}]
        self.assertEqual(len(self._mnemonic_columns(dis)), 1)


class TestCommandAsm(unittest.TestCase):
    """`command_asm()`（asm サブコマンド）のテスト。"""

    def setUp(self):
        """.asm と .bin の一時ファイルを作る。"""
        # テスト用の一時ファイルを作成
        self.asm_fd, self.asm_path = tempfile.mkstemp(suffix=".asm", text=True)
        self.bin_fd, self.bin_path = tempfile.mkstemp(suffix=".bin")
        # ファイルディスクリプタは閉じておく（パスで操作するため）
        os.close(self.asm_fd)
        os.close(self.bin_fd)

    def tearDown(self):
        """一時ファイルを消す。"""
        # 一時ファイルを削除
        if os.path.exists(self.asm_path):
            os.remove(self.asm_path)
        if os.path.exists(self.bin_path):
            os.remove(self.bin_path)

    def _write_asm(self, content):
        """アセンブリソースを一時ファイルに書き込むヘルパー

        Args:
            content (str): ソースの本文。
        """
        with open(self.asm_path, "w", encoding="utf-8") as f:
            f.write(content)

    def test_basic_assemble(self):
        """ソースをアセンブルし、バイト列をファイルに書き出す。"""
        # nop (0x00) と ld a, 0x10 (0x3E, 0x10)
        self._write_asm("  nop\n  ld a, 0x10")

        args = Namespace(file=self.asm_path, output=self.bin_path, size=None)

        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        self.assertEqual(data, b"\x00\x3e\x10")

    def test_org_padding(self):
        """ORG で指定したアドレスより前は 0 で埋める。"""
        # アドレス 0x0005 に 0xAA を置く。0x0000-0x0004 は 0 で埋まる
        self._write_asm("  org 0x0005\n  db 0xAA")

        args = Namespace(file=self.asm_path, output=self.bin_path, size=None)

        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        expected = b"\x00\x00\x00\x00\x00\xaa"
        self.assertEqual(data, expected)

    def test_multiple_orgs(self):
        """ORG を複数使って空いた所は 0 で埋める。"""
        # 0x0000: 0x11
        # 0x0002: 0x22
        self._write_asm("  db 0x11\n  org 0x0002\n  db 0x22")

        args = Namespace(file=self.asm_path, output=self.bin_path, size=None)

        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        # 0x00: 11, 0x01: 00(padding), 0x02: 22
        expected = b"\x11\x00\x22"
        self.assertEqual(data, expected)

    def test_size_option_decimal(self):
        """--size に 10 進数を書くと、出力をその長さにする。"""
        self._write_asm("  db 0xFF")

        # 出力の長さを 10 バイトにする
        args = Namespace(file=self.asm_path, output=self.bin_path, size="10")

        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        self.assertEqual(len(data), 10)
        self.assertEqual(data[0], 0xFF)
        self.assertEqual(data[1:], b"\x00" * 9)

    def test_size_option_hex(self):
        """--size に 16 進数を書くと、出力をその長さにする。"""
        self._write_asm("  db 0xFF")

        # 出力の長さを 0x10（16）バイトにする
        args = Namespace(file=self.asm_path, output=self.bin_path, size="0x10")

        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        self.assertEqual(len(data), 16)
        self.assertEqual(data[0], 0xFF)

    def test_no_org_assembles_from_zero(self):
        """ORG 未指定のソースでもラベルが アドレス 0 基準で解決される。

        以前は _pass0 の base 初期値 -1 がそのままアドレスとして使われ、
        `jp loop` が JP 0xFFFF になっていた。command_asm 側の
        `base < 0 -> 0` クランプは書き出し時なので手遅れだった。
        """
        self._write_asm("loop:\n  nop\n  jp loop\n")

        args = Namespace(file=self.asm_path, output=self.bin_path, size=None)
        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        self.assertEqual(data, b"\x00\xc3\x00\x00")  # nop / jp 0x0000

    def test_empty_char_literal_is_one_error_line_with_line_number(self):
        """空の文字リテラルは、行番号付きの `Error:` 1 行と終了コード 1 で止まる。

        以前は 1 文字目を読もうとして IndexError になり、`Error: string index
        out of range` という行番号の無い 1 行で止まっていた（p8080 から報告）。
        命令のオペランドでは `Invalid operand combination` として出る。Pass 1 の
        式評価が文字リテラルのエラーを拾わないためで、`'ABC'` と同じ出方である。
        """
        sources = [
            "ld a, ''",
            'ld hl, ""',
            "ld a, ''+1",
            "dw ''",
            "dw ''+1",
            "x: equ ''",
        ]
        for src in sources:
            with self.subTest(src=src):
                self._write_asm(f"  nop\n{src}\n")
                args = Namespace(file=self.asm_path, output=self.bin_path, size=None)
                err = io.StringIO()
                with patch("sys.stderr", err), self.assertRaises(SystemExit) as cm:
                    command_asm(args)
                self.assertEqual(cm.exception.code, 1)
                lines = err.getvalue().splitlines()
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("Error: "), lines[0])
                self.assertIn("on line 2 in", lines[0])

    def test_empty_char_literal_in_db_is_zero_bytes(self):
        """`db ''` は 0 バイトとして扱う（今の動作をこのテストで保証する）。"""
        self._write_asm("  db 1, '', 2\n  db ''\n  db 3\n")

        args = Namespace(file=self.asm_path, output=self.bin_path, size=None)
        command_asm(args)

        with open(self.bin_path, "rb") as f:
            data = f.read()

        self.assertEqual(data, b"\x01\x02\x03")


class TestCommandDisasm(unittest.TestCase):
    """`command_disasm()`（disasm サブコマンド）のテスト。"""

    def setUp(self):
        """.bin と設定ファイル（.py）の一時ファイルを作る。"""
        # テスト用の一時ファイルを作成
        self.bin_fd, self.bin_path = tempfile.mkstemp(suffix=".bin")
        self.cfg_fd, self.cfg_path = tempfile.mkstemp(suffix=".py", text=True)
        os.close(self.bin_fd)
        os.close(self.cfg_fd)

    def tearDown(self):
        """一時ファイルを消す。"""
        # 一時ファイルを削除
        if os.path.exists(self.bin_path):
            os.remove(self.bin_path)
        if os.path.exists(self.cfg_path):
            os.remove(self.cfg_path)

    def _write_bin(self, content):
        """バイナリデータを一時ファイルに書き込むヘルパー

        Args:
            content (bytes): 書き込むバイト列。
        """
        with open(self.bin_path, "wb") as f:
            f.write(content)

    def _write_cfg(self, content):
        """設定を一時ファイルに書き込むヘルパー

        Args:
            content (str): 設定ファイルの本文。
        """
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            f.write(content)

    def test_config_loading_from_path(self):
        """設定ファイルをパスで指定して読み込める。"""
        # 設定ファイルでアドレス 0x0000 をデータ領域として定義
        self._write_cfg("data = [[0x0000, 0x0000]]")

        # 入力バイナリはアドレス 0x0000 に NOP (0x00) を配置
        self._write_bin(b"\x00")

        args = Namespace(
            input=[self.bin_path],
            config=self.cfg_path,
            start=0,
            nodump=False,
            output=None,
        )

        captured_output = io.StringIO()
        with patch("sys.stdout", captured_output), patch("sys.exit") as mock_exit:
            command_disasm(args)

        mock_exit.assert_not_called()
        output = captured_output.getvalue()

        # 設定ファイルが読み込まれ、0x00 が "db 0x00" として逆アセンブルされることを確認
        self.assertIn("db 0x00", output)
        self.assertNotIn("nop", output.lower())

    def test_config_entry_adds_label(self):
        """config の entry が disasm でラベル付与に流用される

        `-i` の ROM は 0x0000 に置かれ、`-s` は逆アセンブルを始める位置なので、ROM を
        0x0066 まで届かせる。以前は 2 バイトの ROM で、逆アセンブルする命令が無く、
        `org` の行に付いたラベルを見ていた（ラベルが命令に付くかは確かめていなかった）。
        """
        self._write_bin(bytes(0x0066) + b"\x00\x76")  # 0x0066: NOP / HALT

        def run(cfg):
            self._write_cfg(cfg)
            args = Namespace(
                input=[self.bin_path],
                config=self.cfg_path,
                start=0x0066,
                nodump=False,
                output=None,
            )
            captured_output = io.StringIO()
            with patch("sys.stdout", captured_output), patch("sys.exit") as mock_exit:
                command_disasm(args)
            mock_exit.assert_not_called()
            return captured_output.getvalue()

        self.assertRegex(run('entry = ["NMI"]'), r"(?m)^0x0066 00 +L_0066: +NOP\s*$")
        # entry が無ければラベルは付かない（ラベルが entry から来たことの確認）
        self.assertNotIn("L_0066", run(""))

    def test_config_data_fmt_and_its_warning(self):
        """data の fmt が CLI から効き、割り切れない残りの警告は stderr へ出る

        stdout は `-o` でファイルへ回ることがあるので、警告を混ぜると
        再アセンブルできる出力でなくなる。
        """
        self._write_cfg('data = [{"range": [0x0000, 0x0002], "fmt": "w"}]')
        self._write_bin(b"\x34\x12\x56")

        args = Namespace(
            input=[self.bin_path],
            config=self.cfg_path,
            start=0,
            nodump=True,
            output=None,
        )

        out, err = io.StringIO(), io.StringIO()
        with patch("sys.stdout", out), patch("sys.stderr", err):
            command_disasm(args)

        self.assertIn("dw 0x1234", out.getvalue())
        self.assertIn("db 0x56", out.getvalue())
        self.assertNotIn("Warning", out.getvalue())
        self.assertIn(
            'Warning: data fmt "w" does not fit 0x0000-0x0002', err.getvalue()
        )

    def _run_expecting_error(self, start=0):
        """command_disasm が終了コード 1 で止まることを確かめ、stderr を返すヘルパー

        Args:
            start (int | None): `-s` の値。None なら未指定（設定ファイルの `start`）。

        Returns:
            str: stderr へ出た文字列。
        """
        args = Namespace(
            input=[self.bin_path],
            config=self.cfg_path,
            start=start,
            nodump=False,
            output=None,
        )
        err = io.StringIO()
        with (
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", err),
            self.assertRaises(SystemExit) as cm,
        ):
            command_disasm(args)
        self.assertEqual(cm.exception.code, 1)
        return err.getvalue()

    def test_invalid_config_value_is_one_error_line(self):
        """設定の値の誤り（Disasm のセッターが弾くもの）は `Error:` の 1 行で止まる

        以前はセッターの ValueError を捕まえず、トレースバックが出ていた。
        asm / walk と出方をそろえる。
        """
        self._write_bin(b"\x00")
        self._write_cfg('data = [{"range": [0, 0], "fmt": "q"}]')

        lines = self._run_expecting_error().splitlines()

        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Error: Invalid data fmt"), lines[0])

    def test_error_found_while_disassembling_is_one_error_line(self):
        """逆アセンブル中に分かる誤り（範囲外の comments）も `Error:` の 1 行で止まる

        範囲に関わる検査は exec() の中で行われるので、セッターとは別に捕まえる。
        """
        self._write_bin(b"\x00")
        self._write_cfg('comments = {0x0100: "far"}')

        lines = self._run_expecting_error().splitlines()

        self.assertEqual(len(lines), 1)
        self.assertTrue(
            lines[0].startswith("Error: comment outside the disassembled range"),
            lines[0],
        )

    def test_start_outside_the_rom_is_one_error_line(self):
        """開始アドレスが ROM の終わりより後ろなら `Error:` の 1 行で止まる

        以前は逆アセンブルする命令が無く、`org` の 1 行だけを出して終了コード 0 で
        終わっていた。入口まで ROM が届いていないテストが、それで素通りしていた
        （test_config_entry_adds_label）。
        """
        self._write_bin(b"\x00\x76")
        self._write_cfg("")

        for start in (0x0002, 0x0066):
            lines = self._run_expecting_error(start=start).splitlines()
            self.assertEqual(
                lines,
                [
                    f"Error: start address 0x{start:04X} is outside the ROM (size 0x0002)"
                ],
            )

    def test_start_on_the_last_byte_is_accepted(self):
        """ROM の最後のバイトから始めるのはエラーにならない（境目の確認）"""
        self._write_bin(b"\x00\x76")
        self._write_cfg("")
        args = Namespace(
            input=[self.bin_path],
            config=self.cfg_path,
            start=0x0001,
            nodump=True,
            output=None,
        )
        out = io.StringIO()
        with patch("sys.stdout", out):
            command_disasm(args)
        self.assertIn("HALT", out.getvalue())

    def test_64kb_rom_is_disassembled(self):
        """64KB ちょうどの ROM も逆アセンブルする（以前は何も出なかった）"""
        self._write_bin(bytes(0xFFFF) + b"\x76")
        self._write_cfg("")
        args = Namespace(
            input=[self.bin_path],
            config=self.cfg_path,
            start=0xFFF0,
            nodump=True,
            output=None,
        )
        out = io.StringIO()
        with patch("sys.stdout", out):
            command_disasm(args)
        self.assertIn("HALT", out.getvalue())

    def test_config_start_outside_the_rom_is_an_error(self):
        """設定ファイルの `start` も同じく検査する"""
        self._write_bin(b"\x00\x76")
        self._write_cfg("start = 0x0100")

        lines = self._run_expecting_error(start=None).splitlines()

        self.assertEqual(
            lines, ["Error: start address 0x0100 is outside the ROM (size 0x0002)"]
        )

    def test_start_in_a_bins_gap_reads_from_the_next_rom(self):
        """bins の隙間から始めるのはエラーにせず、次の ROM から逆アセンブルする

        `-s` を書かないときの既定値 0 は、ROM を 0x0000 より後ろに置く設定では
        隙間を指すので、ここをエラーにすると普通の使い方が止まる。
        """
        tmp = tempfile.mkdtemp()
        try:
            bin_path = os.path.join(tmp, "hi.bin")
            with open(bin_path, "wb") as f:
                f.write(b"\x00\x76")
            cfg_path = os.path.join(tmp, "cfg.py")
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write(f'bins = [("{Path(bin_path).as_posix()}", 0x1000)]\n')
            args = Namespace(
                input=None, config=cfg_path, start=None, nodump=True, output=None
            )
            out = io.StringIO()
            with patch("sys.stdout", out):
                command_disasm(args)
            self.assertEqual(
                [line.strip() for line in out.getvalue().splitlines()],
                ["org 0x1000", "NOP", "HALT"],
            )
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    def test_bins_gap_is_excluded_from_the_output(self):
        """bins の隙間は walk と同じく出力から除外する

        以前は隙間の 0x00 が nop の列として出ていた。実在しないバイトを命令として
        読んでいたわけで、同じ config を渡しても walk と見え方が一致しなかった。
        """
        tmp = tempfile.mkdtemp()
        try:
            a = os.path.join(tmp, "a.bin")
            b = os.path.join(tmp, "b.bin")
            with open(a, "wb") as f:
                f.write(b"\x76")  # 0x0000: HALT
            with open(b, "wb") as f:
                f.write(b"\x76")  # 0x0004: HALT（0x0001-0x0003 が隙間）
            cfg = os.path.join(tmp, "gapcfg.py")
            with open(cfg, "w", encoding="utf-8") as f:
                f.write(f"bins = [({a!r}, 0x0000), ({b!r}, 0x0004)]\n")

            args = Namespace(input=None, config=cfg, start=0, nodump=False, output=None)
            captured = io.StringIO()
            with patch("sys.stdout", captured), patch("sys.exit") as mock_exit:
                command_disasm(args)
            mock_exit.assert_not_called()
            output = captured.getvalue()

            self.assertNotIn("nop", output.lower())
            # 隙間を飛ばしたぶん org を出し直す
            self.assertIn("org 0x0000", output)
            self.assertIn("org 0x0004", output)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    def test_output_file_is_utf8_regardless_of_locale(self):
        """-o の出力は常に UTF-8。

        asm.exec() はソースを常に UTF-8 で読むため、chr（strmap）に ASCII 以外を含む場合、
        出力がロケール依存だと disasm -o → asm -f の往復が壊れる（Windows-JP では
        cp932 で書かれ UnicodeDecodeError になっていた）。
        """
        self._write_cfg(
            "data = [[0x0000, 0x0000]]\n"
            'chr = tuple("ア" if i == 0x41 else "." for i in range(256))\n'
        )
        self._write_bin(b"\x41\x76")

        out_fd, out_path = tempfile.mkstemp(suffix=".asm")
        os.close(out_fd)
        try:
            args = Namespace(
                input=[self.bin_path],
                config=self.cfg_path,
                start=0,
                nodump=True,
                output=out_path,
            )
            with patch("sys.exit") as mock_exit:
                command_disasm(args)
            mock_exit.assert_not_called()

            with open(out_path, "rb") as f:
                raw = f.read()
            # カタカナ「ア」が UTF-8 (E3 82 A2) で書かれている（cp932 なら 83 41）
            self.assertIn(b"\xe3\x82\xa2", raw)
            self.assertNotIn(b"\x83\x41", raw)
            # asm 側と同じ UTF-8 で読み戻せる
            self.assertIn("ア", raw.decode("utf-8"))
        finally:
            if os.path.exists(out_path):
                os.remove(out_path)


class TestResolveConfig(unittest.TestCase):
    """resolve_config 関数のテストクラス。

    設定キーの解釈は resolve_config が一手に引き受けるため、
    config → CLI の配線はここでまとめて検証する。
    """

    def setUp(self):
        """一時ディレクトリを作る。"""
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        """一時ディレクトリを中身ごと消す。"""
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def _bin(self, name, content):
        """一時ディレクトリに name のバイナリを書き、そのパスを返す。

        Args:
            name (str): ファイル名。
            content (bytes): 書き込むバイト列。

        Returns:
            str: 書いたファイルのパス。
        """
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def _cfg(self, content):
        """一時ディレクトリに `cfg.py` を書き、そのパスを返す。

        Args:
            content (str): 設定ファイルの本文。

        Returns:
            str: 書いたファイルのパス。
        """
        path = os.path.join(self.tmp, "cfg.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def _args(self, **kw):
        """`resolve_config()` に渡す引数を作る。指定しなかった項目は None。

        Args:
            **kw: `input` / `config` / `start` / `entry` のうち上書きするもの。

        Returns:
            argparse.Namespace: 4 項目を持つ引数。
        """
        base = {"input": None, "config": None, "start": None, "entry": None}
        base.update(kw)
        return Namespace(**base)

    def test_input_files_are_concatenated(self):
        """-i の複数指定は先頭から連結される"""
        a = self._bin("a.bin", b"\x01\x02")
        b = self._bin("b.bin", b"\x03")
        cfg = resolve_config(self._args(input=[a, b]))
        self.assertEqual(cfg.images, [0x01, 0x02, 0x03])
        self.assertEqual(cfg.size, 3)
        # -i の ROM は 0x0000 から並ぶ。bins と同じく ROM のある範囲を持つ
        self.assertEqual(cfg.valid_ranges, [[0x0000, 0x0002]])

    def test_bins_builds_images_and_valid_ranges(self):
        """config の bins からイメージと有効範囲を構築する"""
        a = self._bin("a.bin", b"\xaa")
        b = self._bin("b.bin", b"\xbb")
        cfg_path = self._cfg(f"bins = [({a!r}, 0x0000), ({b!r}, 0x0004)]")
        cfg = resolve_config(self._args(config=cfg_path))

        self.assertEqual(cfg.images, [0xAA, 0, 0, 0, 0xBB])
        self.assertEqual(cfg.valid_ranges, [[0, 0], [4, 4]])

    def test_bins_takes_precedence_over_input(self):
        """bins がある場合 -i は読まれない"""
        a = self._bin("a.bin", b"\xaa")
        other = self._bin("other.bin", b"\xff\xff\xff")
        cfg_path = self._cfg(f"bins = [({a!r}, 0x0000)]")
        cfg = resolve_config(self._args(input=[other], config=cfg_path))
        self.assertEqual(cfg.images, [0xAA])

    def test_start_cli_overrides_config(self):
        """start は CLI の -s が config より優先"""
        a = self._bin("a.bin", b"\x00")
        cfg_path = self._cfg("start = 0x1000")

        from_cfg = resolve_config(self._args(input=[a], config=cfg_path))
        self.assertEqual(from_cfg.start, 0x1000)

        from_cli = resolve_config(self._args(input=[a], config=cfg_path, start=0x2000))
        self.assertEqual(from_cli.start, 0x2000)

    def test_start_defaults_to_zero(self):
        """start 未指定なら 0"""
        a = self._bin("a.bin", b"\x00")
        self.assertEqual(resolve_config(self._args(input=[a])).start, 0)

    def test_entry_merges_config_then_cli(self):
        """entry は config が先、CLI の -e が後にマージされる"""
        a = self._bin("a.bin", b"\x00")
        cfg_path = self._cfg('entry = ["NMI", 0x1234]')
        cfg = resolve_config(self._args(input=[a], config=cfg_path, entry=["0x5678"]))
        self.assertEqual(cfg.entries, ["NMI", 0x1234, "0x5678"])

    def test_m1_handler_is_passed_through(self):
        """m1_handler がそのまま渡る"""
        a = self._bin("a.bin", b"\x00")
        cfg_path = self._cfg("def m1_handler(address, byte):\n    return byte ^ 0xFF\n")
        cfg = resolve_config(self._args(input=[a], config=cfg_path))
        self.assertIsNotNone(cfg.m1_handler)
        self.assertEqual(cfg.m1_handler(0, 0x00), 0xFF)

    def test_disasm_only_keys(self):
        """data / chr / output は disasm 専用キーとして解釈される"""
        a = self._bin("a.bin", b"\x00")
        cfg_path = self._cfg(
            "data = [[0, 0]]\n"
            'chr = tuple("." for _ in range(256))\n'
            "def output(dis, sw):\n    pass\n"
        )
        cfg = resolve_config(self._args(input=[a], config=cfg_path))
        self.assertEqual(cfg.datamap, [[0, 0]])
        self.assertEqual(len(cfg.strmap), 256)
        self.assertTrue(callable(cfg.output))

    def test_unset_keys_are_none(self):
        """未定義のキーは None のまま（コマンド側で既定値を使う）"""
        a = self._bin("a.bin", b"\x00")
        cfg = resolve_config(self._args(input=[a]))
        self.assertIsNone(cfg.datamap)
        self.assertIsNone(cfg.strmap)
        self.assertIsNone(cfg.output)
        self.assertIsNone(cfg.m1_handler)
        self.assertEqual(cfg.entries, [])

    def test_no_input_exits(self):
        """-i も bins も無ければエラー終了"""
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            resolve_config(self._args())

    def test_missing_input_file_exits(self):
        """存在しない -i はエラー終了"""
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            resolve_config(self._args(input=[os.path.join(self.tmp, "nope.bin")]))


if __name__ == "__main__":
    unittest.main()


class TestParseDefines(unittest.TestCase):
    """`parse_defines()`（-D の値の解釈）のテスト。"""

    def test_name_value_pair(self):
        """NAME=VALUE 形式。引用符が要らないので手打ちの既定"""
        self.assertEqual(parse_defines(["DEBUG=1"]), {"DEBUG": 1})
        self.assertEqual(parse_defines(["A=1", "B=2"]), {"A": 1, "B": 2})

    def test_name_without_value_is_one(self):
        """値を省略すると 1（gcc -DFOO と同じ）"""
        self.assertEqual(parse_defines(["DEBUG"]), {"DEBUG": 1})

    def test_name_value_radix(self):
        """値は 10進 / 0x / 0b を受け付ける"""
        got = parse_defines(["A=0x1234", "B=0b1010", "C=42"])
        self.assertEqual(got, {"A": 0x1234, "B": 0b1010, "C": 42})

    def test_name_value_tolerates_spaces(self):
        """引用符付きで空白を挟んでも解釈できる"""
        self.assertEqual(parse_defines([" DEBUG = 1 "]), {"DEBUG": 1})

    def test_both_forms_merge(self):
        """NAME=VALUE と辞書リテラルは混在できる"""
        got = parse_defines(['{"A": 1}', "B=2"])
        self.assertEqual(got, {"A": 1, "B": 2})

    def test_rejects_invalid_symbol_name(self):
        """シンボル名の書式が不正ならエラー"""
        for bad in ["42=1", "_LEAD=1", "=1", "A B=1", "not a dict"]:
            with self.assertRaises(ValueError):
                parse_defines([bad])

    def test_rejects_non_integer_pair_value(self):
        """NAME=VALUE の値が整数でなければエラー"""
        for bad in ["A=text", "A=1.5", "A="]:
            with self.assertRaises(ValueError):
                parse_defines([bad])

    def test_single_dict(self):
        """Python 辞書リテラルを解釈する（シングル/ダブル両方）"""
        self.assertEqual(parse_defines(["{'A': 1, 'B': 2}"]), {"A": 1, "B": 2})
        self.assertEqual(parse_defines(['{"A": 1, "B": 2}']), {"A": 1, "B": 2})

    def test_merged_left_to_right(self):
        """複数指定は左から順にマージされ、同じキーは後勝ち"""
        got = parse_defines(["{'A': 1, 'B': 1}", "{'B': 2, 'C': 3}"])
        self.assertEqual(got, {"A": 1, "B": 2, "C": 3})

    def test_none_and_empty(self):
        """未指定なら空辞書"""
        self.assertEqual(parse_defines(None), {})
        self.assertEqual(parse_defines([]), {})

    def test_hex_values(self):
        """16進リテラルも扱える"""
        self.assertEqual(parse_defines(["{'ADDR': 0x1234}"]), {"ADDR": 0x1234})

    def test_rejects_malformed_dict(self):
        """`{` で始まるのに辞書として壊れていればエラー"""
        for bad in ["{1, 2}", "{'A': 1", "{'A'}"]:
            with self.assertRaises(ValueError):
                parse_defines([bad])

    def test_rejects_non_string_key(self):
        """キーが文字列でなければエラー"""
        with self.assertRaises(ValueError):
            parse_defines(["{1: 2}"])

    def test_rejects_non_integer_value(self):
        """値が整数でなければエラー"""
        for bad in ["{'A': 'text'}", "{'A': 1.5}", "{'A': True}"]:
            with self.assertRaises(ValueError):
                parse_defines([bad])

    def test_does_not_execute_code(self):
        """ast.literal_eval なのでコードは実行されない"""
        for bad in ["{__import__('os').getcwd(): 1}", "__import__('os').getcwd()"]:
            with self.assertRaises(ValueError):
                parse_defines([bad])


class TestCommandAsmDefines(unittest.TestCase):
    """asm サブコマンドの -D を、ソースの条件アセンブルまで通して確かめる。"""

    def setUp(self):
        """`DEBUG` で分岐するソースと、出力先の一時ファイルを作る。"""
        self.asm_fd, self.asm_path = tempfile.mkstemp(suffix=".asm", text=True)
        self.bin_fd, self.bin_path = tempfile.mkstemp(suffix=".bin")
        os.close(self.asm_fd)
        os.close(self.bin_fd)
        with open(self.asm_path, "w", encoding="utf-8") as f:
            f.write("if DEBUG\n  ld a, 0x11\nelse\n  ld a, 0x22\nendif\n")

    def tearDown(self):
        """一時ファイルを消す。"""
        for path in (self.asm_path, self.bin_path):
            if os.path.exists(path):
                os.remove(path)

    def _run(self, define):
        """`-D` に相当する define で command_asm を実行し、出力のバイナリを返す。

        Args:
            define (list[str] | None): `-D` の値（`["DEBUG"]` など）。

        Returns:
            bytes: アセンブル結果。
        """
        args = Namespace(
            file=self.asm_path, output=self.bin_path, size=None, define=define
        )
        command_asm(args)
        with open(self.bin_path, "rb") as f:
            return f.read()

    def test_define_selects_branch(self):
        """-D の値で採用される枝が変わる"""
        self.assertEqual(self._run(["{'DEBUG': 1}"]), b"\x3e\x11")
        self.assertEqual(self._run(["{'DEBUG': 0}"]), b"\x3e\x22")

    def test_missing_define_is_error(self):
        """-D を渡さなければ未定義シンボルとしてエラー終了"""
        with self.assertRaises(SystemExit), patch("sys.stderr"):
            self._run(None)


class TestOutputLanguage(unittest.TestCase):
    """利用者に見える文字列は英語で揃える。

    ヘルプもエラーも英語なのに `--auto-entry` の報告だけ日本語だった
    （2026-09-23 に英語化）。公開したとき日本語を読まない利用者が
    そこだけ読めない、という形の事故になる。

    **コメントと docstring は対象外**。あれは開発者向けで、日本語で書く方針。
    """

    # ひらがな・カタカナ・CJK 統合漢字・全角記号
    _JAPANESE = re.compile(r"[぀-ヿ一-鿿＀-￯]")

    @staticmethod
    def _docstring_ids(tree):
        """docstring として使われている定数ノードの id 集合。

        Args:
            tree (ast.Module): 調べる構文木。

        Returns:
            set[int]: モジュール・関数・クラスの先頭にある文字列定数の `id()`。
        """
        out = set()
        containers = (
            ast.Module,
            ast.FunctionDef,
            ast.AsyncFunctionDef,
            ast.ClassDef,
        )
        for node in ast.walk(tree):
            if not isinstance(node, containers):
                continue
            first = node.body[0] if node.body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                out.add(id(first.value))
        return out

    def _japanese_literals(self, path, nodes):
        """nodes 配下の文字列リテラルのうち日本語を含むものを返す（docstring 除く）。

        Args:
            path (Path): 調べる .py ファイル。
            nodes (callable): 構文木を受け取り、調べる範囲のノードを返す関数。

        Returns:
            list[str]: `  ファイル名:行: 'リテラルの先頭 60 文字'` の形の行。
        """
        tree = ast.parse(path.read_text(encoding="utf-8"))
        skip = self._docstring_ids(tree)
        hits = []
        for root in nodes(tree):
            for node in ast.walk(root):
                if not isinstance(node, ast.Constant):
                    continue
                if not isinstance(node.value, str) or id(node) in skip:
                    continue
                if self._JAPANESE.search(node.value):
                    hits.append(f"  {path.name}:{node.lineno}: {node.value[:60]!r}")
        return hits

    def test_no_japanese_in_user_facing_strings(self):
        """src/pz80 の文字列リテラルに日本語が無い（docstring を除く）。

        ここは**リテラル全部**を検査する。定数に入れてから print する経路も防ぐため。
        """
        root = Path(__file__).parent.parent / "src" / "pz80"
        hits = []
        for path in sorted(root.rglob("*.py")):
            hits += self._japanese_literals(path, lambda t: [t])

        self.assertEqual(
            hits,
            [],
            "利用者に見える文字列に日本語があります（英語にしてください）:\n"
            + "\n".join(hits),
        )

    def test_no_japanese_in_the_published_tool_output(self):
        """公開する保守ツールの**出力**に日本語が無い。

        `tools/generate_codetbl.py` は `z80_opcodes.yaml` と対になっていて、
        YAML を直したら実行する必要があるため公開する範囲に入る（`tools/` のほかのファイルは
        公開していない）。

        **こちらはリテラル全部ではなく、出力へ渡る文字列だけを見る。** この
        スクリプトは `z80.py` に埋め込むコメント行（`# 主命令 (op)` など）を
        文字列として持っており、あれは生成後のソース中のコメントなので日本語で
        よい。「リテラル全部」だと、その方針と衝突する。
        """
        path = Path(__file__).parent.parent / "tools" / "generate_codetbl.py"

        def outputs(tree):
            """出力へ渡る呼び出しのノードを集める（`raise` と `print` / `exit` の呼び出し）。

            Args:
                tree (ast.Module): 調べる構文木。

            Returns:
                list[ast.AST]: 該当する `Raise` / `Call` ノード。
            """
            out = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Raise):
                    out.append(node)
                elif isinstance(node, ast.Call):
                    fn = node.func
                    name = getattr(fn, "id", None) or getattr(fn, "attr", None)
                    if name in ("print", "exit"):
                        out.append(node)
            return out

        hits = self._japanese_literals(path, outputs)
        self.assertEqual(
            hits,
            [],
            "公開ツールの出力に日本語があります（英語にしてください）:\n"
            + "\n".join(hits),
        )
