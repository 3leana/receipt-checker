"""Build dist/receipt-checker.zip, the package to upload to AWS Lambda.

Run from the project folder:   python build_lambda.py

Lambda runs Linux, so the libraries are downloaded as Linux builds even when this runs on
Windows. The app code, the static pages and the test-suite data (answer keys and fake receipt
images) go in. The .env file and the tests are left out on purpose, so no key can end up in the zip.
"""
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
BUILD = ROOT / "build" / "lambda"
ZIP_PATH = ROOT / "dist" / "receipt-checker.zip"

PYTHON_VERSION = "3.13"        # must match the runtime chosen in the Lambda console
PLATFORM = "manylinux2014_x86_64"  # must match the architecture chosen there (x86_64)

CODE_FILES = ["app.py", "checks.py", "extract.py", "images.py", "limits.py",
              "pipeline.py", "scoring.py", "suite.py", "lambda_handler.py"]
CODE_DIRS = ["static"]
LIMIT_MB = 50  # Lambda's limit for a zip uploaded directly


def main():
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)

    subprocess.run(
        [sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements-lambda.txt"),
         "--target", str(BUILD), "--platform", PLATFORM, "--implementation", "cp",
         "--python-version", PYTHON_VERSION, "--only-binary=:all:", "--upgrade", "--quiet"],
        check=True,
    )

    # Tidy the libraries first. This removes test folders from inside them, so it must run before
    # our own folders are copied in (the page has a samples/tests folder that has to stay).
    for junk in list(BUILD.rglob("__pycache__")) + list(BUILD.rglob("tests")):
        shutil.rmtree(junk, ignore_errors=True)

    for name in CODE_FILES:
        shutil.copy2(ROOT / name, BUILD / name)
    for name in CODE_DIRS:
        shutil.copytree(ROOT / name, BUILD / name)
    # The suite reads the answer keys and receipt images. The scripts that generate them stay out.
    shutil.copytree(ROOT / "data", BUILD / "data",
                    ignore=shutil.ignore_patterns("generate_*.py", "__pycache__"))

    ZIP_PATH.parent.mkdir(exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(BUILD.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(BUILD).as_posix())

    names = zipfile.ZipFile(ZIP_PATH).namelist()
    assert not any(Path(n).name.startswith(".env") for n in names), "a .env file got into the zip"
    # Every picture the page points at must be in the zip, or its tile would show as broken.
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    wanted = {"static" + m for m in re.findall(r'path:\s*"(/samples/[^"]+)"', page)}
    missing = sorted(wanted - set(names))
    assert wanted, "found no sample pictures in static/index.html, so the check did not run"
    assert not missing, f"sample pictures missing from the zip: {missing}"
    size_mb = ZIP_PATH.stat().st_size / 1_000_000
    print(f"Built {ZIP_PATH.relative_to(ROOT)}: {len(names)} files, {size_mb:.1f} MB (limit {LIMIT_MB} MB)")
    if size_mb > LIMIT_MB:
        sys.exit("Too big to upload directly.")


if __name__ == "__main__":
    main()