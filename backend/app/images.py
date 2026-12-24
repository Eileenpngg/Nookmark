"""Check an uploaded screenshot and turn it into a small, clean JPEG.

Defences:
- Size cap on the upload itself.
- Only PNG, JPEG and WebP, judged by the file's real content, not its name.
- Pixel cap checked from the header before decoding: a tiny file can claim a
  huge size and expand to gigabytes in memory ("image bomb").
- Re-encoding drops metadata such as GPS location (EXIF) and anything hidden in the file.
"""

import io

from PIL import Image

MAX_UPLOAD_BYTES = 5_000_000
MAX_PIXELS = 40_000_000  # e.g. 8000 x 5000
MAX_SIDE = 1280  # the model doesn't need more; smaller is faster to send
ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP"}


class InvalidImage(ValueError):
    """The upload is not an image we accept. The message is safe to show the user."""


def prepare_image(data: bytes) -> bytes:
    if len(data) > MAX_UPLOAD_BYTES:
        raise InvalidImage("Image is too large (max 5 MB)")
    try:
        with Image.open(io.BytesIO(data)) as img:  # reads the header only
            if img.format not in ALLOWED_FORMATS:
                raise InvalidImage("Image must be PNG, JPEG or WebP")
            width, height = img.size
            if width * height > MAX_PIXELS:
                raise InvalidImage("Image dimensions are too large")
            img.load()  # decode now that the size is known to be safe
            clean = img.convert("RGB")
    except InvalidImage:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as err:
        raise InvalidImage("File is not a readable image") from err

    clean.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    clean.save(out, format="JPEG", quality=85)
    return out.getvalue()


def open_jpeg(jpeg: bytes) -> Image.Image:
    """Open a JPEG that prepare_image already checked and made."""
    with Image.open(io.BytesIO(jpeg)) as img:
        return img.convert("RGB")
