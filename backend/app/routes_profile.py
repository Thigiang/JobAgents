"""My profile: search settings, and a preview of how many jobs they let through. Login required;
each user only ever reads or writes their own row."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .auth import current_user
from .db import get_db
from .filters import check, open_jobs, search_settings
from .models import Profile, User
from .routes_jobs import _summary
from .schemas import FilterPreview, ProfileIn, ProfileOut

router = APIRouter(prefix="/api/profile", tags=["my profile"])


@router.get("", response_model=ProfileOut, summary="My search settings")
def get_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.get(Profile, user.id)
    return ProfileOut.model_validate(profile, from_attributes=True) if profile else ProfileOut()


@router.put("", response_model=ProfileOut, summary="Save my search settings")
def save_profile(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    profile = db.get(Profile, user.id) or Profile(user_id=user.id)
    for field, value in body.model_dump().items():
        setattr(profile, field, value)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return ProfileOut.model_validate(profile, from_attributes=True)


@router.post("/preview", response_model=FilterPreview,
             summary="How many open jobs would these settings let through? (nothing is saved)")
def preview(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    search = search_settings(body)
    jobs = open_jobs(db)
    if not body.title_include:   # the worker matches nothing without a title keyword (see scoring.match_user)
        return FilterPreview(open_jobs=len(jobs), matching=0, blocked=0, examples=[])
    results = [(job, check(job, search)) for job in jobs]
    matching = [job for job, result in results if result == "match"]
    return FilterPreview(
        open_jobs=len(jobs),
        matching=len(matching),
        blocked=sum(result == "blocked" for _, result in results),
        examples=[_summary(job) for job in matching[:5]],
    )
