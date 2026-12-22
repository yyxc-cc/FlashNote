"""生成 KANO闪记 图标（按尺寸分级）—— 0.5.3 漫画贴纸风

思路：
  - 底色：极深墨蓝圆角方块（#1A2340 → #070919）+ 蓝色柔光 + 漫画半调网点
  - 纸页：白色折角纸，整页逆时针斜 8°，粗墨线描边（#0B1020），右下角有一圈硬阴影（赛璐璐平涂），
          左上角硬投影贴纸感
  - 闪电：亮黄漫画闪电（#FFD43B，深墨粗描边）反过来斜 -6°，冲出纸页边缘，带高光与暗部
  - 点缀：右上角两颗黄色放射短线（漫画拟声/动作线），只在 ≥48px 出现
  - 16–24px simple：去掉折角/网点/投影/放射线，纸放大、闪电加粗，保证小尺寸仍是「白纸 + 黄闪电」
  - 全部以 4 倍超采样绘制，再按尺寸 LANCZOS 缩小
"""

import math
from PIL import Image, ImageDraw, ImageFilter

INK_TOP = (26, 35, 64)        # #1A2340
INK_DEEP = (7, 9, 25)         # #070919
GLOW = (43, 90, 160)          # #2B5AA0
HALFTONE = (124, 166, 222)

INK_LINE = (11, 16, 32, 255)  # #0B1020 漫画描边
PAPER = (255, 255, 255, 255)
PAPER_SHADE = (213, 223, 239, 255)  # #D5DFEF 纸面暗部
FOLD = (196, 207, 223, 255)   # #C4CFDF 折角翻面
DROP = (4, 6, 16, 150)        # 硬投影

BOLT_MAIN = (255, 212, 59, 255)   # #FFD43B
BOLT_LIGHT = (255, 240, 160, 255) # #FFF0A0 受光面
BOLT_DARK = (242, 165, 31, 255)   # #F2A51F 背光面

# 256 设计空间的折线闪电（顺时针）
BOLT_256 = [(158, 32), (82, 138), (126, 138), (100, 228), (194, 106), (148, 106)]

TILT_PAGE = 8.0    # 逆时针
TILT_BOLT = -6.0   # 顺时针，和纸页形成对冲


def _lerp(c0, c1, t):
    return tuple(int(c0[k] + (c1[k] - c0[k]) * t) for k in range(3))


def _base(S: int, decorated: bool) -> Image.Image:
    """深墨蓝竖向微渐变 + 圆角遮罩；大尺寸叠柔光与半调网点。"""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i in range(S):
        t = i / max(1, S - 1)
        c = _lerp(INK_TOP, INK_DEEP, t)
        d.line([(0, i), (S, i)], fill=c + (255,))

    if decorated:
        k = S / 256.0
        # 中心偏上的蓝色柔光，让深底不死板
        glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse([(128 - 108) * k, (128 - 108) * k, (128 + 108) * k, (128 + 108) * k],
                   fill=GLOW + (128,))
        glow = glow.filter(ImageFilter.GaussianBlur(radius=34 * k))
        img.alpha_composite(glow)

        # 左下角漫画半调网点（向角落变大）
        dots = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        dd = ImageDraw.Draw(dots)
        step = 15.0
        gy = 0.0
        while gy < 256:
            gx = 0.0
            while gx < 256:
                # 只保留左下区域，且越靠角落点越大
                wx = max(0.0, 1.0 - gx / 96.0)
                wy = max(0.0, 1.0 - (256.0 - gy) / 100.0)
                t = min(1.0, (wx + wy) / 1.4)
                off = step * 0.5 if int(gy / step) % 2 else 0.0
                if t > 0.12:
                    r = (0.7 + 3.1 * t) * k
                    cx, cy = (gx + off) * k, gy * k
                    dd.ellipse([cx - r, cy - r, cx + r, cy + r],
                               fill=HALFTONE + (int(46 * min(1.0, t * 1.6)),))
                gx += step
            gy += step
        img.alpha_composite(dots)

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(round(S * 0.235)), fill=255)
    img.putalpha(mask)
    return img


def _arc(cx, cy, r, a0, a1, n=6):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def _page_path(x0, y0, x1, y1, r, fold):
    """折角纸页轮廓（顺时针，圆角用折线逼近），坐标为设计空间 256。"""
    pts = [(x0 + r, y0), (x1 - fold, y0), (x1, y0 + fold),
           (x1, y1 - r)]
    pts += _arc(x1 - r, y1 - r, r, 0, 90, 6)[1:]
    pts.append((x0 + r, y1))
    pts += _arc(x0 + r, y1 - r, r, 90, 180, 6)[1:]
    pts.append((x0, y0 + r))
    pts += _arc(x0 + r, y0 + r, r, 180, 270, 6)[1:]
    return pts


def _stroke(d, pts, fill, w, closed=True):
    """粗描边：折线 + 顶点圆帽，转角圆润。"""
    w = max(1.0, float(w))
    seq = list(pts) + ([pts[0]] if closed else [])
    d.line(seq, fill=fill, width=int(round(w)), joint="curve")
    r = w / 2.0
    for x, y in pts:
        d.ellipse([x - r, y - r, x + r, y + r], fill=fill)


