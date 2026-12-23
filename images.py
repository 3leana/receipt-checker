"""Checks for uploaded photos. Nothing here stores a file.

The browser shrinks every photo before sending it, but the server never trusts that.
It checks the count, the size and the real file type from the first bytes, not the name.
"""
import base64
import binascii

MAX_IMAGES = 5
MAX_IMAGE_BYTES = 3_000_000
# Base64 text is about 4/3 the size of the bytes. This lets the server refuse a huge
# string before it decodes it.
MAX_IMAGE_CHARS = MAX_IMAGE_BYTES * 4 // 3 + 16


def sniff_media_type(data):
    """Return the image type from the first bytes of the file, or None if it is not JPEG or PNG."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def decode_image(b64_text):
    """Turn one base64 string into {"image": bytes, "media_type": str}. Raises ValueError if unusable."""
    if len(b64_text) > MAX_IMAGE_CHARS:
        raise ValueError("A photo is too large.")
    try:
        data = base64.b64decode(b64_text, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("A photo could not be read.")
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("A photo is empty or too large.")
    media_type = sniff_media_type(data)
    if media_type is None:
        raise ValueError("Only JPG and PNG photos are accepted.")
    return {"image": data, "media_type": media_type}