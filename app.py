import calendar
import inspect
import base64
import io
import tempfile
import time
import uuid
import requests
from PIL import Image
import json
from datetime import date
from pathlib import Path
import pymupdf
import streamlit as st

import payments
import storage_and_auth as auth
from gemini_planner import plan, revise
from pdf_engine import THEMES, COUNTRIES, build_pdf, get_holidays
from security_processor import sanitize

st.set_page_config(page_title="AI Custom Calendar Studio 2027", layout="centered")
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Serif&family=Roboto:wght@400;700;900&display=swap');
.stApp{background:#0A1B2A;color:#F1EADF;font-family:Roboto,sans-serif}
h1,h2,h3{font-family:'Noto Serif',serif!important}
h1,h2,h3,label,p,summary{color:#F1EADF!important}
.hero{min-height:54vh;border-radius:22px;display:flex;flex-direction:column;
 align-items:center;justify-content:center;gap:22px;text-align:center;
 background:radial-gradient(circle at 12% 9%,#E5A93C 0 7px,transparent 8px),
 radial-gradient(circle at 85% 88%,#FFC65C 0 6px,transparent 7px),
 radial-gradient(circle at 22% 93%,#E5A93C 0 4px,transparent 5px),
 radial-gradient(circle at 70% 7%,#FFD97A 0 4px,transparent 5px),
 linear-gradient(150deg,#FBE0A0 0%,#C9A368 25%,#57503F 62%,#262A33 100%)}
.hero b{font:900 clamp(36px,10vw,56px)/1.3 Roboto,sans-serif;color:#FFD27A;
 text-shadow:0 3px 10px #0008}
.hero em{font:italic 400 15px/1.4 'Noto Serif',serif;color:#FFF3D6;opacity:.92}
.stButton button,.stDownloadButton button,.stLinkButton a,.stFormSubmitButton button{
 width:100%;min-height:50px;border-radius:999px;border:0;
 background:linear-gradient(#FFE29A,#F5A93F)}
.stButton button *,.stDownloadButton button *,.stLinkButton a *,
.stFormSubmitButton button *{color:#0A1B2A!important;font-weight:700}
input,textarea{font-size:16px!important}
</style>""", unsafe_allow_html=True)

def secret(name, default=""):
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default

ss = st.session_state
ss.setdefault("specials", {})
ss.setdefault("step", "hero")
BRAND = secret("BRAND_NAME", "Your Brand Name")
MONTHS = list(calendar.month_name)[1:]
TYPES = ["jpg", "jpeg", "png", "webp"]
BANNER_TYPES = ["png", "jpg", "jpeg"]
TRENDING = [
    "Warm Autumn", "Minimal Nordic", "Golden Hour", "Ocean Breeze",
    "Botanical Green", "Pastel Dreams", "Midnight Blue", "Vintage Sepia",
    "Earth Tones", "Festive Gold", "Soft Watercolor", "Bold Geometric",
]
TRENDING_MAP = {
    "Warm Autumn": "Warm Festive Gold",
    "Minimal Nordic": "Minimalist White",
    "Golden Hour": "Warm Festive Gold",
    "Ocean Breeze": "Minimalist White",
    "Botanical Green": "Floral Pastel",
    "Pastel Dreams": "Floral Pastel",
    "Midnight Blue": "Dark Luxury",
    "Vintage Sepia": "Vintage Kraft",
    "Earth Tones": "Vintage Kraft",
    "Festive Gold": "Warm Festive Gold",
    "Soft Watercolor": "Floral Pastel",
    "Bold Geometric": "Minimalist White",
}

# ---- Credit pricing ----
CREDIT_INR_BASE = 33
CREDIT_BLOCK = 100          # 100 credits = ?33
FREE_CREDITS = 300          # 3 free branded calendars OR 1 free clean calendar
COST_BRANDED = 100          # 100 credits = ?33 (with branding)
COST_CLEAN = 300            # 300 credits = ?99 (without branding)
PACKS = [100, 300, 600, 1200]
def pack_price(q):
    return q * CREDIT_INR_BASE // CREDIT_BLOCK
CREDIT_INR = 33

BASE_DIR = Path(__file__).parent
SPONSOR_CACHE_DIR = Path(tempfile.gettempdir()) / "calendar_sponsor_cache"

def _pg_conn():
    import psycopg2
    return psycopg2.connect(secret("DATABASE_URL"))

def _pg_available():
    return bool(secret("DATABASE_URL"))

def _empty_manifest():
    return {"mode": "direct", "show": True, "ver": 0,
            "direct": [], "months": [[] for _ in range(12)]}

def load_manifest():
    if not _pg_available():
        return _empty_manifest()
    try:
        conn = _pg_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("select mode, show, ver from sponsor_manifest where id=1")
                row = cur.fetchone()
                if row:
                    m = _empty_manifest()
                    m["mode"], m["show"], m["ver"] = row[0], row[1], row[2]
                    cur.execute("select bid, ext, kind, month from sponsor_images order by id")
                    for bid, ext, kind, month in cur.fetchall():
                        entry = {"id": bid, "ext": ext}
                        if kind == "direct":
                            m["direct"].append(entry)
                        elif month:
                            m["months"][month - 1].append(entry)
                    return m
        finally:
            conn.close()
    except Exception:
        pass
    return _empty_manifest()

def save_manifest(m):
    if not _pg_available():
        return
    import time as _t
    m["ver"] = int(_t.time() * 1000)
    try:
        conn = _pg_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "update sponsor_manifest set mode=%s, show=%s, ver=%s where id=1",
                    (m["mode"], m["show"], m["ver"]),
                )
                conn.commit()
        finally:
            conn.close()
    except Exception:
        pass

def _cache_banner(entry, ver):
    bid = entry.get("id")
    ext = entry.get("ext", "png")
    if not bid:
        return None
    SPONSOR_CACHE_DIR.mkdir(exist_ok=True)
    path = SPONSOR_CACHE_DIR / f"{ver}_{bid}.{ext}"
    if path.exists() and path.stat().st_size > 0:
        return str(path)
    if not _pg_available():
        return None
    try:
        conn = _pg_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("select data from sponsor_images where bid=%s", (bid,))
                row = cur.fetchone()
                if row:
                    path.write_bytes(base64.b64decode(row[0]))
                    return str(path)
        finally:
            conn.close()
    except Exception:
        pass
    return None

def load_sponsors():
    m = load_manifest()
    return {"mode": m.get("mode", "direct"), "show": m.get("show", True)}

def save_sponsors(data):
    m = load_manifest()
    m["mode"] = data.get("mode", m.get("mode", "direct"))
    m["show"] = data.get("show", m.get("show", True))
    save_manifest(m)

def direct_banners():
    m = load_manifest()
    ver = m.get("ver", 0)
    out = []
    for e in m.get("direct", []):
        p = _cache_banner(e, ver)
        if p:
            out.append(p)
    return out

def monthly_banners():
    m = load_manifest()
    ver = m.get("ver", 0)
    months = m.get("months", [])
    out = []
    for i in range(12):
        entries = months[i] if i < len(months) else []
        lst = []
        for e in entries:
            p = _cache_banner(e, ver)
            if p:
                lst.append(p)
        out.append(lst)
    return out

def _clear_folder(folder):
    if folder.exists():
        for p in folder.iterdir():
            if p.is_file():
                try:
                    p.unlink()
                except Exception:
                    pass

def sign_out():
    google = getattr(st.user, "is_logged_in", False)
    st.session_state.clear()
    if google:
        st.logout()

def current_email():
    if getattr(st.user, "is_logged_in", False) and st.user.get("email_verified"):
        return st.user.email
    return ss.get("email", "")

# ---------- AUTH GATE ----------
email = current_email()
if not email:
    st.subheader("🪙 Sign in to get your Coins")
    st.caption("Sign in to get 300 free Coins (enough for 3 Standard PDFs or 1 Clean PDF).")
    if secret("auth") and st.button("Sign in with Google"):
        st.login()

    host, user, pw = secret("SMTP_HOST"), secret("SMTP_USER"), secret("SMTP_PASSWORD")
    if host and user and pw:
        address = st.text_input("Email", max_chars=120).strip()
        try:
            if st.button("Email me a code") and "@" in address:
                auth.send_otp(address, host, int(secret("SMTP_PORT", 587)), user, pw,
                              secret("SMTP_FROM", user))
                ss.pending = address
                st.success("Code sent. Check your inbox and spam.")
        except ValueError as e:
            st.error(str(e))
        except OSError:
            st.error("The email could not be sent. Please try again.")
        if "pending" in ss:
            code = st.text_input("6-digit code", max_chars=6)
            if st.button("Verify and sign in"):
                if auth.check_otp(ss.pending, code):
                    ss.email = ss.pending
                    st.rerun()
                st.error("Wrong or expired code.")
    elif not secret("auth"):
        st.error("Sign-in is not set up. Add [auth] or SMTP secrets.")

    if st.button("← Back"):
        ss.step = "hero"
        st.rerun()
    st.stop()


if ss.step == "signin":
    ss.step = "photos"
    st.rerun()

if ss.step == "hero":
    st.markdown("""<div class="hero"><b>HAPPY<br>NEW YEAR<br>2027</b>
    <em>Your photos. Your dates. A calendar made for you.</em></div>""",
                unsafe_allow_html=True)
    st.write("")
    if st.button("GET MY CALENDAR"):
        if current_email():
            ss.step = "photos"
        else:
            ss.step = "signin"
        st.rerun()
    st.stop()
def theme_card_html(name, colors):
    bg, ink, accent = colors
    return f"""
<div style="background:{bg};border:2px solid {accent};border-radius:16px;padding:16px;
 min-height:190px;display:flex;flex-direction:column;justify-content:space-between;
 color:{ink};box-shadow:0 6px 18px #0004;margin-bottom:8px;">
  <div style="display:flex;justify-content:space-between;align-items:center;">
    <div style="font-family:'Noto Serif',serif;font-weight:700;font-size:15px;color:{accent};">{name}</div>
    <div style="display:flex;gap:5px;">
      <span style="width:14px;height:14px;border-radius:50%;background:{bg};border:1px solid {ink};display:inline-block;"></span>
      <span style="width:14px;height:14px;border-radius:50%;background:{ink};display:inline-block;"></span>
      <span style="width:14px;height:14px;border-radius:50%;background:{accent};display:inline-block;"></span>
    </div>
  </div>
  <div style="font-family:'Noto Serif',serif;font-size:22px;font-weight:700;margin:10px 0 6px;">January 2027</div>
  <div style="font-style:italic;font-size:11px;opacity:.85;margin-bottom:8px;">"Golden memories all year long"</div>
  <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
    <span style="background:{accent};color:{bg};padding:3px 9px;border-radius:999px;
     font-size:10px;font-weight:700;">Special day</span>
    <span style="border:1px solid {ink};padding:2px 6px;border-radius:6px;font-size:10px;">Sun 12</span>
    <span style="border:1px solid {accent};padding:2px 6px;border-radius:6px;font-size:10px;">Mon 14</span>
  </div>
</div>"""

# After sign-in, always land on Photos (admin uses sidebar for dashboard)
if ss.step == "signin":
    ss.step = "photos"
    st.rerun()



# ---------- SIGNED IN ----------
salt = secret("PHONE_HASH_SALT")
if not salt:
    st.error("Add PHONE_HASH_SALT to the app secrets.")
    st.stop()

uid = auth.user_id(email, salt)
redis = (secret("UPSTASH_REDIS_REST_URL"), secret("UPSTASH_REDIS_REST_TOKEN"))
try:
    left = FREE_CREDITS - auth.change_used(uid, 0, *redis)
except auth.requests.RequestException:
    st.error("Could not check your credits. Please try again.")
    st.stop()

ADMIN_EMAIL = secret("ADMIN_EMAIL", "karmegtech@gmail.com")
is_admin = email == ADMIN_EMAIL


if ss.step not in ("admin", "photos", "style", "dates", "create", "preview"):
    ss.step = "photos"

with st.sidebar:
    st.write(f"✅ {email}")
    st.markdown(
        f"<div style='background:#10263B;border:1px solid #B8862B;border-radius:10px;"
        f"padding:10px 14px;margin:8px 0;'>"
        f"<div style='font-size:11px;color:#B0A99A;letter-spacing:.5px;'>COIN BALANCE</div>"
        f"<div style='font-size:20px;font-weight:800;color:#FFD27A;'>\U0001FA99 {left:,} Coins</div>"
        f"</div>",
        unsafe_allow_html=True,
    )
    if is_admin:
        st.markdown("### 🔧 Admin")
        if st.button("Sponsor Dashboard", use_container_width=True):
            ss.step = "admin"
            st.rerun()
        if st.button("← Back to App", use_container_width=True):
            ss.step = "photos"
            st.rerun()
    st.divider()
    if st.button("Sign out", use_container_width=True):
        sign_out()
        st.rerun()

# ---------- HELPERS ----------
def go(step):
    ss.step = step
    st.rerun()

def render():
    cfg = load_sponsors()
    args = {}
    sig = inspect.signature(build_pdf).parameters
    if cfg.get("show", True) and "sponsor_direct" in sig:
        args["sponsor_direct"] = direct_banners()
        args["sponsor_monthly"] = monthly_banners()
        args["sponsor_mode"] = cfg.get("mode", "direct")
    ss.free = build_pdf(**ss.cal, brand=BRAND, watermark=True, **args)
    with pymupdf.open(stream=ss.free, filetype="pdf") as doc:
        ss.previews = [p.get_pixmap(dpi=70).tobytes("png") for p in doc]
    if ss.get("unlocked_clean"):
        ss.clean = build_pdf(**ss.cal, watermark=False)

def closest_theme(typed, fallback):
    typed = (typed or "").strip()
    if not typed:
        return fallback
    if typed in TRENDING_MAP:
        return TRENDING_MAP[typed]
    low = typed.lower()
    for t in THEMES:
        if t.lower() in low or low in t.lower():
            return t
    try:
        import google.generativeai as genai
        genai.configure(api_key=secret("GEMINI_API_KEY"))
        model = genai.GenerativeModel(secret("GEMINI_MODEL", "gemini-3.5-flash-lite"))
        prompt = (f"Which theme best matches: '{typed}'? "
                  f"Reply with ONLY the theme name from this list: {list(THEMES)}")
        resp = model.generate_content(prompt).text.strip()
        for t in THEMES:
            if t.lower() == resp.lower():
                return t
        for t in THEMES:
            if t.lower() in resp.lower() or resp.lower() in t.lower():
                return t
    except Exception:
        pass
    return fallback

def create_calendar(theme_key):
    note = ss.get("note", "")
    key, model = secret("GEMINI_API_KEY"), secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
    try:
        if ss.photo_mode == "direct":
            clean = ss.photos
            order, captions, ai = plan([t for _, t in clean], key, model, True, note)
            pics = [clean[i][0] for i in order]
            months = ([pics[i::12] for i in range(12)] if len(pics) >= 12
                      else [[pics[i % len(pics)]] for i in range(12)])
        else:
            clean = ss.photos
            months = [[p for p, _ in m] for m in clean]
            thumbs = [m[0][1] for m in clean if m]
            _, found, ai = plan(thumbs, key, model, False, note)
            it = iter(found)
            captions = [next(it) if m else "" for m in months]
        ss.cal = dict(months=months, captions=list(captions), year=ss.year,
                      country=ss.country, theme=theme_key, size=ss.size,
                      specials=dict(ss.specials), fit=[False] * 12)
        ss.pop("unlocked_branded", None)
        ss.pop("unlocked_clean", None)
        ss.pop("clean", None)
        render()
        ss.flash = not ai
        go("preview")
    except ValueError as e:
        st.error(str(e))
    except auth.requests.RequestException:
        st.error("Could not reach the credit service. Please try again.")
    except Exception:
        st.error("Could not create the calendar. Please try again.")

def render_admin_dashboard():
    st.header("Sponsor Dashboard")
    st.caption("Manage sponsor banners for **free** calendars. Stored permanently in Postgres.")
    cfg = load_sponsors()

    st.info("""**Banner size guide (A4 / A5 PDF):**

- Usable footer area (A4): **182 mm x 50 mm** (aspect ~ **3.64 : 1**)
- At 300 DPI: **~2150 x 590 px**
- Square QR / logo works up to **50 x 50 mm**
- Footer background is `#0B1622` - transparent PNGs blend nicely.""")

    mode_choice = st.radio(
        "How do you want to add sponsor banners?",
        ["Direct upload", "Month-wise upload"],
        index=0 if cfg.get("mode", "direct") == "direct" else 1,
        key="sponsor_upload_mode",
    )
    mode_key = "direct" if mode_choice == "Direct upload" else "monthwise"

    with st.form(f"sponsor_upload_form_{mode_key}", clear_on_submit=True):
        direct_files = []
        monthly_files = []
        if mode_key == "direct":
            direct_files = st.file_uploader(
                "Upload 1 to 12 banners (PNG/JPG)",
                BANNER_TYPES, accept_multiple_files=True, key="sp_direct_files") or []
        else:
            for i, name in enumerate(MONTHS, start=1):
                with st.expander(name):
                    monthly_files.append(st.file_uploader(
                        f"Up to 4 banners for {name}", BANNER_TYPES,
                        accept_multiple_files=True, key=f"sp_m_{i}") or [])
        show = st.checkbox("Show sponsor banners on free versions",
                           cfg.get("show", True), key="sp_show")
        save = st.form_submit_button("Save sponsor banners")

    if save:
        if not _pg_available():
            st.error("DATABASE_URL not configured in secrets.")
        else:
            import uuid, base64, io
            from PIL import Image as PILImage
            conn = _pg_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute("delete from sponsor_images")
                    if mode_key == "direct":
                        cur.execute("update sponsor_manifest set mode='direct', show=%s where id=1", (show,))
                        for f in direct_files[:12]:
                            try:
                                img = PILImage.open(io.BytesIO(f.getvalue())).convert("RGB")
                                img.thumbnail((2400, 800))
                                buf = io.BytesIO()
                                img.save(buf, "JPEG", quality=85)
                                ext = "jpg"
                                data = buf.getvalue()
                            except Exception:
                                ext = Path(f.name).suffix.lstrip(".") or "png"
                                data = f.getvalue()
                            bid = uuid.uuid4().hex[:10]
                            b64 = base64.b64encode(data).decode("ascii")
                            cur.execute(
                                "insert into sponsor_images (bid, data, ext, kind, month) values (%s,%s,%s,%s,%s)",
                                (bid, b64, ext, "direct", None),
                            )
                    else:
                        cur.execute("update sponsor_manifest set mode='monthwise', show=%s where id=1", (show,))
                        for m_idx, fs in enumerate(monthly_files, start=1):
                            for f in fs[:4]:
                                try:
                                    img = PILImage.open(io.BytesIO(f.getvalue())).convert("RGB")
                                    img.thumbnail((2400, 800))
                                    buf = io.BytesIO()
                                    img.save(buf, "JPEG", quality=85)
                                    ext = "jpg"
                                    data = buf.getvalue()
                                except Exception:
                                    ext = Path(f.name).suffix.lstrip(".") or "png"
                                    data = f.getvalue()
                                bid = uuid.uuid4().hex[:10]
                                b64 = base64.b64encode(data).decode("ascii")
                                cur.execute(
                                    "insert into sponsor_images (bid, data, ext, kind, month) values (%s,%s,%s,%s,%s)",
                                    (bid, b64, ext, "monthwise", m_idx),
                                )
                    conn.commit()
                st.success("Saved.")
                st.rerun()
            finally:
                conn.close()

    st.divider()
    if mode_key == "direct":
        banners = direct_banners()
        st.subheader(f"Direct banners stored ({len(banners)})")
        if not banners:
            st.caption("No direct banners stored yet.")
        else:
            cols = st.columns(2)
            for i, b in enumerate(banners):
                cols[i % 2].image(b, caption=Path(b).name, width="stretch")
    else:
        monthly = monthly_banners()
        total = sum(len(x) for x in monthly)
        st.subheader(f"Month-wise banners stored ({total})")
        if total == 0:
            st.caption("No month-wise banners stored yet.")
        else:
            for i, lst in enumerate(monthly, start=1):
                if lst:
                    st.markdown(f"**{MONTHS[i-1]}**")
                    cols = st.columns(3)
                    for j, b in enumerate(lst[:3]):
                        cols[j].image(b, caption=Path(b).name, width="stretch")

    if st.button("Remove all sponsor banners"):
        if _pg_available():
            conn = _pg_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute("delete from sponsor_images")
                    conn.commit()
            finally:
                conn.close()
        st.success("All banners removed.")
        st.rerun()

    st.divider()
    st.caption(f"Admin: {email}")

STEPS = {"photos": 1, "style": 2, "dates": 3, "preview": 4}

if ss.step == "admin" and is_admin:
    render_admin_dashboard()
    st.stop()

# ---------- STEP 1: PHOTOS ----------
if ss.step == "photos":
    st.progress(STEPS["photos"] / 4)
    st.subheader("1. Photos")
    st.caption("Location data is removed. Small copies are sent to Google's AI for captions.")
    pmode = st.radio("How do you want to add photos?",
                     ["Direct upload", "Month-wise upload"], key="pmode")
    uploads, by_month = [], []
    if pmode == "Direct upload":
        uploads = st.file_uploader(
            "Upload 1 to 60 photos, up to 50 MB each", TYPES,
            accept_multiple_files=True, key="direct_files") or []
        if uploads:
            total_mb = sum(f.size for f in uploads) / (1024 * 1024)
            st.success(f"{len(uploads)} photo(s) selected ? {total_mb:.1f} MB total.")
    else:
        for name in MONTHS:
            with st.expander(name):
                by_month.append(st.file_uploader(
                    f"Up to 5 photos for {name}", TYPES,
                    accept_multiple_files=True, key=f"m_{name}") or [])
        total_files = sum(len(m) for m in by_month)
        if total_files:
            total_mb = sum(f.size for m in by_month for f in m) / (1024 * 1024)
            st.success(f"{total_files} photo(s) selected ? {total_mb:.1f} MB total.")

    c1, c2 = st.columns(2)
    if c1.button("Back"):
        go("hero")
    if c2.button("Continue"):
        try:
            selected = uploads if pmode == "Direct upload" else [f for m in by_month for f in m]
            if pmode == "Direct upload":
                if not 1 <= len(uploads) <= 60:
                    raise ValueError("Please upload 1 to 60 photos.")
            else:
                total = sum(len(m) for m in by_month)
                if any(len(m) > 5 for m in by_month) or not 1 <= total <= 60:
                    raise ValueError("Add at least one photo, at most 5 per month and 60 in total.")

            # Upload / processing status
            status_text = st.empty()
            progress = st.progress(0)
            n = len(selected)
            processed = []

            if pmode == "Direct upload":
                for idx, f in enumerate(selected, start=1):
                    mb = f.size / (1024 * 1024)
                    status_text.info(
                        f"Uploading and processing photo {idx} of {n} ? {f.name} ({mb:.1f} MB)")
                    processed.append(sanitize(f))
                    progress.progress(idx / n)

                ss.photo_mode = "direct"
                ss.photos = processed
            else:
                processed_months = []
                idx = 0
                for m_idx, mfiles in enumerate(by_month, start=1):
                    month_processed = []
                    for f in mfiles:
                        idx += 1
                        mb = f.size / (1024 * 1024)
                        status_text.info(
                            f"Uploading and processing photo {idx} of {n} ? "
                            f"{MONTHS[m_idx-1]}: {f.name} ({mb:.1f} MB)")
                        month_processed.append(sanitize(f))
                        progress.progress(idx / n)
                    processed_months.append(month_processed)

                ss.photo_mode = "month"
                ss.photos = processed_months

            status_text.success(f"All {n} photo(s) processed.")
            progress.progress(1.0)
            time.sleep(0.4)
            go("style")
        except ValueError as e:
            st.error(str(e))
        except Exception:
            st.error("Could not read those photos. Please try again.")
    st.stop()

# ---------- STEP 2: STYLE ----------
if ss.step == "style":
    st.progress(STEPS["style"] / 4)
    st.subheader("2. Style & opinion")
    if left <= 0:
        st.warning("You have no credits remaining. You can still create a calendar, but you'll need to buy credits to download it.")
    choice = st.radio("How do you want the look?",
                      ["Choose from list", "Describe my own", "Trending pick"],
                      key="style_choice")
    picked, typed = None, ""
    if choice == "Choose from list":
        if ss.get("theme_pick") not in THEMES:
            ss.theme_pick = list(THEMES)[0]
        cols = st.columns(2)
        for idx, tname in enumerate(THEMES):
            with cols[idx % 2]:
                st.markdown(theme_card_html(tname, THEMES[tname]), unsafe_allow_html=True)
                selected = ss.theme_pick == tname
                if st.button("✓ Selected" if selected else "Choose",
                             key=f"th_{tname}", disabled=selected,
                             use_container_width=True):
                    ss.theme_pick = tname
                    st.rerun()
        picked = ss.theme_pick
    elif choice == "Describe my own":
        typed = st.text_input("Describe your theme",
                              placeholder="warm autumn, muted oranges, serif fonts")
    else:
        trend = st.selectbox("Trending themes", TRENDING)
        mapped = TRENDING_MAP.get(trend, list(THEMES)[0])
        st.markdown(theme_card_html(f"{trend} (preview)", THEMES[mapped]),
                    unsafe_allow_html=True)
        typed = trend

    note = st.text_input("Caption style (optional)", placeholder="Family, cheerful")

    c1, c2, c3 = st.columns(3)
    year = c1.selectbox("Year", [2027, 2028], key="w_year")
    country = c2.selectbox("Holidays for", list(COUNTRIES), key="w_country")
    size = c3.selectbox("Print size", ["A4", "A3", "A5"], key="w_size")
    add_dates = st.checkbox("Add important dates (birthdays, anniversaries…)")

    c1, c2 = st.columns(2)
    if c1.button("← Back"):
        go("photos")
    if c2.button("Continue →"):
        ss.year, ss.country, ss.size = year, country, size
        ss.typed_theme, ss.theme_pick, ss.note = typed, picked, note
        go("dates" if add_dates else "create")
    st.stop()

# ---------- STEP 3: DATES ----------
if ss.step == "dates":
    st.progress(STEPS["dates"] / 4)
    st.subheader("3. Important dates")
    d = st.date_input("Date", date(ss.year, 1, 1), date(ss.year, 1, 1),
                      date(ss.year, 12, 31), key=f"d{ss.year}")
    label = st.text_input("Occasion", placeholder="Amma's birthday", max_chars=30)
    color = st.color_picker("Highlight colour", "#E91E63")
    if st.button("Add date") and label.strip():
        ss.specials[d] = (label.strip(), color)
        st.rerun()
    for day, (text, hexc) in sorted(ss.specials.items()):
        a, b = st.columns([4, 1])
        a.color_picker(f"{day:%d %b %Y}: {text}", hexc, disabled=True, key=f"c{day}{hexc}")
        if b.button("✕", key=f"x{day}", help="Remove"):
            del ss.specials[day]
            st.rerun()
    with st.expander(f"{ss.country} holidays in {ss.year}"):
        for day, name in sorted(get_holidays(ss.country, ss.year).items()):
            st.write(f"{day:%d %b}: {name}")
    c1, c2 = st.columns(2)
    if c1.button("← Back"):
        go("style")
    if c2.button("Create my calendar →"):
        go("create")
    st.stop()

# ---------- CREATE ----------
if ss.step == "create":
    fallback = ss.theme_pick or list(THEMES)[0]
    theme_key = closest_theme(ss.typed_theme, fallback)
    create_calendar(theme_key)
    st.stop()

# ---------- PREVIEW ----------
if ss.step == "preview":
    st.progress(1.0)
    if ss.pop("flash", False):
        st.info("AI was unavailable, so standard captions were used.")

    st.subheader("4. Preview and download")
    if st.button("Start over"):
        for k in ("cal", "free", "previews", "photos", "photo_mode",
                  "unlocked_branded", "unlocked_clean", "clean", "buy", "buy_qty"):
            ss.pop(k, None)
        ss.specials = {}
        go("hero")

    i = MONTHS.index(st.selectbox("Month", MONTHS))
    st.image(ss.previews[i], use_container_width=True)
    caption = st.text_input("Caption", ss.cal["captions"][i], key=f"cap{i}", max_chars=45)
    whole = st.checkbox("Fit full photo (no cropping)", ss.cal["fit"][i], key=f"fit{i}")
    if st.button("Apply changes"):
        ss.cal["fit"][i] = whole
        ss.cal["captions"][i] = caption
        render()
        st.rerun()

    st.subheader("Any corrections?")
    wish = st.text_input("Type changes", placeholder="Dark theme, funnier captions")
    if st.button("Make these changes") and wish.strip():
        try:
            new = revise(ss.cal["captions"], ss.cal["theme"], list(THEMES), wish,
                         secret("GEMINI_API_KEY"),
                         secret("GEMINI_MODEL", "gemini-3.5-flash-lite"))
            if len(new.captions) == 12:
                ss.cal["captions"] = new.captions
            if new.theme in THEMES:
                ss.cal["theme"] = new.theme
            ss.cal["fit"] = [m in new.fit_months for m in range(1, 13)]
            for k in list(ss):
                if k.startswith(("cap", "fit")):
                    del ss[k]
            render()
            st.rerun()
        except Exception as e:
            if type(e).__name__ in ("RerunException", "StopException"):
                raise
            st.error("Could not apply that change. Please try again.")

    # ---- Coins Wallet & Download ----
    st.markdown("---")
    st.subheader("\U0001FA99 Your Coins Wallet")

    st.markdown(
        f"<div style='background:linear-gradient(135deg,#10263B,#16344F);"
        f"border:1px solid #B8862B;border-radius:16px;padding:20px 24px;"
        f"margin-bottom:16px;color:#F1EADF;box-shadow:0 8px 24px #0005;'>"
        f"<div style='display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;'>"
        f"<div>"
        f"<div style='font-size:11px;color:#B0A99A;text-transform:uppercase;letter-spacing:1.2px;'>Available Balance</div>"
        f"<div style='font-size:30px;font-weight:900;color:#FFD27A;line-height:1.2;'>\U0001FA99 {left:,} Coins</div>"
        f"</div>"
        f"<div style='text-align:right;font-size:12px;color:#B0A99A;line-height:1.6;'>"
        f"<div>Standard PDF: <b style='color:#F1EADF;'>\U0001FA99 {COST_BRANDED}</b> (\u20b9{pack_price(COST_BRANDED)})</div>"
        f"<div>Clean PDF: <b style='color:#F1EADF;'>\U0001FA99 {COST_CLEAN}</b> (\u20b9{pack_price(COST_CLEAN)})</div>"
        f"<div>Exchange rate: <b>100 Coins = \u20b9{CREDIT_INR_BASE}</b></div>"
        f"</div>"
        f"</div></div>",
        unsafe_allow_html=True,
    )

    d1, d2 = st.columns(2)
    with d1:
        st.markdown("#### \U0001F4C4 Standard PDF")
        st.caption(f"Includes sponsor/brand footer. Costs \U0001FA99 **{COST_BRANDED} Coins** (\u20b9{pack_price(COST_BRANDED)}).")
        if ss.get("unlocked_branded"):
            st.download_button(
                "\u2b07\ufe0f Download Standard PDF",
                ss.free,
                "calendar_standard.pdf",
                "application/pdf",
                use_container_width=True,
                key="dl_branded_pdf",
            )
        elif left >= COST_BRANDED:
            if st.button(
                f"\U0001FA99 Spend {COST_BRANDED} Coins to Unlock",
                key="unlock_branded",
                use_container_width=True,
            ):
                auth.change_used(uid, COST_BRANDED, *redis)
                ss.unlocked_branded = True
                st.rerun()
        else:
            st.button(
                f"\U0001FA99 Need {COST_BRANDED - left:,} more Coins",
                disabled=True,
                key="need_branded",
                use_container_width=True,
            )

    with d2:
        st.markdown("#### \u2728 Clean PDF (No Branding)")
        st.caption(f"No watermark or sponsor footer. Costs \U0001FA99 **{COST_CLEAN} Coins** (\u20b9{pack_price(COST_CLEAN)}).")
        if ss.get("unlocked_clean"):
            st.download_button(
                "\u2b07\ufe0f Download Clean PDF",
                ss.clean,
                "calendar_clean.pdf",
                "application/pdf",
                use_container_width=True,
                key="dl_clean_pdf",
            )
        elif left >= COST_CLEAN:
            if st.button(
                f"\U0001FA99 Spend {COST_CLEAN} Coins to Unlock",
                key="unlock_clean",
                use_container_width=True,
            ):
                auth.change_used(uid, COST_CLEAN, *redis)
                ss.unlocked_clean = True
                ss.clean = build_pdf(**ss.cal, watermark=False)
                st.rerun()
        else:
            st.button(
                f"\U0001FA99 Need {COST_CLEAN - left:,} more Coins",
                disabled=True,
                key="need_clean",
                use_container_width=True,
            )

    st.markdown("---")
    st.subheader("\U0001F4B3 Buy Coins")
    st.caption(
        f"Coins never expire. 100 Coins = \u20b9{CREDIT_INR_BASE}. "
        f"Use Coins to unlock Standard or Clean PDF downloads."
    )

    PACK_NAMES = {
        100: "Starter Pack",
        300: "Standard Pack",
        600: "Family Pack",
        1200: "Value Pack",
    }

    pack = st.selectbox(
        "Choose a Coin Pack",
        PACKS,
        format_func=lambda q: f"\U0001FA99 {q:,} Coins ({PACK_NAMES.get(q, 'Pack')}) \u2014 \u20b9{pack_price(q)}",
        key="credit_pack",
    )
    amount = pack_price(pack)
    rk, rs = secret("RAZORPAY_KEY_ID"), secret("RAZORPAY_KEY_SECRET")
    if not (rk and rs):
        st.caption("Online payments are not configured yet.")
    else:
        if st.button(f"\U0001FA99 Buy {pack:,} Coins for \u20b9{amount}", key="buy_link_btn", use_container_width=True):
            ss.buy = payments.create_link(rk, rs, amount)
            ss.buy_qty = pack
        if "buy" in ss:
            st.link_button(
                f"\U0001FA99 Pay \u20b9{pack_price(ss.buy_qty)} for {ss.buy_qty:,} Coins",
                ss.buy[1],
                use_container_width=True,
            )
            if st.button("I have paid", key="buy_paid_btn", use_container_width=True):
                if payments.is_paid(rk, rs, ss.buy[0]):
                    qty = ss.buy_qty
                    auth.change_used(uid, -qty, *redis)
                    ss.pop("buy", None)
                    ss.pop("buy_qty", None)
                    st.success(f"\U0001F389 Added \U0001FA99 {qty:,} Coins to your wallet!")
                    st.rerun()
                else:
                    st.warning("Payment not received yet. Please try again shortly.")
    st.stop()

