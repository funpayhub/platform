from __future__ import annotations

from .colors import Color, ColorDepth


RESET = '\033[0m'


class Painter:
    """Wraps text in escape sequences of the colors a terminal supports.

    With ``ColorDepth.NONE``, every method returns the text as is, so the same code can
    build both colored and plain output.

    :param depth: How many colors the terminal can show.
    """

    def __init__(self, depth: ColorDepth = ColorDepth.NONE) -> None:
        self._depth = depth

    @property
    def depth(self) -> ColorDepth:
        """How many colors the terminal can show."""
        return self._depth

    @property
    def enabled(self) -> bool:
        """Whether this painter adds any escape sequences."""
        return self._depth is not ColorDepth.NONE

    def paint(
        self,
        text: str,
        fg: Color | None = None,
        bg: Color | None = None,
        bold: bool = False,
        dim: bool = False,
    ) -> str:
        """Returns ``text`` in the given style, reset at the end."""
        if not self.enabled or not text:
            return text

        prefix = ''
        if bold:
            prefix += '\033[1m'
        if dim:
            prefix += '\033[2m'
        if fg is not None:
            prefix += fg.fg(self.depth)
        if bg is not None:
            prefix += bg.bg(self.depth)
        return f'{prefix}{text}{RESET}' if prefix else text

    def with_background(self, text: str, bg: Color, *, fill: bool = False) -> str:
        """Returns ``text`` on a background color.

        Styles inside ``text`` end with a reset, which would also reset the background, so
        the background is set again after each reset.

        :param text: A single line of text, possibly with escape sequences from this painter.
        :param bg: The background color.
        :param fill: Whether to extend the background to the end of the terminal row.
        """
        if not self.enabled or not (text or fill):
            return text

        start = bg.bg(self.depth)
        end = f'\033[K{RESET}' if fill else RESET
        return f'{start}{text.replace(RESET, RESET + start)}{end}'

    def gray(self, text: str) -> str:
        """Returns ``text`` in gray.

        With 8 colors there is no gray, and the nearest color would be white, so the text is
        dimmed instead.
        """
        if self._depth is ColorDepth.COLORS_8:
            return self.paint(text, dim=True)
        return self.paint(text, GRAY)
