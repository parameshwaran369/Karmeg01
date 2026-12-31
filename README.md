# AI Custom Calendar Studio

## Run on Windows (PowerShell)
    py -m venv .venv
    .\.venv\Scripts\python -m pip install -r requirements.txt
    .\.venv\Scripts\python -m streamlit run app.py

## Secrets: create .streamlit/secrets.toml (never upload it to GitHub)
    GEMINI_API_KEY = "..."
    BRAND_NAME = "Your Brand"
    RAZORPAY_KEY_ID = "rzp_test_..."
    RAZORPAY_KEY_SECRET = "..."
    PRICE_INR = 99

## Sign-in secrets (add above any [section])
    PHONE_HASH_SALT = "a long random string"
    SMTP_HOST = "smtp.gmail.com"
    SMTP_PORT = 587
    SMTP_USER = "you@gmail.com"
    SMTP_PASSWORD = "Gmail app password"
    UPSTASH_REDIS_REST_URL = "..."
    UPSTASH_REDIS_REST_TOKEN = "..."

Optional Google button (put these last):

    [auth]
    redirect_uri = "https://YOUR-APP.streamlit.app/oauth2callback"
    cookie_secret = "another long random string"
    [auth.google]
    client_id = "..."
    client_secret = "..."
    server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

Put your logo beside app.py as logo.png.

## Streamlit Community Cloud
Push this folder to GitHub, create an app at share.streamlit.io with app.py as
the entry file, and paste the secrets into the app's Secrets box.
