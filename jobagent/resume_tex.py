"""Read, edit and compile the LaTeX master resume.

The tailoring stage never sees or writes LaTeX. This module renders the .tex as plain text with
an ID on every editable line, applies Claude's edits (plain text) back into the .tex so the
formatting stays exactly as designed, and compiles the result to check the page count.

Editable lines:
  S1    the summary paragraph                  rewrite
  K1..  a Technical Skills row (list part only) rewrite
  B1..  a bullet                                rewrite, remove, move (within its list), add after
  P1..  a Projects entry (title line)           remove (drops the whole project)
"""

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

PDFLATEX = "/Library/TeX/texbin/pdflatex"


@dataclass
class Unit:
    id: str
    kind: str      # summary | skill | bullet | entry
    start: int     # span in the .tex body that this unit owns
    end: int
    text: str      # plain-text rendering
    section: str
    block: int = 0     # bullets: which list they belong to
    label: str = ""    # skills: the bold label, which edits keep
    row_start: int = 0 # skills: where the row (label included) starts
    prefix: str = ""   # bullets: the LaTeX before the text ("  \item ", "  \resumeItem{"), kept on rewrite and add
    suffix: str = ""   # bullets: the LaTeX after it ("\n", "}\n")


# ---------------------------------------------------------------- LaTeX <-> plain text

def _strip_cmd(text: str, cmd: str) -> str:
    """\\cmd{x} -> x, handling nested braces."""
    out, i, key = [], 0, "\\" + cmd + "{"
    while (j := text.find(key, i)) != -1:
        out.append(text[i:j])
        k, depth = j + len(key), 1
        while depth and k < len(text):
            depth += {"{": 1, "}": -1}.get(text[k], 0)
            k += 1
        out.append(text[j + len(key):k - 1])
        i = k
    out.append(text[i:])
    return "".join(out)


def latex_to_plain(tex: str) -> str:
    t = re.sub(r"(?<!\\)%.*", "", tex)
    t = re.sub(r"\\(?:LARGE|Large|large|normalfont|bfseries|itshape)\b\s*", "", t)
    t = re.sub(r"\\(begin|end)\{[^}]*\}", "", t)
    t = re.sub(r"\\\\\[[^\]]*\]", "\n", t)  # \\[3pt]
    t = re.sub(r"\\link\{[^}]*\}\{([^}]*)\}", r"\1", t)
    t = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", t)
    t = re.sub(r"\\textcolor\{[^}]*\}\{([^}]*)\}", r"\1", t)
    for cmd in ("textbf", "textit", "mbox", "emph"):
        t = _strip_cmd(t, cmd)
    t = re.sub(r"\{\\normalfont\s*(.*?)\}", r"\1", t)
    t = t.replace("$|$", "|").replace("\\%", "%").replace("\\&", "&").replace("\\$", "$").replace("\\#", "#")
    t = t.replace("\\\\", "\n").replace("\\par", "\n")   # line breaks first: a break followed by a space is not an escaped space
    t = t.replace("\\_", "_").replace("---", "—").replace("--", "–").replace("\\ ", " ").replace("~", " ")
    t = re.sub(r"\\[a-zA-Z]+\*?(\[[^\]]*\])?", "", t)  # any remaining command
    t = t.replace("{", "").replace("}", "")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r" *\n *", "\n", t).strip()


def plain_to_latex(text: str) -> str:
    t = " ".join(text.split())
    t = t.replace("\\", "").replace("{", "").replace("}", "")
    for ch in "&%$#_":
        t = t.replace(ch, "\\" + ch)
    t = t.replace("—", "---").replace("–", "--").replace("~", "\\textasciitilde{}")
    # After an abbreviation's period LaTeX would leave a wider, end-of-sentence space; "\ " keeps a normal one.
    return _ABBREVIATION_RE.sub(lambda m: m.group(1) + "\\ ", t)


_ABBREVIATION_RE = re.compile(r"\b((?:[A-Za-z]\.){2,}|vs\.|etc\.|approx\.|Dr\.|Jr\.|Sr\.|Inc\.|Co\.|No\.)"
                              r" (?=[a-z0-9A-Z(])")


