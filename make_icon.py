"""生成闪记 FlashNote 图标（按尺寸分级）

调研结论（见 Obsidian《图标设计思路》）：
  - 图标只能有一个视觉核心 → 这里是「一页纸 + 折角」
  - 16/20/24px 必须单独设计，不能直接缩大图 → 拆成 simple / full 两套
  - 小尺寸去掉发丝线、偏好实体而非轮廓
  - 相邻元素间隙 ≥ 线宽，否则小尺寸会粘连
  - 2 的倍数网格：16/20/24/32/40/48/64/128/256
"""

from PIL import Image, ImageDraw

ACCENT = (79, 70, 229)       # #4F46E5
ACCENT_DEEP = (67, 56, 202)  # #4338CA
WHITE = (255, 255, 255)


def _base(size: int) -> Image.Image:
    """靛蓝竖向渐变 + 圆角遮罩。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i in range(size):
        t = i / (size - 1)
        c = tuple(int(ACCENT[k] + (ACCENT_DEEP[k] - ACCENT[k]) * t) for k in range(3))
        d.line([(0, i), (size, i)], fill=c + (255,))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    img.putalpha(mask)
    return img


def draw_full(S: int) -> Image.Image:
    """32px 以上：页 + 折角 + 两条文本线。"""
    img = _base(S)
    d = ImageDraw.Draw(img)

    pw, ph = int(S * 0.56), int(S * 0.66)
    px, py = (S - pw) // 2, (S - ph) // 2
    fold = int(S * 0.18)
    r = max(2, int(S * 0.055))

    page = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(page)
    pd.rounded_rectangle([px, py, px + pw, py + ph], radius=r, fill=WHITE + (255,))
    # 右上折角：切掉三角
    pd.polygon([(px + pw - fold, py - 1), (px + pw + 1, py + fold - 1), (px + pw + 1, py - 1)],
               fill=(0, 0, 0, 0))
    img.alpha_composite(page)

    # 折角翻起的面（比纸略透，做出层次但不描线）
    d.polygon([(px + pw - fold, py + 1), (px + pw - fold, py + fold), (px + pw - 1, py + fold)],
              fill=(255, 255, 255, 170))

    # 两条线：粗 = 线宽，间隙 ≥ 1.6 倍线宽
    lw_line = max(2, int(S * 0.038))
    lx = px + int(pw * 0.17)
    y1 = py + int(ph * 0.40)
    y2 = y1 + lw_line + max(lw_line, int(S * 0.075))
    d.rounded_rectangle([lx, y1, lx + int(pw * 0.66), y1 + lw_line],
                        radius=lw_line // 2, fill=ACCENT + (255,))
    d.rounded_rectangle([lx, y2, lx + int(pw * 0.46), y2 + lw_line],
                        radius=lw_line // 2, fill=ACCENT + (150,))
    return img


def draw_simple(S: int) -> Image.Image:
    """16–24px：纸张放大、折不缩、只留一条实心线。"""
    img = _base(S)
    d = ImageDraw.Draw(img)

    pw, ph = int(round(S * 0.62)), int(round(S * 0.74))
    px, py = (S - pw) // 2, (S - ph) // 2
    fold = max(4, int(round(S * 0.30)))
    r = max(1, int(round(S * 0.08)))

    # 页面单独一层：切角在图层上做，合成后透出的是蓝色底，不会留透明洞
    page = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(page)
    pd.rounded_rectangle([px, py, px + pw - 1, py + ph - 1], radius=r, fill=WHITE + (255,))
    pd.polygon([(px + pw - fold, py - 1), (px + pw + 1, py + fold - 1), (px + pw + 1, py - 1)],
               fill=(0, 0, 0, 0))
    img.alpha_composite(page)

    # 一条粗线，占页宽 60%，线宽 = 2~3px
    lw_line = max(2, int(round(S * 0.13)))
    lx = px + max(2, int(round(pw * 0.22)))
    ly = py + int(round(ph * 0.46))
    d.rounded_rectangle([lx, ly, lx + int(round(pw * 0.56)), ly + lw_line - 1],
                        radius=max(1, lw_line // 2), fill=ACCENT + (255,))
    return img


SPEC = {16: "simple", 20: "simple", 24: "simple", 32: "full", 40: "full", 48: "full",
        64: "full", 96: "full", 128: "full", 256: "full"}


def render(size: int) -> Image.Image:
    """以 4 倍超采样绘制再缩小，避免锯齿。"""
    kind = SPEC.get(size, "full" if size >= 32 else "simple")
    fn = draw_simple if kind == "simple" else draw_full
    big = fn(size * 4)
    return big.resize((size, size), Image.LANCZOS)


def main():
    render(256).resize((1024, 1024), Image.LANCZOS).save("icon_master.png")

    sizes = sorted(SPEC)
    imgs = [render(s) for s in sizes]
    imgs[-1].save("app.ico", format="ICO", sizes=[(s, s) for s in sizes])

    # 可辨识度对照：上排 actual-size 放大(nearest)，下排是我们的分级版
    preview = Image.new("RGBA", (5 * 138 + 12, 300), (245, 246, 250, 255))
    for i, s in enumerate([16, 24, 32, 48, 64]):
        big = render(s).resize((128, 128), Image.NEAREST)
        preview.alpha_composite(big, (12 + i * 138, 20))
    preview.save("icon_preview.png")
    print("app.ico:", ", ".join(str(s) for s in sizes), "| preview 已生成")


if __name__ == "__main__":
    main()
