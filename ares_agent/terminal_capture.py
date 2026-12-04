"""Rasterize the terminal's rendered character cells without starting a browser."""

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from rich.cells import cell_len


def monospace():
    for candidate in (
        Path("C:/Windows/Fonts/consola.ttf"),
        Path("/System/Library/Fonts/Menlo.ttc"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
    ):
        if candidate.is_file():
            return ImageFont.truetype(str(candidate), 15)
    return ImageFont.load_default(size=14)


def glyph_fonts(primary):
    fonts = [primary]
    for candidate in (
        Path("C:/Windows/Fonts/seguisym.ttf"),
        Path("/System/Library/Fonts/Apple Symbols.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ):
        if candidate.is_file():
            fonts.append(ImageFont.truetype(str(candidate), 15))
    return [(font, bytes(font.getmask("\uffff"))) for font in fonts]


def save_png(path, size, rows):
    cols, height = size
    font = monospace()
    fallbacks = glyph_fonts(font)
    picked = {}
    cell = max(8, round(font.getlength("M")))
    leading = 19
    image = Image.new("RGB", (cols * cell + 20, height * leading + 20), "#0d0d0f")
    draw = ImageDraw.Draw(image)
    for row, segments in enumerate(rows):
        x, y = 10, row * leading + 10
        for segment in segments:
            if segment.control:
                continue
            width = segment.cell_length * cell
            style = segment.style
            fg, bg = (style.color, style.bgcolor) if style else (None, None)
            foreground = tuple(fg.get_truecolor()) if fg else "#f4f4f5"
            background = tuple(bg.get_truecolor()) if bg else "#0d0d0f"
            if style and style.reverse:
                foreground, background = background, foreground
                bg = True
            if bg and width:
                draw.rectangle((x, y, x + width - 1, y + leading - 1), fill=background)
            if segment.text.strip():
                if segment.text.isascii():
                    draw.text((x, y), segment.text, fill=foreground, font=font)
                else:
                    cursor = x
                    for char in segment.text:
                        if not char.isspace():
                            if char not in picked:
                                picked[char] = next(
                                    (
                                        face
                                        for face, missing in fallbacks
                                        if bytes(face.getmask(char)) != missing
                                    ),
                                    font,
                                )
                            draw.text((cursor, y), char, fill=foreground, font=picked[char])
                        cursor += cell_len(char) * cell
            x += width
    png = BytesIO()
    image.save(png, "PNG", compress_level=3)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as destination:
        destination.write(png.getbuffer())
    return path
