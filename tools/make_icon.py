"""生成应用图标。

设计：深色圆角方块 + 靛蓝闪电（雷神/加速）+ 两根白色暂停条（暂停时长）。

两个版式：
- full    —— 48px 及以上，留白较多、闪电与暂停条分层
- compact —— 32px 及以下，元素整体放大、间距拉开，避免小尺寸糊成一团

输出：
- assets/icon.png            1024×1024
- assets/icon.ico            16/20/24/32/40/48/64/128/256，逐尺寸写入独立位图
- frontend/public/favicon.ico、logo.png、logo-1024.png

用法：python tools/make_icon.py [--preview]
"""

from __future__ import annotations

import io
import os
import struct
import sys

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
PUBLIC = os.path.join(ROOT, "frontend", "public")

# 配色对齐 UI 深色主题
TILE_TOP = (0x2E, 0x37, 0x55)
TILE_MID = (0x1B, 0x20, 0x30)
TILE_BOTTOM = (0x12, 0x15, 0x21)
BOLT_TOP = (0xC2, 0xCE, 0xFF)
BOLT_MID = (0x76, 0x86, 0xFF)
BOLT_BOTTOM = (0x44, 0x51, 0xE8)
BAR = (0xFF, 0xFF, 0xFF)

# 经典闪电（归一化坐标）
BOLT = [
    (0.615, 0.055), (0.205, 0.560), (0.470, 0.560), (0.385, 0.945),
    (0.795, 0.440), (0.530, 0.440),
]

# 版式参数：(闪电框 x,y,w,h)，[暂停条 (x,y,w,h)]
LAYOUTS = {
    "full": dict(
        bolt=(0.255, 0.090, 0.490, 0.515),
        bars=[(0.355, 0.625, 0.115, 0.235), (0.530, 0.625, 0.115, 0.235)],
        radius=0.225,
    ),
    "compact": dict(
        bolt=(0.190, 0.040, 0.620, 0.520),
        bars=[(0.300, 0.600, 0.155, 0.300), (0.545, 0.600, 0.155, 0.300)],
        radius=0.225,
    ),
}


def vertical_gradient(size: int, stops: list[tuple[float, tuple[int, int, int]]]) -> Image.Image:
    img = Image.new("RGB", (1, size))
    px = img.load()
    stops = sorted(stops, key=lambda s: s[0])
    for y in range(size):
        t = y / (size - 1)
        left, right = stops[0], stops[-1]
        for i in range(len(stops) - 1):
            if stops[i][0] <= t <= stops[i + 1][0]:
                left, right = stops[i], stops[i + 1]
                break
        span = right[0] - left[0]
        k = 0.0 if span <= 0 else (t - left[0]) / span
        px[0, y] = tuple(round(left[1][c] + (right[1][c] - left[1][c]) * k) for c in range(3))
    return img.resize((size, size), Image.BILINEAR)


def squircle_mask(size: int, radius_ratio: float) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * radius_ratio), fill=255
    )
    return mask


def map_poly(points, box, size):
    x0, y0, w, h = box
    return [((x0 + x * w) * size, (y0 + y * h) * size) for x, y in points]


def with_alpha(img: Image.Image, mask: Image.Image, strength: float) -> Image.Image:
    out = img.copy()
    out.putalpha(mask.point(lambda v: int(v * strength)))
    return out


def build_background(size: int, radius_ratio: float) -> Image.Image:
    base = vertical_gradient(size, [(0.0, TILE_TOP), (0.52, TILE_MID), (1.0, TILE_BOTTOM)]).convert("RGBA")

    glow_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(glow_mask).ellipse([size * 0.06, -size * 0.22, size * 0.94, size * 0.62], fill=150)
    glow_mask = glow_mask.filter(ImageFilter.GaussianBlur(size * 0.10))
    base = Image.alpha_composite(
        base, with_alpha(Image.new("RGBA", (size, size), (0x6C, 0x7C, 0xFF, 255)), glow_mask, 0.42)
    )

    shadow_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(shadow_mask).ellipse([-size * 0.2, size * 0.62, size * 1.2, size * 1.35], fill=180)
    shadow_mask = shadow_mask.filter(ImageFilter.GaussianBlur(size * 0.09))
    base = Image.alpha_composite(
        base, with_alpha(Image.new("RGBA", (size, size), (0, 0, 0, 255)), shadow_mask, 0.55)
    )

    stroke = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inset = max(1, round(size * 0.005))
    ImageDraw.Draw(stroke).rounded_rectangle(
        [inset, inset, size - 1 - inset, size - 1 - inset],
        radius=int(size * (radius_ratio - 0.003)),
        outline=(255, 255, 255, 58),
        width=max(2, round(size * 0.006)),
    )
    return Image.alpha_composite(base, stroke)


