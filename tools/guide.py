"""What the tool is doing, over the game: a red border and "HANDS OFF" with the steps while it holds the mouse and keyboard,
and one quiet line under the open tab while prices are looked up. The windows take no focus, clicks go through them, and
they vanish with the process that made them, however it ends."""
import functools

import desk

RED, GREEN, INK, WHITE, GREY = "#dc2626", "#22c55e", "#161412", "#f5f5f4", "#8a8580"
STEPS = {  # command of shop_drive.py: (title, steps)
    "folder": ("Scanning the open folder", ["Reading its tabs", "Saving"]),
    "stash": ("Scanning the open stash tab", ["Looking the tab over", "Reading the items", "Saving"]),
    "read": ("Reading Ange's shop", ["Reading the shop tabs", "Saving"]),
    "inventory": ("Scanning the inventory", ["Reading the items", "Sorting them"]),
    "ritual": ("Scanning the Ritual's rewards", ["Reading the rewards", "Reading what they cost"]),
    "price": ("Setting prices in Ange's shop", ["Setting the new prices", "Saving"]),
}


@functools.lru_cache(None)
def font(size):
    from PIL import ImageFont
    return ImageFont.truetype(desk.font_file(), size)


def panel(title, steps, now, detail="", part=None):
    """The picture of the HANDS OFF panel. part: how much of the present step is done, 0 to 1."""
    from PIL import Image, ImageDraw
    w, line = 620, 38
    img = Image.new("RGB", (w, 190 + line * len(steps) + 34), INK)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 74), fill=RED)
    d.text((w / 2, 27), "HANDS OFF", fill="white", font=font(32), anchor="mm")
    d.text((w / 2, 57), "don't touch mouse, keyboard or gamepad", fill="white", font=font(17), anchor="mm")
    d.text((24, 100), title, fill=WHITE, font=font(20), anchor="lm")
    y = 138
    for i, text in enumerate(steps):
        colour = GREEN if i < now else WHITE if i == now else GREY
        d.ellipse((26, y - 8, 42, y + 8), fill=colour if i <= now else INK, outline=colour, width=2)
        d.text((56, y), text, fill=colour, font=font(19), anchor="lm")
        if i == now and detail:
            x = 56 + d.textlength(text, font(19)) + 14
            size = 16
            while size > 10 and x + d.textlength(detail, font(size)) > w - 20:
                size -= 1
            d.text((x, y), detail, fill="#fbbf24", font=font(size), anchor="lm")
        y += line
    d.rectangle((24, y + 2, w - 24, y + 14), fill="#3a3632")
    if part:
        d.rectangle((24, y + 2, 24 + (w - 48) * min(1, part), y + 14), fill="#fbbf24")
    d.text((w / 2, y + 42), "Esc stops it", fill=GREY, font=font(16), anchor="mm")
    d.rectangle((0, 0, w - 1, img.height - 1), outline=RED, width=3)
    return img


class Guide:
    """The border and the panel of one run. Never lets a failure of its own disturb the run."""

    def __init__(self, job, window):
        self.title, self.steps = STEPS[job]
        self.now, self.detail, self.part, self.last = 0, "", None, None
        x, y, w, h = window
        try:
            from desk.game import Pane
            self.border, self.box = Pane(0xDC2626), Pane()
            self.border.paint(x, y, rects=[(0, 0, w, 6), (0, h - 6, w, 6), (0, 0, 6, h), (w - 6, 0, 6, h)], size=(w, h))
        except Exception as e:
            print(f"no guide over the game ({e})", flush=True)
            self.box = None
        self.at_ = x + w / 2 + 10, y + 60  # right of the stash and shop panels
        self.draw()

    def step(self, now, detail="", part=None):
        """now: 1 is the first step."""
        self.now, self.detail, self.part = max(0, now - 1), detail, part
        self.draw()

    def draw(self):
        state = self.now, self.detail, self.part and round(self.part, 2)
        if not self.box or state == self.last:
            return
        self.last = state
        try:
            self.box.paint(*self.at_, panel(self.title, self.steps, self.now, self.detail, self.part))
        except Exception as e:
            print(f"guide lost ({e})", flush=True)
            self.box = None


def chip(text):
    """The quiet line: play on."""
    from PIL import Image, ImageDraw
    f = font(17)
    w = int(f.getlength(text)) + 52
    img = Image.new("RGB", (w, 34), INK)
    d = ImageDraw.Draw(img)
    d.ellipse((14, 11, 26, 23), fill=GREEN)
    d.text((36, 17), text, fill=WHITE, font=f, anchor="lm")
    d.rectangle((0, 0, w - 1, 33), outline="#14532d", width=2)
    return img
