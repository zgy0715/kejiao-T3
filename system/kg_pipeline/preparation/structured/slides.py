"""Parse a slide package in presentation order, retaining auditable XML locations."""

from hashlib import sha256
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from ..inventory import digest
from .math import M, convert_formula

A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
DGM = "{http://schemas.openxmlformats.org/drawingml/2006/diagram}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
SHAPES = {P + name: kind for name, kind in (
    ("sp", "shape"), ("grpSp", "group"), ("cxnSp", "connector"),
    ("pic", "image"), ("graphicFrame", "frame"), ("contentPart", "content_part"))}
TYPED = {A + "p", M + "oMath", A + "tbl", C + "chart", P + "oleObj", DGM + "relIds",
         A + "blip", A + "videoFile", A + "audioFile", *SHAPES}


def _walk(element, path=()):
    yield element, path
    for index, child in enumerate(element):
        yield from _walk(child, path + (index,))


def plain_text(paragraph):
    return "".join("\n" if node.tag == A + "br" else node.text or ""
                   for node in paragraph.iter() if node.tag in (A + "t", A + "br"))


def _paragraph_data(paragraph):
    runs = []
    default = paragraph.find(A + "pPr/" + A + "defRPr")
    default_baseline = default.get("baseline", "0") if default is not None else "0"
    for child in paragraph:
        if child.tag == A + "br":
            runs.append(dict(text="\n", baseline=0))
        elif child.tag in (A + "r", A + "fld"):
            properties = child.find(A + "rPr")
            baseline = int(properties.get("baseline", default_baseline)
                           if properties is not None else default_baseline)
            runs.append(dict(text=plain_text(child), baseline=baseline))
    grouped = []
    for row in runs:
        text, baseline = row["text"], row["baseline"]
        sign = 1 if baseline > 0 else -1 if baseline < 0 else 0
        if grouped and grouped[-1][0] == sign and sign:
            grouped[-1][1] += text
        else:
            grouped.append([sign, text])
    result = [("^{" + text + "}" if sign > 0 else "_{" + text + "}") if sign else text
              for sign, text in grouped]
    raw = plain_text(paragraph)
    properties = paragraph.find(A + "pPr")
    bullet = None
    if properties is not None:
        for name in ("buChar", "buAutoNum", "buBlip", "buNone"):
            value = properties.find(A + name)
            if value is not None:
                bullet = dict(kind=name, attributes=dict(value.attrib))
                break
    return dict(text=raw, formatted="".join(result) if "".join(r["text"] for r in runs) == raw else raw,
                runs=runs, list_level=int(properties.get("lvl", "0")) if properties is not None else 0,
                bullet=bullet)


def _locator(element, positions, part, number):
    return dict(part=part, page_no=number, xml_path=list(positions[element]),
                xml_sha256=sha256(ET.tostring(element)).hexdigest())


def _paragraphs(element):
    return "\n".join(plain_text(p) for p in element.iter(A + "p"))


def _shape_id(element):
    for tag in ("nvSpPr", "nvGrpSpPr", "nvCxnSpPr", "nvPicPr", "nvGraphicFramePr", "nvContentPartPr"):
        found = element.find(P + tag + "/" + P + "cNvPr")
        if found is not None:
            return int(found.get("id")), found.get("name")
    return None, None


def _transform(element):
    for path in (P + "spPr/" + A + "xfrm", P + "grpSpPr/" + A + "xfrm", P + "xfrm"):
        found = element.find(path)
        if found is not None:
            return dict(attributes=dict(found.attrib), coordinates={
                child.tag.rsplit("}", 1)[-1]: dict(child.attrib) for child in found
                if child.tag in {A + k for k in ("off", "ext", "chOff", "chExt")}})
    return None


def _placeholder(element):
    for child in element:
        if child.tag.startswith(P + "nv"):
            placeholder = child.find(P + "nvPr/" + P + "ph")
            if placeholder is not None:
                return placeholder.get("type", "obj")
    return None


