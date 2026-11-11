"""Tailoring a user's resume to one job: the work the background worker does after scoring.

The flow is the command-line tool's own (jobagent/tailor.run_tailoring): Claude proposes edits to numbered
lines; free automated checks reject invented numbers, tools and durations; the resume is rebuilt to check its
length and Claude revises; an independent auditor reviews the changed lines; the result is checked to fit the
page limit. What the website adds:

  - the user's own file, LaTeX or Word, edited in place (docx_resume.py for Word), so their design stays;
  - every build happens in the sandbox (render.py), never on the server itself;
  - the page limit is the length of the user's own resume;
  - spending limits are checked before a tailoring starts; it then makes at most
    1 + tailoring_max_revisions tailoring calls and 1 audit call, so its cost is bounded;
  - every call is logged in api_calls, and the result is saved per user (tailored file, PDF, report).

It needs the job's full analysis. If the match doesn't have one, asking to tailor also asks for the analysis,
which the worker does first.
"""
import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import anthropic
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from jobagent.costs import Usage
from jobagent.resume_tex import TexDocument
from jobagent.tailor import AuditResult, Prompts, Refused, TailoringResult, _call, _slug, run_tailoring

from . import PROJECT_ROOT
from .config import get_settings
from .docx_resume import DocxDocument
from .models import Job, JobMatch, Profile, Resume, TailoredResume, User
from .render import RenderUnavailable, latex_compiler
from .scoring import FAKE_MODEL, StopRound, log_call, now, spending_block
from .storage import get_store

log = logging.getLogger("jobagents.tailoring")
PROMPTS = PROJECT_ROOT / "prompts"
CLAIM_TIMEOUT = timedelta(minutes=20)  # a tailoring started longer ago than this was left by a stopped worker
MAX_ATTEMPTS = 2


class CantTailor(Exception):
    """A problem with this resume or job that retrying won't fix. The message is shown to the user."""


MAX_LATEX_CHARS = 200_000   # resumes are ~10,000; far bigger isn't a resume and would slow the reader down


def open_document(fmt: str, data: bytes):
    try:
        if fmt == "latex":
            tex = data.decode("utf-8", errors="replace")
            if len(tex) > MAX_LATEX_CHARS:
                raise CantTailor("This LaTeX file is too long to be a resume, so it can't be tailored.")
            return TexDocument(tex, latex_compiler)
        if fmt == "docx":
            return DocxDocument(data)
    except ValueError:      # e.g. unbalanced braces in the LaTeX
        raise CantTailor("We couldn't read the structure of this file (for example, a { without its }).") from None
    raise CantTailor("Only Word and LaTeX resumes can be tailored.")


def prompts(page_limit: int, preferences: str) -> Prompts:
    config = (PROMPTS / "resume_tailoring_config_website.md").read_text().strip()
    config += f"\n\n## Page limit\n- {page_limit} page{'s' if page_limit != 1 else ''}"
    config += "\n\n## Candidate preferences\n" + (preferences.strip() or "(none given)")
    return Prompts((PROMPTS / "resume_tailoring_master_prompt.md").read_text(), config,
                   (PROMPTS / "resume_auditor_prompt.md").read_text())


# ---------------------------------------------------------------- Claude, real or fake

@dataclass
class Caller:
    """Makes a pipeline's Claude calls and logs each one's cost against the user.
    `pick(step)` gives (model, effort) for a step; `fake(step, system, schema)` answers in test mode."""
    db: Session
    user_id: int
    job_id: str
    fake_mode: bool
    pick: object = None
    fake: object = None
    spent: float = 0.0

    def __post_init__(self):
        self.client = None if self.fake_mode else anthropic.Anthropic()
        if self.pick is None:      # tailoring's own models
            s = get_settings()
            self.pick = lambda step: (s.audit_model if step == "audit" else s.tailoring_model, s.tailoring_effort)
        if self.fake is None:
            self.fake = _fake_response

    def __call__(self, step, system, messages, schema):
        if self.fake_mode:
            response = self.fake(step, system, schema)
            self._log(step, Usage(FAKE_MODEL))
            return response
        model, effort = self.pick(step)
        usage = Usage(model)
        try:
            return _call(self.client, model, effort, system, messages, schema, usage)
        finally:   # a call that was answered is billed even if its result can't be used
            if any(usage.tokens.values()):
                self._log(step, usage)

    def _log(self, step, usage):
        log_call(self.db, self.user_id, self.job_id, step, usage)
        self.db.commit()
        self.spent += 0.0 if usage.model == FAKE_MODEL else (usage.cost() or get_settings().call_estimate_usd)


