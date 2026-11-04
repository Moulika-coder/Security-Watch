from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fg_worker.vision.faces import FaceEngine
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from fg_api.core.deps import AdminUser, CurrentUser, DbSession, audit
from fg_api.models import FaceEmbedding, Incident, Person
from fg_api.schemas import (
    EnrollResult,
    PersonCreate,
    PersonOut,
    PersonUpdate,
    RejectedPhoto,
)
from fg_api.services import face_service

router = APIRouter(prefix="/people", tags=["people"])


def get_engine() -> FaceEngine:
    """Dependency so tests can substitute a fake engine."""
    return face_service.get_face_engine()


def _sample_count(db: DbSession, person_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(FaceEmbedding).where(FaceEmbedding.person_id == person_id)
    )


def _out(person: Person, sample_count: int) -> PersonOut:
    return PersonOut(
        **{f: getattr(person, f) for f in PersonOut.model_fields if f != "sample_count"},
        sample_count=sample_count,
    )


def _get_or_404(db: DbSession, person_id: int) -> Person:
    person = db.get(Person, person_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Person not found")
    return person


def _commit(db: DbSession) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A person with that name exists") from None


def _clear_samples(db: DbSession, person_id: int) -> None:
    db.execute(delete(FaceEmbedding).where(FaceEmbedding.person_id == person_id))


@router.get("", response_model=list[PersonOut])
def list_people(_: CurrentUser, db: DbSession) -> list[PersonOut]:
    counts = dict(
        db.execute(
            select(FaceEmbedding.person_id, func.count()).group_by(FaceEmbedding.person_id)
        ).all()
    )
    return [_out(p, counts.get(p.id, 0)) for p in db.scalars(select(Person).order_by(Person.name))]


@router.post("", response_model=PersonOut, status_code=status.HTTP_201_CREATED)
def create_person(body: PersonCreate, admin: AdminUser, db: DbSession) -> PersonOut:
    person = Person(
        name=body.name.strip(),
        notes=body.notes,
        consent=body.consent,
        consent_at=datetime.now(UTC) if body.consent else None,
    )
    db.add(person)
    audit(db, admin, "person_create", person.name)
    _commit(db)
    return _out(person, 0)


@router.patch("/{person_id}", response_model=PersonOut)
def update_person(person_id: int, body: PersonUpdate, admin: AdminUser, db: DbSession) -> PersonOut:
    person = _get_or_404(db, person_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "consent" in changes:
        if changes["consent"] and not person.consent:
            person.consent_at = datetime.now(UTC)
        elif not changes["consent"]:
            # Withdrawing consent erases the person's face data immediately.
            person.consent_at = None
            _clear_samples(db, person.id)
    for field, value in changes.items():
        setattr(person, field, value)
    audit(db, admin, "person_update", person.name)
    _commit(db)
    return _out(person, _sample_count(db, person.id))


@router.delete("/{person_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_person(person_id: int, admin: AdminUser, db: DbSession) -> None:
    person = _get_or_404(db, person_id)
    # Past incidents keep happening, but no longer name the deleted person.
    db.execute(update(Incident).where(Incident.person_id == person.id).values(person_name=None))
    _clear_samples(db, person.id)
    audit(db, admin, "person_delete", person.name)
    db.delete(person)
    db.commit()


@router.post("/{person_id}/faces", response_model=EnrollResult)
async def enroll_faces(
    person_id: int,
    admin: AdminUser,
    db: DbSession,
    engine: Annotated[FaceEngine, Depends(get_engine)],
    photos: Annotated[list[UploadFile], File()],
) -> EnrollResult:
    """Add face samples from photos. Only the encrypted embedding is kept, never the photo."""
    person = _get_or_404(db, person_id)
    if not person.consent:
        raise HTTPException(status.HTTP_409_CONFLICT, "Record the person's consent first")
    if not 1 <= len(photos) <= face_service.MAX_PHOTOS_PER_REQUEST:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Send 1 to {face_service.MAX_PHOTOS_PER_REQUEST} photos at a time",
        )
    uploads = [
        (photo.filename or "photo", await photo.read(face_service.MAX_PHOTO_BYTES + 1))
        for photo in photos
    ]

    def process() -> EnrollResult:
        have = _sample_count(db, person.id)
        accepted, rejected = 0, []
        for filename, data in uploads:
            if have + accepted >= face_service.MAX_SAMPLES_PER_PERSON:
                rejected.append(RejectedPhoto(filename=filename, reason="Sample limit reached"))
                continue
            try:
                vector = face_service.embed_enrollment_photo(engine, data)
            except ValueError as exc:
                rejected.append(RejectedPhoto(filename=filename, reason=str(exc)))
                continue
            db.add(
                FaceEmbedding(
                    person_id=person.id, embedding_encrypted=face_service.pack_embedding(vector)
                )
            )
            accepted += 1
        audit(db, admin, "faces_enroll", f"{person.name}: +{accepted}")
        db.commit()
        return EnrollResult(
            accepted=accepted, rejected=rejected, sample_count=_sample_count(db, person.id)
        )

    return await run_in_threadpool(process)


@router.delete("/{person_id}/faces", status_code=status.HTTP_204_NO_CONTENT)
def clear_faces(person_id: int, admin: AdminUser, db: DbSession) -> None:
    person = _get_or_404(db, person_id)
    _clear_samples(db, person.id)
    audit(db, admin, "faces_clear", person.name)
    db.commit()