def _language_hint(text):
    if re.search(r"(?im)^\s*(?:select\s+\S|insert\s+into\b|update\s+\w+\s+set\b|"
                 r"delete\s+from\b|create\s+(?:table|view|index)\b|alter\s+table\b)", text):
        return "sql"
    if re.search(r"(?is)\bselect\s+[^。！？]{1,3000}\bfrom\s+\w+", text):
        return "sql"
    if re.search(r"(?m)^\s*(?:#include\b|typedef\b|(?:if|for|while|switch)\s*\([^)\n]+\)\s*[{;]|"
                 r"(?:int|void|float|double|char|bool|struct\s+\w+)\s+[*\w]+\s*\([^)\n]*\)\s*\{)", text):
        return "c_like"
    if re.search(r"(?m)^\s*(?:def\s+\w+\([^)]*\)\s*:|class\s+\w+.*:)", text):
        return "python"
    return None


def _endpoint(element, name):
    found = element.find(P + "nvCxnSpPr/" + P + "cNvCxnSpPr/" + A + name)
    return (dict(shape_id=int(found.get("id")), site=int(found.get("idx")))
            if found is not None else None)


def _arrow(element, name):
    found = element.find(P + "spPr/" + A + "ln/" + A + name)
    return found.get("type", "none") if found is not None else None


class _Package:
    def __init__(self, archive):
        self.archive = archive
        self.names = set(archive.namelist())
        self.cache = {}

    def relationships(self, part):
        directory, name = posixpath.split(part)
        rels = posixpath.join(directory, "_rels", name + ".rels")
        if rels not in self.names:
            return {}
        return {x.get("Id"): dict(x.attrib) for x in ET.fromstring(self.archive.read(rels))}

    def target(self, part, row):
        if not row or row.get("TargetMode", "").lower() == "external":
            return None
        target = unquote(row.get("Target", ""))
        name = (posixpath.normpath(target.lstrip("/")) if target.startswith("/") else
                posixpath.normpath(posixpath.join(posixpath.dirname(part), target)))
        return name if not name.startswith("../") and name in self.names else None

    def slide_parts(self):
        # Use original relationships: python-pptx may rename in-memory slide parts on access.
        presentation = next((r for r in self.relationships("").values()
                             if r.get("Type", "").endswith("/officeDocument")), None)
        part = self.target("", presentation)
        if not part:
            raise ValueError("presentation part missing")
        root = ET.fromstring(self.archive.read(part))
        rels = self.relationships(part)
        for slide in root.findall(P + "sldIdLst/" + P + "sldId"):
            relation = rels.get(slide.get(R + "id"))
            target = self.target(part, relation)
            if not target or not relation.get("Type", "").endswith("/slide"):
                raise ValueError("unresolved presentation slide")
            yield slide.get("id"), target

    def resource(self, part, rels, rid):
        row = rels.get(rid)
        if not row:
            return dict(relationship=rid, status="missing_relationship")
        if row.get("TargetMode", "").lower() == "external":
            return dict(relationship=rid, status="external")
        name = self.target(part, row)
        if not name:
            return dict(relationship=rid, status="missing_part")
        if name not in self.cache:
            with self.archive.open(name) as stream:
                checksum = sha256()
                while data := stream.read(1 << 20):
                    checksum.update(data)
            self.cache[name] = dict(part=name, sha256=checksum.hexdigest(),
                                    bytes=self.archive.getinfo(name).file_size, status="located")
        return dict(relationship=rid, **self.cache[name])


def _resources(element, package, part, rels, attributes):
    ids = list(dict.fromkeys(node.get(R + attr) for node in element.iter() for attr in attributes
                             if node.get(R + attr)))
    return [package.resource(part, rels, key) for key in ids]


