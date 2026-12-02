"""Colori, font e widget della finestra del launcher: solo presentazione, con tk semplice (non ttk)."""

import tkinter as tk
from collections.abc import Callable
from typing import Any

BACKGROUND = "#14161A"
CARD = "#1E2127"
CARD_BORDER = "#2E323A"
TEXT = "#ECE7DD"
MUTED = "#A8A296"
GOLD = "#D4A857"
GOLD_HOVER = "#E2BC74"
GOLD_TEXT = "#14161A"
SECONDARY = "#262A31"
SECONDARY_HOVER = "#323741"
OK = "#7FBF8F"
WARNING = "#E0A458"
NEUTRAL = MUTED

FONT_FAMILY = "Segoe UI"
FONT_TITLE = ("Segoe UI Semibold", 20)
FONT_SUBTITLE = (FONT_FAMILY, 11)
FONT_BODY = (FONT_FAMILY, 10)
FONT_SMALL = (FONT_FAMILY, 9)
FONT_PRIMARY = (FONT_FAMILY, 13, "bold")

DIM = 0.5  # quanto un bottone spento si avvicina allo sfondo
REFERENCE_DPI = 96


def px(root: tk.Misc, value: float) -> int:
    """Pixel di progetto convertiti in pixel reali, secondo il DPI dello schermo."""
    return round(value * root.winfo_fpixels("1i") / REFERENCE_DPI)


def mix(color: str, toward: str, amount: float) -> str:
    """`color` avvicinato a `toward`: 0 lascia invariato, 1 diventa `toward`."""
    start = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    end = [int(toward[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(a + (b - a) * amount):02X}" for a, b in zip(start, end))


def label(parent: tk.Misc, *, surface: str, fg: str = TEXT, font: Any = FONT_BODY, **options: Any) -> tk.Label:
    return tk.Label(parent, bg=surface, fg=fg, font=font, **options)


def card(parent: tk.Misc) -> tk.Frame:
    """Riquadro con bordo sottile di 1 px."""
    return tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=CARD_BORDER, highlightcolor=CARD_BORDER)


class StatusDot(tk.Canvas):
    """Pallino colorato di uno stato; `color` dice il colore attuale."""

    def __init__(self, parent: tk.Misc, *, surface: str, size: int) -> None:
        super().__init__(parent, width=size, height=size, bg=surface, bd=0, highlightthickness=0)
        self._oval = self.create_oval(0, 0, size - 1, size - 1, fill=NEUTRAL, outline="")
        self.color = NEUTRAL

    def set_color(self, color: str) -> None:
        self.color = color
        self.itemconfigure(self._oval, fill=color)


class FlatButton(tk.Button):
    """Bottone piatto con colore al passaggio del mouse, anello di focus e spento quando disabilitato.

    Si attiva con Spazio (già della tk) e con Invio.
    """

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], None],
        *,
        surface: str = BACKGROUND,
        primary: bool = False,
        padx: int = 0,
        pady: int = 0,
    ) -> None:
        if primary:
            normal, hover, foreground, ring, font = GOLD, GOLD_HOVER, GOLD_TEXT, GOLD, FONT_PRIMARY
        else:
            normal, hover, foreground, ring, font = SECONDARY, SECONDARY_HOVER, TEXT, TEXT, FONT_BODY
        super().__init__(
            parent,
            text=text,
            command=command,
            font=font,
            relief="flat",
            bd=0,
            cursor="hand2",
            padx=padx,
            pady=pady,
            highlightthickness=2,
            highlightbackground=surface,
            highlightcolor=ring,
            takefocus=1,
        )
        self._normal = normal
        self._hover = hover
        self._foreground = foreground
        self._surface = surface
        self._enabled = True
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Return>", self._on_return)
        self._paint(hovered=False)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.configure(state="normal" if enabled else "disabled")
        self._paint(hovered=False)

    def _paint(self, hovered: bool) -> None:
        if not self._enabled:
            self.configure(
                bg=mix(self._normal, self._surface, DIM),
                fg=mix(self._foreground, self._surface, DIM),
                activebackground=mix(self._normal, self._surface, DIM),
                activeforeground=mix(self._foreground, self._surface, DIM),
            )
            return
        background = self._hover if hovered else self._normal
        self.configure(bg=background, fg=self._foreground, activebackground=self._hover, activeforeground=self._foreground)

    def _on_enter(self, _event: tk.Event) -> None:
        self._paint(hovered=True)

    def _on_leave(self, _event: tk.Event) -> None:
        self._paint(hovered=False)

    def _on_return(self, _event: tk.Event) -> None:
        if self._enabled:
            self.invoke()
