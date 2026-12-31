import requests

API = "https://api.razorpay.com/v1/payment_links"

def create_link(key, secret, rupees):
    r = requests.post(API, auth=(key, secret), timeout=20, json={
        "amount": rupees * 100, "currency": "INR",
        "description": "Calendar PDF without watermark"})
    r.raise_for_status()
    return r.json()["id"], r.json()["short_url"]

def is_paid(key, secret, link_id):
    r = requests.get(f"{API}/{link_id}", auth=(key, secret), timeout=20)
    r.raise_for_status()
    return r.json().get("status") == "paid"
