"""ANSI / VT100 terminal escape sequence parser for rich terminal rendering."""
from dataclasses import dataclass, replace
from typing import List, Optional, Tuple
import re

# One Dark / Windows Terminal inspired 16-color palette
ANSI_16_COLORS: Tuple[str, ...] = (
    "#282c34",  # 0: Black
    "#e06c75",  # 1: Red
    "#98c379",  # 2: Green
    "#e5c07b",  # 3: Yellow
    "#61afef",  # 4: Blue
    "#c678dd",  # 5: Magenta
    "#56b6c2",  # 6: Cyan
    "#abb2bf",  # 7: White
    "#5c6370",  # 8: Bright Black
    "#f14c4c",  # 9: Bright Red
    "#b5e890",  # 10: Bright Green
    "#ffd68a",  # 11: Bright Yellow
    "#7cc3f2",  # 12: Bright Blue
    "#dc93f0",  # 13: Bright Magenta
    "#76d9e6",  # 14: Bright Cyan
    "#ffffff",  # 15: Bright White
)


def xterm_256_color(index: int) -> Optional[str]:
    """Convert an xterm 256-color index (0-255) to a hex color string."""
    if not (0 <= index <= 255):
        return None
    if index < 16:
        return ANSI_16_COLORS[index]
    if index < 232:
        idx = index - 16
        r = idx // 36
        g = (idx % 36) // 6
        b = idx % 6
        levels = (0, 95, 135, 175, 215, 255)
        return f"#{levels[r]:02x}{levels[g]:02x}{levels[b]:02x}"
    gray = 8 + (index - 232) * 10
    return f"#{gray:02x}{gray:02x}{gray:02x}"


@dataclass
class TextStyle:
    """Character cell visual attributes parsed from SGR sequences."""
    fg: Optional[str] = None
    bg: Optional[str] = None
    bold: bool = False
    dim: bool = False
    italic: bool = False
    underline: bool = False

    def copy(self) -> "TextStyle":
        return replace(self)

    def reset(self) -> None:
        self.fg = None
        self.bg = None
        self.bold = False
        self.dim = False
        self.italic = False
        self.underline = False


# Event type: (kind, payload, style)
# kind is one of: "text", "newline", "cr", "bs", "clear_line", "clear_screen"
AnsiEvent = Tuple[str, Optional[object], Optional[TextStyle]]


