"""Tailored resumes. No test calls Claude: "fake" mode makes free test tailorings, and the paid path runs
against a stub that answers like Claude (token counts, edits that fail checks, an audit). PDFs use the fake
builder, except the tests marked "sandbox", which use the real Docker sandbox when it is available."""
import shutil
import subprocess
from io import BytesIO
from types import SimpleNamespace

import pytest
from docx import Document
from sqlalchemy import func, select

from app import render, tailoring
from app.docx_resume import DocxDocument
from app.models import ApiCall, Board, Job, TailoredResume
from app.render import Rendered, RenderUnavailable
from app.scoring import run_round
from jobagent.costs import Usage
from jobagent.factcheck import check_facts, parse_facts
from jobagent.resume_tex import TexDocument, parse, render as render_tex
from jobagent.tailor import AuditResult, TailoringResult
from resume_samples import jake_resume, word_resume
from test_resumes import TEX, stored_files, upload

PW = "correct horse battery"


# ---------------------------------------------------------------- reading and editing Word resumes

def test_word_resume_lines_are_found():
    doc = DocxDocument(word_resume())
    kinds = {u.id: u.kind for u in doc.units}
    assert kinds == {"S1": "summary", "K1": "skill", "K2": "skill", **{f"B{i}": "bullet" for i in range(1, 8)}}
    by_id = {u.id: u for u in doc.units}
    assert by_id["K1"].label == "Languages" and by_id["K1"].text == "Python, SQL, R"
    assert by_id["B4"].text == "Forecasted lab demand with time-series models in Python."   # typed • removed
    # Bullets in different places are different lists (moves stay inside a list).
    assert len({by_id[f"B{i}"].block for i in (1, 2, 3)}) == 1
    assert by_id["B1"].block != by_id["B4"].block != by_id["B6"].block
    text = doc.render()
    assert "## EXPERIENCE" in text and "[K1] Languages: Python, SQL, R" in text
    assert "Data Analyst, Acme Health, 2023 to 2024" in text   # a bold job line with a date is not a heading


def paragraphs(data: bytes):
    d = Document(BytesIO(data))
    return [(p.text, [(r.text, r.bold, r.italic) for r in p.runs]) for p in d.paragraphs]


def test_word_edits_keep_the_formatting():
    doc = DocxDocument(word_resume())
    out = doc.apply([
        dict(op="rewrite", target_id="K1", new_text="SQL, Python"),
        dict(op="rewrite", target_id="B1", new_text="Built a dashboard of 12 clinic KPIs."),
        dict(op="rewrite", target_id="B4", new_text="Forecasted lab demand in Python."),
        dict(op="add", target_id="B1", new_text="A new bullet."),
        dict(op="move", target_id="B3", anchor_id="B1", position="before"),
        dict(op="remove", target_id="B5"),
    ])
    pars = paragraphs(out)
    texts = [t for t, _ in pars]
    skills = next(runs for t, runs in pars if t.startswith("Languages"))
    assert skills[0] == ("Languages:", True, None)                   # the bold label stays bold
    assert "".join(r[0] for r in skills).endswith("SQL, Python") and not skills[-1][1]   # the list isn't bold
    b1 = next(runs for t, runs in pars if t.startswith("Built a dashboard"))
    assert b1 == [("Built a dashboard of 12 clinic KPIs.", None, True)]  # keeps the bullet's own italic
    assert ("A new bullet.", [("A new bullet.", None, True)]) in pars    # copies the bullet it follows
    assert texts.index("Presented findings to clinic managers every month.") < texts.index("Built a dashboard of 12 clinic KPIs.")
    assert "•\tForecasted lab demand in Python." in texts                 # the typed bullet character stays
    assert not any("reviewed by two faculty" in t for t in texts)
    styles = {p.text: p.style.name for p in Document(BytesIO(out)).paragraphs}
    assert styles["A new bullet."] == "List Bullet"


def test_word_table_cell_keeps_a_paragraph():
    doc = DocxDocument(word_resume())
    out = doc.apply([dict(op="remove", target_id="B6"), dict(op="remove", target_id="B7")])
    cell = Document(BytesIO(out)).tables[0].cell(0, 1)
    assert len(cell.paragraphs) == 1 and cell.paragraphs[0].text == ""   # Word needs one paragraph per cell


