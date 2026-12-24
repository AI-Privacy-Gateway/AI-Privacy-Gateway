"""Synthetic OCR corpus with known ground truth.

Every value is invented: names come from small fixed lists, card numbers are the public test
numbers, IBANs are the published example IBANs. So the corpus and the MLflow artifacts that
quote OCR output can be shared freely.

Categories (each one stresses something the gateway will meet in real uploads):

  scan_clean_en   300 dpi office scan of an English form
  scan_noisy_en   skewed, blurred, noisy, JPEG-compressed fax-quality scan
  scan_ar         Arabic form (RTL, Latin digits embedded in Arabic lines)
  scan_mixed      Arabic and English lines on one page
  screenshot_en   small UI text on coloured backgrounds (chat / app screenshot)
  screenshot_ar   Arabic chat screenshot

Scans are saved as image-only PDFs and rasterised again at 300 dpi by the runner, which is
exactly what the production PDF handler does. Screenshots are saved as PNG.
"""
from __future__ import annotations

import io
import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS_LATIN = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]
FONTS_ARABIC = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
]

NAMES_EN = ["Farah Ahmed", "John Carter", "Maria Lopez", "Omar Haddad", "Sarah Mitchell", "Kenji Sato"]
NAMES_AR = ["محمد أحمد علي", "فاطمة حسن محمود", "يوسف إبراهيم", "مريم عبد الله", "خالد منصور", "نور الهدى سالم"]
CITIES_AR = ["القاهرة", "دبي", "الإسكندرية", "أبوظبي", "الجيزة", "الشارقة"]
CARDS = ["4111 1111 1111 1111", "5555 5555 5555 4444", "4012 8888 8888 1881", "3782 822463 10005"]
IBANS = ["EG380019000500000000263180002", "AE070331234567890123456", "GB82WEST12345698765432"]
FILLER_EN = [
    "Please review the attached statement before the end of the month.",
    "The customer requested a replacement card after the incident.",
    "All amounts are shown in local currency unless stated otherwise.",
    "This form must be signed by the account holder.",
]
FILLER_AR = [
    "يرجى مراجعة الكشف المرفق قبل نهاية الشهر.",
    "طلب العميل بطاقة بديلة بعد الحادث.",
    "جميع المبالغ بالعملة المحلية ما لم يذكر خلاف ذلك.",
]


@dataclass
class Sample:
    id: str
    category: str
    language: str          # en | ar | mixed
    path: str              # relative to the corpus dir
    kind: str              # pdf | png
    lines: list[str]       # ground-truth text in logical reading order
    pii: list[dict] = field(default_factory=list)   # [{"type": ..., "value": ...}]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def _phone_eg(r: random.Random) -> str:
    return f"+20 10{r.randint(0, 9)} {r.randint(100, 999)} {r.randint(1000, 9999)}"


def _phone_ae(r: random.Random) -> str:
    return f"+971 5{r.randint(0, 8)} {r.randint(100, 999)} {r.randint(1000, 9999)}"


def _national_id(r: random.Random) -> str:
    return f"{r.choice([2, 3])}{r.randint(50, 99):02d}{r.randint(1, 12):02d}{r.randint(1, 28):02d}{r.randint(10, 35)}{r.randint(10000, 99999)}"


def _email(name: str, r: random.Random) -> str:
    first, last = name.lower().split()[:2]
    return f"{first}.{last}{r.randint(1, 99)}@{r.choice(['example.com', 'mail.example.org', 'corp.example.net'])}"


def _form_en(r: random.Random) -> tuple[list[str], list[dict]]:
    name = r.choice(NAMES_EN)
    email, phone, card, iban = _email(name, r), r.choice([_phone_eg, _phone_ae])(r), r.choice(CARDS), r.choice(IBANS)
    nid = _national_id(r)
    lines = [
        "CUSTOMER INFORMATION FORM",
        f"Full name: {name}",
        f"Email: {email}",
        f"Phone: {phone}",
        f"National ID: {nid}",
        f"Card number: {card}",
        f"IBAN: {iban}",
        r.choice(FILLER_EN),
        r.choice(FILLER_EN),
    ]
    pii = [{"type": "PERSON", "value": name}, {"type": "EMAIL", "value": email}, {"type": "PHONE", "value": phone},
           {"type": "NATIONAL_ID", "value": nid}, {"type": "CREDIT_CARD", "value": card}, {"type": "IBAN", "value": iban}]
    return lines, pii


