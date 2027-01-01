import calendar, io, os, random
from datetime import date
import holidays
from PIL import Image, ImageOps, ImageFilter, ImageEnhance
from reportlab.lib.colors import HexColor, white, black
from reportlab.lib.pagesizes import A4, A3, A5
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
PAGE_SIZES = {"A5": A5, "A4": A4, "A3": A3}

_BASE = os.path.dirname(os.path.abspath(__file__))
_BRAND_LOGO = os.path.join(_BASE, "logo.png")

def get_holidays(country, year):
    code = COUNTRIES[country]
    supported = holidays.country_holidays(code).supported_categories
    cats = tuple(c for c in ("public", "optional") if c in supported)
    return holidays.country_holidays(code, years=year, categories=cats, language="en_US")

def _smart_focus(img, target_aspect):
    small = img.copy()
    small.thumbnail((240, 240))
    edges = small.filter(ImageFilter.FIND_EDGES).convert("L")
    w, h = edges.size
    if w == 0 or h == 0:
        return (0.5, 0.35)
    px = edges.load()
    sx = sy = tot = 0
    for yy in range(0, h, 2):
        for xx in range(0, w, 2):
            v = px[xx, yy]
            if v > 25:
                sx += xx * v
                sy += yy * v
                tot += v
    if tot == 0:
        return (0.5, 0.22 if h >= w else 0.25)
    fx = sx / tot / w
    fy = sy / tot / h
    if h >= w:
        fy = 0.65 * fy + 0.35 * 0.22
    else:
        fy = 0.65 * fy + 0.35 * 0.25
    fx = max(0.25, min(0.75, fx))
    fy = max(0.15, min(0.55, fy))
    return (fx, fy)