def test_word_edits_re_read_cleanly():
    doc = DocxDocument(word_resume())
    out = doc.apply([dict(op="add", target_id="B2", new_text="Another, with a comma & 50% sign.")])
    again = DocxDocument(out)
    assert any(u.text == "Another, with a comma & 50% sign." for u in again.units)
    assert len([u for u in again.units if u.kind == "bullet"]) == 8


# ---------------------------------------------------------------- LaTeX templates other than the CLI's own

def test_jake_style_latex():
    tex = jake_resume()
    units = parse(tex)
    assert [u.kind for u in units].count("skill") == 2 and [u.kind for u in units].count("bullet") == 5
    assert not any("commented out" in u.text for u in units)
    assert not any("Readmission Model" in u.text for u in units if u.kind == "bullet")   # heading item skipped
    doc = TexDocument(tex, compiler=lambda t: (b"%PDF", 1, ""))
    out = doc.apply([dict(op="rewrite", target_id="B1", new_text="Built SQL reports & dashboards, 100% on time"),
                     dict(op="add", target_id="B3", new_text="A new bullet"),
                     dict(op="rewrite", target_id="K2", new_text="Tableau, Git")])
    assert "\\resumeItem{Built SQL reports \\& dashboards, 100\\% on time}" in out   # LaTeX special characters escaped
    assert "\\resumeItem{A new bullet}" in out
    assert "\\textbf{Tools}{: Tableau, Git}" in out
    view = render_tex(tex, units)
    assert "Sam Sample" in view and "\\" not in view and "leftmargin" not in view


def test_abbreviations_keep_a_normal_space():
    from jobagent.resume_tex import plain_to_latex
    assert plain_to_latex("M.S. Statistics, normal vs. abnormal, e.g. SQL. Next") == \
        "M.S.\\ Statistics, normal vs.\\ abnormal, e.g.\\ SQL. Next"


def test_plain_itemize_latex():
    units = parse(TEX.decode())
    assert [u.kind for u in units] == ["bullet"] * 8 and units[0].text.endswith("number 0.")


# ---------------------------------------------------------------- facts typed on the website

def test_typed_facts_all_count_as_confirmed():
    facts, not_held = parse_facts("I used Excel and Looker daily at Acme for 40 reports.\n\n## Confirmed not held\n- AWS")
    assert "Excel" in facts and not_held == ["AWS"]
    units = parse(TEX.decode())
    edits = [dict(op="rewrite", target_id="B1", new_text="Built 40 Excel reports"),
             dict(op="rewrite", target_id="B2", new_text="Used AWS for analysis")]
    problems, _ = check_facts(edits, units, "resume text", "I built 40 reports in Excel.\n\n## Confirmed not held\n- AWS")
    assert 1 not in problems and any("AWS" in p for p in problems[2])


def test_unreadable_latex_is_explained():
    with pytest.raises(tailoring.CantTailor, match="structure"):
        tailoring.open_document("latex", b"\\begin{document}\\begin{itemize}\\resumeItem{never closed\\end{itemize}")
    with pytest.raises(tailoring.CantTailor, match="too long"):
        tailoring.open_document("latex", b"x" * 300_000)


def test_xelatex_only_for_fontspec():
    assert render.latex_engine("\\usepackage{fontspec}") == "xelatex"
    assert render.latex_engine("\\usepackage[T1]{fontenc}") == "pdflatex"


# ---------------------------------------------------------------- the website flow (fake mode, free)

@pytest.fixture
def job(db):
    b = Board(source="greenhouse", slug="acme", full_listing=True)
    db.add(b)
    db.flush()
    db.add(Job(id="gh:acme:1", board_id=b.id, company="Acme Health", title="Data Analyst", location="Remote",
               url="https://x", description="Analyze data with SQL."))
    db.commit()
    return "gh:acme:1"


