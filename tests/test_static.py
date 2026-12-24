"""Every picture the page points at must exist, or its tile shows as a broken image."""
import re
from pathlib import Path

STATIC = Path(__file__).parent.parent / "static"


def test_every_sample_picture_in_the_page_exists():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    paths = re.findall(r'path:\s*"(/samples/[^"]+)"', page)
    assert len(paths) == 11
    missing = [p for p in paths if not (STATIC / p.lstrip("/")).is_file()]
    assert not missing, missing