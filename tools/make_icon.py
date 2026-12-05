"""生成应用图标 assets/app.ico（多尺寸）+ assets/app.png。

纯 Pillow 绘制：蓝色渐变圆角方块 + 白色 IC 字标。
每个尺寸单独排版并 4x 超采样缩回，小图不糊。
注意 ImageDraw 不做 alpha 混合，所以高光/描边都画在独立图层再 alpha_composite。

用法: python -m tools.make_icon
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
SIZES = (16, 24, 32, 48, 64, 128, 256)

TOP = (63, 122, 245)      # #3F7AF5
BOTTOM = (30, 79, 191)    # #1E4FBF


def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("arialbd.ttf", "segoeuib.ttf", "msyhbd.ttc", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _gradient(size: int) -> Image.Image:
    grad = Image.new("RGBA", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        grad.putpixel(
            (0, y),
            (
                int(TOP[0] + (BOTTOM[0] - TOP[0]) * t),
                int(TOP[1] + (BOTTOM[1] - TOP[1]) * t),
                int(TOP[2] + (BOTTOM[2] - TOP[2]) * t),
                255,
            ),
        )
    return grad.resize((size, size))


def render(size: int) -> Image.Image:
    s = size * 4                      # 超采样
    radius = int(s * 0.22)

    # 底板：渐变 + 圆角遮罩
    base = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, s - 1, s - 1), radius=radius, fill=255)
    base.paste(_gradient(s), (0, 0), mask)

    # 高光：单独图层做 alpha 混合（ImageDraw 直接画会覆盖掉底下的像素）
    gloss = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    gd.rounded_rectangle(
        (int(s * 0.03), int(s * 0.03), s - int(s * 0.03), int(s * 0.52)),
        radius=int(s * 0.19),
        fill=(255, 255, 255, 30),
    )
    base = Image.alpha_composite(base, Image.composite(gloss, Image.new("RGBA", (s, s), (0, 0, 0, 0)), mask))

    # 字标
    d = ImageDraw.Draw(base)
    text = "IC"
    f = _font(int(s * 0.44))
    bbox = d.textbbox((0, 0), text, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (s - tw) / 2 - bbox[0]
    y = (s - th) / 2 - bbox[1] - s * 0.01
    d.text((x, y), text, font=f, fill=(255, 255, 255, 255))

    return base.resize((size, size), Image.LANCZOS)


def main() -> int:
    ASSETS.mkdir(exist_ok=True)
    frames = [render(s) for s in SIZES]
    ico = ASSETS / "app.ico"
    frames[-1].save(ico, format="ICO", sizes=[(s, s) for s in SIZES])
    frames[-1].save(ASSETS / "app.png", format="PNG")

    # 小尺寸预览图（1x 实际像素放大 3 倍看清晰度）
    build = ROOT / "build"
    if build.exists():
        strip = Image.new("RGBA", (3 * (16 + 32 + 48) + 40, 3 * 48 + 20), (18, 20, 26, 255))
        x = 10
        for size in (16, 32, 48):
            im = frames[SIZES.index(size)].resize((size * 3, size * 3), Image.NEAREST)
            strip.paste(im, (x, 10), im)
            x += size * 3 + 10
        strip.save(build / "icon_sizes.png")
    print(f"[icon] {ico}  ({ico.stat().st_size} bytes, {len(SIZES)} 个尺寸)")
    print(f"[icon] {ASSETS / 'app.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())