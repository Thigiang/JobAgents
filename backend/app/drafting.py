"""Drafting application answers: a short cover letter, or an answer to one question from the employer's form.

Only on the user's request, and built like tailoring so it stays truthful:
  1. Claude drafts from the user's resume and confirmed facts only, listing the evidence for each claim and
     leaving [bracketed placeholders] for personal reasons it can't know.
  2. Free checks (the CLI's fact checker): no number, tool or years-of-experience claim that isn't in the
     resume or facts, and nothing the user said they don't have. Problems go back for one revision.
  3. An independent reviewer checks the draft and fixes CRITICAL/HIGH/MEDIUM problems with minimal changes.
At most 3 calls (2 drafts, 1 review); the spending limits are checked before starting.
"""
import logging
import re
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Literal

import anthropic
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from jobagent import factcheck
from jobagent.sources import strip_boilerplate
from jobagent.tailor import Refused

from . import PROJECT_ROOT
from .config import get_settings
from .models import ApplicationDraft, Job, JobMatch, Profile, Resume, User
from .scoring import StopRound, active_resume, now, spending_block
from .tailoring import Caller

log = logging.getLogger("jobagents.drafting")
PROMPTS = PROJECT_ROOT / "prompts"
CLAIM_TIMEOUT = timedelta(minutes=10)
MAX_ATTEMPTS = 2


# ---------------------------------------------------------------- what Claude returns

class Claim(BaseModel):
    claim: str
    evidence: str = Field(description="The resume line or supplemental fact that supports it.")


class Placeholder(BaseModel):
    placeholder: str = Field(description="The bracketed text exactly as it appears in the answer.")
    what_to_write: str


class DraftResult(BaseModel):
    answer: str
    claims: list[Claim]
    placeholders: list[Placeholder]
    limitations: list[str]


class ReviewFinding(BaseModel):
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    issue: str


class ReviewResult(BaseModel):
    overall_verdict: str
    findings: list[ReviewFinding]
    revised_answer: str = Field(description="The full corrected answer if any finding is CRITICAL, HIGH or MEDIUM; else empty.")
    limitations: list[str]


# ---------------------------------------------------------------- the pipeline

def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", text))


def _request_text(kind: str, question: str, max_words: int) -> str:
    what = ("A short cover letter for this application." if kind == "cover_letter"
            else f"An answer to this question from the employer's application form:\n{question.strip()}")
    return f"{what}\nWord limit: {max_words} words."


