#!/usr/bin/env python3
"""Generate image fixtures for the Pereira v. Volnyx test matter.

Produces:
  - whatsapp-thread.png       iPhone-style chat between Pereira and Reuter
  - contract-photo-page1.jpg  phone-photo of page 1 of the employment agreement

Run from repo root:
  .venv/bin/python tests/fixtures/scripts/generate_pereira_volnyx_images.py
"""

from __future__ import annotations

import os
import random
from datetime import date as _date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont


REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = REPO_ROOT / "tests/fixtures/matters/pereira-volnyx/raw/uploads"


# ---------------------------------------------------------------------------
# Fonts (best-effort with platform fallbacks)
# ---------------------------------------------------------------------------

FONT_CANDIDATES = {
    "sans": [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    "sans-bold": [
        "/System/Library/Fonts/Helvetica.ttc",
        "/Library/Fonts/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "serif": [
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "/Library/Fonts/Times New Roman.ttf",
        "/System/Library/Fonts/Times.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ],
}


def get_font(family: str, size: int) -> ImageFont.FreeTypeFont:
    for path in FONT_CANDIDATES.get(family, []):
        if not os.path.exists(path):
            continue
        try:
            if family == "sans-bold" and path.endswith(".ttc"):
                try:
                    return ImageFont.truetype(path, size, index=1)
                except OSError:
                    pass
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def text_size(font: ImageFont.FreeTypeFont, s: str) -> tuple[int, int]:
    bbox = font.getbbox(s)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    words = text.split(" ")
    lines: list[str] = []
    line = ""
    for w in words:
        candidate = (line + " " + w).strip()
        if text_size(font, candidate)[0] <= max_w:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines


# ---------------------------------------------------------------------------
# WhatsApp screenshot
# ---------------------------------------------------------------------------

WIDTH = 750
HEADER_H = 132
BG_COLOR = (236, 229, 221)
HEADER_BG = (32, 44, 51)
SELF_BUBBLE = (215, 251, 197)
OTHER_BUBBLE = (255, 255, 255)
TEXT_COLOR = (15, 20, 25)
META_COLOR = (130, 130, 130)
PILL_BG = (225, 240, 232)
PILL_FG = (80, 100, 110)
BUBBLE_PAD_X = 18
BUBBLE_PAD_Y = 12
BUBBLE_RADIUS = 16
BUBBLE_MAX_W = 540

MESSAGES = [
    ("2023-08-14", "09:12", "self",  "Just signed! See you Sept 5."),
    ("2023-08-14", "09:14", "other", "Welcome aboard!! Thrilled to have you."),
    ("2023-11-22", "17:45", "self",  "Aldreth pilot signed!! 180k ARR."),
    ("2023-11-22", "17:46", "other", "Huge huge huge. Buy yourself something nice."),
    ("2024-02-08", "16:02", "self",  "Banco Mediterraneo just closed today, 240k ARR."),
    ("2024-02-08", "16:30", "other", "Amazing. Let's celebrate when I'm in Madrid next week."),
    ("2024-02-26", "11:20", "other", "Need to revisit the comp plan btw - will send you something soon."),
    ("2024-02-26", "11:22", "self",  "ok, just keep me in the loop."),
    ("2024-09-30", "19:15", "self",  "Helix Sports closed!! 420k ARR. Biggest deal yet."),
    ("2024-09-30", "19:18", "other", "Incredible. You're killing it."),
    ("2025-01-14", "10:30", "self",  "I sent you a formal email re commissions. We need to talk."),
    ("2025-04-22", "22:08", "other", "Look, I get it. Let's resolve this quietly. Don't make me bring lawyers."),
]


def date_pill_label(iso_date: str) -> str:
    y, m, d = (int(p) for p in iso_date.split("-"))
    return _date(y, m, d).strftime("%B %d, %Y").upper()


def render_whatsapp(out_path: Path) -> None:
    body_font = get_font("sans", 22)
    meta_font = get_font("sans", 14)
    header_font = get_font("sans-bold", 22)
    pill_font = get_font("sans-bold", 14)

    line_h = text_size(body_font, "Mg")[1] + 6
    meta_h = text_size(meta_font, "00:00")[1]

    pieces: list[tuple] = []
    last_date = None

    for date, time_str, sender, text in MESSAGES:
        if date != last_date:
            label = date_pill_label(date)
            ph = text_size(pill_font, label)[1] + 12
            pieces.append(("pill", (label,), ph + 18))
            last_date = date

        lines = wrap_text(text, body_font, BUBBLE_MAX_W - 2 * BUBBLE_PAD_X)
        text_h = line_h * len(lines)
        bubble_h = text_h + 2 * BUBBLE_PAD_Y + meta_h + 2
        pieces.append(("bubble", (sender, lines, time_str, text_h), bubble_h + 12))

    total_h = HEADER_H + sum(p[2] for p in pieces) + 32

    img = Image.new("RGB", (WIDTH, total_h), BG_COLOR)
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, WIDTH, HEADER_H], fill=HEADER_BG)
    draw.text((24, 14), "9:41", font=get_font("sans-bold", 18), fill=(255, 255, 255))
    draw.text((WIDTH - 100, 14), "100%", font=meta_font, fill=(255, 255, 255))
    draw.polygon([(40, 75), (55, 60), (55, 90)], fill=(255, 255, 255))
    draw.ellipse([(70, 56), (102, 88)], fill=(120, 160, 130))
    draw.text((110, 60), "Jonas R.", font=header_font, fill=(255, 255, 255))
    draw.text((110, 92), "online", font=meta_font, fill=(190, 220, 200))

    y = HEADER_H + 16
    for kind, payload, h in pieces:
        if kind == "pill":
            (label,) = payload
            tw, th = text_size(pill_font, label)
            pw, ph = tw + 24, th + 12
            px = (WIDTH - pw) // 2
            draw.rounded_rectangle([px, y, px + pw, y + ph], radius=ph // 2, fill=PILL_BG)
            draw.text((px + 12, y + 6), label, font=pill_font, fill=PILL_FG)
        else:
            sender, lines, time_str, text_h = payload
            max_line_w = max(text_size(body_font, line)[0] for line in lines)
            time_w = text_size(meta_font, time_str)[0]
            content_w = max(max_line_w, time_w + 40)
            bubble_w = min(content_w + 2 * BUBBLE_PAD_X, BUBBLE_MAX_W)
            bubble_h = h - 12
            if sender == "self":
                bx2 = WIDTH - 18
                bx1 = bx2 - bubble_w
                fill = SELF_BUBBLE
            else:
                bx1 = 18
                bx2 = bx1 + bubble_w
                fill = OTHER_BUBBLE
            draw.rounded_rectangle([bx1, y, bx2, y + bubble_h], radius=BUBBLE_RADIUS, fill=fill)
            tx = bx1 + BUBBLE_PAD_X
            ty = y + BUBBLE_PAD_Y
            for line in lines:
                draw.text((tx, ty), line, font=body_font, fill=TEXT_COLOR)
                ty += line_h
            ts_x = bx2 - BUBBLE_PAD_X - time_w
            ts_y = y + bubble_h - meta_h - 6
            draw.text((ts_x, ts_y), time_str, font=meta_font, fill=META_COLOR)
        y += h

    img.save(out_path, "PNG")
    print(f"Wrote {out_path.relative_to(REPO_ROOT)} ({img.size[0]}x{img.size[1]})")


# ---------------------------------------------------------------------------
# Phone-photo of contract page 1
# ---------------------------------------------------------------------------

CONTRACT_PAGE1 = """\
EMPLOYMENT AGREEMENT


This Employment Agreement (this "Agreement") is entered into as of August 12, 2023 (the "Effective Date") by and between Volnyx Labs, Inc., a Delaware corporation with principal offices at 1209 Orange Street, Wilmington, Delaware 19801 ("Company"), and Marisol Pereira, an individual residing at Calle de Velazquez 47, 3 Izq., 28001 Madrid, Spain ("Employee").


1. POSITION AND DUTIES.

Employee shall serve as EU Sales Lead, reporting to the Chief Executive Officer. Employee shall devote her full business time and attention to the affairs of the Company.


2. COMPENSATION.

2.1 Base Salary. Company shall pay Employee a base salary of EUR 95,000 per annum, payable in equal monthly installments in accordance with the Company's standard payroll practices.

2.2 Commissions. Employee shall be entitled to commissions in accordance with the Sales Compensation Plan attached as Schedule A, which the Company may amend from time to time upon written notice to Employee.

2.3 Equity. Employee shall be granted 12,000 incentive stock options pursuant to the Company's 2021 Equity Incentive Plan, vesting over four (4) years with a one-year cliff.


3. TERM.

This Agreement shall commence on September 5, 2023 (the "Start Date") and shall continue until terminated in accordance with Section 6.
"""


def render_contract_photo(out_path: Path) -> None:
    rng = random.Random(42)
    page_w, page_h = 1240, 1754

    paper = Image.new("RGB", (page_w, page_h), (252, 248, 240))
    draw = ImageDraw.Draw(paper)

    body = get_font("serif", 22)
    line_h = text_size(body, "Mg")[1] + 10

    margin_x = 110
    margin_y = 130
    max_text_w = page_w - 2 * margin_x

    y = margin_y
    for paragraph in CONTRACT_PAGE1.split("\n"):
        if not paragraph.strip():
            y += line_h // 2
            continue
        words = paragraph.split(" ")
        line = ""
        for w in words:
            candidate = (line + " " + w).strip()
            if text_size(body, candidate)[0] <= max_text_w:
                line = candidate
            else:
                draw.text((margin_x, y), line, font=body, fill=(20, 20, 20))
                y += line_h
                line = w
        if line:
            draw.text((margin_x, y), line, font=body, fill=(20, 20, 20))
            y += line_h

    speckle = Image.new("RGB", (page_w, page_h), (252, 248, 240))
    sd = ImageDraw.Draw(speckle)
    for _ in range(800):
        sx = rng.randint(0, page_w - 1)
        sy = rng.randint(0, page_h - 1)
        gray = rng.randint(225, 245)
        sd.point((sx, sy), fill=(gray, gray, gray))
    paper = Image.blend(paper, speckle, 0.15)

    canvas_w, canvas_h = int(page_w * 1.25), int(page_h * 1.18)
    canvas = Image.new("RGB", (canvas_w, canvas_h), (38, 36, 34))
    paste_x = (canvas_w - page_w) // 2
    paste_y = (canvas_h - page_h) // 2
    canvas.paste(paper, (paste_x, paste_y))

    rotated = canvas.rotate(-2.4, resample=Image.BICUBIC, fillcolor=(38, 36, 34))
    blurred = rotated.filter(ImageFilter.GaussianBlur(radius=0.8))

    vignette = Image.new("L", (canvas_w, canvas_h), 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse(
        [-canvas_w // 4, -canvas_h // 4, canvas_w + canvas_w // 4, canvas_h + canvas_h // 4],
        fill=255,
    )
    vignette = vignette.filter(ImageFilter.GaussianBlur(radius=180))
    dark = Image.new("RGB", (canvas_w, canvas_h), (0, 0, 0))
    composed = Image.composite(blurred, dark, vignette)

    final = composed.resize(
        (int(canvas_w * 0.85), int(canvas_h * 0.85)),
        Image.LANCZOS,
    )
    final.save(out_path, "JPEG", quality=78, optimize=True)
    print(f"Wrote {out_path.relative_to(REPO_ROOT)} ({final.size[0]}x{final.size[1]})")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    render_whatsapp(OUT_DIR / "whatsapp-thread.png")
    render_contract_photo(OUT_DIR / "contract-photo-page1.jpg")


if __name__ == "__main__":
    main()
