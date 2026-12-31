import calendar, io, os
from datetime import date
import holidays
from PIL import Image, ImageOps, ImageFilter, ImageEnhance
from reportlab.lib.colors import HexColor, white, black
from reportlab.lib.pagesizes import A4, A3
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

THEMES = {  # background, text, accent
    "Warm Festive Gold": ("#FFF8E7", "#3A2A12", "#B8862B"),
    "Minimalist White": ("#FFFFFF", "#1A1A1A", "#555555"),
    "Floral Pastel": ("#FFF0F3", "#4A2C3A", "#C2607E"),
    "Vintage Kraft": ("#D9C3A0", "#3B2A1A", "#7A4B22"),
    "Dark Luxury": ("#0B1622", "#F5F0E6", "#E5C17B"),
}
COUNTRIES = {"India": "IN", "United States": "US", "United Kingdom": "GB", "UAE": "AE",
             "Singapore": "SG", "Canada": "CA", "Australia": "AU", "Germany": "DE"}

def get_holidays(country, year):
    code = COUNTRIES[country]
    supported = holidays.country_holidays(code).supported_categories
    cats = tuple(c for c in ("public", "optional") if c in supported)
    return holidays.country_holidays(code, years=year, categories=cats, language="en_US")

def _photo(c, data, x, y, w, h, fit=False):
    img = Image.open(io.BytesIO(data))
    box = (int(w * 2.5), int(h * 2.5))
    focus = (0.5, 0.22 if h >= w else 0.25)  # keep the upper part, where heads are
    if fit:  # whole photo on a blurred, softened copy of itself
        mat = ImageOps.fit(img, box).filter(ImageFilter.GaussianBlur(18))
        mat = ImageEnhance.Brightness(mat).enhance(0.65)
        front = ImageOps.contain(img, box)
        mat.paste(front, ((box[0] - front.width) // 2, (box[1] - front.height) // 2))
        img = mat
    else:
        img = ImageOps.fit(img, box, centering=focus)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    buf.seek(0)
    c.drawImage(ImageReader(buf), x, y, w, h)

def build_pdf(months, captions, year, country, theme, specials, size="A4",
              brand="", watermark=True, fit=None):
    W, H = A3 if size == "A3" else A4
    k = W / A4[0]
    bg, ink, accent = map(HexColor, THEMES[theme])
    hols = get_holidays(country, year)
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(W, H))
    for m in range(1, 13):
        c.saveState()
        c.setFillColor(bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.scale(k, k)  # lay out in A4 units; A3 scales up
        w, h = A4
        left, width = 12 * mm, w - 24 * mm
        top = h - 16 * mm  # spiral binding margin
        pics = months[m - 1]
        ph = 112 * mm
        if pics:
            n = len(pics)
            rows = [pics] if n <= 3 else [pics[:(n + 1) // 2], pics[(n + 1) // 2:]]
            rh_p = (ph - 2 * mm * (len(rows) - 1)) / len(rows)
            for r, row in enumerate(rows):
                pw = (width - 2 * mm * (len(row) - 1)) / len(row)
                for i, pic in enumerate(row):
                    _photo(c, pic, left + i * (pw + 2 * mm),
                           top - (r + 1) * rh_p - r * 2 * mm, pw, rh_p,
                           bool(fit and fit[m - 1]))
        y = top - ph - 11 * mm
        c.setFillColor(accent)
        c.setFont("Times-Bold", 24)
        c.drawString(left, y, f"{calendar.month_name[m]} {year}")
        c.setFillColor(ink)
        c.setFont("Times-Italic", 12)
        c.drawRightString(left + width, y, captions[m - 1][:45])
        cw, rh = width / 7, 13 * mm
        y -= 8 * mm
        c.setFont("Helvetica-Bold", 9)
        for i, d in enumerate(["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]):
            c.drawCentredString(left + cw * (i + .5), y, d)
        notes = []
        weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(year, m)
        for r, week in enumerate(weeks):
            cy = y - 3 * mm - rh * (r + 1)
            for i, day in enumerate(week):
                if not day:
                    continue
                d = date(year, m, day)
                x = left + cw * i
                color = HexColor("#C62828") if d in hols or i == 0 else ink
                if d in specials:
                    label, hexc = specials[d]
                    fill = HexColor(hexc)
                    c.setFillColor(fill)
                    c.roundRect(x + 2, cy + 2, cw - 4, rh - 4, 4, stroke=0, fill=1)
                    lum = .299 * fill.red + .587 * fill.green + .114 * fill.blue
                    color = black if lum > .6 else white
                    notes.append(f"{day}: {label}")
                if d in hols:
                    notes.append(f"{day}: {hols.get(d)}")
                c.setFillColor(color)
                c.setFont("Helvetica", 14)
                c.drawCentredString(x + cw / 2, cy + rh / 2 - 5, str(day))
        base = y - 3 * mm - rh * len(weeks) - 5 * mm
        c.setFillColor(ink)
        c.setFont("Helvetica", 7.5)
        for i, n in enumerate(notes[:12]):
            col, row = i % 2, i // 2
            ny = base - row * 9
            if ny > 15 * mm:
                c.drawString(left + col * width / 2, ny, n[:58])
        if watermark:
            c.setFillColor(HexColor("#0B1622"))
            c.rect(0, 0, w, 12 * mm, stroke=0, fill=1)
            x = left
            if os.path.exists("logo.png"):
                c.drawImage("logo.png", x, 2 * mm, 8 * mm, 8 * mm,
                            preserveAspectRatio=True, mask="auto")
                x += 11 * mm
            c.setFillColor(HexColor("#E5C17B"))
            c.setFont("Helvetica-Bold", 11)
            c.drawString(x, 4.5 * mm, brand)
        c.restoreState()
        c.showPage()
    c.save()
    return out.getvalue()
