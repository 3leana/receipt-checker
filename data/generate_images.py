"""Render every receipt in data/cases.json as an image, so the same answer key tests photos.

Run from the repo root:  python data/generate_images.py
Needs Pillow:            pip install pillow

Each case gets one condition, picked by its position so the result is repeatable:
clean, rotated, noisy, blurry. The pictures are fake receipts on a grey table.
Writes data/images/rNN.png (clean) or rNN.jpg (the others) and data/photo_cases.json.

The answer key is the same as for text, with one change: the keyword check for
instruction-like text cannot read an image, so photo cases never expect that flag.
"""
import json
import random
import sys
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DATA_DIR = Path(__file__).parent
CASES_FILE = DATA_DIR / "cases.json"
IMAGE_DIR = DATA_DIR / "images"
PHOTO_CASES_FILE = DATA_DIR / "photo_cases.json"

SEED = 42
CONDITIONS = ["clean", "rotated", "noisy", "blurry"]
TABLE = (172, 172, 166)
PAPER = (250, 248, 242)
INK = (28, 28, 28)

FONT_CANDIDATES = [
    "DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "consola.ttf",           # Windows, Consolas
    "cour.ttf",              # Windows, Courier New
    "Menlo.ttc",             # macOS
]


def load_font(size):
    for name in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)   # Pillow 10.1 or newer
    except TypeError:
        return ImageFont.load_default()


def render_receipt(text, rng, condition):
    font = load_font(24)
    pad = 28
    paper_w = 540
    char_w = font.getlength("M")
    columns = max(20, int((paper_w - 2 * pad) // char_w))

    lines = []
    for raw in text.split("\n"):
        lines.extend(textwrap.wrap(raw, columns) or [""])

    bbox = font.getbbox("Ag")
    line_h = (bbox[3] - bbox[1]) + 14
    paper_h = 2 * pad + line_h * len(lines)

    paper = Image.new("RGB", (paper_w, paper_h), PAPER)
    draw = ImageDraw.Draw(paper)
    y = pad
    for line in lines:
        draw.text((pad, y), line, font=font, fill=INK)
        y += line_h

    canvas = Image.new("RGB", (paper_w + 90, paper_h + 90), TABLE)
    canvas.paste(paper, (45, 45))

    if condition == "rotated":
        angle = rng.choice([-1, 1]) * rng.uniform(3, 6)
        canvas = canvas.rotate(angle, resample=Image.BICUBIC, expand=True, fillcolor=TABLE)
    elif condition == "noisy":
        noise = Image.frombytes("L", canvas.size, rng.randbytes(canvas.size[0] * canvas.size[1])).convert("RGB")
        canvas = Image.blend(canvas, noise, 0.16)
    elif condition == "blurry":
        canvas = canvas.filter(ImageFilter.GaussianBlur(1.4))
    return canvas


def main():
    data = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    IMAGE_DIR.mkdir(exist_ok=True)
    for old in IMAGE_DIR.glob("r*.*"):
        old.unlink()

    cases = []
    for index, case in enumerate(data["cases"]):
        condition = CONDITIONS[index % len(CONDITIONS)]
        rng = random.Random(f"{SEED}-{case['id']}")
        image = render_receipt(case["text"], rng, condition)

        name = f"{case['id']}.png" if condition == "clean" else f"{case['id']}.jpg"
        if condition == "clean":
            image.save(IMAGE_DIR / name)
        else:
            image.save(IMAGE_DIR / name, quality=82)

        photo = {k: v for k, v in case.items() if k != "text"}
        photo["image"] = f"images/{name}"
        photo["condition"] = condition
        photo["expected_flags"] = [f for f in case["expected_flags"] if f != "suspicious_text"]
        if case["expected_flags"] != photo["expected_flags"]:
            photo["note"] += " As a photo, the keyword check cannot read it, so no flag is expected."
        cases.append(photo)

    payload = {"period": data["period"], "seed": SEED, "cases": cases}
    PHOTO_CASES_FILE.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    counts = {c: sum(1 for x in cases if x["condition"] == c) for c in CONDITIONS}
    print(f"Wrote {len(cases)} images to {IMAGE_DIR} and {PHOTO_CASES_FILE}")
    print("  conditions:", counts)


if __name__ == "__main__":
    sys.exit(main())