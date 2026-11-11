"""Checking uploaded resumes and reading their text.

Accepted: Word (.docx) and LaTeX (.tex). Not PDF: a PDF can't be edited reliably, and tailoring (Stage 6)
edits the user's own file. Uploads are untrusted, so every file is checked by its contents, not its name:
  - a .docx must really be a Word document (a zip with word/document.xml), small when unpacked
    (a "zip bomb" unpacks to gigabytes), and free of macros (small programs that can run in Word);
  - a .tex must be plain UTF-8 text with \\begin{document}. It is only read as text here, never compiled.
    Compiling untrusted LaTeX can read or write files on the server, so Stage 6 will compile it in a
    locked-down sandbox.

The text read here is what the AI will see (scoring in Stage 5, tailoring in Stage 6). The profile page
shows it to the user, so they can spot anything that didn't come through.
"""
import io
import re
import zipfile
from dataclasses import dataclass

from docx import Document

from jobagent.resume_tex import latex_to_plain

MAX_UNPACKED_BYTES = 25 * 1024 * 1024   # a real resume .docx unpacks to well under 5 MB
MAX_ZIP_ENTRIES = 500
MIN_TEXT_CHARS = 200                    # less than this is not a readable resume
MAX_TEXT_CHARS = 50_000

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


class ResumeError(ValueError):
    """A problem the user can fix. The message is shown to them as is."""


@dataclass
class ParsedResume:
    format: str   # docx | latex
    extension: str
    text: str


def parse_resume(filename: str, data: bytes) -> ParsedResume:
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension == "docx":
        parsed = ParsedResume("docx", "docx", _docx_text(data))
    elif extension == "tex":
        parsed = ParsedResume("latex", "tex", _latex_text(data))
    elif extension == "pdf":
        raise ResumeError("PDF files aren't accepted, because a PDF can't be edited for tailoring. "
                          "Please upload the Word (.docx) or LaTeX (.tex) version of your resume.")
    elif extension == "doc":
        raise ResumeError("This is the old Word format (.doc). Open it in Word, choose File → Save As → "
                          "Word Document (.docx), and upload that file.")
    elif extension == "docm":
        raise ResumeError("This Word file contains macros. Save it as a plain Word Document (.docx) and upload that.")
    else:
        raise ResumeError("Please upload a Word (.docx) or LaTeX (.tex) file.")

    parsed.text = _tidy(parsed.text)
    if len(parsed.text) < MIN_TEXT_CHARS:
        raise ResumeError("We couldn't find enough text in this file. If your resume's text is inside images "
                          "or text boxes, move it into normal paragraphs and upload again.")
    return parsed


# ---------------------------------------------------------------- Word

def _docx_text(data: bytes) -> str:
    not_word = ResumeError("This file isn't a Word document, even though its name ends in .docx.")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise not_word
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            entries = z.infolist()
    except zipfile.BadZipFile:
        raise not_word from None
    names = {e.filename.lower() for e in entries}
    if "word/document.xml" not in names:
        raise not_word
    if len(entries) > MAX_ZIP_ENTRIES or sum(e.file_size for e in entries) > MAX_UNPACKED_BYTES:
        raise ResumeError("This Word file is unusually large inside (often from big images). "
                          "Remove images, save, and upload again.")
    if any(n.endswith("vbaproject.bin") for n in names):
        raise ResumeError("This Word file contains macros. Save it as a plain Word Document (.docx) and upload that.")
    try:
        doc = Document(io.BytesIO(data))  # python-docx reads XML with outside references turned off
    except Exception:
        raise ResumeError("This Word file couldn't be opened. Open it in Word, save it again, and re-upload.") from None

    lines: list[str] = []
    for section in doc.sections:  # names and contact details often sit in the page header
        headers = [section.first_page_header] if section.different_first_page_header_footer else []
        for header in headers + [section.header]:
            if not header.is_linked_to_previous:  # "linked" means it has no header of its own
                lines += _paragraph_lines(header._element)
    lines += _paragraph_lines(doc.element.body)
    return "\n".join(lines)


