"""中文字体回退检测。

cairosvg 的字体匹配对 font-family 顺序敏感：若 Arial 排在首位，中文字符
可能被当作缺字渲染成方框。这里按“CJK 优先、再回退拉丁字体”的顺序生成
字体栈，并在常见系统字体目录中探测可用的中文字体。
"""

from __future__ import annotations

import os

_CANDIDATES = [
    "Noto Sans SC",
    "Noto Sans CJK SC",
    "Microsoft YaHei",
    "Source Han Sans SC",
    "PingFang SC",
    "SimHei",
    "DengXian",
    "SimSun",
    "WenQuanYi Micro Hei",
]

_FONT_DIRS = [
    "C:/Windows/Fonts",
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"),
]


def _font_exists(name: str) -> bool:
    base = name.lower()
    for d in _FONT_DIRS:
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for fn in files:
                low = fn.lower()
                if low.endswith((".ttf", ".ttc", ".otf")):
                    stem = os.path.splitext(fn)[0].lower().replace("_", "").replace("-", "").replace(" ", "")
                    if base.replace(" ", "").lower() in stem or stem in base.replace(" ", "").lower():
                        return True
    return False


def cjk_font_stack(latin_fallback: str = "Arial, sans-serif") -> str:
    """返回 CJK 优先的字体栈，未探测到时仍给出常见候选。"""
    found = [c for c in _CANDIDATES if _font_exists(c)]
    if not found:
        # 无法探测目录时保守给出一组常见字体，交由渲染器回退
        found = ["Noto Sans SC", "Microsoft YaHei", "SimHei"]
    return ", ".join(found + [latin_fallback])


def set_style_fonts(style, latin_fallback: str = "Arial, sans-serif") -> None:
    """把 StyleSpec 的 font_family 替换为 CJK 优先栈（就地修改）。"""
    style.font_family = cjk_font_stack(latin_fallback)