class AnsiParser:
    """Streaming parser preserving whitespace while decoding SGR and basic VT100 controls."""

    # Complete escape sequences at position 0 of the buffer
    _OSC_COMPLETE = re.compile(r"^\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
    _CSI_COMPLETE = re.compile(r"^\x1b\[[0-?]*[ -/]*[@-~]")
    _TWO_CHAR_ESC = re.compile(r"^\x1b[@-Z\\-_]")
    _CHARSET_ESC = re.compile(r"^\x1b[()*+][0-9A-Za-z]")
    _DEFAULT_MAX_PENDING = 256

    def __init__(self) -> None:
        self.style = TextStyle()
        self._pending = ""

    def reset(self) -> None:
        """Reset current style and pending partial sequence buffer."""
        self.style.reset()
        self._pending = ""

    def feed(self, chunk: str) -> List[AnsiEvent]:
        """Parse a chunk of terminal output into ordered rendering events."""
        if not chunk and not self._pending:
            return []

        data = self._pending + chunk
        self._pending = ""
        events: List[AnsiEvent] = []
        text_buf: List[str] = []
        i = 0
        n = len(data)

        def flush_text() -> None:
            if text_buf:
                events.append(("text", "".join(text_buf), self.style.copy()))
                text_buf.clear()

        while i < n:
            ch = data[i]

            if ch == "\x1b":
                flush_text()
                rem = data[i:]

                if len(rem) == 1:
                    self._pending = rem
                    break

                nxt = rem[1]
                if nxt == "]":
                    m = self._OSC_COMPLETE.match(rem)
                    if m:
                        i += m.end()
                        continue
                    if len(rem) < self._DEFAULT_MAX_PENDING:
                        self._pending = rem
                        break
                    # Drop runaway unterminated OSC sequence
                    i += 2
                    continue

                if nxt == "[":
                    m = self._CSI_COMPLETE.match(rem)
                    if m:
                        seq = m.group(0)
                        self._handle_csi(seq[2:-1], seq[-1], events)
                        i += m.end()
                        continue
                    if len(rem) < 64:
                        self._pending = rem
                        break
                    i += 2
                    continue

                if nxt in "()*+":
                    if len(rem) < 3:
                        self._pending = rem
                        break
                    m = self._CHARSET_ESC.match(rem)
                    i += m.end() if m else 2
                    continue

                m = self._TWO_CHAR_ESC.match(rem)
                i += m.end() if m else 2
                continue

            if ch == "\n":
                flush_text()
                events.append(("newline", None, None))
            elif ch == "\r":
                flush_text()
                events.append(("cr", None, None))
            elif ch == "\b":
                flush_text()
                events.append(("bs", None, None))
            elif ch == "\t":
                text_buf.append("\t")
            elif ch == "\x07":
                # Terminal bell: ignore quietly
                pass
            elif ord(ch) >= 0x20 and ord(ch) != 0x7F:
                text_buf.append(ch)
            # Other non-printable C0 controls are ignored cleanly

            i += 1

        flush_text()
        return events

    def _handle_csi(self, params_str: str, final: str, events: List[AnsiEvent]) -> None:
        if final == "m":
            self._apply_sgr(params_str)
            return

        if final == "K":
            # Erase in line: 0=cursor to end, 1=start to cursor, 2=entire line
            mode = 0
            if params_str.isdigit():
                mode = int(params_str)
            events.append(("clear_line", mode, None))
            return

        if final == "J":
            # Erase in display: 2 or 3 clears screen
            if params_str in ("2", "3"):
                events.append(("clear_screen", None, None))
            return

        # All other CSI/DEC private sequences (e.g. ?2004h, cursor toggles, ?1h)
        # are intentionally ignored so raw escape fragments never pollute output.

    def _apply_sgr(self, params_str: str) -> None:
        if not params_str:
            self.style.reset()
            return

        parts = params_str.split(";")
        codes: List[int] = []
        for p in parts:
            if not p:
                codes.append(0)
            elif p.isdigit():
                codes.append(int(p))
            else:
                # Ignore malformed/private SGR parameters
                return

        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0:
                self.style.reset()
            elif c == 1:
                self.style.bold = True
            elif c == 2:
                self.style.dim = True
            elif c == 3:
                self.style.italic = True
            elif c == 4:
                self.style.underline = True
            elif c == 22:
                self.style.bold = False
                self.style.dim = False
            elif c == 23:
                self.style.italic = False
            elif c == 24:
                self.style.underline = False
            elif 30 <= c <= 37:
                self.style.fg = ANSI_16_COLORS[c - 30]
            elif 90 <= c <= 97:
                self.style.fg = ANSI_16_COLORS[c - 90 + 8]
            elif c == 39:
                self.style.fg = None
            elif 40 <= c <= 47:
                self.style.bg = ANSI_16_COLORS[c - 40]
            elif 100 <= c <= 107:
                self.style.bg = ANSI_16_COLORS[c - 100 + 8]
            elif c == 49:
                self.style.bg = None
            elif c in (38, 48):
                is_fg = c == 38
                if i + 1 < len(codes):
                    mode = codes[i + 1]
                    if mode == 5 and i + 2 < len(codes):
                        color = xterm_256_color(codes[i + 2])
                        if is_fg:
                            self.style.fg = color
                        else:
                            self.style.bg = color
                        i += 2
                    elif mode == 2 and i + 4 < len(codes):
                        r = max(0, min(255, codes[i + 2]))
                        g = max(0, min(255, codes[i + 3]))
                        b = max(0, min(255, codes[i + 4]))
                        color = f"#{r:02x}{g:02x}{b:02x}"
                        if is_fg:
                            self.style.fg = color
                        else:
                            self.style.bg = color
                        i += 4
            i += 1
