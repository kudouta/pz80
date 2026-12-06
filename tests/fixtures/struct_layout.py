#!/usr/bin/env python3

"""テスト用のフィクスチャ: 構造体レイアウトを Python で定義する例。

pz80 は `INCLUDE` や `MACRO` を実装せず、それらで行うような生成は Python 側で書く
方針を取っている。この `Struct` は、その方針に沿って **構造体レイアウト（RAM 上の
データの並び）を Python で定義し、`EQU` 行として `assemble_chunks()` に渡す**書き方の例。

文書の中のコードは実行されないので、古くなって実態と合わなくなりやすい。この例を
テストの側に置いたのは、**テストで実行して回帰を防ぐ**ためである。

この書き方は、トークナイザ（ソースをトークンに分ける処理）の 2 つの挙動に依存している。

* `SYMBOL.member` の `.` が識別子の一部として残ること
* `SYMBOL[2].member` の `[` `]` が区切り文字でないこと

どちらも、これらの文字が区切り文字（`_tokenizer.SINGLE_CHAR_TOKENS`）に入っていない
ことによる挙動で、意図して設計したものではない。区切り文字を増やすと壊れる可能性が
あるため、このテストで保証する。
"""

BYTE, WORD = 1, 2


class Struct:
    """構造体レイアウト。`EQU` 行の生成と、Python 側からの参照の両方を受け持つ。

    メンバの型には `BYTE` / `WORD` のほか `Struct` も指定できるため、入れ子にできる。

    Args:
        name (str): 構造体の名前。生成するシンボルの先頭に付く。
        members (list): `[(メンバ名, サイズか Struct), ...]`。定義順に並べる。
        base (int | None): 先頭アドレス。`None` ならオフセットだけを生成する。
        count (int): 配列の要素数。

    Attributes:
        sizeof (int): 構造体 1 個分のバイト数（入れ子を展開した合計）。
    """

    def __init__(self, name, members, base=None, count=1):
        """Struct を初期化し、メンバのオフセットと `sizeof` を求めます。"""
        self.name = name
        self.members = members
        self.base = base
        self.count = count

        self.offsets = {}
        offset = 0
        for member, size in members:
            self.offsets[member] = offset
            offset += size.sizeof if isinstance(size, Struct) else size
        self.sizeof = offset

    def ofs(self, path):
        """メンバのオフセットを返します。

        Args:
            path (str): `"hp"` や `"pos.y"` のようなドット区切りのパス。

        Returns:
            int: 構造体先頭からのバイトオフセット。
        """
        head, _, rest = path.partition(".")
        offset = self.offsets[head]
        if rest:
            offset += dict(self.members)[head].ofs(rest)
        return offset

    def paths(self, prefix=""):
        """入れ子を展開したメンバのパスを、定義順に列挙します。

        Args:
            prefix (str): 再帰で使う、パスの先頭の部分。呼び出し側では指定しない。

        Yields:
            str: `"pos.x"` のようなパス。
        """
        for member, size in self.members:
            path = f"{prefix}.{member}" if prefix else member
            if isinstance(size, Struct):
                yield from size.paths(path)
            else:
                yield path

    def equ(self):
        """レイアウトを `EQU` 行のリストとして返します。

        生成するシンボルは 3 種類。

            NAME.sizeof         構造体 1 個分のバイト数
            NAME.<path>.ofs     先頭からのオフセット
            NAME[i].<path>      i 番目の要素のメンバの絶対アドレス

        添字なしの `NAME` / `NAME.<path>` も、0 番目の要素を指すシンボルとして生成する。
        要素が 1 個のときに `NAME[0]` と書かなくて済むようにするためである。

        Returns:
            list[str]: `EQU` 行のリスト。`base` が `None` ならオフセットのみ。
        """
        lines = [f"{self.name}.sizeof: EQU {self.sizeof}"]
        for path in self.paths():
            lines.append(f"{self.name}.{path}.ofs: EQU {self.ofs(path)}")

        if self.base is None:
            return lines

        for index in range(self.count):
            addr = self.base + index * self.sizeof
            # 0 番目だけは、添字なしのシンボルも生成する
            prefixes = [f"{self.name}[{index}]"]
            if index == 0:
                prefixes.append(self.name)
            for prefix in prefixes:
                lines.append(f"{prefix}: EQU 0x{addr:04X}")
                for path in self.paths():
                    lines.append(f"{prefix}.{path}: EQU 0x{addr + self.ofs(path):04X}")
        return lines

    def data(self, values):
        """ROM の中に構造体のデータを置く `DB` / `DW` 行を返します。

        Args:
            values (dict): メンバ名 -> 値。入れ子は辞書を入れ子にする。

        Returns:
            list[str]: `DB` / `DW` 行のリスト。
        """
        lines = []
        for member, size in self.members:
            value = values[member]
            if isinstance(size, Struct):
                lines += size.data(value)
            else:
                lines.append(f"    {'DB' if size == BYTE else 'DW'} {value}")
        return lines


# --- このフィクスチャで使うレイアウト -------------------------------------
#
# 「タスク制御ブロックの配列」を題材にする。値も名前も、実在の ROM から取ったものではない。

POINT = Struct("POINT", [("x", WORD), ("y", WORD)])

TASK = Struct(
    "TASK",
    [
        ("pos", POINT),  # 入れ子（4 バイト）
        ("handler", WORD),  # 再開先アドレス
        ("timer", BYTE),
        ("state", BYTE),
    ],
    base=0xC000,
    count=4,
)
