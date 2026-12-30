"""The presses of F8 and F9 in the order they came: one is at work, the others wait for their turn.

Up to 0.9.14 a press was lost while another was at work («Вношу…  подождите»), so an operator with ten folders sat and
waited for each of them.  Now what is selected is asked for at the press, and the work comes in its turn; a folder that
Switcher renames meanwhile (F8 signs it) is still the same one.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TypeVar

T = TypeVar("T")

SIGNING_SECONDS = 5          # F8 takes a moment; longer — the share does not answer


class Busy(Exception):
    """F8 has been renaming for too long: what is selected can't be told."""


@dataclass(eq=False)
class Turn:
    signs: bool = False                                    # F8's: it renames folders
    folder: str = ""                                       # F9's: where its folder is now
    names: set[str] = field(default_factory=set)           # … and every path it has had
    told: bool = True                                      # False: the tip doesn't name its folder (a window shows it)
    begun: bool = False
    dropped: bool = False                                  # not to be tried any more (drop_the_rest)


class Line:
    def __init__(self):
        self._change = threading.Condition()
        self._turns: list[Turn] = []                       # the first one is at work
        self._signed = 0                                   # turns of F8 that are over

    def join(self, signs: bool = False, told: bool = True) -> Turn:
        with self._change:
            self._turns.append(turn := Turn(signs=signs, told=told))
            return turn

    def first(self, turn: Turn) -> bool:
        with self._change:
            return self._turns[0] is turn

    def wait(self, turn: Turn) -> None:
        with self._change:
            self._change.wait_for(lambda: self._turns[0] is turn)

    def give_way(self, turn: Turn) -> None:
        """The first one waits for something else (a minute with room for its rows): the F8s behind it go meanwhile."""
        with self._change:
            self._turns.sort(key=lambda other: not other.signs)          # (the rest keep their order)
            self._change.notify_all()
            self._change.wait_for(lambda: self._turns[0] is turn)

    def leave(self, turn: Turn) -> None:
        with self._change:
            self._turns.remove(turn)
            self._signed += turn.signs
            self._change.notify_all()

    def selected(self, turn: Turn, ask: Callable[[], T]) -> T:
        """What the file manager answers.  While F8 renames a folder its selection comes and goes, so it is asked after
        that; an F8 that still waits for its turn is not waited for: the operator goes on to other folders."""
        while True:
            with self._change:
                if not self._change.wait_for(lambda: self._still(turn), SIGNING_SECONDS):
                    raise Busy
                signed = self._signed
            answer = ask()
            with self._change:
                if signed == self._signed and self._still(turn):
                    return answer

    def _still(self, turn: Turn) -> bool:
        return self._turns[0] is turn or not self._turns[0].signs

    def take(self, turn: Turn, folder: str) -> bool:
        """The turn is for this folder; False: another turn is for it already."""
        with self._change:
            if any(folder.casefold() in other.names for other in self._turns if other is not turn):
                return False
            turn.folder = folder
            turn.names.add(folder.casefold())
            return True

    def renamed(self, old: str, new: str) -> None:
        """Switcher has renamed or moved a folder."""
        with self._change:
            for turn in self._turns:
                if turn.folder.casefold() == old.casefold():
                    turn.folder = new
                    turn.names.add(new.casefold())

    def _waiting(self) -> list[Turn]:
        return [turn for turn in self._turns if turn.folder and turn.told and not turn.begun and not turn.dropped]

    def waiting(self) -> list[str]:
        """The folders that wait for their turn."""
        with self._change:
            return [turn.folder for turn in self._waiting()]

    def drop_the_rest(self) -> list[str]:
        """The folders that wait are not worth trying (the CRM can't be reached): they are named to the operator."""
        with self._change:
            rest = self._waiting()
            for turn in rest:
                turn.dropped = True
            return [turn.folder for turn in rest]
