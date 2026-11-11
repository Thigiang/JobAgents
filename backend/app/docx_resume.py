"""A Word resume as the tailoring pipeline sees it (the Word twin of jobagent/resume_tex.TexDocument).

The pipeline never sees Word's internals. This module finds the lines Claude may edit, shows the resume as
plain text with an ID on each of them, and writes Claude's plain-text edits back into the .docx so the
user's own design stays: fonts, sizes, colors, spacing, bullets and layout come from their file.

Editable lines (the same IDs as LaTeX):
  S1    the summary paragraph (the first paragraph under a Summary / Profile / Objective heading)
  K1..  a skills line under a Skills heading ("Languages: Python, SQL"; the label before ":" is kept)
  B1..  a bullet: a Word list paragraph, or a line starting with a bullet character such as •

How a rewrite keeps the formatting: the paragraph's own settings (indent, bullet, spacing) stay; any label
or bullet character at the start stays; the rest of the text is replaced by one piece of text that copies
the formatting of the first piece it replaces. So a bullet with one word in bold comes back all in the
bullet's normal style; everything else about it is unchanged.
"""
import copy
import re
from io import BytesIO

from docx import Document
from docx.text.paragraph import Paragraph

from jobagent.resume_tex import SUMMARY_TITLES, Unit

from .render import render_docx

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CONTAINERS = {f"{W}tbl", f"{W}tr", f"{W}tc", f"{W}sdt", f"{W}sdtContent", f"{W}customXml"}
SECTION_WORDS = {"summary", "profile", "objective", "about", "experience", "work experience", "employment",
                 "professional experience", "research experience", "education", "skills", "technical skills",
                 "projects", "certifications", "certificates", "publications", "awards", "honors", "leadership",
                 "volunteer", "volunteering", "activities", "interests", "languages", "references", "courses",
                 "relevant coursework", "coursework", "research", "teaching", "presentations"}
GLYPH_RE = re.compile(r"^(\s*[•●▪■◦○·‣⁃∙➢➤►▶✓✔\-–—*][ \t]+)")
LABEL_RE = re.compile(r"^([^:,.]{1,40}):[ \t]*(?=\S)")


def walk(body):
    """Every paragraph in the body, in reading order, including those inside tables and content controls."""
    for child in body.iterchildren():
        if child.tag == f"{W}p":
            yield child
        elif child.tag in CONTAINERS:
            yield from walk(child)


def _is_list(p, par: Paragraph) -> bool:
    ppr = p.find(f"{W}pPr")
    if ppr is not None and ppr.find(f"{W}numPr") is not None:
        num = ppr.find(f"{W}numPr").find(f"{W}numId")
        return num is None or num.get(f"{W}val") != "0"
    style = par.style
    while style is not None:
        el = style.element.find(f"{W}pPr")
        if el is not None and el.find(f"{W}numPr") is not None:
            return True
        style = style.base_style
    return False


def _is_heading(par: Paragraph, text: str, is_list: bool) -> bool:
    if is_list or not text:
        return False
    style = (par.style.name or "").lower() if par.style is not None else ""
    if style.startswith("heading") or style == "title":
        return True
    t = text.strip().rstrip(":").strip()
    if len(t.split()) > 5 or re.search(r"\d", t):
        return False
    if t.isupper() and re.search(r"[A-Z]", t):
        return True
    runs = [r for r in par.runs if r.text.strip()]
    all_bold = bool(runs) and all(r.bold or (r.style is not None and r.style.font.bold) for r in runs)
    return all_bold and t.lower() in SECTION_WORDS


