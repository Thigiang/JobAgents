"""Sample resumes for tests: a Word file built here, and a LaTeX file in the widely used "Jake's resume" style."""
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.shared import Pt

FIXTURES = Path(__file__).parent / "fixtures"


def word_resume() -> bytes:
    """A typical Word resume: capitalized headings, a summary, labeled skills (bold label), a bold job line,
    Word list bullets, a typed • bullet, and a two-column table holding more bullets."""
    d = Document()
    d.add_paragraph("Alex Example").runs[0].font.size = Pt(18)
    d.add_paragraph("San Jose, CA | alex@example.com")
    d.add_paragraph("SUMMARY")
    d.add_paragraph("Data analyst with research experience in Python and SQL, building dashboards for clinical teams.")
    d.add_paragraph("SKILLS")
    p = d.add_paragraph()
    p.add_run("Languages:").bold = True
    p.add_run(" Python, SQL, R")
    p = d.add_paragraph()
    p.add_run("Tools:").bold = True
    p.add_run(" Tableau, Excel, Git")
    d.add_paragraph("EXPERIENCE")
    d.add_paragraph().add_run("Data Analyst, Acme Health, 2023 to 2024").bold = True
    first = d.add_paragraph("Built a Tableau dashboard tracking 12 clinic KPIs for operations staff.", style="List Bullet")
    first.runs[0].italic = True
    d.add_paragraph("Cleaned 40,000 patient visit records in SQL to find scheduling delays.", style="List Bullet")
    d.add_paragraph("Presented findings to clinic managers every month.", style="List Bullet")
    d.add_paragraph().add_run("Research Assistant, State University, 2022").bold = True
    d.add_paragraph("•\tForecasted lab demand with time-series models in Python.")
    d.add_paragraph("•\tWrote analysis code reviewed by two faculty members.")
    d.add_paragraph("PROJECTS")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Readmission model"
    t.cell(0, 1).paragraphs[0].text = "Trained a logistic regression on 5,000 discharges."
    t.cell(0, 1).paragraphs[0].style = d.styles["List Bullet"]
    t.cell(0, 1).add_paragraph("Reported calibration to the course team.", style="List Bullet")
    d.add_paragraph("EDUCATION")
    d.add_paragraph("M.S. Statistics, State University, 2023")
    out = BytesIO()
    d.save(out)
    return out.getvalue()


def jake_resume() -> str:
    return (FIXTURES / "jake_style.tex").read_text()
