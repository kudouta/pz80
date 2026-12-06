"""ラベル名の文字種に関する不変条件。

`labels = {0x0A40: "Msg.Title.01"}` で再アセンブルできなくなった不具合を受けて
追加した。ラベル名の後ろの部分を `\\w+` で読んでいたため、ドットの所で名前が切れ、
定義と参照で綴りが食い違っていた。

**問題は、ドットを扱えなかったことよりも、使える文字を検査するテストが無かったことにある。**
当時の `label_names` のテストは `MSG_TABLE` / `NMI` / `DRAW_SPRITE` のように、
すべて `\\w` に入る文字だけの名前で書かれていて、入力の境界に当たる文字を 1 つも
試していなかった。仕組みは試していたが、使える文字の種類は試していなかった。

そこで個別の例を足すのではなく、**文字クラスに入る文字をすべて試す**形にしてある。
`_RE_LABEL_NAME` を広げれば検査の対象も自動で広がるので、同じ見落としが起きない。

ラベル名の綴りを決める所は 4 か所に分かれている。このファイルは、それらが食い違って
いないことを検査する。

| 場所 | パターン | 役割 |
| --- | --- | --- |
| `_preprocess._RE_LABEL_START` | `^[A-Za-z@]+` | 先頭文字（アセンブラ） |
| `_tokenizer.DELIMITERS` | 区切り文字 | 1 トークンに収まるか |
| `disasm._RE_LABEL_NAME` | `[\\w.]+` | `labels` に書ける名前 |
| `disasm._re_label` / `walk._RE_LABEL` / `_auto_entry.ADDR16` | `L_xxxx(@…)?` | ラベルからアドレスを読み取る |
"""

import string

import pytest

from pz80 import to_bytes
from pz80._auto_entry import RE_CALL
from pz80._tokenizer import DELIMITERS, tokenize
from pz80.asm import Asm
from pz80.disasm import _RE_LABEL_NAME, Disasm, disassemble
from pz80.walk import _RE_LABEL

# 空白以外の印字可能 ASCII。ラベル名に現れうる文字の全集合として使う。
PRINTABLE = [c for c in string.printable if c not in string.whitespace]

# `;` は区切り文字集合には入っていないが、コメント開始なので同じく名前に使えない。
UNUSABLE = DELIMITERS + ";"


def _is_allowed(ch):
    """その文字が `labels` の名前に使えるか（検証器の判断）。

    Args:
        ch (str): 調べる 1 文字。名前の途中（`A` と `Z` の間）に置いて確かめる。

    Returns:
        bool: 使えるなら True。
    """
    return _RE_LABEL_NAME.match(f"A{ch}Z") is not None


ALLOWED = [c for c in PRINTABLE if _is_allowed(c)]
REJECTED = [c for c in PRINTABLE if not _is_allowed(c)]


def test_the_partition_is_not_degenerate():
    """使える文字と使えない文字の両方に中身がある（走査が何も試していない、ということが無い）。"""
    assert len(ALLOWED) >= 60
    assert len(REJECTED) >= 20
    assert len(ALLOWED) + len(REJECTED) == len(PRINTABLE)


def test_the_required_characters_are_never_dropped():
    """名前に必ず使える文字（英字・数字・`_`・`.`）が、使える文字に入っている。

    **この検査だけは走査に頼れない。** `ALLOWED` / `REJECTED` は
    `_RE_LABEL_NAME` から作っているので、文字クラスを狭めると走査する側も一緒に
    狭まり、外した文字が「使えなくて当然の文字」として検査を通ってしまう。
    `_RE_LABEL_NAME` から作った一覧で検査しても、「広すぎる」ことは分かるが
    「狭すぎる」ことは分からない。

    実際、`[\\w.]+` を `\\w+` に戻す変更を試しに入れたとき、走査する側のテストは
    すべて成功したままだった。必ず使える文字をここに直接書いておいて、初めて失敗する。

    `.` が必須なのは `Msg.Title.01` のような名前を実際に書くからで、
    構造体レイアウトの `TASK.pos` もこの文字に依存している。
    """
    for ch in string.ascii_letters + string.digits + "_.":
        assert _is_allowed(ch), f"{ch!r} は名前に使えなければならない"


