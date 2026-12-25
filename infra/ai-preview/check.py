"""Run inside the isolated preview image with python - < check.py."""
import json
import subprocess
import tempfile
import zipfile
from base64 import b64decode
from io import BytesIO
from pathlib import Path

from render import Refused, contents, convert, convert_slides, extract, widen_slide

SLIDES = """<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" office:version="1.3"><office:body><office:presentation>%s
 </office:presentation></office:body></office:document-content>""" % "".join(
    f'<draw:page draw:name="{n}"><draw:frame svg:x="2cm" svg:y="2cm" svg:width="20cm" svg:height="4cm"><draw:text-box>'
    f"<text:p>{line}</text:p></draw:text-box></draw:frame></draw:page>" for n, line in enumerate(("► 焊缝应力 42 MPa", "研究成果"), 1))
# 01_周报/a.pptx and 01_周报/b.txt in one folder, solid; the third has encrypted names too. Made with rar 6.24.
RAR4 = "UmFyIRoHADvQcwgADQAAAAAAAAA0vnSAkl0AFgAAAAwAAAADUH7EKn0qmF0dMzgApIEAADIwMjYxMjI0XzE2V1/nlLJcMDFf5ZGo5oqlXGEucHB0eAB10AsyXDAKMV9oVKViAFxhLnAAcHR4ALB2OoM8SL7IsqZ9i4dSTRIH8P/a6CPoac6AmgF0kJJbAAEAAAABAAAAA4MW3Ix9KphdHTM2AKSBAAAyMDI2MTIyNF8xNldf55SyXDAxX+WRqOaKpVxiLnR4dAB10AsyXDAKMV9oVKViAFxiLnQAeHQAsHY6g3ELNXTwkk0AAAAAAAAAAAADAAAAAH0qmF0UMCgA7UEAADIwMjYxMjI0XzE2V1/nlLJcMDFf5ZGo5oqlAHXQCzJcMAoxX2hUpWIAsHY6g/njdPCSOgAAAAAAAAAAAAMAAAAAfSqYXRQwFQDtQQAAMjAyNjEyMjRfMTZXX+eUsgB10AsyALB2OoPEPXsAQAcA"
RAR5 = "UmFyIRoHAQAgtvoRCgEFBgQFAQGAgAAxZlhhPwIDC5gABIwApIMCUH7EKoAbASEyMDI2MTIyNF8xNldf55SyLzAxX+WRqOaKpS9hLnBwdHgKAxP+Gy1rNdZCM8WKFfEi+yLKmfYuHUkUCB///ltwQuDzyAZlq0c+AgMLhAAEgQCkgwKDFtyMwBsBIDIwMjYxMjI0XzE2V1/nlLIvMDFf5ZGo5oqlL2IudHh0CgMT/hstazXWQjNCGQGgMr5kZDYCAwsABQDtgwEAAAAAwAABGjIwMjYxMjI0XzE2V1/nlLIvMDFf5ZGo5oqlCgMT/hstazXWQjOsIZu0LAIDCwAFAO2DAQAAAADAAAEQMjAyNjEyMjRfMTZXX+eUsgoDE/4bLWs11kIzHXdWUQMFBAA="
HIDDEN = "UmFyIRoHAQASvGilIQQAAAEPq+LIs7TZ3xwp/4Y8+M4FSiHk4Kime9aD2RCYmxEVkIjaWnd+/WzC3ti+1BjcFLQo6AXmj7HrIl3Ff8dOSkb550B519P7vS5dAe58kBQg2fJFyOfg5hM4CENuwn/IFkqVqe6FGx51/WbgMjYHO7/WUqNk0TK69Q2jC0VabeB6GoL/OWIuGCmxVX87sz1O86eX5//WqneJfC08pUDjSFG54Se6BFeDZ43O5kCiloRey8H9AN3DBIqSrFcvT7akBRGKq54z2BhSnpDDNuZHBHxe3K6TCJ9jTmNDWKLHOx6BTpDNAzViLAHVkrQhEzl94+olsX0dkkiUacR5kTP/FXTD1JO3LrTVY1dEjI++ACp/6s6kIfoNts63A9Lv1boXoILMAs2vaC1/bLWwWeCW9iZMRCmD50fF6SLtZPeAIFTmoHqv0iwQqNUa6USnRCzyhNYxxQxAqGcRYO++c8OO66SKDL8QG8DUypeH4LOQnSepG/hgn3KTtf5x5+/1cyFmXnW1NhnyqbUaQTmDz4kWVnq4KJ1qGs9YTMEAOq5IVqs+pqyp8u7Zcc350+QlVhY4oBbZz6M84pdcZ9KuGP1CEwftey2Gvij/Zs4kKUKSqS0TdHrdUYD3v089fprqOsiwLjJlJ6CFZI4EJKY3KJ3drL159/QMwKsR+ln2XVvOo8yxCfMhsmLWDvzao1XUrRxYTfSooQtvSVD3BEp4dtaVAOGeNw2eYsKTDp8o7NsVE0MbYs3y00/2lC3co8RmgN3nVBfFwnynGB8C+Fi7M8wD"
TITLE = """<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="500000" cy="9"/>
 </a:xfrm></p:spPr><p:txBody><a:bodyPr wrap="%s"/><a:p><a:r><a:t>本周工作</a:t></a:r></a:p></p:txBody></p:sp></p:sld>"""