def _fake_response(step: str, system, schema):
    """Free stand-in for Claude while building: moves the second bullet of the first list to the top, and
    asks one question. Clearly marked as a test everywhere it shows."""
    text = system[0]["text"]
    resume = text[text.find("<SOURCE_RESUME>"):] if "<SOURCE_RESUME>" in text else ""
    bullets = re.findall(r"^\[(B\d+)\] - (.*)$", resume, re.M)
    if schema is AuditResult:
        out = AuditResult(overall_verdict="Test audit: no AI was used. 0 issues.", findings=[], unverified_claims=[],
                          readability_notes=[], sources_sufficient=True, limitations=["Test audit"])
    else:
        edits = []
        if len(bullets) >= 2:
            (first, _), (second, second_text) = bullets[0], bullets[1]
            edits.append(dict(op="move", target_id=second, target_text=second_text, anchor_id=first, position="before",
                              reason="Test edit: puts this bullet first.", evidence_source=second,
                              meaning_changed=False))
        out = TailoringResult(
            decision="tailor", decision_reason="Test tailoring made without AI.",
            strategy=["Test tailoring: one bullet moved up, no wording changed. No AI was used."], edits=edits,
            remaining_gaps=["Test gap"],
            questions=[dict(question="Test question: have you used this job's main tool at work?",
                            missing_evidence="-", why_it_matters="-", resume_section="Skills",
                            acceptable_evidence="-")],
            limitations=["Test tailoring"], industry="Test", company_short="Test")
    return SimpleNamespace(parsed_output=out, content=[])


# ---------------------------------------------------------------- the worker's step

def _waiting():
    stale = now() - CLAIM_TIMEOUT
    return or_(TailoredResume.status == "queued",
               (TailoredResume.status == "running") & (TailoredResume.started_at < stale))


def next_for(db: Session, user: User) -> TailoredResume | None:
    """Claim this user's oldest waiting tailoring whose job has its full analysis (or fail it if the
    analysis can't be done). SKIP LOCKED: two workers never take the same one."""
    s = get_settings()
    rows = db.execute(select(TailoredResume, JobMatch).join(JobMatch, TailoredResume.match_id == JobMatch.id)
                      .where(TailoredResume.user_id == user.id, _waiting())
                      .order_by(TailoredResume.requested_at)
                      .with_for_update(skip_locked=True, of=TailoredResume)).all()
    for t, match in rows:
        analysis_pending = match.analysis_requested_at is not None and (
            match.analyzed_at is None or match.analyzed_at < match.analysis_requested_at)
        if match.analysis is not None and not analysis_pending:
            t.status, t.started_at, t.attempts = "running", now(), t.attempts + 1
            db.commit()
            return t
        if match.score_attempts >= s.max_score_attempts:
            _finish(t, "failed", error="The job's full analysis couldn't be done, so the resume wasn't tailored. "
                                       + (match.score_error or ""))
        elif match.analysis_requested_at is None:
            match.analysis_requested_at = now()   # tailoring needs it; the analysis step picks it up next round
    db.commit()
    return None


def _finish(t: TailoredResume, status: str, error: str | None = None):
    t.status, t.error, t.finished_at = status, error, now()


