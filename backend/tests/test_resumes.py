"""Resumes: only real Word and LaTeX files get in, files are private to their owner, and deleting removes
the file from storage too."""
import io
import zipfile

import docx
import pytest

from app.storage import get_store

PW = "correct horse battery"
BULLETS = [f"Built a model that predicts hospital readmissions, project number {i}." for i in range(8)]
TEX = ("\\documentclass{article}\n\\newcommand{\\entry}[2]{#1 #2}\n\\begin{document}\n"
       "\\section{Experience}\n\\entry{Acme Health}{2024--2025}\n\\begin{itemize}[leftmargin=*]\n"
       + "".join(f"\\item {b} % a comment\n" for b in BULLETS)
       + "\\end{itemize}\n\\href{https://github.com/ana}{github.com/ana}\n\\end{document}\n").encode()
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def make_docx(header="Ana Example · ana@example.com") -> bytes:
    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = header
    d.add_heading("Experience", 1)
    for b in BULLETS:
        d.add_paragraph(b, style="List Bullet")
    table = d.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Skills", "Python, SQL"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def zip_with(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


def user(make_client, email):
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": email, "password": PW}).status_code == 201
    return c


def upload(c, name, data, content_type="application/octet-stream"):
    return c.post("/api/resumes", files={"file": (name, data, content_type)})


def stored_files():
    return sorted(p.name for p in get_store().root.rglob("*") if p.is_file()) if get_store().root.exists() else []


def test_every_endpoint_needs_a_login(client):
    assert client.get("/api/resumes").status_code == 401
    assert upload(client, "cv.docx", make_docx()).status_code == 401
    assert client.get("/api/resumes/1").status_code == 401
    assert client.get("/api/resumes/1/file").status_code == 401
    assert client.post("/api/resumes/1/activate").status_code == 401
    assert client.delete("/api/resumes/1").status_code == 401
    assert stored_files() == []