def _one_line(tex: str) -> str:
    return " ".join(latex_to_plain(tex).split())


def same_text(a: str, b: str) -> bool:
    norm = lambda s: " ".join(s.replace("–", "-").replace("—", "-").split()).strip().lower()
    return norm(a) == norm(b)


# ---------------------------------------------------------------- parsing

def _matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    for k in range(open_idx, len(text)):
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return k
    raise ValueError("unbalanced braces")


SECTION_RE = re.compile(r"\\section\*?\{([^}]*)\}")
SUMMARY_TITLES = ("summary", "professional summary", "profile", "professional profile", "objective",
                  "career objective", "about", "about me", "summary of qualifications")
_LIST_BEGIN = r"\\begin\{(?:itemize|enumerate)\}|\\resumeItemListStart\b"
_LIST_END = r"\\end\{(?:itemize|enumerate)\}|\\resumeItemListEnd\b"
_TOKEN_RE = re.compile(rf"(?P<begin>{_LIST_BEGIN})|(?P<end>{_LIST_END})|(?P<macro>\\resumeItem\s*\{{)"
                       r"|(?P<item>\\item\b(?:\s*\[[^\]\n]*\])?\s*)")


def _comment_starts(tex: str) -> list[tuple[int, int]]:
    """Spans of LaTeX comments (an unescaped % to the end of its line)."""
    return [(m.start(), m.end()) for m in re.finditer(r"(?<!\\)%[^\n]*", tex)]


def _in_spans(pos: int, spans) -> bool:
    return any(a <= pos < b for a, b in spans)


def _line_start(tex: str, pos: int) -> int:
    """Start of pos's line if only spaces come before pos on it, else pos."""
    ls = tex.rfind("\n", 0, pos) + 1
    return ls if not tex[ls:pos].strip() else pos


def _skills(tex: str, body_start: int, sections, end_doc: int) -> list[Unit]:
    """Skills rows, in three common layouts:
       \\textbf{Label:} & list \\\\        (a table, like the CLI's own resume)
       \\textbf{Label}{: list} \\\\        (the widely used "Jake's resume" template)
       \\textbf{Label:} list \\\\          (a plain line, only inside a section whose title mentions skills)"""
    found = []
    for m in re.finditer(r"\\textbf\{([^}]*?):\}\s*&\s*(.*?)\s*\\\\", tex, re.S):
        if m.start() > body_start:
            found.append((m.start(), m.start(2), m.end(2), m.group(1)))
    for m in re.finditer(r"\\textbf\{([^}:]*)\}\s*\{:\s*", tex):
        if m.start() > body_start:
            close = _matching_brace(tex, tex.rfind("{", m.start(), m.end()))
            value_end = close
            while value_end > m.end() and tex[value_end - 1].isspace():
                value_end -= 1
            found.append((m.start(), m.end(), value_end, m.group(1)))
    for i, (start, title) in enumerate(sections):
        if "skill" not in title.lower():
            continue
        stop = sections[i + 1][0] if i + 1 < len(sections) else end_doc
        for m in re.finditer(r"\\textbf\{([^}&]*?):\}(?![ \t]*&)[ \t]*([^\n]*?)\s*\\\\", tex[start:stop]):
            a = start + m.start()
            if m.group(2).strip() and not any(a == f[0] for f in found):
                found.append((a, start + m.start(2), start + m.end(2), m.group(1)))
    found.sort()
    return [Unit(f"K{i}", "skill", s, e, _one_line(tex[s:e]), "", label=latex_to_plain(label), row_start=row)
            for i, (row, s, e, label) in enumerate(found, 1)]