def _form_ar(r: random.Random) -> tuple[list[str], list[dict]]:
    name, city = r.choice(NAMES_AR), r.choice(CITIES_AR)
    phone, nid, iban = r.choice([_phone_eg, _phone_ae])(r), _national_id(r), r.choice(IBANS)
    lines = [
        "نموذج بيانات العميل",
        f"الاسم الكامل: {name}",
        f"المدينة: {city}",
        f"رقم الهاتف: {phone}",
        f"الرقم القومي: {nid}",
        f"رقم الحساب الدولي: {iban}",
        r.choice(FILLER_AR),
    ]
    pii = [{"type": "PERSON", "value": name}, {"type": "LOCATION", "value": city}, {"type": "PHONE", "value": phone},
           {"type": "NATIONAL_ID", "value": nid}, {"type": "IBAN", "value": iban}]
    return lines, pii


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, layout_engine=ImageFont.Layout.RAQM)


def _is_arabic(s: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in s)


def _render(lines: list[str], *, width: int, height: int, font_path_latin: str, font_path_ar: str,
            size: int, bg=(255, 255, 255), fg=(0, 0, 0), margin: int = 120, spacing: float = 1.9) -> Image.Image:
    img = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(img)
    y = margin
    for line in lines:
        ar = _is_arabic(line)
        font = _font(font_path_ar if ar else font_path_latin, size)
        if ar:      # right-aligned, RTL shaping by libraqm; Latin runs inside keep their order
            w = d.textlength(line, font=font, direction="rtl")
            d.text((width - margin - w, y), line, font=font, fill=fg, direction="rtl")
        else:
            d.text((margin, y), line, font=font, fill=fg)
        y += int(size * spacing)
    return img


def _degrade(img: Image.Image, r: random.Random, *, skew: float, blur: float, noise: float, jpeg_q: int,
             downscale: float = 1.0) -> Image.Image:
    img = img.convert("L")
    if downscale != 1.0:
        w, h = img.size
        img = img.resize((int(w * downscale), int(h * downscale)), Image.BILINEAR).resize((w, h), Image.BILINEAR)
    if skew:
        img = img.rotate(r.uniform(-skew, skew), resample=Image.BICUBIC, expand=False, fillcolor=255)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        arr = np.asarray(img).astype(np.int16)
        rng = np.random.default_rng(r.randint(0, 2**31))
        arr = np.clip(arr + rng.normal(0, noise, arr.shape), 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=jpeg_q)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def _to_image_pdf(img: Image.Image, path: Path, dpi: int) -> None:
    """Save as an image-only PDF page (what a scanner produces): no text layer."""
    import pymupdf
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    w_pt, h_pt = img.width * 72 / dpi, img.height * 72 / dpi
    doc = pymupdf.open()
    page = doc.new_page(width=w_pt, height=h_pt)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)
    doc.close()


