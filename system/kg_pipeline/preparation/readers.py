"""Read local files only. Preserve the physical order of pages and subtitle entries."""

import hashlib
from io import BytesIO
from pathlib import Path
import re

from PIL import Image
from pptx import Presentation
from pptx.oxml.ns import qn

STAMP = r"(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})"
TIMING = re.compile(STAMP + r"\s*-->\s*" + STAMP)


def milliseconds(fields):
    hours, minutes, seconds, fraction = map(int, fields)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + fraction


def read_srt(path: Path) -> tuple[list[dict], list[dict]]:
    raw = path.read_text(encoding="utf-8-sig").strip("\n")
    if not raw.strip():
        raise ValueError("empty subtitle file")
    entries, issues, seen = [], [], set()
    previous_id = 0
    for number, block in enumerate(re.split(r"\n(?:[ \t]*\n)+", raw), 1):
        lines = block.split("\n")
        location = {"block": number, "entry_id": lines[0].strip()}
        key = location["entry_id"]
        if not key.isdecimal() or int(key) < 1 or key in seen:
            issues.append(dict(location, kind="invalid_id"))
            continue
        seen.add(key)
        if int(key) != previous_id + 1:
            issues.append(dict(location, kind="sequence", previous=previous_id))
        previous_id = int(key)
        match = TIMING.fullmatch(lines[1].strip()) if len(lines) > 1 else None
        if not match:
            issues.append(dict(location, kind="bad_timestamp"))
            continue
        start = milliseconds(match.groups()[:4])
        end = milliseconds(match.groups()[4:])
        if end <= start:
            issues.append(dict(location, kind="reversed", start_ms=start, end_ms=end))
            continue
        if entries:
            last = entries[-1]["end_ms"]
            if start < last or start - last >= 120_000:
                issues.append(dict(location, kind="overlap" if start < last else "gap",
                                   previous_end_ms=last, start_ms=start, duration_ms=abs(start-last)))
        text = "\n".join(lines[2:])
        if not text.strip():
            issues.append(dict(location, kind="empty", start_ms=start, end_ms=end))
        entries.append(dict(entry_id=key, start_ms=start, end_ms=end, text=text))
    return entries, issues


def _image(slide, blip, cache):
    rid = blip.get(qn("r:embed"))
    if not rid:
        return {"status": "external_or_missing"}
    try:
        part = slide.part.related_part(rid)
        name = str(part.partname)
        if name not in cache:
            blob = part.blob
            result = dict(part=name, sha256=hashlib.sha256(blob).hexdigest())
            if name.lower().endswith((".wmf", ".emf", ".svg")):
                result.update(status="vector_unverified")
            else:
                with Image.open(BytesIO(blob)) as image:
                    image.load()
                    result.update(status="decoded", size=list(image.size))
            cache[name] = result
        return dict(cache[name], relationship=rid)
    except (KeyError, ValueError, OSError, Image.DecompressionBombError) as error:
        return dict(relationship=rid, status="failed", error=type(error).__name__)


def read_slides(path: Path) -> list[dict]:
    """Presentation order, not the numeric order of ZIP part names."""
    pages, cache = [], {}
    for number, slide in enumerate(Presentation(path).slides, 1):
        tree = slide.shapes._spTree
        paragraphs = []
        for paragraph in tree.iter(qn("a:p")):
            line = "".join("\n" if node.tag == qn("a:br") else node.text or ""
                           for node in paragraph.iter() if node.tag in (qn("a:t"), qn("a:br")))
            if line.strip():
                paragraphs.append(line)
        text = "\n".join(paragraphs)
        images = [_image(slide, node, cache) for node in tree.iter(qn("a:blip"))]
        unsupported = [n.tag.split("}")[-1] for n in tree.iter()
                       if isinstance(n.tag, str) and n.tag.split("}")[-1] in
                       {"oleObj", "chart", "relIds", "oMath", "videoFile", "audioFile"}]
        pages.append(dict(page_no=number, text=text, images=images, unsupported=unsupported,
                          groups=len(list(tree.iter(qn("p:grpSp")))),
                          state="text" if text else "image_only" if images else "no_text"))
    if not pages:
        raise ValueError("empty presentation")
    return pages
