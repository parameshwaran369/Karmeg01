import hashlib, hmac, secrets, smtplib, threading, time
from email.message import EmailMessage
import requests
import streamlit as st

FREE = 3

@st.cache_resource
def _mem():  # shared by all sessions; lost when the app restarts
    return {"used": {}, "otp": {}, "sends": [], "lock": threading.Lock()}

def normalise(email):
    user, _, domain = email.strip().lower().partition("@")
    user = user.split("+")[0]
    if domain in ("gmail.com", "googlemail.com"):
        user, domain = user.replace(".", ""), "gmail.com"
    return f"{user}@{domain}"

def user_id(email, salt):
    return hmac.new(salt.encode(), normalise(email).encode(), hashlib.sha256).hexdigest()

def _redis(url, token, *cmd):
    r = requests.post(url, json=list(cmd), timeout=10,
                      headers={"Authorization": f"Bearer {token}"})
    r.raise_for_status()
    return r.json()["result"]

def _db_url():
    try:
        return st.secrets.get("DATABASE_URL", "") or ""
    except Exception:
        return ""

def change_used(uid, step, url="", token=""):
    """Atomically adds step to credits.used. Uses Postgres if DATABASE_URL set, else memory."""
    db_url = _db_url()
    if db_url:
        import psycopg2
        conn = psycopg2.connect(db_url)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "insert into credits (uid, used) values (%s, %s) "
                    "on conflict (uid) do update set used = credits.used + %s "
                    "returning used",
                    (uid, step, step),
                )
                used = cur.fetchone()[0]
                conn.commit()
                return int(used)
        finally:
            conn.close()
    m = _mem()
    with m["lock"]:
        m["used"][uid] = m["used"].get(uid, 0) + step
        return m["used"][uid]

def send_otp(email, host, port, user, password, sender):
    m, key, now = _mem(), normalise(email), time.time()
    with m["lock"]:
        m["sends"] = [t for t in m["sends"] if now - t[0] < 3600]
        mine = [t for t, k in m["sends"] if k == key]
        if (mine and now - mine[-1] < 60) or len(mine) >= 5 or len(m["sends"]) >= 100:
            raise ValueError("Too many codes requested. Please wait and try again.")
        m["sends"].append((now, key))
    code = f"{secrets.randbelow(10**6):06d}"
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Your calendar sign-in code", sender, email
    msg.set_content(f"Your code is {code}. It expires in 10 minutes.")
    with smtplib.SMTP(host, port, timeout=20) as s:
        s.starttls()
        s.login(user, password)
        s.send_message(msg)
    m["otp"][key] = [hashlib.sha256(code.encode()).hexdigest(), now + 600, 5]

def check_otp(email, code):
    m, key = _mem(), normalise(email)
    with m["lock"]:
        item = m["otp"].get(key)
        if not item or time.time() > item[1] or item[2] <= 0:
            return False
        item[2] -= 1
        if hmac.compare_digest(item[0], hashlib.sha256(code.strip().encode()).hexdigest()):
            del m["otp"][key]
            return True
        return False
