"""Run inside the isolated preview image with python - < check.py."""
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

from render import convert

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    source = root / "test.txt"
    source.write_text("Phase preview 42 MPa", encoding="utf-8")
    for suffix in ("doc", "docx", "pdf"):
        subprocess.run(["soffice", "--headless", "--convert-to", suffix, source], check=True,
                       env={"HOME": folder, "LANG": "C.UTF-8"}, cwd=folder, timeout=30)
        with tempfile.TemporaryDirectory() as job:
            result = convert(Path(job), suffix, source.with_suffix("." + suffix).read_bytes())
        with zipfile.ZipFile(BytesIO(result)) as z:
            assert z.namelist() == ["text", "1.jpg"]
            assert b"42 MPa" in z.read("text")
            assert z.read("1.jpg").startswith(b"\xff\xd8\xff")
        try:
            convert(root, suffix, b"invalid")
        except (ValueError, zipfile.BadZipFile):
            pass
        else:
            raise AssertionError(suffix)
        print(suffix, "OK")
