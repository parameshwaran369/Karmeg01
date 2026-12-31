import calendar
from datetime import date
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
.hero{min-height:68vh;border-radius:22px;display:flex;flex-direction:column;
 align-items:center;justify-content:center;gap:28px;text-align:center;
 background:radial-gradient(circle at 12% 9%,#E5A93C 0 7px,transparent 8px),
 radial-gradient(circle at 85% 88%,#FFC65C 0 6px,transparent 7px),
 radial-gradient(circle at 22% 93%,#E5A93C 0 4px,transparent 5px),
 radial-gradient(circle at 70% 7%,#FFD97A 0 4px,transparent 5px),
 linear-gradient(150deg,#FBE0A0 0%,#C9A368 25%,#57503F 62%,#262A33 100%)}
.hero b{font:900 clamp(36px,11vw,58px)/1.3 Roboto,sans-serif;color:#FFD27A;
 text-shadow:0 3px 10px #0008}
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
TRENDING = [
    "Warm Autumn", "Minimal Nordic", "Golden Hour", "Ocean Breeze",
    "Botanical Green", "Pastel Dreams", "Midnight Blue", "Vintage Sepia",
    "Earth Tones", "Festive Gold", "Soft Watercolor", "Bold Geometric",
]

def sign_out():
    google = getattr(st.user, "is_logged_in", False)
    st.session_state.clear()
    if google:
        st.logout()

# ---------- Auth gate ----------
email = ""
if getattr(st.user, "is_logged_in", False):
    if st.user.get("email_verified"):
        email = st.user.email
else:
    email = ss.get("email", "")

if not email:
    st.subheader("Welcome. Sign in to get 3 free calendars")
    if secret("auth") and st.button("Sign in with Google"):
        st.login("google")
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
    st.stop()

salt = secret("PHONE_HASH_SALT")
if not salt:
    st.error("Add PHONE_HASH_SALT to the app secrets.")
    st.stop()
uid = auth.user_id(email, salt)
redis = (secret("UPSTASH_REDIS_REST_URL"), secret("UPSTASH_REDIS_REST_TOKEN"))
try:
    left = max(0, auth.FREE - auth.change_used(uid, 0, *redis))
except auth.requests.RequestException:
    st.error("Could not check your free credits. Please try again.")
    st.stop()
st.write(f"✅ {email}: {left} of {auth.FREE} free calendars left")
if st.button("Sign out"):
    sign_out()
    st.rerun()

# ---------- Helpers ----------
def go(step):
    ss.step = step
    st.rerun()

def render():
    ss.free = build_pdf(**ss.cal, brand=BRAND, watermark=True)
    with pymupdf.open(stream=ss.free, filetype="pdf") as doc:
        ss.previews = [p.get_pixmap(dpi=70).tobytes("png") for p in doc]
    for key in ("paid", "link", "clean"):
        ss.pop(key, None)

def closest_theme(typed, fallback):
    """Map free-text theme to the closest key in THEMES."""
    typed = (typed or "").strip()
    if not typed:
        return fallback
    low = typed.lower()
    for t in THEMES:
        if t.lower() in low or low in t.lower():
            return t
    try:
        new = revise([], fallback, list(THEMES),
                     f"Pick the single closest theme to: {typed}",
                     secret("GEMINI_API_KEY"),
                     secret("GEMINI_MODEL", "gemini-3.5-flash-lite"))
        if new.theme in THEMES:
            return new.theme
    except Exception:
        pass
    return fallback

def create_calendar(theme_key):
    note = ss.get("note", "")
    key, model = secret("GEMINI_API_KEY"), secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
    spent = done = False
    try:
        spent = True
        if auth.change_used(uid, 1, *redis) > auth.FREE:
            raise ValueError("You have used all 3 free calendars.")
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
        render()
        done = True
    except ValueError as e:
        st.error(str(e))
    except auth.requests.RequestException:
        st.error("Could not check your free credits. Please try again.")
    finally:
        if spent and not done:
            auth.change_used(uid, -1, *redis)
    if done:
        ss.flash = not ai
        go("preview")

STEPS = {"hero": 0, "photos": 1, "style": 2, "dates": 3, "preview": 4}

# ---------- Step 0: Hero ----------
if ss.step == "hero":
    st.markdown("""<div class="hero"><b>HAPPY<br>NEW YEAR<br>2027</b></div>""",
                unsafe_allow_html=True)
    if st.button("GET MY CALENDAR"):
        go("photos")
    st.stop()

st.progress(STEPS.get(ss.step, 0) / 4)

# ---------- Step 1: Photos ----------
if ss.step == "photos":
    st.subheader("1. Photos")
    st.caption("Location data is removed. Small copies are sent to Google's AI for captions.")
    pmode = st.radio("How do you want to add photos?",
                     ["Direct upload", "Month-wise upload"], key="pmode")
    uploads = []
    by_month = []
    if pmode == "Direct upload":
        uploads = st.file_uploader("Upload 1 to 60 photos, up to 50 MB each", TYPES,
                                   accept_multiple_files=True, key="direct_files") or []
    else:
        for name in MONTHS:
            with st.expander(name):
                by_month.append(st.file_uploader(
                    f"Up to 5 photos for {name}", TYPES,
                    accept_multiple_files=True, key=f"m_{name}") or [])

    colb, colc = st.columns(2)
    if colb.button("← Back"):
        go("hero")
    if colc.button("Continue →"):
        try:
            if pmode == "Direct upload":
                if not 1 <= len(uploads) <= 60:
                    raise ValueError("Please upload 1 to 60 photos.")
                ss.photo_mode = "direct"
                ss.photos = [sanitize(f) for f in uploads]
            else:
                total = sum(len(m) for m in by_month)
                if any(len(m) > 5 for m in by_month) or not 1 <= total <= 60:
                    raise ValueError("Add at least one photo, at most 5 per month and 60 in total.")
                ss.photo_mode = "month"
                ss.photos = [[sanitize(f) for f in m] for m in by_month]
            go("style")
        except ValueError as e:
            st.error(str(e))
        except Exception:
            st.error("Could not read those photos. Please try again.")
    st.stop()

# ---------- Step 2: Style ----------
if ss.step == "style":
    st.subheader("2. Style & opinion")
    choice = st.radio("How do you want the look?",
                      ["Choose from list", "Describe my own", "Trending pick"],
                      key="style_choice")
    picked, typed = None, ""
    if choice == "Choose from list":
        picked = st.selectbox("Theme", list(THEMES))
    elif choice == "Describe my own":
        typed = st.text_input("Describe your theme",
                              placeholder="warm autumn, muted oranges, serif fonts")
    else:
        typed = st.selectbox("Trending themes", TRENDING)

    note = st.text_input("Caption style (optional)", placeholder="Family, cheerful")

    c1, c2, c3 = st.columns(3)
    year = c1.selectbox("Year", [2027, 2028], key="w_year")
    country = c2.selectbox("Holidays for", list(COUNTRIES), key="w_country")
    size = c3.selectbox("Print size", ["A4", "A3"], key="w_size")

    add_dates = st.checkbox("Add important dates (birthdays, anniversaries…)")

    colb, colc = st.columns(2)
    if colb.button("← Back"):
        go("photos")
    if colc.button("Continue →"):
        ss.year, ss.country, ss.size = year, country, size
        ss.typed_theme, ss.theme_pick, ss.note = typed, picked, note
        go("dates" if add_dates else "create")
    st.stop()

# ---------- Step 3: Important dates ----------
if ss.step == "dates":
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
    colb, colc = st.columns(2)
    if colb.button("← Back"):
        go("style")
    if colc.button("Create my calendar →"):
        go("create")
    st.stop()

# ---------- Create ----------
if ss.step == "create":
    fallback = ss.theme_pick or list(THEMES)[0]
    theme_key = closest_theme(ss.typed_theme, fallback)
    create_calendar(theme_key)
    st.stop()

# ---------- Step 4: Preview & download ----------
if ss.step == "preview":
    if ss.pop("flash", False):
        st.info("AI was unavailable, so standard captions were used.")

    st.subheader("4. Preview and download")
    if st.button("Start over"):
        for k in ("cal", "free", "previews", "photos", "photo_mode", "paid", "link", "clean"):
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

    st.download_button("Download free PDF", ss.free, "calendar_free.pdf", "application/pdf")
    rk, rs = secret("RAZORPAY_KEY_ID"), secret("RAZORPAY_KEY_SECRET")
    price = int(secret("PRICE_INR", 99))
    if ss.get("paid"):
        st.download_button("Download clean PDF", ss.clean, "calendar.pdf", "application/pdf")
    elif not (rk and rs):
        st.caption("Paid download is not set up yet.")
    else:
        st.write(f"Remove the branding for ₹{price}. Finish changes before paying.")
        try:
            if st.button("Get payment link"):
                ss.link = payments.create_link(rk, rs, price)
            if "link" in ss:
                st.link_button(f"Pay ₹{price}", ss.link[1])
                if st.button("I have paid"):
                    if payments.is_paid(rk, rs, ss.link[0]):
                        ss.clean = build_pdf(**ss.cal, watermark=False)
                        ss.paid = True
                        st.rerun()
                    st.warning("Payment not received yet. Try again shortly.")
        except payments.requests.RequestException:
            st.error("Could not reach the payment service. Please try again.")
    st.stop()