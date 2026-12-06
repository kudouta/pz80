"""DD(IX) プレフィックスと FD(IY) プレフィックスの命令が、完全に対称であることを検証する。

IX と IY の動作は完全に対称である（非公式命令や DDCB/FDCB も含む）。
そのため、DD 側と FD 側の命令表は、次の置き換えを除いて **完全に一致** するはずである。

    プレフィックス  0xDD ↔ 0xFD
    レジスタ        ix ↔ iy, ixh ↔ iyh, ixl ↔ iyl

この対称性は一次仕様が保証しているので、外部ツールや例外のリストなしに検査できる。
DD 側だけにある命令や、FD 側だけにある命令は無い。

以前は、FD 側の dec iyl(0x2D) / ld iyl,n(0x2E) の欠落や、sbc の表記の非対称を
検出できなかった。以前のテストが、表にあるエントリだけを対象にしていたためである。
このテストで、その不足を補う。
"""

import unittest
from pathlib import Path

import yaml

YAML_PATH = Path(__file__).parent.parent / "src" / "pz80" / "z80_opcodes.yaml"

# IX 側と IY 側のトークンの対応
_MIRROR = {
    "ix": "iy",
    "ixh": "iyh",
    "ixl": "iyl",
    "iy": "ix",
    "iyh": "ixh",
    "iyl": "ixl",
}


def _prefix(entry):
    """opcode の先頭のバイト（0xDD / 0xFD / それ以外）を返す。

    Args:
        entry (dict): YAML の 1 エントリ。

    Returns:
        int | None: `code` の先頭バイト。`code` が無ければ None。
    """
    code = entry.get("code") or []
    return code[0] if code else None


def _mirror(entry, src, dst):
    """DD 側のエントリを FD 側の形に（またはその逆に）置き換えた、比較用のタプルを返す。

    src/dst は 0xDD/0xFD のどちらか。code の先頭のバイトと asm のレジスタのトークンを
    置き換え、それ以外（bytes/type/ext/undoc/alt_encoding）はそのまま比較に含める。

    Args:
        entry (dict): YAML の 1 エントリ。
        src (int): 置き換える前のプレフィックス。
        dst (int): 置き換えた後のプレフィックス。

    Returns:
        tuple: (code, bytes, asm, type, ext, undoc, alt_encoding)。`_identity()` と同じ形。
    """
    code = list(entry["code"])
    code = [dst if b == src else b for b in code]
    asm = tuple(_MIRROR.get(t, t) for t in entry["asm"])
    ext = entry.get("ext")
    return (
        tuple(code),
        entry["bytes"],
        asm,
        entry.get("type"),
        ext,
        bool(entry.get("undoc", False)),
        bool(entry.get("alt_encoding", False)),
    )


def _identity(entry):
    """置き換えずに、比較用のタプルにする（比較の相手側に使う）。

    Args:
        entry (dict): YAML の 1 エントリ。

    Returns:
        tuple: (code, bytes, asm, type, ext, undoc, alt_encoding)。`_mirror()` と同じ形。
    """
    code = tuple(entry["code"])
    ext = entry.get("ext")
    return (
        code,
        entry["bytes"],
        tuple(entry["asm"]),
        entry.get("type"),
        ext,
        bool(entry.get("undoc", False)),
        bool(entry.get("alt_encoding", False)),
    )


class TestDDFDSymmetry(unittest.TestCase):
    """DD 側と FD 側が完全に対称であることを検証する。"""

    @classmethod
    def setUpClass(cls):
        """YAML を読み、DD 側と FD 側のエントリを分けて持つ。"""
        with open(YAML_PATH, encoding="utf-8") as f:
            entries = yaml.safe_load(f)
        cls.dd = [e for e in entries if _prefix(e) == 0xDD]
        cls.fd = [e for e in entries if _prefix(e) == 0xFD]

    def test_counts_match(self):
        """DD 側と FD 側の命令の数が一致する。"""
        self.assertEqual(
            len(self.dd),
            len(self.fd),
            f"DD={len(self.dd)} 件, FD={len(self.fd)} 件 で数が非対称",
        )

    def test_every_dd_has_matching_fd(self):
        """すべての DD エントリに、対応する FD エントリがあり、内容も一致する。"""
        fd_set = {_identity(e) for e in self.fd}
        missing = [e for e in self.dd if _mirror(e, 0xDD, 0xFD) not in fd_set]
        self.assertEqual(
            missing,
            [],
            "FD 側に対応が無い、または内容が一致しない DD 命令:\n"
            + "\n".join(
                f"  {' '.join(map(str, e['asm']))}  code={e['code']}"
                + (f" ext={e['ext']}" if e.get("ext") else "")
                for e in missing
            ),
        )

    def test_every_fd_has_matching_dd(self):
        """すべての FD エントリに、対応する DD エントリがあり、内容も一致する。"""
        dd_set = {_identity(e) for e in self.dd}
        missing = [e for e in self.fd if _mirror(e, 0xFD, 0xDD) not in dd_set]
        self.assertEqual(
            missing,
            [],
            "DD 側に対応が無い、または内容が一致しない FD 命令:\n"
            + "\n".join(
                f"  {' '.join(map(str, e['asm']))}  code={e['code']}"
                + (f" ext={e['ext']}" if e.get("ext") else "")
                for e in missing
            ),
        )


if __name__ == "__main__":
    unittest.main()