def _table_data(element, locate):
    rows = []
    for row in element.findall(A + "tr"):
        cells = []
        for cell in row.findall(A + "tc"):
            cells.append(dict(text=_paragraphs(cell), locator=locate(cell),
                              grid_span=int(cell.get("gridSpan", "1")), row_span=int(cell.get("rowSpan", "1")),
                              horizontal_merge=cell.get("hMerge") in ("1", "true"),
                              vertical_merge=cell.get("vMerge") in ("1", "true")))
        rows.append(cells)
    return dict(rows=rows, grid_widths=[int(col.get("w", "0")) for col in
                                      element.findall(A + "tblGrid/" + A + "gridCol")])


def _cache_points(el, field):
    item = el.find(C + field)
    if item is None:
        return []
    return [dict(index=int(point.get("idx")), value=point.findtext(C + "v", default=""))
            for point in item.iter(C + "pt")]


def _chart_data(package, resources):
    target = next((r for r in resources if r["status"] == "located"), None)
    if not target:
        return [], "pending"
    try:
        root = ET.fromstring(package.archive.read(target["part"]))
    except ET.ParseError:
        return [], "pending"
    rows = []
    for ser in root.iter(C + "ser"):
        series = dict(name=ser.findtext(".//" + C + "tx/" + C + "v", default=""),
                      names=_cache_points(ser, "tx"),
                      categories=_cache_points(ser, "cat"), values=_cache_points(ser, "val"),
                      x_values=_cache_points(ser, "xVal"), y_values=_cache_points(ser, "yVal"))
        rows.append(series)
    return rows, ("parsed" if rows and all(r["values"] or r["y_values"] for r in rows) else "partial")