def _scaled(pts, S):
    k = S / 256.0
    return [(x * k, y * k) for x, y in pts]


def _rot(layer, angle, S):
    return layer.rotate(angle, resample=Image.BICUBIC, center=(S / 2.0, S / 2.0))


def draw_full(S: int) -> Image.Image:
    """≥32px：完整漫画贴纸版。"""
    k = S / 256.0
    base_size = S // 4
    img = _base(S, decorated=True)

    # ---- 纸页参数（256 空间）
    px0, py0, px1, py1 = 64, 36, 188, 224
    r, fold = 13, 40
    pts = _page_path(px0, py0, px1, py1, r, fold)
    ow = 8.5 * k    # 纸页描边

    # ---- 硬投影（贴纸感）：沿 (8, 10) 偏移的纸形
    sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon(_scaled([(x + 8, y + 10) for x, y in pts], S), fill=DROP)
    img.alpha_composite(_rot(sh, TILT_PAGE, S))

    # ---- 纸页本层（先画在正立坐标，再整体旋转）
    page = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(page)
    # 暗部打底，再把白纸向左上偏移 (-11, -13) 盖上 → 右下留一圈赛璐璐阴影
    pd.polygon(_scaled(pts, S), fill=PAPER_SHADE)
    inner = _scaled([(x - 11, y - 13) for x, y in pts], S)
    pd.polygon(inner, fill=PAPER)

    # 折角翻面（浅灰）+ 折线描边
    A = (px1 - fold, py0)
    B = (px1, py0 + fold)
    C = (px1 - fold, py0 + fold)
    pd.polygon(_scaled([A, B, C], S), fill=FOLD)
    _stroke(pd, _scaled([A, B, C], S), INK_LINE, ow * 0.72)

    # 纸面外轮廓粗描边
    _stroke(pd, _scaled(pts, S), INK_LINE, ow)
    # 折角斜边再压一条，保证外轮廓连贯
    _stroke(pd, _scaled([(px1 - fold, py0), (px1, py0 + fold)], S), INK_LINE, ow, closed=False)
    img.alpha_composite(_rot(page, TILT_PAGE, S))

    # ---- 黄色漫画闪电（比纸页更大，冲出边缘）
    bolt = _scaled(BOLT_256, S)
    ow_b = 11.5 * k
    bl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bl)
    bd.polygon(bolt, fill=BOLT_MAIN)
    # 受光面：左上长条
    bd.polygon(_scaled([(158, 40), (94, 130), (110, 130), (152, 66)], S), fill=BOLT_LIGHT)
    # 背光面：右下长条
    bd.polygon(_scaled([(112, 214), (182, 114), (166, 114), (108, 192)], S), fill=BOLT_DARK)
    _stroke(bd, bolt, INK_LINE, ow_b)
    img.alpha_composite(_rot(bl, TILT_BOLT, S))

    # ---- 漫画动作线（右上角两颗放射短线，≥48px 才画）
    if base_size >= 48:
        d = ImageDraw.Draw(img)
        ticks = [
            [(198, 34), (228, 14)],
            [(214, 56), (244, 44)],
        ]
        for seg in ticks:
            seg_s = _scaled(seg, S)
            _stroke(d, seg_s, INK_LINE, 12.0 * k, closed=False)
            _stroke(d, seg_s, BOLT_MAIN, 6.0 * k, closed=False)
    return img


def draw_simple(S: int) -> Image.Image:
    """16–24px：去掉装饰，只留「白纸 + 黄闪电」，全部加粗。"""
    k = S / 256.0
    img = _base(S, decorated=False)

    page = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    pd = ImageDraw.Draw(page)
    px0, py0, px1, py1 = 52, 24, 204, 232
    pts = _page_path(px0, py0, px1, py1, 18, 0)
    pd.polygon(_scaled(pts, S), fill=PAPER)
    _stroke(pd, _scaled(pts, S), INK_LINE, 14.0 * k)
    img.alpha_composite(_rot(page, TILT_PAGE, S))

    bolt = _scaled([(128 + (x - 128) * 1.2, 130 + (y - 128) * 1.16) for x, y in BOLT_256], S)
    bl = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bl)
    bd.polygon(bolt, fill=BOLT_MAIN)
    _stroke(bd, bolt, INK_LINE, 15.0 * k)
    img.alpha_composite(_rot(bl, TILT_BOLT, S))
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

    # 可辨识度对照：上排放大(nearest)，下排实际像素尺寸
    preview = Image.new("RGBA", (5 * 138 + 12, 300), (242, 243, 245, 255))
    for i, s in enumerate([16, 24, 32, 48, 64]):
        big = render(s).resize((128, 128), Image.NEAREST)
        preview.alpha_composite(big, (12 + i * 138, 20))
        sm = render(s)
        preview.alpha_composite(sm, (12 + i * 138 + (128 - s) // 2, 170 + (64 - s) // 2))
    preview.save("icon_preview.png")
    print("app.ico:", ", ".join(str(s) for s in sizes), "| preview 已生成")


if __name__ == "__main__":
    main()
