from fastapi import APIRouter, HTTPException, status

from fg_api.core.config import get_settings
from fg_api.core.deps import AdminUser, DbSession, audit
from fg_api.models import AppSetting
from fg_api.schemas import AppSettings, AppSettingsUpdate, TestEmailResult
from fg_api.services import notifier

router = APIRouter(prefix="/settings", tags=["settings"])
_KEY = "app"


def load_settings(db: DbSession) -> AppSettings:
    row = db.get(AppSetting, _KEY)
    return AppSettings.model_validate_json(row.value) if row else AppSettings()


@router.get("", response_model=AppSettings)
def get_app_settings(_: AdminUser, db: DbSession) -> AppSettings:
    return load_settings(db)


@router.put("", response_model=AppSettings)
def update_app_settings(body: AppSettingsUpdate, admin: AdminUser, db: DbSession) -> AppSettings:
    merged = load_settings(db).model_copy(update=body.model_dump(exclude_none=True))
    value = AppSettings.model_validate(merged.model_dump()).model_dump_json()
    row = db.get(AppSetting, _KEY)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=_KEY, value=value))
    audit(db, admin, "settings_update")
    db.commit()
    return AppSettings.model_validate_json(value)


@router.post("/test-email", response_model=TestEmailResult)
def send_test_email(admin: AdminUser, db: DbSession) -> TestEmailResult:
    """Send a test message to the saved alert recipients to prove SMTP works."""
    recipients = [str(r) for r in load_settings(db).alert_recipients]
    if not recipients:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add at least one alert recipient first")
    settings = get_settings()
    try:
        notifier.deliver(
            notifier.build_test_message(sender=settings.smtp_from), recipients, settings
        )
    except notifier.EmailNotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None
    except Exception as exc:  # smtplib raises many distinct errors; show the admin which
        detail = f"Could not send: {type(exc).__name__}: {exc}"
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail) from None
    audit(db, admin, "test_email", f"{len(recipients)} recipients")
    db.commit()
    return TestEmailResult(sent_to=len(recipients))