class DocxDocument:
    format = "docx"

    def __init__(self, data: bytes):
        self.data = data
        doc = Document(BytesIO(data))
        self._lines = []    # (paragraph index, kind, text) for the plain-text view; kind: heading|unit|text
        self.units: list[Unit] = []
        self._header = [p.text.strip() for s in doc.sections[:1] for p in s.header.paragraphs if p.text.strip()]
        section, block, last_parent, in_list = "", 0, None, False
        summary_wanted = False
        counts = {"bullet": 0, "skill": 0}
        for i, p in enumerate(walk(doc.element.body)):
            par = Paragraph(p, doc._body)
            text = par.text
            plain = " ".join(text.split())
            is_list = _is_list(p, par)
            glyph = GLYPH_RE.match(text)
            if _is_heading(par, plain, is_list or bool(glyph)):
                section = plain.rstrip(":").strip()
                summary_wanted = section.lower() in SUMMARY_TITLES
                self._lines.append((i, "heading", section))
                in_list = False
                continue
            if not plain:
                continue
            bullet = is_list or bool(glyph)
            prefix = glyph.group(1) if glyph else ""
            body = " ".join(text[len(prefix):].split())
            if "skill" in section.lower() and (LABEL_RE.match(body) or "," in body):
                label = LABEL_RE.match(body)
                counts["skill"] += 1
                u = Unit(f"K{counts['skill']}", "skill", i, i + 1, body[label.end():] if label else body, section,
                         label=label.group(1).strip() if label else "", prefix=prefix)
                self.units.append(u)
                self._lines.append((i, "unit", u))
                in_list = False
                continue
            if bullet:
                if not in_list or p.getparent() is not last_parent:
                    block += 1
                in_list, last_parent = True, p.getparent()
                counts["bullet"] += 1
                u = Unit(f"B{counts['bullet']}", "bullet", i, i + 1, body, section, block=block, prefix=prefix)
                self.units.append(u)
                self._lines.append((i, "unit", u))
                continue
            in_list = False
            if summary_wanted and len(plain.split()) >= 6:
                u = Unit("S1", "summary", i, i + 1, plain, section)
                self.units.insert(0, u)
                self._lines.append((i, "unit", u))
                summary_wanted = False
                continue
            self._lines.append((i, "text", plain))

    # ------------------------------------------------------------ the plain-text view

    def render(self) -> str:
        out = list(self._header)
        for _, kind, item in self._lines:
            if kind == "heading":
                out += ["", f"## {item.upper()}"]
            elif kind == "text":
                out.append(item)
            elif item.kind == "skill":
                out.append(f"[{item.id}] {item.label}: {item.text}" if item.label else f"[{item.id}] {item.text}")
            elif item.kind == "bullet":
                out.append(f"[{item.id}] - {item.text}")
            else:
                out.append(f"[{item.id}] {item.text}")
        return "\n".join(out).strip()

    # ------------------------------------------------------------ editing

    def apply(self, edits: list[dict]) -> bytes:
        doc = Document(BytesIO(self.data))
        paragraphs = list(walk(doc.element.body))
        by_id = {u.id: u for u in self.units}
        el = {u.id: paragraphs[u.start] for u in self.units}
        last_added: dict[str, object] = {}

        for e in edits:      # wording first, so additions copy the paragraph as it was
            if e["op"] == "rewrite":
                u = by_id[e["target_id"]]
                _set_text(el[u.id], u, e["new_text"])
        for e in edits:
            u = by_id[e["target_id"]]
            if e["op"] == "add":
                new = copy.deepcopy(el[u.id])
                _set_text(new, u, e["new_text"])
                after = last_added.get(u.id)
                (after if after is not None else el[u.id]).addnext(new)
                last_added[u.id] = new
            elif e["op"] == "move":
                anchor = el[e["anchor_id"]]
                if e["position"] == "after":
                    after = last_added.get(e["anchor_id"])
                    (after if after is not None else anchor).addnext(el[u.id])
                else:
                    anchor.addprevious(el[u.id])
        for e in edits:
            if e["op"] == "remove":
                p = el[e["target_id"]]
                parent = p.getparent()
                if parent.tag == f"{W}tc" and len(parent.findall(f"{W}p")) == 1:
                    _set_text(p, by_id[e["target_id"]], "")   # a table cell must keep one paragraph
                else:
                    parent.remove(p)
        out = BytesIO()
        doc.save(out)
        return out.getvalue()

    def pages(self, source: bytes) -> tuple[int, str]:
        r = render_docx(source)
        return r.pages, r.error

    def pdf(self, source: bytes) -> tuple[bytes | None, int, str]:
        r = render_docx(source)
        return r.pdf, r.pages, r.error


def _runs(p):
    """Runs holding the paragraph's text, in order (also inside links and tracked insertions)."""
    return [r for r in p.iter(f"{W}r") if not any(a.tag == f"{W}txbxContent" for a in r.iterancestors())]


def _run_text(r) -> str:
    out = []
    for c in r:
        if c.tag == f"{W}t":
            out.append(c.text or "")
        elif c.tag == f"{W}tab":
            out.append("\t")
        elif c.tag in (f"{W}br", f"{W}cr"):
            out.append("\n")
    return "".join(out)


def _set_run_text(r, text: str):
    for c in list(r):
        if c.tag in (f"{W}t", f"{W}tab", f"{W}br", f"{W}cr"):
            r.remove(c)
    for i, part in enumerate(text.split("\t")):
        if i:
            r.append(r.makeelement(f"{W}tab", {}))
        if part:
            t = r.makeelement(f"{W}t", {})
            t.text = part
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            r.append(t)


def _set_text(p, u: Unit, new_text: str):
    """Replace the paragraph's text after its bullet character or skills label, keeping its formatting."""
    runs = _runs(p)
    full = "".join(_run_text(r) for r in runs)
    keep = len(u.prefix)
    if u.kind == "skill" and u.label:
        m = re.search(re.escape(u.label) + r"\s*:[ \t]*", full)
        keep = m.end() if m else keep
    template = None
    pos = 0
    for r in runs:
        t = _run_text(r)
        start, end = pos, pos + len(t)
        pos = end
        if end <= keep:
            continue                      # entirely bullet character or label: kept
        if template is None and t[max(0, keep - start):].strip():
            template = copy.deepcopy(r.find(f"{W}rPr"))
        if start < keep:
            _set_run_text(r, t[:keep - start])   # the label ends inside this run: keep that part
        else:
            r.getparent().remove(r)
    for link in p.findall(f"{W}hyperlink"):
        if not link.findall(f"{W}r"):
            p.remove(link)
    if not new_text:
        return
    run = p.makeelement(f"{W}r", {})
    if template is not None:
        if u.kind == "skill" and u.label:          # don't carry the label's bold into the list
            for b in template.findall(f"{W}b") + template.findall(f"{W}bCs"):
                template.remove(b)
        run.append(template)
    _set_run_text(run, new_text)
    p.append(run)