def _bullets(tex: str, body_start: int, end_doc: int) -> list[Unit]:
    """Every bullet in the body, in \\item form or the \\resumeItem{...} macro. Bullets are grouped by the
    list they belong to (moves stay within a list). An \\item that only holds a nested list is skipped."""
    comments = _comment_starts(tex)
    tokens = [m for m in _TOKEN_RE.finditer(tex, body_start, end_doc) if not _in_spans(m.start(), comments)]
    units, stack, next_block = [], [], 0
    for n, m in enumerate(tokens):
        kind = m.lastgroup
        if kind == "begin":
            next_block += 1
            stack.append(next_block)
            continue
        if kind == "end":
            if stack:
                stack.pop()
            continue
        start = _line_start(tex, m.start())
        if kind == "macro":
            close = _matching_brace(tex, m.end() - 1)
            text_start, text_end, end = m.end(), close, close + 1
        else:
            if not stack:
                continue
            nxt = tokens[n + 1] if n + 1 < len(tokens) else None
            if nxt is not None and nxt.lastgroup == "begin":
                continue  # a heading item that holds a nested list
            text_start = m.end()
            text_end = nxt.start() if nxt is not None else end_doc
            # Drop trailing blank and comment-only lines; they belong to whatever follows.
            lines = tex[text_start:text_end].split("\n")
            while len(lines) > 1 and (not lines[-1].strip() or lines[-1].strip().startswith("%")):
                lines.pop()
            text_end = text_start + len("\n".join(lines).rstrip())
            end = text_end
        if tex.startswith("\n", end):
            end += 1
        body = tex[text_start:text_end]
        if not _one_line(body):
            continue
        units.append(Unit("", "bullet", start, end, _one_line(body), "", block=stack[-1] if stack else 0,
                          prefix=tex[start:text_start], suffix=tex[text_end:end]))
    return units


def parse(tex: str) -> list[Unit]:
    units: list[Unit] = []
    begin = tex.find("\\begin{document}")
    body_start = begin + len("\\begin{document}") if begin != -1 else 0
    end_doc = tex.find("\\end{document}")
    end_doc = end_doc if end_doc != -1 else len(tex)
    comments = _comment_starts(tex)
    sections = [(m.start(), m.group(1).strip()) for m in SECTION_RE.finditer(tex, body_start, end_doc)
                if not _in_spans(m.start(), comments)]

    def section_at(pos: int) -> str:
        name = ""
        for start, title in sections:
            if start <= pos:
                name = title
        return name

    def section_end(title: str) -> int:
        for i, (start, t) in enumerate(sections):
            if t == title:
                return sections[i + 1][0] if i + 1 < len(sections) else end_doc
        return -1

    # Summary: the paragraph after a Summary (or Profile, Objective...) heading
    for start, title in sections:
        if latex_to_plain(title).lower() not in SUMMARY_TITLES:
            continue
        m = re.compile(r"\\section\*?\{[^}]*\}[^\n]*\n").match(tex, start)
        if not m:
            break
        body_end = section_end(title)
        para = tex[m.end():body_end]
        para = re.split(r"\n\s*\n|\n%", para)[0]
        if _one_line(para) and not re.match(r"\s*\\(begin|item|resumeItem)", para):
            units.append(Unit("S1", "summary", m.end(), m.end() + len(para.rstrip()), _one_line(para), title))
        break

    skills = _skills(tex, body_start, sections, end_doc)
    for u in skills:
        u.section = section_at(u.row_start)
    units += skills

    # Bullets, grouped by list. A bullet that wraps skills rows (as in Jake's template) is a skills block, not a bullet.
    for u in _bullets(tex, body_start, end_doc):
        if any(u.start <= k.row_start < u.end for k in skills):
            continue
        u.section = section_at(u.start)
        units.append(u)
    for i, u in enumerate((u for u in units if u.kind == "bullet"), 1):
        u.id = f"B{i}"

    # Projects entries: \entry{...}{date} through the end of its bullet list
    proj_start, proj_end = next(((s, section_end(t)) for s, t in sections if t == "Projects"), (-1, -1))
    i = 0
    for m in re.finditer(r"\\entry\{", tex):
        if not proj_start <= m.start() < proj_end:
            continue
        title_end = _matching_brace(tex, m.end() - 1)
        date_end = _matching_brace(tex, title_end + 1)
        lst_end = tex.find("\\end{itemize}", date_end)
        nxt = tex.find("\\entry{", date_end)
        end = lst_end + len("\\end{itemize}") if lst_end != -1 and (nxt == -1 or lst_end < nxt) else date_end + 1
        tail = re.match(r"\s*\\smallskip\s*\n", tex[end:])
        end += tail.end() if tail else 0
        i += 1
        title = _one_line(tex[m.end():title_end]) + " — " + _one_line(tex[title_end + 2:date_end])
        units.append(Unit(f"P{i}", "entry", m.start(), end, title, "Projects"))
    return units