def bolt_layer(size: int, box) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).polygon(map_poly(BOLT, box, size), fill=255)
    grad = vertical_gradient(size, [(0.0, BOLT_TOP), (0.48, BOLT_MID), (1.0, BOLT_BOTTOM)])
    out = grad.convert("RGBA")
    out.putalpha(mask)
    return out


def bars_layer(size: int, rects) -> Image.Image:
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    for x0, y0, w, h in rects:
        draw.rounded_rectangle(
            [x0 * size, y0 * size, (x0 + w) * size, (y0 + h) * size],
            radius=int(w * size * 0.5),
            fill=BAR + (255,),
        )
    return layer


def build_design(size: int, compact: bool) -> Image.Image:
    p = LAYOUTS["compact" if compact else "full"]
    img = build_background(size, p["radius"])

    # 闪电自身的柔光
    glow = bolt_layer(size, p["bolt"]).filter(ImageFilter.GaussianBlur(max(1, round(size * 0.030))))
    img = Image.alpha_composite(img, with_alpha(glow, glow.getchannel("A"), 0.5))
    img = Image.alpha_composite(img, bolt_layer(size, p["bolt"]))
    img = Image.alpha_composite(img, bars_layer(size, p["bars"]))
    return img


def render(size: int, compact: bool | None = None, ss: int = 4) -> Image.Image:
    """超采样绘制后降采样，并按圆角裁出透明角。"""
    if compact is None:
        compact = size <= 32
    canvas = build_design(size * ss, compact)
    tile = canvas.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(tile, (0, 0), squircle_mask(size, LAYOUTS["compact" if compact else "full"]["radius"]))
    return out


def write_ico(path: str, images: list[tuple[int, Image.Image]]) -> None:
    """逐尺寸写入 PNG 载荷的 ICO（Vista 起支持，可让每个尺寸用不同版式）。"""
    blobs = []
    for size, img in images:
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        blobs.append((size, buf.getvalue()))

    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, body = b"", b""
    for size, blob in blobs:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
        body += blob
    with open(path, "wb") as f:
        f.write(header + entries + body)


ICO_SIZES = [256, 128, 64, 48, 40, 32, 24, 20, 16]


def preview() -> None:
    cols = [(s, render(s)) for s in (256, 128, 64, 48, 32, 24, 16)]
    pad = 26
    w = pad + sum(size + pad for size, _ in cols)
    canvas = Image.new("RGB", (w, 600), (0x0F, 0x11, 0x16))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 300, w, 600], fill=(0xF5, 0xF6, 0xF8))
    for row in range(2):
        x = pad
        for size, icon in cols:
            canvas.paste(icon, (x, 24 if row == 0 else 324), icon)
            draw.text((x, 270 if row == 0 else 570), str(size), fill=(150, 156, 170))
            x += size + pad
    canvas.save(os.path.join(ASSETS, "_check.png"))
    print("check ->", os.path.join(ASSETS, "_check.png"))


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(PUBLIC, exist_ok=True)

    if "--preview" in sys.argv:
        preview()
        return

    icon = render(1024)
    icon.save(os.path.join(ASSETS, "icon.png"))
    write_ico(os.path.join(ASSETS, "icon.ico"), [(s, render(s)) for s in ICO_SIZES])

    icon.resize((512, 512), Image.LANCZOS).save(os.path.join(PUBLIC, "logo.png"))
    icon.save(os.path.join(PUBLIC, "logo-1024.png"))
    write_ico(os.path.join(PUBLIC, "favicon.ico"), [(s, render(s, compact=True)) for s in (64, 32, 16)])
    print("已生成 icon.png / icon.ico / favicon.ico / logo.png")


if __name__ == "__main__":
    main()
