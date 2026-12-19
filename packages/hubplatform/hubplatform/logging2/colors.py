from __future__ import annotations

import os
import sys
from typing import TextIO
from dataclasses import dataclass
from enum import IntEnum
from collections.abc import Mapping


class ColorDepth(IntEnum):
    """How many colors a terminal can show. Ordered: ``depth >= ColorDepth.COLORS_256``."""

    NONE = 0
    COLORS_8 = 1
    COLORS_16 = 2
    COLORS_256 = 3
    TRUECOLOR = 4

    @classmethod
    def detect(
        cls,
        stream: TextIO = sys.stderr,
        env: Mapping[str, str] = os.environ,
    ) -> ColorDepth:
        if env.get('NO_COLOR'):
            return cls.NONE
        forced = bool(env.get('FORCE_COLOR') or env.get('CLICOLOR_FORCE'))
        if not forced and not stream.isatty():
            return cls.NONE

        term = env.get('TERM', '')
        if term == 'dumb':
            return cls.NONE
        if env.get('COLORTERM', '').lower() in ('truecolor', '24bit') or 'WT_SESSION' in env:
            return cls.TRUECOLOR
        if '256color' in term:
            return cls.COLORS_256
        if term == 'linux' or term.startswith(('xterm', 'screen', 'tmux', 'rxvt', 'ansi')):
            return cls.COLORS_16
        return cls.COLORS_8


@dataclass(frozen=True)
class Color:
    rgb: tuple[int, int, int]
    c256: int
    c16: int
    c8: int

    def fg(self, depth: ColorDepth) -> str:
        return self._esc_seq(depth, False)

    def bg(self, depth: ColorDepth) -> str:
        return self._esc_seq(depth, True)

    def _esc_seq(self, depth: ColorDepth, background: bool) -> str:
        if depth is ColorDepth.NONE:
            return ''

        if depth is ColorDepth.TRUECOLOR:
            return f'\033[{48 if background else 38};2;{self.rgb[0]};{self.rgb[1]};{self.rgb[2]}m'
        if depth is ColorDepth.COLORS_256:
            return f'\033[{48 if background else 38};5;{self.c256}m'
        if depth is ColorDepth.COLORS_16:
            index = self.c16
        else:
            index = self.c8

        base = (40 if background else 30) if index < 8 else (100 if background else 90)
        return f'\033[{base + index % 8}m'
