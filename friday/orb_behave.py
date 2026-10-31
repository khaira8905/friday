"""Orb window behaviour added in Phase 28 (mixed into friday.orb.Orb): editor settings (opacity, speed, fps cap,
always on top, click-through, hide in full-screen apps) and one-shot animations (boot, wake, shutdown).
"""
from __future__ import annotations

import time

from friday import orb_art
from friday.orb_look import Look
from friday.orb_win import fullscreen_app_running, set_click_through, set_topmost, user32

CHECK_TIMER, CHECK_MS = 2, 3000


class OrbBehaviour:
    look: Look
    _oneshot: list | None = None
    _oneshot_i = 0
    _fs_hidden = False
    _flags: tuple | None = None

    @property
    def opacity(self) -> float:
        return self.look.opacity

    def effective_fps(self, state: str) -> int:
        base = orb_art.FPS.get(state, 0)
        if self._oneshot:
            base = 30
        return int(min(self.look.fps, max(1, round(base * self.look.speed)))) if base else 0

    def apply_window_flags(self) -> None:
        flags = (self.look.on_top, self.look.click_through)
        if self.hwnd and flags != self._flags:
            set_topmost(self.hwnd, self.look.on_top)
            set_click_through(self.hwnd, self.look.click_through)
            self._flags = flags

    def check_fullscreen(self) -> None:
        """Every few seconds: hide while a full-screen app is in front (if the user wants that), show again after."""
        hide = bool(self.look.hide_fullscreen and fullscreen_app_running())
        if hide != self._fs_hidden and self.hwnd:
            self._fs_hidden = hide
            if not self.hidden:
                user32.ShowWindow(self.hwnd, 0 if hide else 4)
            self._post()

    def start_check_timer(self) -> None:
        user32.SetTimer(self.hwnd, CHECK_TIMER, CHECK_MS, None)

    # ---- one-shot sequences ----------------------------------------------------------------------------------
    def play_once(self, name: str) -> None:
        if name in orb_art.ONESHOT and self._motion_ok():
            self._oneshot, self._oneshot_i = list(orb_art.loop(name, self.size)), 0
            self._post()

    def oneshot_frame(self):
        if not self._oneshot:
            return None
        i = min(self._oneshot_i, len(self._oneshot) - 1)
        return self._oneshot[i]

    def advance_oneshot(self) -> bool:
        """Step the one-shot; True when it just finished."""
        if not self._oneshot:
            return False
        self._oneshot_i += 1
        if self._oneshot_i >= len(self._oneshot):
            self._oneshot = None
            return True
        return False

    def _motion_ok(self) -> bool:
        return bool(getattr(self, "_motion", True)) and not self.hidden and not self._fs_hidden

    def close_animated(self, seconds: float = 0.6) -> None:
        """Quick power-down before the window closes (skipped with reduce-motion or while hidden)."""
        if self.hwnd and self._motion_ok():
            self.play_once("shutdown")
            time.sleep(seconds)

    # ---- Phase 29: a countdown arc on the outer ring while a quiet mode runs ------------------------------------
    _countdown: tuple | None = None

    def set_countdown(self, value) -> None:
        value = (round(value[0], 3), tuple(value[1])) if value else None
        if value != self._countdown:
            self._countdown = value
            self._post()

    def countdown_overlay(self, img):
        if not self._countdown:
            return img
        from PIL import Image, ImageDraw
        frac, col = self._countdown
        s = img.size[0]
        over = Image.new("RGBA", img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(over)
        m, w = max(1, s // 40), max(2, s // 26)
        d.arc((m, m, s - m, s - m), 0, 360, fill=tuple(col) + (50,), width=w)
        if frac > 0:
            d.arc((m, m, s - m, s - m), -90, -90 + 360 * frac, fill=tuple(col) + (235,), width=w)
        return Image.alpha_composite(img, over)
