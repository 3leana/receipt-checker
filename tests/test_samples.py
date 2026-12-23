"""Every sample photo the page offers must exist and be a real JPEG or PNG."""
import re
from pathlib import Path

from images import sniff_media_type

STATIC = Path(__file__).parent.parent / "static"


def referenced_samples():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    paths = re.findall(r'"(/samples/[^"]+\.(?:jpg|png))"', page)
    tests = ["/samples/tests/" + name for name in re.findall(r'file: "([^"]+\.(?:jpg|png))"', page)]
    return paths + tests


def test_the_page_offers_the_expected_number_of_samples():
    found = referenced_samples()
    assert len([p for p in found if "/tests/" in p]) == 8
    assert len([p for p in found if "/tests/" not in p]) == 3


def test_every_sample_file_exists_and_is_a_real_image():
    for path in referenced_samples():
        file = STATIC / path.lstrip("/")
        assert file.exists(), path
        assert sniff_media_type(file.read_bytes()) is not None, path
        assert file.stat().st_size < 600_000, f"{path} is larger than it needs to be"