def _photo(c, data, x, y, w, h, fit=False):
    img = Image.open(io.BytesIO(data))
    if img.mode != "RGB":
        img = img.convert("RGB")
    box_w = int(w / 72 * 300)
    box_h = int(h / 72 * 300)
    box = (max(box_w, 200), max(box_h, 200))
    if fit:
        mat = ImageOps.fit(img, box).filter(ImageFilter.GaussianBlur(18))
        mat = ImageEnhance.Brightness(mat).enhance(0.65)
        front = ImageOps.contain(img, box)
        mat.paste(front, ((box[0] - front.width) // 2, (box[1] - front.height) // 2))
        img = mat
    else:
        focus = _smart_focus(img, box[0] / max(box[1], 1))
        img = ImageOps.fit(img, box, centering=focus)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, dpi=(300, 300))
    buf.seek(0)
    c.drawImage(ImageReader(buf), x, y, w, h)

def _draw_single_banner(c, path, x, y, w, h):
    if not path or not os.path.exists(path):
        return False
    try:
        img = Image.open(path)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            img = img.convert("RGBA")
            bg = Image.new("RGBA", img.size, (11, 22, 34, 255))
            img = Image.alpha_composite(bg, img).convert("RGB")
        else:
            img = img.convert("RGB")
        box_px_w = max(int(w / 72 * 300), 100)
        box_px_h = max(int(h / 72 * 300), 100)
        img.thumbnail((box_px_w, box_px_h), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        buf.seek(0)
        ir = ImageReader(buf)
        iw, ih = img.size
        aspect = iw / max(ih, 1)
        box_aspect = w / max(h, 1)
        if aspect >= box_aspect:
            draw_w = w
            draw_h = w / aspect
        else:
            draw_h = h
            draw_w = h * aspect
        dx = x + (w - draw_w) / 2
        dy = y + (h - draw_h) / 2
        c.drawImage(ir, dx, dy, draw_w, draw_h, mask="auto")
        return True
    except Exception:
        return False

def _draw_footer_banner(c, page_w, left, width, footer_y, footer_h, banner_paths, brand):
    c.setFillColor(HexColor("#0B1622"))
    c.rect(0, footer_y, page_w, footer_h, stroke=0, fill=1)

    pad_y = 3 * mm
    pad_x = 2 * mm
    box_x = left + pad_x
    box_y = footer_y + pad_y
    box_w = width - 2 * pad_x
    box_h = footer_h - 2 * pad_y

    paths = [p for p in (banner_paths or []) if p and os.path.exists(p)]

    if not paths:
        c.setFillColor(HexColor("#E5C17B"))
        c.setFont("Helvetica-Bold", 14)
        c.drawCentredString(page_w / 2, footer_y + footer_h / 2 - 5, brand)
        return

    if len(paths) == 1:
        if _draw_single_banner(c, paths[0], box_x, box_y, box_w, box_h):
            return
    else:
        paths = paths[:4]
        n = len(paths)
        gap = 6 * mm
        slot_w = (box_w - gap * (n - 1)) / n
        for i, p in enumerate(paths):
            sx = box_x + i * (slot_w + gap)
            _draw_single_banner(c, p, sx, box_y, slot_w, box_h)

def build_pdf(months, captions, year, country, theme, specials, size="A4",
              brand="", watermark=True, fit=None,
              sponsor_direct=None, sponsor_monthly=None, sponsor_mode="direct"):
    W, H = PAGE_SIZES.get(size, A4)
    k = W / A4[0]
    bg, ink, accent = map(HexColor, THEMES[theme])
    hols = get_holidays(country, year)
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=(W, H))

    month_pools = [[] for _ in range(12)]
    if sponsor_mode == "monthwise":
        monthly = sponsor_monthly or []
        for i in range(12):
            lst = monthly[i] if i < len(monthly) else []
            month_pools[i] = [p for p in (lst or []) if p and os.path.exists(p)][:4]
    else:
        pool = [p for p in (sponsor_direct or []) if p and os.path.exists(p)]
        if pool:
            if len(pool) <= 4:
                for i in range(12):
                    shuf = pool[:]
                    random.shuffle(shuf)
                    month_pools[i] = shuf
            else:
                shuffled = pool[:]
                random.shuffle(shuffled)
                for i in range(12):
                    month_pools[i] = [shuffled[i % len(shuffled)]]

    for m in range(1, 13):
        c.saveState()
        c.setFillColor(bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.scale(k, k)
        w, h = A4
        left, width = 12 * mm, w - 24 * mm
        top = h - 20 * mm  # spiral binding margin

        footer_y = 4 * mm
        footer_h = 56 * mm if watermark else 0
        content_bottom = footer_y + footer_h + (5 * mm if watermark else 10 * mm)

        # Photo area
        ph = 114 * mm
        pics = months[m - 1]
        if pics:
            n = len(pics)
            rows = [pics] if n <= 3 else [pics[:(n + 1) // 2], pics[(n + 1) // 2:]]
            rh_p = (ph - 3 * mm * (len(rows) - 1)) / len(rows)
            for r, row in enumerate(rows):
                pw = (width - 3 * mm * (len(row) - 1)) / len(row)
                for i, pic in enumerate(row):
                    _photo(c, pic, left + i * (pw + 3 * mm),
                           top - (r + 1) * rh_p - r * 3 * mm, pw, rh_p,
                           bool(fit and fit[m - 1]))

        # Month title + caption
        y = top - ph - 10 * mm
        c.setFillColor(accent)
        c.setFont("Times-Bold", 24)
        c.drawString(left, y, f"{calendar.month_name[m]} {year}")
        c.setFillColor(ink)
        c.setFont("Times-Italic", 12)
        c.drawRightString(left + width, y, captions[m - 1][:45])

        # Calendar grid + sidebar
        y -= 9 * mm
        grid_w = width * 0.68
        side_x = left + grid_w + 8 * mm
        cw, rh = grid_w / 7, 12.8 * mm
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
                    c.roundRect(x + 3, cy + 2.5, cw - 6, rh - 5, 4, stroke=0, fill=1)
                    lum = .299 * fill.red + .587 * fill.green + .114 * fill.blue
                    color = black if lum > .6 else white
                    notes.append((d, label, hexc))
                if d in hols:
                    notes.append((d, str(hols.get(d)), "#C62828"))
                c.setFillColor(color)
                c.setFont("Helvetica", 13)
                c.drawCentredString(x + cw / 2, cy + rh / 2 - 4.5, str(day))

        if notes:
            notes.sort(key=lambda t: t[0])
            side_top = y - 3 * mm
            c.setFillColor(accent)
            c.setFont("Times-Bold", 11)
            c.drawString(side_x, side_top - 4, "Important dates")
            sy = side_top - 16
            max_notes = 16
            for i, (d, label, hexc) in enumerate(notes[:max_notes]):
                if sy < content_bottom + 4:
                    break
                try:
                    c.setFillColor(HexColor(hexc))
                    c.circle(side_x + 3, sy + 2.5, 3, stroke=0, fill=1)
                except Exception:
                    pass
                c.setFillColor(ink)
                c.setFont("Helvetica", 8.5)
                text = f"{d.day} {calendar.month_abbr[d.month]}: {label}"
                c.drawString(side_x + 10, sy, text[:32])
                sy -= 12.5
            if len(notes) > max_notes:
                c.setFillColor(ink)
                c.setFont("Helvetica-Oblique", 7)
                c.drawString(side_x + 10, sy, f"+ {len(notes) - max_notes} more")

        # Sponsor footer
        if watermark:
            _draw_footer_banner(c, w, left, width, footer_y, footer_h,
                                month_pools[m - 1], brand)

        c.restoreState()
        c.showPage()
    c.save()
    return out.getvalue()
