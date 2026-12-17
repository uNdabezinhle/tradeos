"""TRADΞOS icon: the Ξ as three rounded bars on the app's dark background."""
import math, sys
import cairocffi as cairo

BG = (0x0B/255, 0x0F/255, 0x14/255)
TOP = (0x8A/255, 0xB4/255, 0xFF/255)   # lighter blue
BOT = (0x5B/255, 0x8D/255, 0xEF/255)   # app accent

def rrect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()

def draw(size, out, *, maskable=False, rounded=True):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(s)
    # background
    if maskable or not rounded:
        c.rectangle(0, 0, size, size)
    else:
        rrect(c, 0, 0, size, size, size * 0.22)
    c.set_source_rgb(*BG)
    c.fill()
    # glyph area: maskable icons keep the mark inside the 80% safe zone
    area = size * (0.58 if maskable else 0.72)
    x0 = (size - area) / 2
    y0 = (size - area) / 2
    bar_h = area * 0.22
    gap = (area - 3 * bar_h) / 2
    if size <= 64:  # small favicons: snap to whole pixels so bars stay crisp
        bar_h = max(2, round(bar_h))
        gap = max(1, round(gap))
        area = round(area)
        total = 3 * bar_h + 2 * gap
        x0 = (size - area) // 2
        y0 = (size - total) // 2
    grad = cairo.LinearGradient(0, y0, 0, y0 + area)
    grad.add_color_stop_rgb(0, *TOP)
    grad.add_color_stop_rgb(1, *BOT)
    widths = [1.0, 0.62, 1.0]           # Ξ: shorter middle bar
    for i, wf in enumerate(widths):
        w = area * wf
        x = x0 + (area - w) / 2
        if size <= 64:
            w = round(w / 2) * 2 if (area % 2 == 0) else round((w - 1) / 2) * 2 + 1
            x = x0 + (area - w) // 2
        y = y0 + i * (bar_h + gap)
        rrect(c, x, y, w, bar_h, max(1.0, bar_h * 0.14))  # near-square, typographic
        c.set_source(grad)
        c.fill()
    s.write_to_png(out)

if __name__ == "__main__":
    d = sys.argv[1]
    draw(512, f"{d}/Icon-512.png")
    draw(192, f"{d}/Icon-192.png")
    draw(512, f"{d}/Icon-maskable-512.png", maskable=True)
    draw(192, f"{d}/Icon-maskable-192.png", maskable=True)
    draw(180, f"{d}/apple-touch-icon.png", rounded=False)  # iOS rounds it itself
    draw(64, f"{d}/favicon-64.png")
    draw(32, f"{d}/favicon-32.png")
    draw(16, f"{d}/favicon-16.png")
