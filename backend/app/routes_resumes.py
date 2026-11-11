"""My resumes: upload, list, read, download, choose the active one, delete. Login required.

Someone else's resume is answered with 404, exactly like one that doesn't exist (see routes_matches.py).
"""
import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .auth import current_user
from .config import get_settings
from .db import get_db
from .models import Resume, User
from .resume_files import ResumeError, parse_resume
from .schemas import ResumeDetail, ResumeOut
from .storage import FileStore, get_store

router = APIRouter(prefix="/api/resumes", tags=["my resumes"])

MEDIA_TYPES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
               "latex": "application/x-tex"}


def _own_resume(db: Session, user: User, resume_id: int) -> Resume:
    resume = db.scalar(select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id))
    if resume is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resume not found")
    return resume


def _clean_filename(name: str | None) -> str:
    """The name to show the user. Only ever displayed or offered as a download name, never used as a path."""
    name = (name or "resume").replace("\\", "/").rsplit("/", 1)[-1]   # drop any folder part
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip() or "resume"   # drop invisible control characters
    return name[-200:]


def _activate(db: Session, user: User, resume: Resume):
    # Turn the others off first: the database allows only one active resume per user.
    db.execute(update(Resume).where(Resume.user_id == user.id, Resume.id != resume.id).values(is_active=False))
    db.flush()
    resume.is_active = True


@router.get("", response_model=list[ResumeOut], summary="My resumes, newest first")
def list_resumes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Resume).where(Resume.user_id == user.id)
                      .order_by(Resume.uploaded_at.desc(), Resume.id.desc())).all()


@router.post("", response_model=ResumeDetail, status_code=201,
             summary="Upload a resume (.docx or .tex, up to 2 MB). It becomes the active one.")
def upload_resume(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db),
                  store: FileStore = Depends(get_store)):
    settings = get_settings()
    count = db.scalar(select(func.count()).select_from(Resume).where(Resume.user_id == user.id))
    if count >= settings.max_resumes_per_user:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"You can keep up to {settings.max_resumes_per_user} resumes. Delete one first.")
    data = file.file.read(settings.max_resume_bytes + 1)
    if len(data) > settings.max_resume_bytes:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                            f"This file is over {settings.max_resume_bytes // (1024 * 1024)} MB. "
                            "Resumes are usually under 200 KB; try removing images.")
    filename = _clean_filename(file.filename)
    try:
        parsed = parse_resume(filename, data)
    except ResumeError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None

    key = store.save(user.id, data, parsed.extension)
    try:
        resume = Resume(user_id=user.id, filename=filename, format=parsed.format, storage_key=key,
                        size_bytes=len(data), text=parsed.text, is_active=False)
        db.add(resume)
        db.flush()
        _activate(db, user, resume)
        db.commit()
    except Exception:
        store.delete(key)  # don't leave an orphan file behind if the database step fails
        raise
    return resume


@router.get("/{resume_id}", response_model=ResumeDetail, summary="One resume, with the text the AI will read")
def get_resume(resume_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _own_resume(db, user, resume_id)


@router.get("/{resume_id}/file", summary="Download the file exactly as uploaded")
def download_resume(resume_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                    store: FileStore = Depends(get_store)):
    resume = _own_resume(db, user, resume_id)
    return Response(
        store.read(resume.storage_key),
        media_type=MEDIA_TYPES[resume.format],
        headers={
            # "attachment": always save the file, never open it inside our site's page.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(resume.filename)}",
            "Cache-Control": "private, no-store",  # personal data: don't keep copies in caches
        },
    )


@router.post("/{resume_id}/activate", response_model=ResumeOut, summary="Use this resume for scoring and tailoring")
def activate_resume(resume_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    resume = _own_resume(db, user, resume_id)
    _activate(db, user, resume)
    db.commit()
    return resume


@router.delete("/{resume_id}", status_code=204, summary="Delete a resume and its file")
def delete_resume(resume_id: int, user: User = Depends(current_user), db: Session = Depends(get_db),
                  store: FileStore = Depends(get_store)):
    resume = _own_resume(db, user, resume_id)
    was_active, key = resume.is_active, resume.storage_key
    db.delete(resume)
    db.flush()
    if was_active:  # the newest remaining one takes over
        newest = db.scalar(select(Resume).where(Resume.user_id == user.id)
                           .order_by(Resume.uploaded_at.desc(), Resume.id.desc()).limit(1))
        if newest:
            newest.is_active = True
    db.commit()
    store.delete(key)