def _checks(answer: str, resume_text: str, facts: str, max_words: int) -> tuple[list[str], list[str]]:
    """(problems that need a revision, warnings for the reviewer)."""
    # Placeholders like "[2 sentences on ...]" are instructions to the user, not claims: leave them out of the checks.
    claims_only = re.sub(r"\[[^\]\n]*\]", " ", answer)
    edit = [{"op": "add", "target_id": "-", "new_text": claims_only}]
    problems, warnings = factcheck.check_facts(edit, [], resume_text, facts)
    found = list(problems.get(1, []))
    # A few words over isn't worth a paid revision (counts differ slightly between counters anyway).
    if word_count(answer) > max_words + max(5, max_words // 20):
        found.append(f"the answer has {word_count(answer)} words; the limit is {max_words}")
    return found, list(warnings.get(1, []))


def run_draft(resume_text: str, facts: str, preferences: str, job: dict, match_summary: str, kind: str,
              question: str, max_words: int, call, max_revisions: int = 1) -> tuple[str, dict]:
    """Returns (final answer, report). `call(step, system, messages, schema)` makes one Claude call."""
    system = [{"type": "text", "cache_control": {"type": "ephemeral"}, "text": (
        f"{(PROMPTS / 'application_answer_prompt.md').read_text().strip()}\n\n"
        f"<SOURCE_RESUME>\n{resume_text.strip()}\n</SOURCE_RESUME>\n\n"
        f"<VERIFIED_SUPPLEMENTAL_FACTS>\n{facts.strip()}\n</VERIFIED_SUPPLEMENTAL_FACTS>\n\n"
        f"<CANDIDATE_PREFERENCES>\n{preferences.strip()}\n</CANDIDATE_PREFERENCES>\n")}]
    request = _request_text(kind, question, max_words)
    job_block = (f"<JOB_DESCRIPTION>\nJob title: {job['title']}\nCompany: {job['company']}\nLocation: {job['location']}\n\n"
                 f"{strip_boilerplate(job['description'])}\n</JOB_DESCRIPTION>\n\n"
                 f"<MATCH_SUMMARY>\n{match_summary.strip() or '(none)'}\n</MATCH_SUMMARY>\n\n"
                 f"<REQUEST>\n{request}\n</REQUEST>")
    messages = [{"role": "user", "content": job_block}]
    rounds = []
    for attempt in range(max_revisions + 1):
        response = call("draft", system, messages, DraftResult)
        draft: DraftResult = response.parsed_output
        problems, warnings = _checks(draft.answer, resume_text, facts, max_words)
        rounds.append({"words": word_count(draft.answer), "problems": problems})
        if not problems or attempt == max_revisions:
            break
        feedback = "\n".join(f"- {p}" for p in problems)
        messages += [{"role": "assistant", "content": response.content},
                     {"role": "user", "content": f"<WORKFLOW_FEEDBACK>\n{feedback}\n</WORKFLOW_FEEDBACK>\n\n"
                      "Fix these problems and return the complete result again."}]

    review_system = [{"type": "text", "cache_control": {"type": "ephemeral"}, "text": (
        f"{(PROMPTS / 'application_answer_review_prompt.md').read_text().strip()}\n\n"
        f"<ORIGINAL_RESUME>\n{resume_text.strip()}\n</ORIGINAL_RESUME>\n\n"
        f"<VERIFIED_SUPPLEMENTAL_FACTS>\n{facts.strip()}\n</VERIFIED_SUPPLEMENTAL_FACTS>\n\n"
        f"<CANDIDATE_PREFERENCES>\n{preferences.strip()}\n</CANDIDATE_PREFERENCES>\n")}]
    notes = problems + warnings
    review_msg = (f"<JOB_DESCRIPTION>\nJob title: {job['title']}\nCompany: {job['company']}\n\n"
                  f"{strip_boilerplate(job['description'])}\n</JOB_DESCRIPTION>\n\n<REQUEST>\n{request}\n</REQUEST>\n\n"
                  f"<DRAFT>\n{draft.answer}\n"
                  + (f"\nAutomated check notes: {'; '.join(notes)}\n" if notes else "")
                  + "</DRAFT>\n\nReview this draft.")
    review: ReviewResult = call("review", review_system, [{"role": "user", "content": review_msg}], ReviewResult).parsed_output

    answer, review_action, rejected_because = draft.answer, None, []
    serious = [f for f in review.findings if f.severity != "LOW"]
    if serious and review.revised_answer.strip():
        fixed_problems, _ = _checks(review.revised_answer, resume_text, facts, max_words)
        if not fixed_problems:
            answer, review_action = review.revised_answer.strip(), "revised"
        else:
            review_action = "revision_rejected"   # the reviewer's own wording failed the checks: keep the draft, show findings
            rejected_because = fixed_problems
    final_problems, _ = _checks(answer, resume_text, facts, max_words)
    placeholders = [p.model_dump() for p in draft.placeholders if p.placeholder in answer]
    placeholders += [{"placeholder": m, "what_to_write": ""} for m in re.findall(r"\[[^\]\n]{3,200}\]", answer)
                     if m not in {p["placeholder"] for p in placeholders}]
    report = {"claims": [c.model_dump() for c in draft.claims], "placeholders": placeholders,
              "limitations": draft.limitations + review.limitations, "rounds": rounds,
              "review": {"verdict": review.overall_verdict, "findings": [f.model_dump() for f in review.findings],
                         "action": review_action, "rejected_because": rejected_because},
              "unresolved": final_problems, "words": word_count(answer)}
    return answer, report


# ---------------------------------------------------------------- test mode

def _fake_response(step, system, schema):
    text = system[0]["text"]
    resume = text[text.find("<SOURCE_RESUME>") + len("<SOURCE_RESUME>"):text.find("</SOURCE_RESUME>")].strip()
    first = next((l.strip("-• ").strip() for l in resume.splitlines() if len(l.split()) >= 6), "my experience")
    if schema is ReviewResult:
        out = ReviewResult(overall_verdict="Test review: no AI was used. 0 issues.", findings=[], revised_answer="",
                           limitations=["Test review"])
    else:
        answer = (f"Test draft, made without AI. One thing from my resume that fits this role: {first} "
                  "[one sentence on why this company matters to you]")
        out = DraftResult(answer=answer, claims=[Claim(claim=first, evidence="Resume")],
                          placeholders=[Placeholder(placeholder="[one sentence on why this company matters to you]",
                                                    what_to_write="Your own reason, in one sentence.")],
                          limitations=["Test draft"])
    return SimpleNamespace(parsed_output=out, content=[])


# ---------------------------------------------------------------- the worker's step

def _waiting():
    return or_(ApplicationDraft.status == "queued",
               (ApplicationDraft.status == "running") & (ApplicationDraft.started_at < now() - CLAIM_TIMEOUT))


def _claim(db: Session, user: User) -> ApplicationDraft | None:
    d = db.scalar(select(ApplicationDraft).where(ApplicationDraft.user_id == user.id, _waiting())
                  .order_by(ApplicationDraft.requested_at).limit(1).with_for_update(skip_locked=True))
    if d is not None:
        d.status, d.started_at, d.attempts = "running", now(), d.attempts + 1
    db.commit()
    return d


def _finish(d: ApplicationDraft, status: str, error: str | None = None):
    d.status, d.error, d.finished_at = status, error, now()


def draft_one(db: Session, user: User, d: ApplicationDraft) -> None:
    s = get_settings()
    match = db.get(JobMatch, d.match_id)
    job = db.get(Job, match.job_id)
    resume: Resume | None = active_resume(db, user.id)
    profile = db.get(Profile, user.id)
    fake = s.scorer_mode == "fake"
    caller = Caller(db, user.id, job.id, fake_mode=fake,
                    pick=lambda step: (s.drafting_model, s.drafting_effort) if step == "draft" else (s.audit_model, s.review_effort),
                    fake=_fake_response)
    verdict = match.analysis or match.verdict or {}
    summary = "\n".join([verdict.get("summary") or ""]
                        + [f"Strength: {x}" for x in verdict.get("top_strengths") or []]
                        + [f"Gap: {x}" for x in verdict.get("top_gaps_or_uncertainties") or []])
    try:
        if resume is None:
            raise ValueError("no resume")
        answer, report = run_draft(resume.text, profile.facts if profile else "", profile.preferences if profile else "",
                                   dict(title=job.title, company=job.company, location=job.location or "",
                                        description=job.description or ""),
                                   summary, d.kind, d.question, d.max_words, caller, s.drafting_max_revisions)
    except ValueError:
        _finish(d, "failed", "Upload a resume first; drafts are written from it.")
    except Refused:
        _finish(d, "failed", "The AI declined to write this answer.")
    except anthropic.AuthenticationError:
        d.status, d.started_at, d.attempts = "queued", None, d.attempts - 1
        db.commit()
        raise StopRound("The Claude API key is missing or wrong.") from None
    except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
        d.status, d.started_at = "queued", None
        db.commit()
        raise StopRound(f"Claude is busy or unreachable ({type(e).__name__}); trying again later.") from None
    except Exception:
        log.exception("draft %s failed", d.id)
        if d.attempts >= MAX_ATTEMPTS:
            _finish(d, "failed", "Drafting failed because of a problem on our side.")
        else:
            d.status, d.started_at = "queued", None
    else:
        d.text, d.report, d.test_only = answer, report, fake
        _finish(d, "done")
    d.cost_usd = Decimal(str(round(float(d.cost_usd or 0) + caller.spent, 5)))
    db.commit()


def run_drafts(db: Session, users: list[User], report) -> None:
    """One draft per user per round, oldest request first."""
    from .scoring import STOP
    s = get_settings()
    for user in users:
        if STOP.is_set():
            return
        if spending_block(db, user, s.drafting_estimate_usd):
            continue
        d = _claim(db, user)
        if d is not None:
            draft_one(db, user, d)
            report.drafted += 1
