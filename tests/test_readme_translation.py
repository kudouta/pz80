"""README.md と英語版 README.en.md の構成が対応していることの検査。

2026-10-07、英語圏の読者向けに、文書の中では README だけを英訳した（`guide/` の文書は
日本語のまま）。2 つのファイルを手作業で同期するので、一方だけを更新する誤りが起きやすい。
以前、公開リポジトリの README を別のファイルで管理していたときは、3 か月の間、
一方だけが更新されたままになっていた。

訳文が古くなったかどうかは自動では判定できないため、**構成が対応しているか**を検査する。

* マーカーの並び。マーカーは README の中の HTML コメントで、公開する範囲を示すもの
  （`public:add` は公開版にだけ入れる部分、`public:cut` は公開版から除く部分）や、
  自動で実行するコード例を示す `check:run` など
* コード例（言語指定とコメントを除いた中身）
* リンク先の並び（言語を切り替えるリンクは除く）
* 見出しの数
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JA = ROOT / "README.md"
EN = ROOT / "README.en.md"

_RE_MARKER = re.compile(r"<!-- (public:add|public:cut|public:/cut|check:\w+)")
_RE_BLOCK = re.compile(r"^```(\w*)[ \t]*\r?\n(.*?)^```", re.S | re.M)
_RE_LINK = re.compile(r"\]\(([^)\s]+)\)")
_RE_HEADING = re.compile(r"^#{1,6} ", re.M)


def _read(path):
    """README を読む。

    Args:
        path (Path): 読むファイル。

    Returns:
        str: 本文（改行は LF にそろえる）。
    """
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _code(body, lang):
    """コード例からコメントと空行を除いた行を返す（コメントは翻訳されるため比較しない）。

    Args:
        body (str): コードブロックの中身。
        lang (str): コードブロックの言語（`bash` / `python` など）。

    Returns:
        list[str]: 比べる行。`bash` と `python` は `#` 以降、`asm` は `;` 以降を除く。
    """
    mark = ";" if lang == "asm" else "#"
    out = []
    for line in body.splitlines():
        code = (
            line.split(mark, 1)[0].rstrip()
            if lang in ("bash", "python", "asm")
            else line
        )
        if code.strip():
            out.append(code)
    return out


def _links(text):
    """リンク先を出てくる順に返す。言語を切り替えるリンク（README 同士）は除く。

    Args:
        text (str): README の本文。

    Returns:
        list[str]: リンク先。
    """
    return [t for t in _RE_LINK.findall(text) if t not in ("README.md", "README.en.md")]


def test_markers_are_in_the_same_order():
    """マーカーが同じ順に並ぶ（公開リポジトリに入る内容と、実行するコード例が対応する）。"""
    assert _RE_MARKER.findall(_read(EN)) == _RE_MARKER.findall(_read(JA))


def test_code_examples_are_the_same():
    """コード例の言語と中身（コメントを除く）が同じである。"""
    ja = [(lang, _code(body, lang)) for lang, body in _RE_BLOCK.findall(_read(JA))]
    en = [(lang, _code(body, lang)) for lang, body in _RE_BLOCK.findall(_read(EN))]
    assert en == ja


def test_links_point_to_the_same_places():
    """リンク先が同じ順に並ぶ（`guide/` へのリンクの付け忘れや付け違いを検出する）。"""
    assert _links(_read(EN)) == _links(_read(JA))


def test_headings_are_the_same_in_number():
    """見出しの数が同じである（節の追加し忘れを検出する。見出しの対応までは見ない）。"""
    assert len(_RE_HEADING.findall(_read(EN))) == len(_RE_HEADING.findall(_read(JA)))


def test_each_links_to_the_other():
    """どちらの README も、冒頭にもう一方の言語版へのリンクがある。"""
    assert _read(JA).startswith("[English](README.en.md)")
    assert _read(EN).startswith("English | [日本語](README.md)")
