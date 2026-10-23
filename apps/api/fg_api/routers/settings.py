from fastapi import APIRouter

from fg_api.deps import AdminUser, DbSession, audit
from fg_api.models import AppSetting
from fg_api.schemas import AppSettings, AppSettingsUpdate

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
