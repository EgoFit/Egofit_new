from datetime import date as date_type, datetime
import re

import jdatetime
from django import template
from django.core.files.storage import default_storage
from django.templatetags.static import static
from django.utils import timezone
from django.utils.safestring import mark_safe

from home.rich_text import is_safe_article_url, sanitize_rich_text

register = template.Library()

_BLANK_CMS_VALUES = frozenset({"none", "null", "undefined", "-", "—"})


def _is_blank_cms_value(value) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    if not text:
        return True
    return text.casefold() in _BLANK_CMS_VALUES


def format_duration(total_seconds):
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours > 0:
        return f"{int(hours)}:{int(minutes):02d}:{int(seconds):02d}"
    return f"{int(minutes)}:{int(seconds):02d}"


@register.simple_tag
def calculate_episodes_and_duration(series):
    cached = getattr(series, "_episode_summary_cache", None)
    if cached is not None:
        return cached

    total_duration_seconds = 0
    total_episodes_count = 0

    for season in series.seasons.all():
        episodes = list(season.episodes.all())
        total_episodes_count += len(episodes)
        total_duration_seconds += sum(episode.get_duration_in_seconds() for episode in episodes)

    summary = {
        "total_duration": format_duration(total_duration_seconds),
        "total_episodes": total_episodes_count,
    }
    series._episode_summary_cache = summary
    return summary


@register.filter
def to_jalali(value):
    if value:
        if isinstance(value, datetime):
            if timezone.is_aware(value):
                value = timezone.localtime(value)
            value = value.date()
        if isinstance(value, date_type):
            return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")
    return ""


@register.filter
def persian_digits(value):
    """Render ASCII digits with Persian numerals in user-facing values."""
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if value is not None else ""


@register.filter
def persian_number(value):
    """Render a number with Persian digits and a Persian decimal separator."""
    return persian_digits(value).replace(".", "٫")


@register.filter
def extract_discount_amount(message):
    parts = (message or "").split()
    if len(parts) >= 2:
        return parts[1]
    return message or ""


@register.filter
def public_media_url(file_field):
    if not file_field:
        return ""

    file_name = getattr(file_field, "name", "")
    if not file_name:
        return ""

    if str(file_name).startswith(("http://", "https://")):
        return file_name

    try:
        storage = getattr(file_field, "storage", None) or default_storage
        return storage.url(file_name)
    except Exception:
        try:
            return file_field.url
        except Exception:
            return ""


@register.filter
def author_image_url(obj):
    """Resolve an article/series author image with profile + default fallbacks."""
    if not obj:
        return static("images/avatars/download.png")

    url = public_media_url(getattr(obj, "author_image", None))
    if url:
        return url

    author = getattr(obj, "author", None)
    if author:
        url = public_media_url(getattr(author, "profile_picture", None))
        if url:
            return url

    return static("images/avatars/download.png")


@register.filter
def default_cms(value, fallback):
    if _is_blank_cms_value(value):
        return fallback
    return value


@register.filter
def split_paragraphs(value):
    if not value:
        return []

    normalized = str(value).replace("\r\n", "\n").strip()
    if not normalized:
        return []

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n+", normalized) if part.strip()]
    if paragraphs:
        return paragraphs

    return [line.strip() for line in normalized.split("\n") if line.strip()]


@register.filter
def article_content(value):
    return mark_safe(sanitize_rich_text(value))


@register.filter
def article_link_url(value):
    value = str(value or "").strip()
    return value if is_safe_article_url(value) else ""


@register.filter
def note_segments(value):
    """Split a movement note into plain and red-flagged warning segments."""
    text = str(value or "").strip()
    if not text:
        return []

    segments = []
    for index, part in enumerate(text.split("هشدار:")):
        part = part.strip()
        if not part:
            continue
        if index == 0:
            segments.append({"text": part, "warning": False})
        else:
            segments.append({"text": "هشدار: " + part, "warning": True})
    return segments
