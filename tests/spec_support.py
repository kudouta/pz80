"""命令表を一次仕様と突き合わせるテストの共通部分。

SUT（被検証物。ここでは pz80 の命令表 `z80_opcodes.yaml`）が、一次仕様（Zilog の
Z80 CPU User Manual と、Sean Young の "The Undocumented Z80 Documented"）と
一致するかを検査する。テストは opcode の範囲やプレフィックスで分けたまとまり
（ブロック）ごとにファイルを分けている。

各ブロックのテストは、次の 2 つを `diff()` に渡す。

- 仕様モデル: 一次仕様だけから、YAML を見ずに作成した dict
- SUT から取り出した dict

どちらも `{opcode (int): 正準表記 (str)}` の形をとる。正準表記は、オペランドまで含めた
小文字の命令の文字列である（例: `'ld b, (hl)'`）。YAML のエントリを正準表記に
変える関数（`normalize_tokens()` と `normalize_entry()`）を Adapter と呼ぶ。このファイルは、
比較と Adapter を受け持つ。

命令は、Zilog のマニュアルに載っているかどうかで 2 つに分けて呼ぶ。

- 公式命令: Zilog のマニュアルに載っている命令
- 非公式命令（undocumented）: マニュアルには載っていないが、実際の CPU で動く命令。
  Sean Young の文書に載っているものを使う

検査項目には、非公開の設計書での番号（I1〜I5）を添えている。I1 は網羅性（仕様モデルの
命令がすべて SUT にある）、I2 は健全性（SUT の命令はすべて仕様モデルにある）、I4 は
正準表記の一致、I5 は非公式命令の印（`undoc`）の一致である。I3（符号化の一致）には、
別の検査を置いていない。仕様モデルは一次仕様のビット列から、SUT は YAML の `code` から
opcode を得て、それをキーに突き合わせる。そのため、符号化が違えば、I1・I2・I4 の
どれかで食い違いとして現れる。
"""

from pathlib import Path

import yaml

YAML_PATH = Path(__file__).parent.parent / "src" / "pz80" / "z80_opcodes.yaml"


def load_entries():
    """SUT（z80_opcodes.yaml）の全エントリを読み込む。

    Returns:
        list[dict]: YAML のエントリ。各要素は `code` / `asm` / `bytes` などを持つ。
    """
    with open(YAML_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


def normalize_tokens(tokens):
    """pz80 の asm トークン列を正準表記の文字列にする（Adapter）。

    例: ['ld','b',',','(','hl',')'] -> 'ld b, (hl)'
    括弧の前後とカンマの後の空白の違いをそろえ、文字列として比較できるようにする。

    Args:
        tokens (list[str]): YAML の `asm` のトークン列。

    Returns:
        str: 小文字のまま空白を整えた文字列。
    """
    s = ""
    for t in tokens:
        if t == ",":
            s += ", "
        elif t == "(":
            if s and not s.endswith((" ", "(")):
                s += " "
            s += "("
        elif t == ")":
            s += ")"
        elif t == "+":
            s += "+"
        else:
            # '+' の直後（(ix+d) の d など）や '(' の直後には空白を入れない
            if s and not s.endswith((" ", "(", "+")):
                s += " "
            s += t
    return s


def normalize_entry(entry):
    """1 エントリを正準表記にする（Adapter）。プレースホルダーを Zilog の記法に置き換える。

        0x{1}{0} -> nn（16 ビットの即値かアドレス）
        0x{0}    -> e（相対変位。`rel` フラグがある場合）/ n（1 バイトの即値）
        0x{1}    -> n（2 つ目の即値）

    `(ix+d)` のように `+` の直後にある 0x{0} は、変位として d に置き換える。

    Args:
        entry (dict): YAML の 1 エントリ（`asm` と、相対分岐なら `rel` を持つ）。

    Returns:
        str: `normalize_tokens()` の形の文字列（例: `'jr nz, e'`）。
    """
    src = entry["asm"]
    toks = []
    for i, t in enumerate(src):
        if t == "0x{1}{0}":
            toks.append("nn")
        elif t == "0x{0}":
            if i > 0 and src[i - 1] == "+":
                toks.append("d")  # (ix+d) の変位
            elif entry.get("rel"):
                toks.append("e")
            else:
                toks.append("n")
        elif t == "0x{1}":
            toks.append("n")
        else:
            toks.append(t)
    return normalize_tokens(toks)


def diff(spec, sut):
    """仕様モデルと SUT を突き合わせる（どちらも {opcode (int): 正準表記 (str)}）。

    Args:
        spec (dict): 仕様モデル。
        sut (dict): SUT（YAML）から取り出した dict。

    Returns:
        (missing, extra, mismatch)
        missing  : 仕様モデルにあり、SUT に無い opcode のリスト（I1 網羅性）
        extra    : SUT にあり、仕様モデルに無い opcode のリスト（I2 健全性）
        mismatch : 両方にあるが正準表記が違うもののリスト（I4 正準表記の一致）。
                   各要素は (opcode, 仕様モデルの正準表記, SUT の正準表記)
    """
    missing = sorted(set(spec) - set(sut))
    extra = sorted(set(sut) - set(spec))
    mismatch = sorted(
        (op, spec[op], sut[op]) for op in set(spec) & set(sut) if spec[op] != sut[op]
    )
    return missing, extra, mismatch