def member(make_client, email="a@example.com", resume=("cv.tex", TEX)):
    c = make_client()
    assert c.post("/api/auth/signup", json={"email": email, "password": PW}).status_code == 201
    if resume:
        assert upload(c, *resume).status_code == 201
    assert c.put("/api/profile", json={"preferences": "Entry-level data roles", "facts": ""}).status_code == 200
    return c


def saved(c, job_id):
    r = c.post("/api/matches", json={"job_id": job_id})
    assert r.status_code == 201
    return r.json()["id"]


def calls(db, step=None):
    q = select(func.count()).select_from(ApiCall)
    return db.scalar(q.where(ApiCall.step == step) if step else q)


def test_tailoring_needs_a_login_and_ai_turned_on(client, make_client, db, job):
    assert client.post("/api/matches/1/tailor").status_code == 401
    assert client.get("/api/tailorings/1").status_code == 401
    c = member(make_client)
    match = saved(c, job)
    r = c.post(f"/api/matches/{match}/tailor")
    assert r.status_code == 409 and "turned off" in r.json()["detail"]


def test_tailoring_needs_a_resume(make_client, db, job, settings):
    settings(scorer_mode="fake")
    c = member(make_client, resume=None)
    r = c.post(f"/api/matches/{saved(c, job)}/tailor")
    assert r.status_code == 409 and "resume" in r.json()["detail"]


def test_fake_tailoring_end_to_end(make_client, db, job, settings):
    settings(scorer_mode="fake")
    c = member(make_client)
    match = saved(c, job)
    t = c.post(f"/api/matches/{match}/tailor").json()
    assert t["status"] == "queued" and t["waiting_for"] == "analysis"     # the full analysis comes first
    assert c.post(f"/api/matches/{match}/tailor").status_code == 409     # one at a time per job

    report = run_round(db)
    assert report.analyzed == 1 and report.tailored == 1
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "done" and t["test_only"] and t["cost_usd"] == 0
    assert t["has_file"] and t["has_pdf"] and t["pages"] == 1 and t["file_name"] == "Resume_Test_Data-Analyst"
    edit = t["report"]["applied_edits"][0]
    assert edit["op"] == "move" and t["report"]["originals"][edit["target_id"]]
    assert t["report"]["result"]["questions"]

    tex = c.get(f"/api/tailorings/{t['id']}/download").content.decode()
    assert tex.index("project number 1.") < tex.index("project number 0.")   # the fake moves the 2nd bullet first
    r = c.get(f"/api/tailorings/{t['id']}/download?kind=pdf")
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == "attachment; filename*=UTF-8''Resume_Test_Data-Analyst.pdf"
    assert r.headers["cache-control"] == "private, no-store"
    assert [x["id"] for x in c.get(f"/api/matches/{match}/tailorings").json()] == [t["id"]]

    other = member(make_client, "b@example.com")
    assert other.get(f"/api/tailorings/{t['id']}").status_code == 404
    assert other.get(f"/api/tailorings/{t['id']}/download").status_code == 404
    assert other.get(f"/api/matches/{match}/tailorings").status_code == 404

    files_before = len(stored_files())
    assert c.delete(f"/api/tailorings/{t['id']}").status_code == 204
    assert len(stored_files()) == files_before - 2 and c.get(f"/api/tailorings/{t['id']}").status_code == 404


def test_word_resume_is_tailored_as_word(make_client, db, job, settings):
    settings(scorer_mode="fake")
    c = member(make_client, resume=("cv.docx", word_resume()))
    match = saved(c, job)
    t = c.post(f"/api/matches/{match}/tailor").json()
    assert t["format"] == "docx"
    run_round(db)
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "done"
    r = c.get(f"/api/tailorings/{t['id']}/download")
    assert r.headers["content-disposition"].endswith(".docx")
    texts = [p.text for p in Document(BytesIO(r.content)).paragraphs]
    assert texts.index("Cleaned 40,000 patient visit records in SQL to find scheduling delays.") < \
        texts.index("Built a Tableau dashboard tracking 12 clinic KPIs for operations staff.")


