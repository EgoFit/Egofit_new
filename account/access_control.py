"""Shared permission names and checks for the three EgoFit portals."""

ADMIN_PERMISSION_CODENAMES = {
    "access_admin_portal": "دسترسی پایه به پنل ادمین",
    "manage_users": "مدیریت کاربران",
    "manage_coaches": "مدیریت مربیان",
    "manage_health_records": "مدیریت اطلاعات سلامت",
    "manage_training_programs": "مدیریت برنامه‌های تمرینی",
    "manage_exercise_library": "مدیریت کتابخانه حرکات",
    "moderate_content": "مدیریت و بررسی محتوا",
    "view_analytics": "مشاهده گزارش‌ها و تحلیل‌ها",
    "manage_access_groups": "مدیریت گروه‌های دسترسی",
}

COACH_PERMISSION_CODENAMES = {
    "coach_view_assigned_athletes": "مشاهده شاگردان منتسب‌شده",
    "coach_manage_athletes": "افزودن شاگرد به فهرست مربی",
    "coach_manage_programs": "مدیریت برنامه شاگردان",
    "coach_view_health_records": "مشاهده سوابق مرتبط با تمرین",
    "coach_manage_health_alerts": "مدیریت اعلان‌های سلامت شاگردان",
    "coach_manage_athlete_requests": "مدیریت درخواست‌های شاگردان",
    "coach_use_automatic_programming": "استفاده از برنامه‌ریزی خودکار",
}

ADMIN_GROUP_SPECS = (
    ("مدیر پایه پنل", "دسترسی به داشبورد ادمین", ("access_admin_portal",)),
    ("مدیر کاربران", "مدیریت حساب‌ها و اطلاعات کاربران", ("access_admin_portal", "manage_users")),
    ("مدیر مربیان", "مدیریت مربیان و درخواست‌های مربی‌گری", ("access_admin_portal", "manage_coaches")),
    ("مدیر سلامت", "مشاهده و مدیریت پرونده‌های سلامت", ("access_admin_portal", "manage_health_records")),
    ("مدیر تمرین", "مدیریت برنامه‌ها و ابزارهای تمرینی", ("access_admin_portal", "manage_training_programs")),
    ("مدیر کتابخانه", "مدیریت حرکات و داده‌های کتابخانه", ("access_admin_portal", "manage_exercise_library")),
    ("مدیر محتوا", "بررسی و مدیریت محتوای منتشرشده", ("access_admin_portal", "moderate_content")),
    ("تحلیل‌گر", "مشاهده گزارش‌ها و تحلیل‌ها", ("access_admin_portal", "view_analytics")),
    ("مدیر دسترسی", "مدیریت گروه‌های دسترسی", ("access_admin_portal", "manage_access_groups")),
)

COACH_BASE_GROUP = (
    "مربی پایه",
    "دسترسی روزمره مربی به شاگردان منتسب‌شده، برنامه‌ها و اعلان‌های سلامت",
    (
        "coach_view_assigned_athletes",
        "coach_manage_athletes",
        "coach_manage_programs",
        "coach_view_health_records",
        "coach_manage_health_alerts",
        "coach_manage_athlete_requests",
    ),
)

COACH_GROUP_SPECS = (
    COACH_BASE_GROUP,
    (
        "مربی برنامه‌ریزی خودکار",
        "اجازه استفاده از ابزار برنامه‌ریزی خودکار",
        ("coach_use_automatic_programming",),
    ),
)


def has_admin_permission(user, codename: str) -> bool:
    """Return whether an active administrator has a portal permission."""
    if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return False
    if not getattr(user, "is_admin", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    return user.has_perm(f"account.{codename}")


def has_coach_capability(user, codename: str) -> bool:
    checker = getattr(user, "has_coach_capability", None)
    return bool(checker and checker(codename))