@pytest.mark.parametrize("ch", ALLOWED, ids=lambda c: f"{ord(c):02X}")
def test_allowed_name_char_survives_the_round_trip(ch):
    """名前に使える文字なら、逆アセンブルした出力を再アセンブルできる。

    ドットで名前が切れていた不具合は、このテストで失敗する。定義側と参照側の綴りが
    食い違うと `Undefined symbol` になる。
    """
    # 0x0000: C3 04 00 -> jp 0x0004 / 0x0004: halt
    data = b"\xc3\x04\x00\x00\x76"
    lines = disassemble(data, label_names={0x0004: f"A{ch}Z"})
    assert to_bytes(Asm().assemble_lines(lines)) == data


@pytest.mark.parametrize("ch", ALLOWED, ids=lambda c: f"{ord(c):02X}")
def test_allowed_name_char_stays_one_token(ch):
    """名前に使える文字なら、ラベル全体が 1 つのトークンに収まる。

    再アセンブルできるための前提。これが成り立たないと、逆アセンブルして
    再アセンブルする検査より前の段階で失敗する。
    """
    assert len(tokenize(f"L_0004@A{ch}Z")) == 1


@pytest.mark.parametrize("ch", REJECTED, ids=lambda c: f"{ord(c):02X}")
def test_rejected_name_char_raises_at_the_entrance(ch):
    """使えない文字は、名前を設定する時点でエラーにする。

    受け付けてしまうと、出力は一見正しいのに再アセンブルできない状態になり、気づきにくい。
    """
    with pytest.raises(ValueError, match="Invalid label name"):
        Disasm().label_names = {0x0000: f"A{ch}Z"}


@pytest.mark.parametrize("ch", UNUSABLE, ids=lambda c: f"{ord(c):02X}")
def test_tokenizer_delimiters_are_never_allowed(ch):
    """トークナイザの区切り文字は、名前に使えない。

    `disasm._RE_LABEL_NAME` と `_tokenizer.DELIMITERS` が食い違っていないかを検査する。
    片方だけを変えると、このテストが失敗する。
    """
    assert not _is_allowed(ch)


@pytest.mark.parametrize("name", [None, 123, b"BYTES", ["LIST"]])
def test_non_string_names_are_rejected(name):
    """文字列でない名前も、設定する時点でエラーにする。"""
    with pytest.raises(ValueError, match="Invalid label name"):
        Disasm().label_names = {0x0000: name}


def test_empty_name_is_rejected():
    """空の名前はエラーにする（`L_0004@` のように、@ の後ろが無い綴りを作らない）。"""
    with pytest.raises(ValueError, match="Invalid label name"):
        Disasm().label_names = {0x0000: ""}


def test_every_address_parser_reads_the_same_label():
    """名前付きのラベルから、3 つの正規表現が同じアドレスを読み取る。

    ドットの不具合では `walk` だけが正しく、`disasm` と `_auto_entry` は
    名前の途中で読むのをやめていた。3 つがそろっていることを、このテストで検査する。
    """
    text = "CALL L_0A40@Msg.Title.01"

    m = Disasm()._re_label.search(text)
    assert m is not None
    # 定義側はこの group(1) から作られる。接尾辞ごと拾えていないと
    # 参照側と食い違い、再アセンブルできなくなる。
    assert m.group(1) == "L_0A40@Msg.Title.01"
    assert int(m.group(2), 16) == 0x0A40

    assert _RE_LABEL.findall(text) == ["0A40"]

    m = RE_CALL.match(text)
    assert m is not None and m.group(2) == "0A40"


def test_address_parsers_still_read_the_plain_form():
    """名前を付けない従来の綴りも 3 本とも読めること（後方互換）"""
    text = "CALL L_0A40"

    m = Disasm()._re_label.search(text)
    assert m.group(1) == "L_0A40"
    assert _RE_LABEL.findall(text) == ["0A40"]
    assert RE_CALL.match(text).group(2) == "0A40"


def test_assembler_accepts_more_than_labels_allows():
    """アセンブラのラベル文字種は `labels` の許容より広い

    `labels` 側を意図的に狭くしている（`L_xxxx@名前` として安全に往復できる
    範囲に絞る）ことの記録。アセンブラ側を狭めたわけではない。
    """
    # `[` `]` はアセンブラでは通る（構造体の配列記法 PLAYER[2].hp が通る理由）
    Asm().assemble_lines(["ORG 0", "TBL[2]: nop"])
    # しかし labels の名前としては受け付けない
    assert not _is_allowed("[")