def _chat_screenshot(lines: list[str], r: random.Random, *, arabic: bool) -> Image.Image:
    """App-like screenshot: 1x scale, 14-16 px text, bubbles on tinted backgrounds."""
    width = 900
    size = r.choice([14, 15, 16])
    bgs = [(245, 246, 250), (32, 33, 36), (236, 229, 221)]
    bg = r.choice(bgs)
    dark = bg == (32, 33, 36)
    height = 60 + len(lines) * (size * 3 + 10)
    img = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(img)
    y = 30
    for i, line in enumerate(lines):
        ar = _is_arabic(line)
        font = _font(r.choice(FONTS_ARABIC) if ar else r.choice(FONTS_LATIN), size)
        tw = d.textlength(line, font=font, direction="rtl" if ar else None)
        mine = i % 2 == 1
        bubble = ((60, 64, 72) if dark else (255, 255, 255)) if not mine else ((25, 103, 210) if not dark else (138, 180, 248))
        fg = (255, 255, 255) if (mine and not dark) or (dark and not mine) else (20, 20, 20)
        x0 = width - 40 - tw - 24 if (mine ^ arabic) else 40
        d.rounded_rectangle((x0, y, x0 + tw + 24, y + size * 2 + 6), radius=12, fill=bubble)
        d.text((x0 + 12, y + size // 2), line, font=font, fill=fg, direction="rtl" if ar else None)
        y += size * 3 + 10
    return img


def build(out_dir: str | Path, per_category: int = 6, seed: int = 7) -> list[Sample]:
    """Write the corpus to `out_dir` (manifest.json + files) and return the samples."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    r = random.Random(seed)
    samples: list[Sample] = []
    dpi = 300
    W, H = int(8.27 * dpi), int(11.69 * dpi)   # A4 at 300 dpi

    def add(cat: str, lang: str, lines, pii, img: Image.Image, kind: str, idx: int):
        sid = f"{cat}_{idx:02d}"
        rel = f"{sid}.{kind}"
        if kind == "pdf":
            _to_image_pdf(img, out / rel, dpi)
        else:
            img.save(out / rel)
        samples.append(Sample(sid, cat, lang, rel, kind, lines, pii))

    for i in range(per_category):
        lines, pii = _form_en(r)
        img = _render(lines, width=W, height=H, font_path_latin=r.choice(FONTS_LATIN), font_path_ar=FONTS_ARABIC[0], size=r.choice([38, 42, 46]))
        add("scan_clean_en", "en", lines, pii, _degrade(img, r, skew=0.4, blur=0.3, noise=4, jpeg_q=90), "pdf", i)

        lines, pii = _form_en(r)
        img = _render(lines, width=W, height=H, font_path_latin=r.choice(FONTS_LATIN), font_path_ar=FONTS_ARABIC[0], size=r.choice([34, 38]))
        add("scan_noisy_en", "en", lines, pii, _degrade(img, r, skew=3.0, blur=1.3, noise=28, jpeg_q=30, downscale=0.33), "pdf", i)

        lines, pii = _form_ar(r)
        img = _render(lines, width=W, height=H, font_path_latin=FONTS_LATIN[0], font_path_ar=r.choice(FONTS_ARABIC), size=r.choice([42, 46, 50]))
        add("scan_ar", "ar", lines, pii, _degrade(img, r, skew=0.8, blur=0.5, noise=8, jpeg_q=75), "pdf", i)

        en_lines, en_pii = _form_en(r)
        ar_lines, ar_pii = _form_ar(r)
        lines = ar_lines[:4] + en_lines[1:5]
        pii = [p for p in ar_pii if any(p["value"] in l for l in lines)] + [p for p in en_pii if any(p["value"] in l for l in lines)]
        img = _render(lines, width=W, height=H, font_path_latin=r.choice(FONTS_LATIN), font_path_ar=r.choice(FONTS_ARABIC), size=r.choice([40, 44]))
        add("scan_mixed", "mixed", lines, pii, _degrade(img, r, skew=0.8, blur=0.5, noise=8, jpeg_q=75), "pdf", i)

        name = r.choice(NAMES_EN)
        email, phone, card = _email(name, r), _phone_eg(r), r.choice(CARDS)
        lines = [f"Hi, this is {name} from the finance team",
                 "Can you update my contact details?",
                 f"New email is {email} and my number is {phone}",
                 "Sure, I will update it today.",
                 f"Also please charge the card {card}",
                 "Done. Anything else?"]
        pii = [{"type": "PERSON", "value": name}, {"type": "EMAIL", "value": email},
               {"type": "PHONE", "value": phone}, {"type": "CREDIT_CARD", "value": card}]
        add("screenshot_en", "en", lines, pii, _chat_screenshot(lines, r, arabic=False), "png", i)

        name, city, phone = r.choice(NAMES_AR), r.choice(CITIES_AR), _phone_ae(r)
        lines = [f"مرحبا، أنا {name}",
                 "أريد تحديث بيانات الاتصال الخاصة بي",
                 f"رقمي الجديد {phone}",
                 "تمام، سيتم التحديث اليوم",
                 f"وعنواني الآن في {city}",
                 "شكرا لك"]
        pii = [{"type": "PERSON", "value": name}, {"type": "PHONE", "value": phone}, {"type": "LOCATION", "value": city}]
        add("screenshot_ar", "ar", lines, pii, _chat_screenshot(lines, r, arabic=True), "png", i)

    (out / "manifest.json").write_text(json.dumps([asdict(s) for s in samples], ensure_ascii=False, indent=1), encoding="utf-8")
    return samples


def load(corpus_dir: str | Path) -> list[Sample]:
    raw = json.loads((Path(corpus_dir) / "manifest.json").read_text(encoding="utf-8"))
    return [Sample(**s) for s in raw]


def load_image(corpus_dir: str | Path, s: Sample, dpi: int = 300) -> np.ndarray:
    """RGB uint8 array. PDFs are rasterised the same way the production PDF handler will."""
    path = Path(corpus_dir) / s.path
    if s.kind == "pdf":
        import pymupdf
        with pymupdf.open(path) as doc:
            pix = doc[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
            return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).copy()
    return np.asarray(Image.open(path).convert("RGB"))
