"""Tests for the image redactor REST API server."""

import base64
from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import ExifTags, Image

from app import create_app


@pytest.fixture
def client():
    with patch("app.ImageRedactorEngine") as engine:
        # Return the image the engine was given, so the response shows it.
        engine.return_value.redact.side_effect = lambda image, *_, **__: image
        yield create_app().test_client()


@pytest.mark.parametrize("as_json", [False, True])
def test_given_exif_rotated_photo_then_engine_gets_it_upright(client, as_json):
    # The left half is black when the photo is viewed the right way up.
    upright = Image.new("RGB", (64, 32), "white")
    upright.paste("black", (0, 0, 32, 32))
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = 6  # Rotate by 90 degrees clockwise to view.
    photo = BytesIO()
    upright.transpose(Image.Transpose.ROTATE_90).save(photo, "JPEG", exif=exif)

    if as_json:
        image = base64.b64encode(photo.getvalue()).decode()
        response = client.post("/redact", json={"image": image})
        body = base64.b64decode(response.data)
    else:
        photo.seek(0)
        response = client.post("/redact", data={"image": (photo, "photo.jpg")})
        body = response.data

    assert response.status_code == 200
    result = Image.open(BytesIO(body))
    assert result.format == "JPEG"
    assert result.size == (64, 32)
    assert result.getpixel((8, 16))[0] < 50 < 200 < result.getpixel((56, 16))[0]


@pytest.mark.parametrize("image_format", ["PNG", "WEBP"])
def test_given_damaged_exif_then_image_is_still_redacted(client, image_format):
    photo = BytesIO()
    Image.new("RGB", (64, 32)).save(photo, image_format, exif=b"damaged")
    photo.seek(0)

    response = client.post("/redact", data={"image": (photo, "photo")})

    assert response.status_code == 200
    assert Image.open(BytesIO(response.data)).size == (64, 32)


def test_given_damaged_pixels_then_request_fails(client):
    photo = BytesIO()
    Image.linear_gradient("L").save(photo, "PNG")
    data = bytearray(photo.getvalue())
    data[data.index(b"IDAT") + 64] ^= 0xFF

    response = client.post("/redact", data={"image": (BytesIO(data), "photo.png")})

    assert response.status_code == 500