def test_upload_word_reads_text_and_downloads_unchanged(make_client):
    ana = user(make_client, "ana@example.com")
    data = make_docx()
    r = upload(ana, "Ana Resume.docx", data, DOCX_TYPE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["format"] == "docx" and body["is_active"] and body["size_bytes"] == len(data)
    assert body["text"].startswith("Ana Example · ana@example.com")   # the page header is read too
    assert BULLETS[3] in body["text"] and "Python, SQL" in body["text"]

    file = ana.get(f"/api/resumes/{body['id']}/file")
    assert file.content == data and file.headers["content-type"] == DOCX_TYPE
    assert file.headers["content-disposition"] == "attachment; filename*=UTF-8''Ana%20Resume.docx"
    assert "no-store" in file.headers["cache-control"]


def test_upload_latex_reads_text_without_compiling(make_client):
    body = upload(user(make_client, "ana@example.com"), "cv.tex", TEX).json()
    assert body["format"] == "latex"
    text = body["text"]
    assert "Experience" in text and BULLETS[0] in text and "github.com/ana" in text
    assert "comment" not in text and "leftmargin" not in text and "\\" not in text
    assert "Acme Health | 2024–2025" in text   # fields of a custom command stay apart


def test_latex_keeps_the_name_and_reads_tables():
    """Found while testing in the browser: the name inside \\begin{center}{...} was dropped."""
    from app.resume_files import parse_resume
    tex = ("\\begin{document}\n\\begin{center}{\\LARGE \\textbf{Sam Example}}\\\\ Oakland, CA\\end{center}\n"
           "\\begin{tabular*}{\\textwidth}{l@{\\extracolsep{\\fill}}r}\nPython & SQL \\\\\n\\end{tabular*}\n"
           + "".join(f"\\item {b}\n" for b in BULLETS) + "\\end{document}").encode()
    text = parse_resume("cv.tex", tex).text
    assert text.startswith("Sam Example\nOakland, CA")
    assert "Python | SQL" in text and "\\" not in text and "extracolsep" not in text


def test_stored_under_a_random_name_in_a_private_folder(make_client):
    ana = user(make_client, "ana@example.com")
    upload(ana, "../../.env.docx", make_docx())
    [path] = [p for p in get_store().root.rglob("*") if p.is_file()]
    assert path.parent.name == "u1" and path.parent.parent == get_store().root   # stays inside storage
    assert "env" not in path.name and len(path.stem) == 32                        # random, not the user's name
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert oct(path.parent.stat().st_mode & 0o777) == oct(get_store().root.stat().st_mode & 0o777) == "0o700"
    assert ana.get("/api/resumes").json()[0]["filename"] == ".env.docx"           # folder part removed for display


@pytest.mark.parametrize("name,data,message", [
    ("cv.pdf", b"%PDF-1.7 ...", "PDF files aren't accepted"),
    ("cv.doc", b"\xd0\xcf\x11\xe0 old word", "old Word format"),
    ("cv.docm", b"x", "macros"),
    ("cv.txt", b"plain text", "Word (.docx) or LaTeX (.tex)"),
    ("cv", b"no extension", "Word (.docx) or LaTeX (.tex)"),
    ("cv.docx", b"MZ\x90\x00 a program renamed to .docx", "isn't a Word document"),
    ("cv.docx", zip_with({"hello.txt": b"a zip, but not Word"}), "isn't a Word document"),
    ("cv.docx", zip_with({"word/document.xml": b"<x/>", "word/vbaProject.bin": b"macro"}), "macros"),
    ("cv.docx", zip_with({"word/document.xml": b"<x/>", "big.bin": b"\0" * (26 * 1024 * 1024)}), "unusually large"),
    ("cv.docx", zip_with({"word/document.xml": b"broken xml"}), "couldn't be opened"),
    ("cv.docx", make_docx(header=""), None),  # fine: header is optional (checked below)
    ("cv.tex", b"\\documentclass{article} no document body", "no \\begin{document}"),
    ("cv.tex", "\\begin{document} café".encode("utf-16"), "UTF-8"),
    ("cv.tex", b"\\begin{document} too short \\end{document}", "enough text"),
])
def test_rejects_files_that_are_not_real_resumes(make_client, name, data, message):
    r = upload(user(make_client, "ana@example.com"), name, data)
    if message is None:
        assert r.status_code == 201
        return
    assert r.status_code == 422 and message in r.json()["detail"], r.text
    assert stored_files() == []   # nothing is kept from a rejected upload


def test_rejects_files_over_2_mb(make_client):
    ana = user(make_client, "ana@example.com")
    r = upload(ana, "cv.tex", b"\\begin{document}" + b"x" * (2 * 1024 * 1024))
    assert r.status_code == 413
    # Far over the limit: refused by the size check in main.py before the upload is even read.
    r = upload(ana, "cv.tex", b"x" * (3 * 1024 * 1024))
    assert r.status_code == 413 and r.json()["detail"] == "This file is too large. Resumes can be up to 2 MB."
    assert stored_files() == []


def test_newest_upload_becomes_active_and_switching_works(make_client):
    ana = user(make_client, "ana@example.com")
    first = upload(ana, "a.docx", make_docx()).json()["id"]
    second = upload(ana, "b.tex", TEX).json()["id"]
    listed = ana.get("/api/resumes").json()
    assert [(r["id"], r["is_active"]) for r in listed] == [(second, True), (first, False)]
    assert "text" not in listed[0]   # the list stays small; the text comes with one resume

    assert ana.post(f"/api/resumes/{first}/activate").json()["is_active"]
    assert {r["id"]: r["is_active"] for r in ana.get("/api/resumes").json()} == {first: True, second: False}


def test_limit_of_five_resumes(make_client):
    ana = user(make_client, "ana@example.com")
    for n in range(5):
        assert upload(ana, f"{n}.tex", TEX).status_code == 201
    r = upload(ana, "6.tex", TEX)
    assert r.status_code == 409 and "up to 5" in r.json()["detail"]


def test_delete_removes_the_file_and_hands_over_active(make_client):
    ana = user(make_client, "ana@example.com")
    first = upload(ana, "a.docx", make_docx()).json()["id"]
    second = upload(ana, "b.tex", TEX).json()["id"]   # active
    assert len(stored_files()) == 2
    assert ana.delete(f"/api/resumes/{second}").status_code == 204
    assert len(stored_files()) == 1
    assert [(r["id"], r["is_active"]) for r in ana.get("/api/resumes").json()] == [(first, True)]
    assert ana.get(f"/api/resumes/{second}").status_code == 404


def test_others_cannot_see_download_switch_or_delete(make_client):
    ana, bo = user(make_client, "ana@example.com"), user(make_client, "bo@example.com")
    rid = upload(ana, "ana.docx", make_docx()).json()["id"]
    assert bo.get("/api/resumes").json() == []
    for response in (bo.get(f"/api/resumes/{rid}"), bo.get(f"/api/resumes/{rid}/file"),
                     bo.post(f"/api/resumes/{rid}/activate"), bo.delete(f"/api/resumes/{rid}")):
        assert response.status_code == 404
    # Same answer as for a resume that doesn't exist at all.
    assert bo.get(f"/api/resumes/{rid}").json() == bo.get("/api/resumes/999").json()
    assert ana.get(f"/api/resumes/{rid}/file").status_code == 200   # still there for Ana


def test_deleting_the_account_deletes_the_files(make_client):
    ana, bo = user(make_client, "ana@example.com"), user(make_client, "bo@example.com")
    upload(ana, "a.docx", make_docx())
    upload(ana, "b.tex", TEX)
    upload(bo, "bo.tex", TEX)
    ana.put("/api/profile", json={"facts": "private"})
    assert ana.request("DELETE", "/api/auth/me", json={"password": PW}).status_code == 204
    assert not (get_store().root / "u1").exists()
    assert len(stored_files()) == 1   # Bo's file is untouched
    assert bo.get("/api/resumes").json()[0]["filename"] == "bo.tex"


def test_blocked_from_another_website(make_client):
    ana = user(make_client, "ana@example.com")
    r = ana.post("/api/resumes", files={"file": ("cv.docx", make_docx(), DOCX_TYPE)},
                 headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and stored_files() == []
