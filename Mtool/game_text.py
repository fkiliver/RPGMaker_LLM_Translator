"""Line-level game syntax shared by MTool, Translator++ and the offline review checks in web/review.js."""

import re

JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
RESOURCE = re.compile(
    r"(?:^|[/\\])(?:audio|img|movies|fonts|pictures|bgm|bgs|se|me)[/\\]"
    r"|\.(?:[a-z0-9]{3}|jpeg|webp|webm|rpgmvp|rpgmvo|rpgmvm|ogg_|png_|m4a_)$",
    re.I | re.ASCII,
)
# Protect runtime parameters, Translator++ variables, positional arguments and common formatting tags.
# Use non-capturing groups so findall() always returns whole tokens in their original case.
CONTROLS = re.compile(
    r"控制符【\d+】|\\(?:[a-z0-9]+(?:\[[^\]\r\n]*\]|<[^>\r\n]*>)|[a-z]+|[{}\\$.|<>^!])"
    r"|\$(?:\{dat\[\d+\]\}|dat\[\d+\])"
    r"|%(?:\d+\$)?[-+0]?\d*(?:\.\d+)?[sdifux]|%\d+"
    r"|\{\d+(?:[,:][^{}\r\n]*)?\}|</?(?:color|size|b|i|u|ruby|br)(?=[\s=>/])[^<>\r\n]*>",
    re.I | re.ASCII,
)


def needs_translation(text):
    return any(JAPANESE.search(line) and not RESOURCE.search(line.strip()) for line in re.split(r"\r\n?|\n", text))
