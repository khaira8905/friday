"""Orb window behaviour added in Phase 28 (mixed into friday.orb.Orb): editor settings (opacity, speed, fps cap,
always on top, click-through, hide in full-screen apps) and one-shot animations (boot, wake, shutdown).
"""
from __future__ import annotations

import time

from friday import orb_art
from friday.orb_look import Look
from friday.orb_win import fullscreen_app_running, set_click_through, set_topmost, user32

CHECK_TIMER, CHECK_MS, CURSOR_TIMER = 2, 3000, 3


class OrbBehaviour:
    look: Look
    _oneshot: list | None = None
    _oneshot_i = 0
    _fs_hidden = False
    _flags: tuple | None = None

    @property
    def opacity(self) -> float:
        return self.look.opacity

    # Phase 48 (calmer orb): "still" never animates; idle animates only while hovered; the profile caps the frame rate
    # (15 fps on battery or in Eco, 30 max).
    still = False
    fps_cap = 30
    _near = False
    _cursor_ms = 0

    def effective_fps(self, state: str) -> int:
        if self.still:
            return 0
        base = orb_art.FPS.get(state, 0)
        if state == "idle" and self._attn <= 0.01:   # nothing to show and nobody looking: a still frame
            base = 0
        if self._oneshot or self._attn > 0.01:       # one-shots and the cursor reaction run smoothly
            base = 30
        cap = max(1, min(self.look.fps, self.fps_cap))
        return int(min(cap, max(1, round(base * self.look.speed)))) if base else 0

    def cursor_interval(self) -> int:
        """How often to look at the pointer (ms): never when still or turned off, 10x a second while it is near the
        orb, twice a second otherwise (a far pointer only needs noticing when it comes close)."""
        if self.still or not getattr(self.look, "cursor_react", True):
            return 0
        return 100 if self._attn > 0.01 or self._near else 500

    def set_limits(self, fps_cap: int, still: bool) -> None:
        if (int(fps_cap), bool(still)) != (self.fps_cap, self.still):
            self.fps_cap, self.still = int(fps_cap), bool(still)
            self._post()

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
        return bool(getattr(self, "_motion", True)) and not self.hidden and not self._fs_hidden and not self.still

    def close_animated(self, seconds: float = 0.6) -> None:
        """Quick power-down before the window closes (skipped with reduce-motion or while hidden)."""
        if self.hwnd and self._motion_ok():
            self.play_once("shutdown")
            time.sleep(seconds)

    # ---- Phase 45: a red dot while screen memory records -------------------------------------------------------
    _rec_dot = False

    def set_recording_dot(self, on: bool) -> None:
        if bool(on) != self._rec_dot:
            self._rec_dot = bool(on)
            self._post()

    # ---- Phase 51: a mic dot (top left) while the wake word / clap listener has the microphone open ----------------
    _mic_dot = False

    def set_mic_dot(self, on: bool) -> None:
        if bool(on) != self._mic_dot:
            self._mic_dot = bool(on)
            self._post()

    def mic_overlay(self, img):
        if not self._mic_dot:
            return img
        from PIL import Image, ImageDraw
        s = img.size[0]
        over = Image.new("RGBA", img.size, (0, 0, 0, 0))
        r = max(3, s // 14)
        x = y = max(1, s // 30)
        d = ImageDraw.Draw(over)
        d.ellipse((x - 1, y - 1, x + 2 * r + 1, y + 2 * r + 1), fill=(255, 255, 255, 220))
        d.ellipse((x, y, x + 2 * r, y + 2 * r), fill=(40, 140, 255, 255))
        return Image.alpha_composite(img, over)

    def rec_overlay(self, img):
        img = self.mic_overlay(img)
        if not self._rec_dot:
            return img
        from PIL import Image, ImageDraw
        s = img.size[0]
        over = Image.new("RGBA", img.size, (0, 0, 0, 0))
        r = max(3, s // 14)
        x, y = s - 2 * r - max(1, s // 30), max(1, s // 30)
        d = ImageDraw.Draw(over)
        d.ellipse((x - 1, y - 1, x + 2 * r + 1, y + 2 * r + 1), fill=(255, 255, 255, 220))
        d.ellipse((x, y, x + 2 * r, y + 2 * r), fill=(230, 30, 40, 255))
        return Image.alpha_composite(img, over)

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

    # ---- Phase 34: the orb notices the cursor --------------------------------------------------------------
    # When the pointer comes near, the orb leans toward it (core, rings and particles drift that way), and its glow
    # brightens on the near side; when the pointer leaves, it eases back. Done on the cached frame (a small shift
    # and a soft highlight), so it costs almost nothing, and the timer only speeds up while the pointer is close.
    _attn = 0.0
    _lean = (0.0, 0.0)
    _hl_cache: dict = {}

    def cursor_tick(self) -> None:
        if not getattr(self.look, "cursor_react", True) or not self.hwnd:
            self._attn = 0.0
            return
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        l, t, r, b = self.rect()
        cx, cy, size = (l + r) / 2, (t + b) / 2, max(1, r - l)
        dx, dy = pt.x - cx, pt.y - cy
        dist = (dx * dx + dy * dy) ** 0.5
        self._near = dist < size * 3.5                                            # Phase 48: look 10x/s only now
        near = max(0.0, min(1.0, 1 - (dist - size * 0.4) / (size * 2.2)))       # 1 on the orb, 0 at ~2.6 sizes
        self._attn += (near - self._attn) * 0.25                                  # ease in and settle back
        if dist > 1:
            k = min(1.0, dist / size)
            tx, ty = dx / dist * k, dy / dist * k
            self._lean = (self._lean[0] + (tx - self._lean[0]) * 0.25, self._lean[1] + (ty - self._lean[1]) * 0.25)
        if self._attn < 0.005:
            self._attn = 0.0

    def cursor_overlay(self, img):
        a = self._attn
        if a <= 0.01:
            return img
        from PIL import Image, ImageChops, ImageEnhance
        s = img.size[0]
        shift = (round(self._lean[0] * a * s * 0.045), round(self._lean[1] * a * s * 0.045))
        if shift != (0, 0):
            img = ImageChops.offset(img, *shift)
        img = ImageEnhance.Brightness(img).enhance(1 + 0.18 * a)
        key = (s, round(self._lean[0], 1), round(self._lean[1], 1))
        hl = self._hl_cache.get(key)
        if hl is None:                                                            # soft glow on the near side
            import numpy as np
            y, x = np.mgrid[0:s, 0:s].astype("float32") - s / 2
            hx, hy = self._lean[0] * s * 0.22, self._lean[1] * s * 0.22
            g = np.clip(1 - np.sqrt((x - hx) ** 2 + (y - hy) ** 2) / (s * 0.42), 0, 1) ** 2
            hl = Image.fromarray(np.dstack([np.full((s, s, 3), 255, "uint8"), (g * 90).astype("uint8")]), "RGBA")
            if len(self._hl_cache) > 64:
                self._hl_cache.clear()
            self._hl_cache[key] = hl
        mask = img.getchannel("A")
        glow = hl.copy()
        glow.putalpha(ImageChops.multiply(hl.getchannel("A").point(lambda v: int(v * a)), mask))
        return Image.alpha_composite(img, glow)