DECK = "20261224_16W_甲/01_周报/a.pptx"


def refused(package, reason):
    try:
        contents(package)
    except Refused as exc:
        assert str(exc) == reason, (package.name, str(exc))
    else:
        raise AssertionError(package.name)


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

    source, kind = root / "slides.odp", "application/vnd.oasis.opendocument.presentation"
    with zipfile.ZipFile(source, "w") as z:
        z.writestr("mimetype", kind)
        z.writestr("content.xml", SLIDES)
        z.writestr("META-INF/manifest.xml", '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
                   f'<manifest:file-entry manifest:full-path="/" manifest:media-type="{kind}"/>'
                   '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
    for suffix in ("pptx", "ppt"):
        subprocess.run(["soffice", "--headless", "--convert-to", suffix, source], check=True,
                       env={"HOME": folder, "LANG": "C.UTF-8"}, cwd=folder, timeout=60)
        with tempfile.TemporaryDirectory() as job:
            result = convert_slides(Path(job), suffix, source.with_suffix("." + suffix).read_bytes())
        with zipfile.ZipFile(BytesIO(result)) as z:
            assert z.namelist() == ["info", "0.jpg", "1.jpg", "2.jpg"]
            assert json.loads(z.read("info")) == {"slides": 2, "topics": ["焊缝应力 42 MPa"]}, z.read("info").decode()
            assert all(z.read(name).startswith(b"\xff\xd8\xff") for name in z.namelist()[1:])
            small = z.read("0.jpg")
            height = int.from_bytes(small[(at := small.index(b"\xff\xc0") + 5):at + 2], "big")
            assert height == 318, height  # a result was found: its section title is cut off
        print(suffix, "OK")
    assert b'cx="500000"' not in widen_slide((TITLE % "none").encode())
    assert b'cx="500000"' in widen_slide((TITLE % "square").encode())
    print("titles OK")
    for family in ("微软雅黑:bold", "Microsoft YaHei:bold", "SimHei", "宋体"):
        font = subprocess.run(["fc-match", family, "file"], check=True, capture_output=True, text=True).stdout
        assert "Noto" in font and ("Bold" in font) == ("bold" in family), (family, font)
    print("fonts OK")

    # 7-Zip can write a 7z but not a rar.
    path = root / DECK
    path.parent.mkdir(parents=True)
    path.write_bytes(b"PK test deck")
    (path.parent / "b.txt").write_bytes(b"x")
    pack = ["7zz", "a", "-bso0", "-ms=on"]
    subprocess.run([*pack, "whole.7z", DECK.split("/")[0]], check=True, cwd=root)
    subprocess.run([*pack, "-psecret", "-mhe=on", "hidden.7z", DECK.split("/")[0]], check=True, cwd=root)
    subprocess.run([*pack, "-psecret", "locked.7z", DECK.split("/")[0]], check=True, cwd=root)
    subprocess.run([*pack, "-v100b", "parts.7z", DECK.split("/")[0]], check=True, cwd=root)
    for name, data in (("four.rar", RAR4), ("five.rar", RAR5), ("hidden.rar", HIDDEN)):
        (root / name).write_bytes(b64decode(data))
    for name in ("whole.7z", "four.rar", "five.rar"):
        found = contents(root / name)
        assert sorted(f[:2] for f in found) == [[DECK, 12], [DECK.replace("a.pptx", "b.txt"), 1]], (name, found)
        assert extract(root / name, DECK) == b"PK test deck", name
        print(name, "OK")
    for name in ("hidden.7z", "locked.7z", "hidden.rar"):
        refused(root / name, "encrypted")
    refused(root / "parts.7z.001", "broken")
    refused(source, "format")
    print("refused OK")
