import os
import tempfile
import unittest

from pz80 import read_chunks, write_chunks


class TestReadChunks(unittest.TestCase):
    def _write_bin(self, content):
        """content を一時ファイルに書き、そのパスを返す（消すのは呼び出し側）。

        Args:
            content (bytes): 書き込むバイト列。

        Returns:
            str: 作った `.bin` のパス。
        """
        fd, path = tempfile.mkstemp(suffix=".bin")
        os.close(fd)
        with open(path, "wb") as f:
            f.write(content)
        return path

    def test_single_file(self):
        path = self._write_bin(bytes([0x00, 0x76, 0xFF]))
        try:
            result = read_chunks(path)
            self.assertEqual(result, [0x00, 0x76, 0xFF])
        finally:
            os.remove(path)

    def test_single_file_pathlike(self):
        import pathlib

        path = self._write_bin(bytes([0x01, 0x02]))
        try:
            result = read_chunks(pathlib.Path(path))
            self.assertEqual(result, [0x01, 0x02])
        finally:
            os.remove(path)

    def test_single_file_returns_list(self):
        path = self._write_bin(b"\xab")
        try:
            result = read_chunks(path)
            self.assertIsInstance(result, list)
        finally:
            os.remove(path)

    def test_multiple_files_no_gap(self):
        p1 = self._write_bin(bytes([0x01, 0x02]))
        p2 = self._write_bin(bytes([0x03, 0x04]))
        try:
            result = read_chunks([(p1, 0x0000), (p2, 0x0002)])
            self.assertEqual(result, [0x01, 0x02, 0x03, 0x04])
        finally:
            os.remove(p1)
            os.remove(p2)

    def test_multiple_files_with_gap(self):
        p1 = self._write_bin(bytes([0xAA]))
        p2 = self._write_bin(bytes([0xBB]))
        try:
            result = read_chunks([(p1, 0x0000), (p2, 0x0003)])
            self.assertEqual(result, [0xAA, 0x00, 0x00, 0xBB])
        finally:
            os.remove(p1)
            os.remove(p2)

    def test_multiple_files_non_zero_start(self):
        p1 = self._write_bin(bytes([0x11, 0x22]))
        try:
            result = read_chunks([(p1, 0x0002)])
            self.assertEqual(result, [0x00, 0x00, 0x11, 0x22])
        finally:
            os.remove(p1)

    def test_empty_file(self):
        path = self._write_bin(b"")
        try:
            result = read_chunks(path)
            self.assertEqual(result, [])
        finally:
            os.remove(path)

    def test_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            read_chunks("nonexistent_file.bin")

    def test_negative_address_raises(self):
        path = self._write_bin(bytes([0x00]))
        try:
            with self.assertRaises(ValueError):
                read_chunks([(path, -1)])
        finally:
            os.remove(path)

    def test_empty_list(self):
        result = read_chunks([])
        self.assertEqual(result, [])


class TestWriteChunks(unittest.TestCase):
    def _tmp_path(self):
        """空の一時ファイルを作り、そのパスを返す（書き出し先に使う）。

        Returns:
            str: 作った `.bin` のパス。
        """
        fd, path = tempfile.mkstemp(suffix=".bin")
        os.close(fd)
        return path

    def test_single_file(self):
        path = self._tmp_path()
        try:
            write_chunks(path, [0x00, 0x76, 0xFF])
            with open(path, "rb") as f:
                self.assertEqual(list(f.read()), [0x00, 0x76, 0xFF])
        finally:
            os.remove(path)

    def test_single_file_pathlike(self):
        import pathlib

        path = self._tmp_path()
        try:
            write_chunks(pathlib.Path(path), [0x01, 0x02])
            with open(path, "rb") as f:
                self.assertEqual(list(f.read()), [0x01, 0x02])
        finally:
            os.remove(path)

    def test_roundtrip_single(self):
        """read_chunks で読み、write_chunks で書き出し、read_chunks で読み直すと、元のデータと一致する。"""
        fd, src = tempfile.mkstemp(suffix=".bin")
        os.close(fd)
        dst = self._tmp_path()
        original = list(range(256))
        try:
            with open(src, "wb") as f:
                f.write(bytes(original))
            data = read_chunks(src)
            write_chunks(dst, data)
            result = read_chunks(dst)
            self.assertEqual(result, original)
        finally:
            os.remove(src)
            os.remove(dst)

    def test_multiple_files_split(self):
        """1 つにまとめたバイト列を、範囲を指定して複数のファイルに分けて書き出せる。"""
        p1 = self._tmp_path()
        p2 = self._tmp_path()
        data = [0x11, 0x22, 0x33, 0x44]
        try:
            write_chunks([(p1, 0x0000, 0x0001), (p2, 0x0002, 0x0003)], data)
            with open(p1, "rb") as f:
                self.assertEqual(list(f.read()), [0x11, 0x22])
            with open(p2, "rb") as f:
                self.assertEqual(list(f.read()), [0x33, 0x44])
        finally:
            os.remove(p1)
            os.remove(p2)

    def test_roundtrip_multiple(self):
        """複数のファイルを read_chunks で読み、1 バイト書き換えて write_chunks で書き出し、読み直すと一致する。"""
        fd1, src1 = tempfile.mkstemp(suffix=".bin")
        fd2, src2 = tempfile.mkstemp(suffix=".bin")
        dst1 = self._tmp_path()
        dst2 = self._tmp_path()
        os.close(fd1)
        os.close(fd2)
        try:
            with open(src1, "wb") as f:
                f.write(bytes([0xAA, 0xBB]))
            with open(src2, "wb") as f:
                f.write(bytes([0xCC, 0xDD]))

            data = read_chunks([(src1, 0x0000), (src2, 0x0002)])
            data[0x0001] = 0xFF  # patch

            write_chunks([(dst1, 0x0000, 0x0001), (dst2, 0x0002, 0x0003)], data)

            self.assertEqual(read_chunks(dst1), [0xAA, 0xFF])
            self.assertEqual(read_chunks(dst2), [0xCC, 0xDD])
        finally:
            for p in (src1, src2, dst1, dst2):
                if os.path.exists(p):
                    os.remove(p)

    def test_invalid_range_start_gt_end(self):
        path = self._tmp_path()
        try:
            with self.assertRaises(ValueError):
                write_chunks([(path, 0x0010, 0x0000)], [0x00] * 32)
        finally:
            os.remove(path)

    def test_invalid_range_negative_start(self):
        path = self._tmp_path()
        try:
            with self.assertRaises(ValueError):
                write_chunks([(path, -1, 0x0010)], [0x00] * 32)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
