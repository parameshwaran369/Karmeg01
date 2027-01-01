import io
from PIL import Image, ImageOps

MAX_BYTES = 50 * 1024 * 1024

def _jpeg(img, side, quality):
    copy = img.copy()
    copy.thumbnail((side, side))
    out = io.BytesIO()
    copy.save(out, "JPEG", quality=quality)  # no EXIF/GPS written
    return out.getvalue()

def sanitize(file):
    """Returns (print_bytes, thumb_bytes). Never writes to disk."""
    if file.size > MAX_BYTES:
        raise ValueError(f"{file.name} is over 50 MB")
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(file.getvalue())))
        img = img.convert("RGB")
    except Exception:
        raise ValueError(f"{file.name} is not a readable photo")
    return _jpeg(img, 1800, 92), _jpeg(img, 384, 82)