def tailor_one(db: Session, user: User, t: TailoredResume) -> None:
    """Run one claimed tailoring to the end. Raises StopRound for problems that affect every job."""
    s = get_settings()
    match = db.get(JobMatch, t.match_id)
    job = db.get(Job, match.job_id)
    resume = db.get(Resume, t.resume_id) if t.resume_id else None
    profile = db.get(Profile, user.id)
    caller = Caller(db, user.id, job.id, fake_mode=s.scorer_mode == "fake")
    try:
        if resume is None:
            raise CantTailor("The resume this was asked for has been deleted. Upload or choose a resume and try again.")
        store = get_store()
        doc = open_document(t.format, store.read(resume.storage_key))
        if not any(u.kind in ("bullet", "summary") for u in doc.units):
            raise CantTailor("We couldn't find bullet points or a summary in this resume, so there is nothing we can "
                             "safely edit. Resumes with a bulleted list under each job work best.")
        original_pages, error = doc.pages(doc.apply([]))
        if error:
            raise CantTailor(f"Your {'LaTeX' if t.format == 'latex' else 'Word'} file couldn't be turned into a PDF "
                             f"on our system, so its length can't be checked: {error}")
        row = dict(title=job.title, company=job.company, location=job.location or "", url=job.url,
                   description=job.description or "")
        report, final = run_tailoring(doc, row, match.analysis, prompts(original_pages, profile.preferences if profile else ""),
                                      profile.facts if profile else "", original_pages, caller,
                                      s.tailoring_max_revisions, log=lambda m: log.info("tailoring %s: %s", t.id, m.strip()),
                                      anyway=t.anyway)
    except CantTailor as e:
        _finish(t, "failed", str(e))
    except RenderUnavailable as e:
        log.error("the PDF sandbox isn't available: %s", e)
        t.status, t.started_at, t.attempts = "queued", None, t.attempts - 1   # not the user's fault: retry later
        db.commit()
        raise StopRound("The PDF builder isn't running (Docker).") from None
    except Refused:
        _finish(t, "failed", "The AI declined to tailor for this posting.")
    except anthropic.AuthenticationError:
        t.status, t.started_at, t.attempts = "queued", None, t.attempts - 1
        db.commit()
        raise StopRound("The Claude API key is missing or wrong.") from None
    except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
        t.status, t.started_at = "queued", None
        db.commit()
        raise StopRound(f"Claude is busy or unreachable ({type(e).__name__}); trying again later.") from None
    except Exception:
        log.exception("tailoring %s failed", t.id)
        if t.attempts >= MAX_ATTEMPTS:
            _finish(t, "failed", "Tailoring failed because of a problem on our side.")
        else:
            t.status, t.started_at = "queued", None
    else:
        _save(t, job, doc, report, final, caller.fake_mode)
    t.cost_usd = Decimal(str(round((float(t.cost_usd or 0)) + caller.spent, 5)))
    db.commit()


def _save(t: TailoredResume, job: Job, doc, report: dict, final, fake: bool):
    t.report, t.test_only = report, fake
    if report["decision"] == "skip":
        _finish(t, "skipped")
        return
    store = get_store()
    source = final.encode() if isinstance(final, str) else final
    t.file_key = store.save(t.user_id, source, "tex" if t.format == "latex" else "docx")
    pdf, pages, error = doc.pdf(final)
    if pdf:
        t.pdf_key = store.save(t.user_id, pdf, "pdf")
    t.pages = pages or report.get("pages")
    company = report["result"].get("company_short") or job.company
    t.file_name = f"Resume_{_slug(company)[:40]}_{_slug(job.title)[:60]}".strip("_")
    _finish(t, "done", None if pdf else f"The tailored file is ready, but its PDF couldn't be made: {error}")


def run_tailorings(db: Session, users: list[User], report) -> None:
    """One tailoring per user per round (each takes a minute or two), oldest request first."""
    from .scoring import STOP
    s = get_settings()
    for user in users:
        if STOP.is_set():
            return
        if spending_block(db, user, s.tailoring_estimate_usd):
            continue    # stays queued; the job page says why
        t = next_for(db, user)
        if t is None:
            continue
        tailor_one(db, user, t)
        report.tailored += 1


def delete_files(t: TailoredResume) -> None:
    store = get_store()
    for key in (t.file_key, t.pdf_key):
        if key:
            store.delete(key)