def render(tex: str, units: list[Unit]) -> str:
    """Plain-text resume with [ID] in front of every editable line."""
    body_start = tex.find("\\begin{document}") + len("\\begin{document}")
    body = tex[body_start:tex.find("\\end{document}")]
    marks = []  # (pos, length to replace, marker)
    for u in units:
        if u.kind == "entry":
            marks.append((u.start - body_start, 0, f"\x00{u.id}\x00"))
        else:
            start = u.row_start if u.kind == "skill" else u.start
            marks.append((start - body_start, u.end - start, f"\x00{u.id}\x00"))
    for pos, length, marker in sorted(marks, reverse=True):
        body = body[:pos] + marker + ("\n" if length else "") + body[pos + length:]
    body = SECTION_RE.sub(lambda m: f"\n\n## {latex_to_plain(m.group(1)).upper()}\n", body)
    # \entry{title}{date} -> "title — date" on its own line
    while (j := body.find("\\entry{")) != -1:
        title_end = _matching_brace(body, j + len("\\entry"))
        date_end = _matching_brace(body, title_end + 1)
        title = " ".join(body[j + len("\\entry{"):title_end].split())
        body = body[:j] + "\n" + title + " — " + body[title_end + 2:date_end] + "\n" + body[date_end + 1:]
    body = re.sub(r"\\begin\{(?:itemize|enumerate)\}\[[^\]]*\]", "", body)   # list options: [leftmargin=...]
    body = re.sub(r"\\(begin|end)\{tabular\}(\{[^\n]*\})?|\\setlength\{[^}]*\}\{[^}]*\}|\\vspace\{[^}]*\}", "", body)
    # Other templates put an entry's parts in one macro (\resumeSubheading{Company}{Dates}{Title}{Place}):
    # keep links' text, then separate the remaining arguments so they don't run together.
    body = re.sub(r"\\(?:link|href|textcolor)\{[^}]*\}\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\}[ \t]*\{", "} | {", body)
    text = latex_to_plain(body)
    by_id = {u.id: u for u in units}

    def line_for(m):
        u = by_id[m.group(1)]
        if u.kind == "skill":
            return f"[{u.id}] {u.label}: {u.text}"
        if u.kind == "bullet":
            return f"[{u.id}] - {u.text}"
        if u.kind == "entry":
            return f"[{u.id}] "
        return f"[{u.id}] {u.text}"
    text = re.sub(r"\x00([SKBP]\d+)\x00", line_for, text)
    text = re.sub(r"(\[P\d+\]) \n+", r"\1 ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


# ---------------------------------------------------------------- editing

class EditError(Exception):
    pass


def apply_edits(tex: str, units: list[Unit], edits: list[dict]) -> str:
    """Apply validated edits (dicts with op, target_id, new_text, anchor_id, position)."""
    by_id = {u.id: u for u in units}
    replacement: dict[str, str] = {}      # unit id -> new LaTeX for its span
    after: dict[str, list[str]] = {}      # unit id -> bullet lines to insert after it
    before: dict[str, list[str]] = {}
    removed_entries = set()

    def bullet_line(u: Unit, latex_text: str) -> str:
        """A bullet written the same way as u (same \\item or \\resumeItem{...}, same indent)."""
        return f"{u.prefix}{latex_text}{u.suffix}"

    def new_line(u: Unit, latex_text: str) -> str:
        line = bullet_line(u, latex_text)
        return line if u.suffix.endswith("\n") else " " + line

    for e in edits:
        u = by_id[e["target_id"]]
        if e["op"] == "rewrite":
            replacement[u.id] = bullet_line(u, plain_to_latex(e["new_text"])) if u.kind == "bullet" else plain_to_latex(e["new_text"])
        elif e["op"] == "remove":
            replacement[u.id] = ""
            if u.kind == "entry":
                removed_entries.add(u.id)
        elif e["op"] == "add":
            after.setdefault(u.id, []).append(new_line(u, plain_to_latex(e["new_text"])))
        elif e["op"] == "move":
            line = tex[u.start:u.end]
            replacement[u.id] = ""
            (after if e["position"] == "after" else before).setdefault(e["anchor_id"], []).append(line)

    out, pos = [], 0
    for u in sorted(units, key=lambda u: u.start):
        if u.start < pos:  # inside a removed entry
            continue
        out.append(tex[pos:u.start])
        if u.id in removed_entries:
            pos = u.end
            continue
        out.extend(before.get(u.id, []))
        if u.kind == "entry":   # entries are only removable; keep them and continue inside
            pos = u.start
            continue
        current = tex[u.start:u.end]
        out.append(replacement.get(u.id, current))
        out.extend(after.get(u.id, []))
        pos = u.end
    out.append(tex[pos:])
    return "".join(out)


# ---------------------------------------------------------------- compiling

def compile_pdf(tex: str, out_dir: Path, name: str) -> tuple[Path | None, int, str]:
    """Compile to out_dir/name.pdf. Returns (pdf path or None, page count, error text)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"{name}.tex"
        src.write_text(tex)
        proc = subprocess.run([PDFLATEX, "-interaction=nonstopmode", "-halt-on-error", src.name],
                              cwd=tmp, capture_output=True, text=True, timeout=120)
        log = (Path(tmp) / f"{name}.log").read_text(errors="replace") if (Path(tmp) / f"{name}.log").exists() else proc.stdout
        m = re.search(r"Output written on .*?\((\d+) pages?", log.replace("\n", ""))
        if proc.returncode != 0 or not m:
            errors = [l for l in log.splitlines() if l.startswith("!")]
            return None, 0, "\n".join(errors[:5]) or "pdflatex failed"
        pdf = out_dir / f"{name}.pdf"
        pdf.write_bytes((Path(tmp) / f"{name}.pdf").read_bytes())
        return pdf, int(m.group(1)), ""


def page_count(tex: str) -> tuple[int, str]:
    """Compile in a scratch folder just to count pages."""
    with tempfile.TemporaryDirectory() as tmp:
        _, pages, err = compile_pdf(tex, Path(tmp), "check")
        return pages, err


def spare_lines(tex: str, units: list[Unit], page_limit: int, max_probe: int = 3) -> int:
    """How many extra one-line bullets fit before the resume exceeds page_limit (0..max_probe).
    Found by compiling the resume with short filler bullets added; returns -1 if it can't be measured."""
    anchor = next((u for u in units if u.kind == "bullet"), None)
    if anchor is None:
        return -1
    for n in range(1, max_probe + 1):
        filler = [{"op": "add", "target_id": anchor.id, "new_text": "Filler line"}] * n
        pages, err = page_count(apply_edits(tex, units, filler))
        if err:
            return -1
        if pages > page_limit:
            return n - 1
    return max_probe


# ---------------------------------------------------------------- one resume, for the tailoring pipeline

class TexDocument:
    """A LaTeX resume as the tailoring pipeline sees it: editable lines, a plain-text view, and a way to
    apply edits and count pages. `compiler` turns LaTeX into (pdf bytes or None, pages, error); the CLI
    compiles locally, the website compiles inside its sandbox."""
    format = "latex"

    def __init__(self, tex: str, compiler=None):
        self.tex = tex
        self.units = parse(tex)
        self.compiler = compiler or _local_compile

    def render(self) -> str:
        return render(self.tex, self.units)

    def apply(self, edits: list[dict]) -> str:
        return apply_edits(self.tex, self.units, edits)

    def pages(self, source: str) -> tuple[int, str]:
        _, pages, err = self.compiler(source)
        return pages, err

    def pdf(self, source: str) -> tuple[bytes | None, int, str]:
        return self.compiler(source)


def _local_compile(tex: str) -> tuple[bytes | None, int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        pdf, pages, err = compile_pdf(tex, Path(tmp), "resume")
        return (pdf.read_bytes() if pdf else None), pages, err

