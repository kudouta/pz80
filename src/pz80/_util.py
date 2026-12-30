#!/usr/bin/env python3
"""pz80 内部ヘルパー関数。"""


def format_location(line, file):
    """エラーメッセージ用の位置情報文字列を生成する。

    Args:
        line (int): 行番号。
        file (str | None): ソース識別子。

    Returns:
        str: "line 5 in main.asm" または "line 5" の形式。
    """
    return f"line {line} in {file}" if file else f"line {line}"


def current_address(item):
    """`$` として解決する現在アドレスを返す。未確定なら None。

    ベースアドレスは Pass 0 で確定するが、ORG より前の行など未設定の場合がある。
    その場合は `$` を解決できないため None を返し、評価器側でエラーにさせる。

    Args:
        item (dict): アセンブル行。"base" と "offset" を参照する。

    Returns:
        int | None: base + offset。base が未設定・負なら None。
    """
    base = item.get("base")
    if base is None or base < 0:
        return None
    return base + item.get("offset", 0)


def check_fits_in_64k(item, size):
    """この行のバイトが 0xFFFF までに収まるかを検査する。

    Z80 のアドレスは 16 ビットなので、0xFFFF を超えた所には置けない。

    調べるのは**バイトを置く行だけ**で、大きさが 0 なら 0x10000 でも通す。
    64KB の終わりに置いたラベルは 0x10000 になり、`TBL_END - TBL` のように
    大きさを計算する式で使えるため。

    Args:
        item (dict): アセンブル行。"base" と "offset" を置く先のアドレスに使う。
        size (int): この行が置くバイト数。

    Raises:
        ValueError: 0xFFFF を超える場合。
            例: "Output goes past 0xFFFF on line 2: 2 bytes at 0xFFFF"
    """
    address = item["base"] + item["offset"]
    if size > 0 and address + size > 0x10000:
        loc = format_location(item["line"], item.get("file"))
        raise ValueError(
            f"Output goes past 0xFFFF on {loc}: {size} bytes at 0x{address:04X}"
        )


def check_characters_fit_in_a_byte(text, loc):
    """1 文字を 1 バイトに置く文字列に、収まらない文字が無いかを検査する。

    `db` の文字列と、2 文字のリテラル（`'AB'` → 0x4142）で使う。文字コードが
    0xFF までの文字（`é` = 0xE9 など）は通す。

    Args:
        text (str): 検査する文字列（引用符を外したもの）。
        loc (str): エラーメッセージ用の位置情報。

    Raises:
        ValueError: 0xFF を超える文字がある場合。
            例: "Character '漢' does not fit in a byte on line 3"
    """
    for character in text:
        if ord(character) > 0xFF:
            raise ValueError(f"Character '{character}' does not fit in a byte on {loc}")
