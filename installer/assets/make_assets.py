"""Generate the installer artwork: wizard images at every DPI scale and the application icon.

One mixed waveform fans out into four coloured stem waveforms on a dark background (the mixed wave is the
sum of the four stems, so the picture is also honest about what the tool does).

Run with any Python that has Pillow, e.g.
    py -3 -m uv run --with pillow installer/assets/make_assets.py
Output: installer/assets/*.bmp, installer/assets/stemsplit.ico and app/stemsplit.ico (the GUI uses it if present).
"""
import math
import os
import random
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(os.path.dirname(HERE)), "app")

BG_TOP = (14, 19, 33)
BG_BOTTOM = (26, 36, 62)
MIX = (232, 236, 245)
STEMS = [(255, 107, 139), (255, 179, 71), (79, 209, 197), (139, 123, 255)]  # vocals, drums, bass, other

# Sizes Inno Setup 6 asks for at 100% .. 250% scaling.
LARGE = [(164, 314), (192, 386), (246, 459), (273, 556), (328, 604), (355, 700), (410, 797)]
SMALL = [(55, 55), (64, 68), (83, 80), (92, 97), (110, 106), (119, 123), (138, 140)]
SS = 4  # supersampling factor


def gradient(w, h):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        c = tuple(round(BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * t) for i in range(3))
        for x in range(w):
            px[x, y] = c
    return img


def envelope(n, seed):
    """Smooth, non-negative 'loudness' curve with a few swells, values 0.15..1."""
    rnd = random.Random(seed)
    parts = [(rnd.uniform(0.6, 2.6), rnd.uniform(0, 6.28), rnd.uniform(0.4, 1.0)) for _ in range(4)]
    out = []
    for i in range(n):
        t = i / max(n - 1, 1)
        v = sum(a * (0.5 + 0.5 * math.sin(6.28 * f * t + p)) for f, p, a in parts) / sum(a for _, _, a in parts)
        out.append(0.15 + 0.85 * v ** 1.3)
    return out


def bars(draw, x0, x1, yc, half, env, color, bar, gap):
    """Mirrored vertical bars (a waveform) between x0 and x1, centred on yc, max half-height `half`."""
    n = len(env)
    step = (x1 - x0) / n
    for i, e in enumerate(env):
        h = max(half * e, bar * 0.6)
        x = x0 + i * step
        draw.rounded_rectangle([x, yc - h, x + max(step - gap, 1), yc + h], radius=bar / 2, fill=color)


def link(draw, x0, y0, x1, y1, color, width):
    """Cubic curve that drops from (x0,y0), then turns right into (x1,y1)."""
    p = [(x0, y0), (x0, y1), (x1 - (x1 - x0) * 0.1, y1), (x1, y1)]
    pts = []
    for i in range(61):
        t = i / 60
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        pts.append((a * p[0][0] + b * p[1][0] + c * p[2][0] + d * p[3][0],
                    a * p[0][1] + b * p[1][1] + c * p[2][1] + d * p[3][1]))
    draw.line(pts, fill=color, width=width, joint="curve")


def blend(c, bg, a):
    return tuple(round(bg[i] + (c[i] - bg[i]) * a) for i in range(3))


def draw_large(w, h):
    W, H = w * SS, h * SS
    img = gradient(W, H)
    d = ImageDraw.Draw(img)
    pad = W * 0.11
    n = 22
    bar = (W - 2 * pad) / n * 0.55
    gap = (W - 2 * pad) / n * 0.45
    lane_n = 17
    envs = [envelope(n, 11 + i * 7) for i in range(4)]
    lane_envs = [envelope(lane_n, 11 + i * 7) for i in range(4)]
    mix = [min(1.0, math.sqrt(sum(e[i] ** 2 for e in envs)) / 1.55) for i in range(n)]

    # title
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", int(W * 0.105))
        small = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", int(W * 0.062))
    except OSError:
        font = small = ImageFont.load_default()
    d.text((pad, H * 0.065), "Stem Splitter", font=font, fill=(245, 247, 252))
    d.text((pad, H * 0.065 + W * 0.15), "Studio stems from any song", font=small, fill=(140, 152, 182))

    # mixed waveform near the top
    mix_y, mix_half = H * 0.285, H * 0.055
    bars(d, pad, W - pad, mix_y, mix_half, mix, MIX, bar, gap)

    # four lanes at the bottom, with links dropping through the left gutter from the mix
    lane_top, lane_bottom = H * 0.50, H * 0.90
    lane_h = (lane_bottom - lane_top) / 4
    link_w = max(int(W * 0.007), 2)
    xl = pad * 2.1  # lanes start here; the gutter to the left carries the links
    for i, (col, env) in enumerate(zip(STEMS, lane_envs)):
        yc = lane_top + lane_h * (i + 0.5)
        x0 = xl - (xl - pad) * (0.12 + 0.76 * i / 3)
        link(d, x0, mix_y + mix_half + H * 0.012, xl - W * 0.012, yc, blend(col, BG_BOTTOM, 0.7), link_w)
        bars(d, xl, W - pad, yc, lane_h * 0.34, env, col, bar * 0.85, gap * 1.1)
    return img.resize((w, h), Image.LANCZOS)


def draw_small(w, h):
    W, H = w * SS, h * SS
    img = gradient(W, H)
    d = ImageDraw.Draw(img)
    heights = [0.55, 0.9, 0.7, 0.4]
    n = 4
    bw = W * 0.14
    gap = W * 0.07
    total = n * bw + (n - 1) * gap
    x = (W - total) / 2
    for col, hf in zip(STEMS, heights):
        hh = H * 0.36 * hf
        d.rounded_rectangle([x, H / 2 - hh, x + bw, H / 2 + hh], radius=bw / 2, fill=col)
        x += bw + gap
    return img.resize((w, h), Image.LANCZOS)


def draw_icon(size):
    S = size * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg = gradient(S, S).convert("RGBA")
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.22, fill=255)
    img.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(img)
    heights = [0.5, 0.88, 0.68, 0.36]
    bw, gap = S * 0.13, S * 0.075
    x = (S - (4 * bw + 3 * gap)) / 2
    for col, hf in zip(STEMS, heights):
        hh = S * 0.36 * hf
        d.rounded_rectangle([x, S / 2 - hh, x + bw, S / 2 + hh], radius=bw / 2, fill=col)
        x += bw + gap
    return img.resize((size, size), Image.LANCZOS)


def main():
    large = [os.path.join(HERE, f"wizard-large-{w}x{h}.bmp") for w, h in LARGE]
    small = [os.path.join(HERE, f"wizard-small-{w}x{h}.bmp") for w, h in SMALL]
    for (w, h), p in zip(LARGE, large):
        draw_large(w, h).save(p, "BMP")
    for (w, h), p in zip(SMALL, small):
        draw_small(w, h).save(p, "BMP")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    icon = draw_icon(256)
    ico = os.path.join(HERE, "stemsplit.ico")
    icon.save(ico, sizes=[(s, s) for s in sizes])
    if os.path.isdir(APP_DIR):
        icon.save(os.path.join(APP_DIR, "stemsplit.ico"), sizes=[(s, s) for s in sizes])
    print("wrote", len(large) + len(small), "bitmaps and the icon")


if __name__ == "__main__":
    sys.exit(main())