def _page(root, number, part, package):
    tree = root.find("./" + P + "cSld/" + P + "spTree")
    if tree is None:
        raise ValueError("missing slide shape tree")
    positions = {element: path for element, path in _walk(root)}
    parents = {child: el for el in root.iter() for child in el}
    rels = package.relationships(part)

    def locate(element):
        return _locator(element, positions, part, number)

    def ancestors(element):
        while element in parents:
            element = parents[element]
            if element.tag in SHAPES:
                yield element

    def compatibility(element):
        while element in parents:
            if element.tag in (MC + "Choice", MC + "Fallback"):
                alternative = parents[element]
                return dict(branch=element.tag.rsplit("}", 1)[-1],
                            alternate_xml_path=list(positions[alternative])), alternative
            element = parents[element]
        return None, None

    objects, texts = [], []
    shape_ids = {}
    for element in tree.iter():
        if element.tag in SHAPES:
            sid, _ = _shape_id(element)
            if sid is not None:
                shape_ids[sid] = shape_ids.get(sid, 0) + 1
    offset = 0
    for element in tree.iter():
        if element.tag not in TYPED:
            continue
        locator = locate(element)
        owner = next(ancestors(element), None)
        owner_id = _shape_id(owner)[0] if owner is not None else None
        branch, alternative = compatibility(element)
        if element.tag == A + "p":
            values = _paragraph_data(element)
            text = values["text"]
            if not text.strip():
                continue
            values["legacy_span"] = [offset, offset + len(text)]
            texts.append(text)
            offset += len(text) + 1
            values["shape_id"] = owner_id
            values["role"] = "title" if owner is not None and _placeholder(owner) in ("title", "ctrTitle") else "body"
            kind, status = "paragraph", "parsed"
        elif element.tag == M + "oMath":
            values = convert_formula(element)
            values["shape_id"] = owner_id
            kind, status = "formula", values.pop("status")
        elif element.tag == A + "tbl":
            kind, status = "table", "parsed"
            values = _table_data(element, locate)
            values["shape_id"] = owner_id
        elif element.tag == C + "chart":
            kind = "chart"
            resources = _resources(element, package, part, rels, ("id",))
            series, status = _chart_data(package, resources)
            values = dict(shape_id=owner_id, resources=resources, series=series)
        elif element.tag == P + "oleObj":
            kind, status = "embedded", "pending"
            rid = element.get(R + "id")
            preview = alternative if alternative is not None else element
            preview_ids = list(dict.fromkeys(n.get(R + attr) for n in preview.iter(A + "blip")
                                             for attr in ("embed", "link") if n.get(R + attr)))
            values = dict(shape_id=owner_id, prog_id=element.get("progId"),
                          name=element.get("name"),
                          resources=[package.resource(part, rels, rid)] if rid else [],
                          preview_resources=[package.resource(part, rels, key) for key in preview_ids])
        elif element.tag == DGM + "relIds":
            kind, status = "diagram", "pending"
            values = dict(shape_id=owner_id, resources=_resources(
                element, package, part, rels, ("dm", "lo", "qs", "cs")))
        elif element.tag == A + "blip":
            if owner is not None and owner.tag == P + "pic":
                continue
            kind = "image_reference"
            resources = _resources(element, package, part, rels, ("embed", "link"))
            status = "located" if resources and all(r["status"] == "located" for r in resources) else "pending"
            values = dict(shape_id=owner_id, resources=resources)
        elif element.tag in (A + "videoFile", A + "audioFile"):
            kind, status = "media", "pending"
            values = dict(shape_id=owner_id, resources=_resources(element, package, part, rels, ("id", "link", "embed")))
        elif element.tag in SHAPES:
            kind, status = SHAPES[element.tag], "parsed"
            sid, name = _shape_id(element)
            values = dict(shape_id=sid, name=name, parent_shape_id=owner_id,
                          transform=_transform(element), placeholder=_placeholder(element))
            if kind == "shape":
                body = element.find(P + "txBody")
                body_text = _paragraphs(body) if body is not None else ""
                hint = _language_hint(body_text)
                values["text"] = body_text
                if hint:
                    kind = "code"
                    values["language_hint"] = hint
            elif kind == "connector":
                start, end = _endpoint(element, "stCxn"), _endpoint(element, "endCxn")
                values.update(start_connection=start, end_connection=end,
                              start_arrow=_arrow(element, "headEnd"), end_arrow=_arrow(element, "tailEnd"))
                if any(s is None or shape_ids.get(s["shape_id"]) != 1 for s in (start, end)):
                    status = "located"
            elif kind == "image":
                values["resources"] = _resources(element, package, part, rels, ("embed", "link"))
                status = "located" if values["resources"] and all(r["status"] == "located"
                                                                  for r in values["resources"]) else "pending"
            elif kind == "content_part":
                values["resources"] = _resources(element, package, part, rels, ("id",))
                status = "pending"
            elif kind == "frame":
                graphic = element.find(A + "graphic/" + A + "graphicData")
                values["graphic_type"] = graphic.get("uri") if graphic is not None else None
                if graphic is None or not any(n.tag in {A + "tbl", C + "chart", P + "oleObj", DGM + "relIds"}
                                              for n in graphic.iter()):
                    status = "pending"
        else:
            continue
        objects.append(dict(kind=kind, status=status, locator=locator, compatibility=branch, **values))
    return dict(page_no=number, part=part, legacy_text="\n".join(texts), objects=objects)


def read_structured_slides(path):
    """Return the old text stream and separate structured source objects."""
    path = Path(path)
    source_hash = digest(path)
    pages = []
    with ZipFile(path) as archive:
        package = _Package(archive)
        for number, (slide_id, part) in enumerate(package.slide_parts(), 1):
            root = ET.fromstring(archive.read(part))
            page = _page(root, number, part, package)
            page["slide_id"] = slide_id
            for obj in page["objects"]:
                obj["object_id"] = sha256(
                    f"{source_hash}|{part}|{obj['locator']['xml_path']}".encode()).hexdigest()
            pages.append(page)
    if not pages or digest(path) != source_hash:
        raise ValueError("missing slides or changed source")
    return dict(source_sha256=source_hash, pages=pages)