def _paragraph_lines(root) -> list[str]:
    """Every paragraph's text in document order, including tables and text boxes, each once."""
    lines = []
    for p in root.iter(W + "p"):
        # Word saves text boxes twice (new style, plus an old-style fallback copy); skip the copy.
        if any(a.tag == MC_FALLBACK for a in p.iterancestors()):
            continue
        parts = []
        for el in p.iter(W + "t", W + "tab", W + "br"):
            if next(el.iterancestors(W + "p"), None) is not p:  # belongs to a paragraph nested inside this one
                continue
            parts.append(el.text or "" if el.tag == W + "t" else "\t" if el.tag == W + "tab" else "\n")
        lines.append("".join(parts))
    return lines


# ---------------------------------------------------------------- LaTeX

def _latex_text(data: bytes) -> str:
    try:
        tex = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ResumeError("This .tex file isn't plain text (UTF-8). Save it as UTF-8 text and upload again.") from None
    if "\x00" in tex:
        raise ResumeError("This file isn't a LaTeX text file.")
    match = re.search(r"\\begin\{document\}(.*?)(?:\\end\{document\}|$)", tex, re.S)
    if not match:
        raise ResumeError("This doesn't look like a complete LaTeX resume: it has no \\begin{document}. "
                          "Upload your main .tex file.")
    body = re.sub(r"(?<!\\)%.*", "", match.group(1))                          # comments
    body = re.sub(r"\\(?:href|link)\{[^}]*\}\{([^}]*)\}", r"\1", body)         # links: keep the visible text
    body = re.sub(r"\\textcolor\{[^}]*\}\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\\[vh]space\*?\{[^}]*\}", " ", body)                      # spacing commands
    body = _drop_environment_markers(body)
    body = re.sub(r"(?<!\\)&", " | ", body)                                   # table columns
    body = re.sub(r"\\\\(\[[^\]]*\])?", "\n", body)                           # \\ and \\[4pt] line breaks
    body = re.sub(r"\\(?:sub)*section\*?\{([^}]*)\}", r"\n\n\1\n", body)      # headings on their own line
    body = re.sub(r"\\item\b(\[[^\]]*\])?", "\n- ", body)                      # bullets
    body = re.sub(r"\}\s*\{", "} | {", body)  # custom commands like \resumeEntry{Company}{Dates}: keep fields apart
    return latex_to_plain(body)


# How many {…} settings each environment takes after \begin{name}, e.g. \begin{tabular*}{\textwidth}{lr}.
# Other environments (center, itemize, …) take none: braces after them are content, like a name in
# \begin{center}{\LARGE Sam}, and must be kept.
_ENVIRONMENT_ARGS = {"tabular": 1, "tabular*": 2, "tabularx": 2, "array": 1, "minipage": 1, "multicols": 1,
                     "minipage*": 1, "wrapfigure": 2}


def _drop_environment_markers(body: str) -> str:
    """Replace \\begin{…} and \\end{…} (with their [options] and {settings}) by line breaks, keeping content."""
    out, i = [], 0
    for m in re.finditer(r"\\(begin|end)\{([^}]*)\}", body):
        if m.start() < i:   # inside settings already skipped
            continue
        out.append(body[i:m.start()] + "\n")
        i = m.end()
        if m.group(1) == "begin":
            i = _skip_options(body, i)
            for _ in range(_ENVIRONMENT_ARGS.get(m.group(2), 0)):
                i = _skip_group(body, _skip_options(body, i))
    out.append(body[i:])
    return "".join(out)


def _skip_options(text: str, i: int) -> int:
    """Skip spaces and one [options] block, if there is one."""
    j = i
    while j < len(text) and text[j] in " \t":
        j += 1
    if j < len(text) and text[j] == "[":
        end = text.find("]", j)
        return end + 1 if end != -1 else i
    return i


def _skip_group(text: str, i: int) -> int:
    """Skip one {…} group, counting nested braces, e.g. {l@{\\extracolsep{\\fill}}r}."""
    while i < len(text) and text[i] in " \t\n":
        i += 1
    if i >= len(text) or text[i] != "{":
        return i
    depth = 0
    for k in range(i, len(text)):
        if text[k] == "\\":
            continue
        depth += {"{": 1, "}": -1}.get(text[k], 0)
        if depth == 0:
            return k + 1
    return len(text)


# ---------------------------------------------------------------- both

def _tidy(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.replace("\r", "\n").split("\n")]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return out[:MAX_TEXT_CHARS]
