"""A name looked for in a list of files by typing its first letters (Explorer, RustyFiles), in whichever layout.

Letters typed into a list are not text: the program jumps to the first name that begins with them.  Switcher used to
erase and retype them as everywhere, and there Backspace is «Назад»: Explorer went back a folder for every letter.
Now nothing is erased there, and the names in the list tell the layout: when none of them begins with what was typed
and one begins with what the same keys give in the other layout, that one was meant.  Explorer is put on it at once;
where that can't be done (RustyFiles, file dialogs) the name is typed again as soon as the program has forgotten the
first letters.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .layouts import Keyboard, Stroke

PAUSE = 0.9          # seconds; after a longer pause a letter begins another name (Explorer: 0.8-1.0, RustyFiles: 0.9)
FORGOTTEN = 1.1      # … and surely so
SETTLED = 2.0        # a key pressed longer ago than this has been dealt with
PROMPT = 0.3         # a program that answers later than this is busy: it may have keys waiting
STUCK = 2.0          # and later than this it is not waited for any more


@dataclass
class Name:
    """A name being typed into a list."""
    lang: str                                                      # the layout its first letter was typed in
    keys: list[Stroke | None] = field(default_factory=list)        # None: a space
    at: float = 0.0                                                # its last letter
    other: bool = False                                            # meant in the other layout (where no names are read)

    def text(self, keyboard: Keyboard, lang: str) -> str:
        return "".join(" " if key is None else keyboard.layouts[lang].char(key) for key in self.keys)

    def is_over(self, now: float) -> bool:
        return now - self.at > PAUSE


def meant(names: Sequence[str], typed: str, other: str, current: int = -1) -> int | None:
    """The name looked for with keys that give ``typed``, and ``other`` in the second layout: its number in the list.

    None: the program finds it by itself (a name begins with ``typed``), or no name begins with either.  ``current``:
    the item the list is on.  As in Explorer, one letter goes on to the next name, more letters stay on a name that
    still fits, and a letter pressed again and again goes from one name to the next.
    """
    names = [name.casefold() for name in names]
    typed, other = typed.casefold(), other.casefold()
    if not other or any(name.startswith(typed) for name in names):
        return None
    again = len(set(other)) == 1                     # one letter, once or several times
    if again and any(name.startswith(typed[0]) for name in names):
        return None
    if again and not any(name.startswith(other) for name in names):
        other = other[0]
    first = max(current + 1 if len(other) == 1 else current, 0)
    for step in range(len(names)):
        number = (first + step) % len(names)
        if names[number].startswith(other):
            return number
    return None
