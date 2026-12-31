import random
from pydantic import BaseModel

DEFAULTS = ["New beginnings", "Made with love", "Blooming days", "Sunny smiles",
            "Summer stories", "Little joys", "Rainy day magic", "Together always",
            "Golden moments", "Festive lights", "Grateful hearts", "A year to remember"]

class Plan(BaseModel):
    order: list[int]
    captions: list[str]

def plan(thumbs, api_key, model, sort=True, note=""):
    """Returns (photo_order, 12_captions, used_ai)."""
    order = list(range(len(thumbs)))
    random.shuffle(order)
    if not api_key:
        return order, DEFAULTS, False
    try:
        from google import genai
        from google.genai import types
        parts = []
        for i, t in enumerate(thumbs):
            parts += [f"Photo {i}:", types.Part.from_bytes(data=t, mime_type="image/jpeg")]
        task = ("Order these photo numbers so they suit January to December seasonally. "
                if sort else "The photos are already in January to December order. ")
        parts.append(task + "Write 12 warm captions, one per month, under 6 words, "
                     f"plain English, no emojis. User wishes: {note}")
        with genai.Client(api_key=api_key) as client:
            res = client.models.generate_content(
                model=model, contents=parts,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json", response_schema=Plan))
        p = res.parsed
        if sorted(p.order) == list(range(len(thumbs))):
            order = p.order
        return order, (p.captions + DEFAULTS[len(p.captions):])[:12], True
    except Exception:
        return order, DEFAULTS, False

class Edit(BaseModel):
    captions: list[str]
    theme: str
    fit_months: list[int]

def revise(captions, theme, themes, request, api_key, model):
    from google import genai
    from google.genai import types
    prompt = (f"Calendar captions Jan-Dec: {captions}. Theme: {theme}. Themes: {themes}. "
              f"Change request: {request}. Return 12 captions (plain English, under 6 words), "
              "one theme from the list, and month numbers (1-12) whose photos must be shown "
              "uncropped. Keep anything not asked about.")
    with genai.Client(api_key=api_key) as client:
        return client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json", response_schema=Edit)).parsed
