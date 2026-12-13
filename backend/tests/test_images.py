import io

import pytest
from PIL import Image

from app import images
from app.images import InvalidImage, prepare_image


def image_bytes(fmt="PNG", size=(400, 300), **save_args) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, "green").save(buf, format=fmt, **save_args)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_accepted_formats_become_jpeg(fmt):
    out = prepare_image(image_bytes(fmt))

    assert Image.open(io.BytesIO(out)).format == "JPEG"


def test_large_image_is_shrunk():
    out = Image.open(io.BytesIO(prepare_image(image_bytes(size=(4000, 2000)))))

    assert max(out.size) == images.MAX_SIDE


def test_metadata_is_stripped():
    exif = Image.Exif()
    exif[0x010F] = "SecretCameraMaker"  # EXIF "Make" tag; GPS works the same way
    data = image_bytes("JPEG", exif=exif.tobytes())

    out = prepare_image(data)

    assert b"SecretCameraMaker" in data
    assert b"SecretCameraMaker" not in out


def test_rejects_non_image():
    with pytest.raises(InvalidImage, match="not a readable image"):
        prepare_image(b"<?php echo 'hi'; ?>")


def test_rejects_other_formats_even_if_valid_images():
    with pytest.raises(InvalidImage, match="PNG, JPEG or WebP"):
        prepare_image(image_bytes("GIF"))


def test_rejects_oversized_upload(monkeypatch):
    monkeypatch.setattr(images, "MAX_UPLOAD_BYTES", 100)

    with pytest.raises(InvalidImage, match="too large"):
        prepare_image(image_bytes())


def test_rejects_image_bomb_before_decoding(monkeypatch):
    # Small file, but its header claims more pixels than we allow.
    monkeypatch.setattr(images, "MAX_PIXELS", 1000)

    with pytest.raises(InvalidImage, match="dimensions"):
        prepare_image(image_bytes(size=(100, 100)))


def test_rejects_truncated_image():
    with pytest.raises(InvalidImage):
        prepare_image(image_bytes("PNG")[:60])
