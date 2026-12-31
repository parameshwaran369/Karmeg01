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
.hero a{background:linear-gradient(#FFE29A,#F5A93F);color:#0A1B2A!important;
 padding:15px 34px;border-radius:999px;font-weight:700;text-decoration:none;
 box-shadow:0 8px 18px #0007}
.stButton button,.stDownloadButton button,.stLinkButton a,.stFormSubmitButton button{
 width:100%;min-height:50px;border-radius:999px;border:0;
 background:linear-gradient(#FFE29A,#F5A93F)}
.stButton button *,.stDownloadButton button *,.stLinkButton a *,
.stFormSubmitButton button *{color:#0A1B2A!important;font-weight:700}
input,textarea{font-size:16px!important}
</style>
<div class="hero"><b>HAPPY<br>NEW YEAR<br>2027</b>
<a href="#start">GET MY CALENDAR</a></div><div id="start"></div>""", unsafe_allow_html=True)

def secret(name, default=""):
    try:
        return st.secrets.get(name, default)
    except FileNotFoundError:
        return default

ss = st.session_state
ss.setdefault("specials", {})
BRAND = secret("BRAND_NAME", "Your Brand Name")
MONTHS = list(calendar.month_name)[1:]

def sign_out():
    google = getattr(st.user, "is_logged_in", False)
    st.session_state.clear()
    if google:
        st.logout()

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

def render():
    """Free (branded) PDF plus phone previews. Any change resets payment."""
    ss.free = build_pdf(**ss.cal, brand=BRAND, watermark=True)
    with pymupdf.open(stream=ss.free, filetype="pdf") as doc:
        ss.previews = [p.get_pixmap(dpi=70).tobytes("png") for p in doc]
    for key in ("paid", "link", "clean"):
        ss.pop(key, None)

st.subheader("1. Your calendar")
mode = st.radio("How do you want to make it?", ["Quick AI calendar", "Choose photos by month"])
if "next_theme" in ss:
    ss.theme = ss.pop("next_theme")
theme = st.selectbox("Theme", list(THEMES), key="theme")
country = st.selectbox("Holidays for", list(COUNTRIES))
year = st.selectbox("Year", [2027, 2028])
size = st.selectbox("Print size", ["A4", "A3"])

st.subheader("2. Important dates")
d = st.date_input("Date", date(year, 1, 1), date(year, 1, 1), date(year, 12, 31),
                  key=f"d{year}")
label = st.text_input("Occasion", placeholder="Amma's birthday", max_chars=30)
color = st.color_picker("Highlight colour", "#E91E63")
if st.button("Add date") and label.strip():
    ss.specials[d] = (label.strip(), color)
for day, (text, hexc) in sorted(ss.specials.items()):
    a, b = st.columns([4, 1])
    a.color_picker(f"{day:%d %b %Y}: {text}", hexc, disabled=True, key=f"c{day}{hexc}")
    if b.button("✕", key=f"x{day}", help="Remove"):
        del ss.specials[day]
        st.rerun()
with st.expander(f"{country} holidays in {year}"):
    for day, name in sorted(get_holidays(country, year).items()):
        st.write(f"{day:%d %b}: {name}")

st.subheader("3. Photos")
st.caption("Location data is removed. Small copies are sent to Google's AI for captions.")
TYPES = ["jpg", "jpeg", "png", "webp"]
with st.form("photos", clear_on_submit=True):
    if mode == "Quick AI calendar":
        files = st.file_uploader("Upload 1 to 60 photos, up to 50 MB each", TYPES, accept_multiple_files=True)
    else:
        by_month = []
        for name in MONTHS:
            with st.expander(name):
                by_month.append(st.file_uploader(
                    f"Up to 5 photos for {name}", TYPES,
                    accept_multiple_files=True, key=name))
    note = st.text_input("Caption style (optional)", placeholder="Family, cheerful")
    go = st.form_submit_button("Create my calendar")

if go:
    spent = done = False
    try:
        key, model = secret("GEMINI_API_KEY"), secret("GEMINI_MODEL", "gemini-3.5-flash-lite")
        with st.spinner("Making your calendar..."):
            spent = True
            if auth.change_used(uid, 1, *redis) > auth.FREE:
                raise ValueError("You have used all 3 free calendars.")
            if mode == "Quick AI calendar":
                if not 1 <= len(files) <= 60:
                    raise ValueError("Please upload 1 to 60 photos.")
                clean = [sanitize(f) for f in files]
                order, captions, ai = plan([t for _, t in clean], key, model, True, note)
                pics = [clean[i][0] for i in order]
                months = ([pics[i::12] for i in range(12)] if len(pics) >= 12
                          else [[pics[i % len(pics)]] for i in range(12)])
            else:
                if any(len(f) > 5 for f in by_month) or not 1 <= sum(map(len, by_month)) <= 60:
                    raise ValueError("Add at least one photo, and at most 5 per month and 60 in total.")
                clean = [[sanitize(f) for f in fs] for fs in by_month]
                months = [[p for p, _ in m] for m in clean]
                thumbs = [m[0][1] for m in clean if m]
                _, found, ai = plan(thumbs, key, model, False, note)
                it = iter(found)
                captions = [next(it) if m else "" for m in months]
            ss.cal = dict(months=months, captions=list(captions), year=year,
                          country=country, theme=theme, size=size,
                          specials=dict(ss.specials), fit=[False] * 12)
            render()
            done = True
    except ValueError as e:
        st.error(str(e))
    except auth.requests.RequestException:
        st.error("Could not check your free credits. Please try again.")
    finally:
        if spent and not done:  # nothing was made, so give the credit back
            auth.change_used(uid, -1, *redis)
    if done:
        st.session_state.flash = not ai
        st.rerun()

if ss.pop("flash", False):
    st.info("AI was unavailable, so standard captions were used.")

if "cal" in ss:
    st.subheader("4. Preview and download")
    i = MONTHS.index(st.selectbox("Month", MONTHS))
    st.image(ss.previews[i], use_container_width=True)
    caption = st.text_input("Caption", ss.cal["captions"][i], key=f"cap{i}", max_chars=45)
    whole = st.checkbox("Fit full photo (no cropping)", ss.cal["fit"][i], key=f"fit{i}")
    if st.button("Apply changes"):
        ss.cal["fit"][i] = whole
        ss.cal["captions"][i] = caption
        ss.cal.update(theme=theme, country=country, size=size,
                      specials=dict(ss.specials))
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
                ss.cal["theme"] = ss.next_theme = new.theme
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