def test_removing_a_saved_match_removes_its_files(make_client, db, job, settings):
    settings(scorer_mode="fake")
    c = member(make_client)
    match = saved(c, job)
    c.post(f"/api/matches/{match}/tailor")
    run_round(db)
    before = len(stored_files())
    assert c.delete(f"/api/matches/{match}").status_code == 204
    assert len(stored_files()) == before - 2 and db.scalar(select(func.count()).select_from(TailoredResume)) == 0


def test_a_resume_without_bullets_fails_before_any_call(make_client, db, job, settings):
    settings(scorer_mode="fake")
    flat = (b"\\documentclass{article}\\begin{document}\\section{Experience}Data Analyst at Acme Health, where "
            b"I built models that predict hospital readmissions and wrote weekly reports. " * 3 + b"\\end{document}")
    c = member(make_client, resume=("cv.tex", flat))
    t = c.post(f"/api/matches/{saved(c, job)}/tailor").json()
    run_round(db)
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "failed" and "bullet points" in t["error"]
    assert calls(db, "tailor") == 0


def test_a_resume_that_doesnt_compile_fails_with_the_reason(make_client, db, job, settings, monkeypatch):
    settings(scorer_mode="fake")
    monkeypatch.setattr(render, "render_latex", lambda tex: Rendered(None, 0, "! LaTeX Error: File `custom.cls' not found."))
    c = member(make_client)
    t = c.post(f"/api/matches/{saved(c, job)}/tailor").json()
    run_round(db)
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "failed" and "custom.cls" in t["error"] and calls(db, "tailor") == 0


def test_no_sandbox_means_wait_not_fail(make_client, db, job, settings, monkeypatch):
    settings(scorer_mode="fake")

    def down(tex):
        raise RenderUnavailable("Cannot connect to the Docker daemon")
    monkeypatch.setattr(render, "render_latex", down)
    c = member(make_client)
    t = c.post(f"/api/matches/{saved(c, job)}/tailor").json()
    report = run_round(db)
    assert "PDF builder" in report.stopped
    assert c.get(f"/api/tailorings/{t['id']}").json()["status"] == "queued"


def test_spending_limits(make_client, db, job, settings):
    settings(scorer_mode="fake", monthly_budget_free_usd=0.50)
    c = member(make_client)
    match = saved(c, job)
    r = c.post(f"/api/matches/{match}/tailor")       # needs about $0.60 + $0.20 for the analysis
    assert r.status_code == 409 and "credit" in r.json()["detail"]

    settings(monthly_budget_free_usd=2.00)
    t = c.post(f"/api/matches/{match}/tailor").json()
    db.add(ApiCall(user_id=1, step="screen", model="claude-opus-5-5", input_tokens=0, output_tokens=0,
                   cache_write_tokens=0, cache_read_tokens=0, cost_usd=1.70))
    db.commit()
    run_round(db)       # the analysis ($0.20 estimate) still fits; the tailoring ($0.60) doesn't
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "queued" and t["waiting_for"] == "limit"


# ---------------------------------------------------------------- the paid path, against a stub

class StubClaude:
    """Stands in for jobagent.tailor._call: answers from `plan` and bills like Opus 5.5
    (2,000 input, 1,000 output, 10,000 cache-write tokens = $0.078 per call)."""

    def __init__(self, plan):
        self.plan, self.models = list(plan), []

    def __call__(self, client, model, effort, system, messages, schema, usage):
        self.models.append((model, effort, schema.__name__))
        usage.tokens.update({"in": 2000, "out": 1000, "cache_write": 10_000})
        return SimpleNamespace(parsed_output=self.plan.pop(0), content=[])


def tailored(edits, decision="tailor"):
    return TailoringResult(decision=decision, decision_reason="r", strategy=["s"], edits=edits, remaining_gaps=[],
                           questions=[], limitations=[], industry="HealthTech", company_short="Acme")


def edit(**kw):
    return dict(reason="r", evidence_source="B1", meaning_changed=False, **kw)


@pytest.fixture
def live(settings, monkeypatch):
    settings(scorer_mode="live")
    monkeypatch.setattr(tailoring.anthropic, "Anthropic", lambda: object())   # the stub never uses the client


