"""Turns resumes into PDFs, safely.

Users' LaTeX and Word files are untrusted: LaTeX is a programming language (it can read files and, if
allowed, run commands), and a Word file is a complex format that converters have had bugs in. So they are
never compiled on the server itself. Each one is compiled in a throwaway Docker container (image built from
backend/render/Dockerfile) that:
  - has no network at all (--network none), so nothing can be sent anywhere;
  - sees only a temporary folder holding this one file, and a read-only system;
  - runs as an unprivileged user with every Linux capability dropped;
  - is limited in memory, CPU, number of processes and time, then removed.

settings.renderer picks how:
  docker  the sandbox above (the default)
  fake    no compiling: a made-up page count from the text length, for tests and machines without Docker
"""
import logging
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from .config import get_settings

log = logging.getLogger("jobagents.render")


@dataclass
class Rendered:
    pdf: bytes | None
    pages: int
    error: str


class RenderUnavailable(Exception):
    """The sandbox can't run (Docker not running, image not built). Not the user's fault: try again later."""


def latex_engine(tex: str) -> str:
    """fontspec (custom system fonts) needs XeLaTeX; everything else uses pdfLaTeX."""
    return "xelatex" if re.search(r"\\usepackage(\[[^\]]*\])?\{[^}]*\bfontspec\b", tex) else "pdflatex"


def render_latex(tex: str) -> Rendered:
    if get_settings().renderer == "fake":
        return _fake(len(tex))
    return _docker("in.tex", tex.encode(), ["latex", latex_engine(tex)])


def render_docx(data: bytes) -> Rendered:
    if get_settings().renderer == "fake":
        return _fake(len(data) // 4)
    return _docker("in.docx", data, ["docx"])


def _fake(size: int) -> Rendered:
    pages = 1 + size // get_settings().fake_render_chars_per_page
    return Rendered(b"%PDF-1.4 fake\n", pages, "")


def _docker(filename: str, data: bytes, args: list[str]) -> Rendered:
    s = get_settings()
    docker = shutil.which("docker") or "/usr/local/bin/docker"
    name = f"jobagents-render-{uuid.uuid4().hex[:12]}"
    with tempfile.TemporaryDirectory(prefix="render-", dir=s.render_tmp_dir or None) as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        work.chmod(0o777)            # the container's user (uid 1000) must be able to write the PDF here
        (work / filename).write_bytes(data)
        cmd = [docker, "run", "--rm", "--name", name,
               "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=128m,mode=1777",
               "--memory", "1g", "--memory-swap", "1g", "--cpus", "1", "--pids-limit", "128",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "-v", f"{work}:/work", s.render_image, *args]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=s.render_timeout_seconds)
        except subprocess.TimeoutExpired:
            subprocess.run([docker, "kill", name], capture_output=True)
            return Rendered(None, 0, "Making the PDF took too long and was stopped.")
        except FileNotFoundError:
            raise RenderUnavailable("Docker isn't installed") from None
        if proc.returncode == 125 or "Cannot connect to the Docker daemon" in proc.stderr:
            raise RenderUnavailable(proc.stderr.strip()[:300])
        pdf_path = work / "in.pdf"
        if proc.returncode != 0 or not pdf_path.exists():
            errors = proc.stderr.strip() or "the file couldn't be turned into a PDF"
            if proc.returncode == 124:
                errors = "Making the PDF took too long and was stopped."
            return Rendered(None, 0, errors[:500])
        pdf = pdf_path.read_bytes()
    try:
        pages = len(PdfReader(BytesIO(pdf)).pages)
    except Exception:  # noqa: BLE001 - a broken PDF is a failed render, whatever the reason
        return Rendered(None, 0, "the PDF that came out couldn't be read")
    return Rendered(pdf, pages, "")


def latex_compiler(tex: str) -> tuple[bytes | None, int, str]:
    """For resume_tex.TexDocument: LaTeX -> (pdf, pages, error), in the sandbox."""
    r = render_latex(tex)
    return r.pdf, r.pages, r.error