def test_live_tailoring_checks_revises_audits_and_bills(make_client, db, job, live, monkeypatch):
    c = member(make_client)
    match_id = saved(c, job)
    from app.models import JobMatch
    m = db.get(JobMatch, match_id)
    m.analysis = {"overall_score": 70, "summary": "fits"}
    db.commit()
    bullet = parse(TEX.decode())[0]
    stub = StubClaude([
        tailored([edit(op="rewrite", target_id="B1", target_text=bullet.text, new_text="Cut costs by 37% using Snowflake")]),
        tailored([edit(op="rewrite", target_id="B1", target_text=bullet.text, new_text="Built a readmission model for the care team")]),
        AuditResult(overall_verdict="ok", findings=[], unverified_claims=[], readability_notes=[],
                    sources_sufficient=True, limitations=[]),
    ])
    monkeypatch.setattr(tailoring, "_call", stub)
    t = c.post(f"/api/matches/{match_id}/tailor").json()
    assert t["waiting_for"] is None
    run_round(db)
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "done" and not t["test_only"]
    rounds = t["report"]["rounds"]
    assert len(rounds) == 2 and "37" in rounds[0]["feedback"] and "snowflake" in rounds[0]["feedback"]
    assert t["report"]["applied_edits"][0]["new_text"] == "Built a readmission model for the care team"
    assert [x[2] for x in stub.models] == ["TailoringResult", "TailoringResult", "AuditResult"]
    assert stub.models[0][:2] == ("claude-opus-5-5", "medium")
    assert calls(db, "tailor") == 2 and calls(db, "audit") == 1
    assert t["cost_usd"] == pytest.approx(3 * 0.078)
    assert t["file_name"] == "Resume_Acme_Data-Analyst"


def test_live_skip_is_reported_and_billed(make_client, db, job, live, monkeypatch):
    c = member(make_client)
    match_id = saved(c, job)
    from app.models import JobMatch
    db.get(JobMatch, match_id).analysis = {"overall_score": 20}
    db.commit()
    monkeypatch.setattr(tailoring, "_call", StubClaude([tailored([], decision="skip")]))
    t = c.post(f"/api/matches/{match_id}/tailor").json()
    run_round(db)
    t = c.get(f"/api/tailorings/{t['id']}").json()
    assert t["status"] == "skipped" and not t["has_file"] and calls(db, "tailor") == 1


# ---------------------------------------------------------------- the real sandbox (needs Docker)

def sandbox_ready() -> bool:
    docker = shutil.which("docker") or "/usr/local/bin/docker"
    try:
        return subprocess.run([docker, "image", "inspect", "jobagents-render:1"], capture_output=True,
                              timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


sandbox = pytest.mark.skipif(not sandbox_ready(), reason="Docker or the jobagents-render image isn't available")


@pytest.fixture
def real_sandbox(settings):
    settings(renderer="docker")


def pdf_text(pdf: bytes) -> str:
    from pypdf import PdfReader
    return "".join(p.extract_text() for p in PdfReader(BytesIO(pdf)).pages)


@sandbox
def test_sandbox_builds_latex_and_word(real_sandbox):
    r = render.render_latex(jake_resume())
    assert r.error == "" and r.pages == 1 and "Sam Sample" in pdf_text(r.pdf)
    r = render.render_docx(word_resume())
    assert r.error == "" and r.pages == 1 and "Alex Example" in pdf_text(r.pdf)


@sandbox
def test_sandbox_blocks_reading_files_and_running_commands(real_sandbox):
    doc = ("\\documentclass{article}\\begin{document}"
           "\\immediate\\write18{echo made > made.tex}\\IfFileExists{made.tex}{RAN}{NOCOMMAND} "
           "\\IfFileExists{/etc/hostname}{READ}{NOREAD}\\end{document}")
    text = pdf_text(render.render_latex(doc).pdf)
    assert "NOCOMMAND" in text and "NOREAD" in text


@sandbox
def test_sandbox_stops_endless_loops(real_sandbox):
    r = render.render_latex("\\documentclass{article}\\begin{document}\\def\\x{\\x}\\x\\end{document}")
    assert r.pdf is None and "too long" in r.error
