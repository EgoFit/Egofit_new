from __future__ import annotations

import hashlib
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import requests
from django.conf import settings
from django.core import signing
from django.utils.translation import gettext_lazy as _


USDA_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
USDA_FOOD_URL = "https://api.nal.usda.gov/fdc/v1/food/{fdc_id}"
API_NINJAS_URL = "https://api.api-ninjas.com/v1/nutritionitem"
GOOGLE_TRANSLATE_URL = "https://translate.google.com/translate_a/single"
REQUEST_TIMEOUT_SECONDS = 10
IMPORT_TOKEN_SALT = "account.nutrition-food-import.v1"
CANDIDATE_TOKEN_SALT = "account.nutrition-food-candidate.v1"
TOKEN_MAX_AGE_SECONDS = 30 * 60

NUTRIENT_IDS = {
    # Foundation Foods uses the newer Atwater identifiers in some records.
    "calories_kcal": {"208", "1008", "957", "958"},
    "protein_g": {"203", "1003"},
    "fat_g": {"204", "1004"},
    "carbs_g": {"205", "1005"},
    "fiber_g": {"291", "293", "1079"},
}
NUTRIENT_NAMES = {
    "calories_kcal": (
        "energy",
        "energy (kcal)",
        "energy (atwater general factors)",
        "energy (atwater specific factors)",
    ),
    "protein_g": ("protein",),
    "fat_g": ("total lipid (fat)", "total fat", "fat, total"),
    "carbs_g": ("carbohydrate, by difference", "carbohydrate", "carbohydrates"),
    "fiber_g": ("fiber, total dietary", "dietary fiber", "fiber"),
}
DISPLAY_NAMES = {
    "calories_kcal": "calories",
    "protein_g": "protein",
    "fat_g": "total fat",
    "carbs_g": "carbohydrates",
    "fiber_g": "fiber",
}
MICRONUTRIENT_IDS = {
    "calcium_mg": {"301"},
    "iron_mg": {"303"},
    "magnesium_mg": {"304"},
    "potassium_mg": {"306"},
    "sodium_mg": {"307"},
    "zinc_mg": {"309"},
    "selenium_mcg": {"317"},
    "vitamin_c_mg": {"401"},
    "vitamin_b12_mcg": {"418"},
    "vitamin_d_mcg": {"328"},
}
MICRONUTRIENT_NAMES = {
    "calcium_mg": ("calcium, ca", "calcium"),
    "iron_mg": ("iron, fe", "iron"),
    "magnesium_mg": ("magnesium, mg", "magnesium"),
    "potassium_mg": ("potassium, k", "potassium"),
    "sodium_mg": ("sodium, na", "sodium"),
    "zinc_mg": ("zinc, zn", "zinc"),
    "selenium_mcg": ("selenium, se", "selenium"),
    "vitamin_c_mg": ("vitamin c, total ascorbic acid", "vitamin c"),
    "vitamin_b12_mcg": ("vitamin b-12", "vitamin b12"),
    "vitamin_d_mcg": ("vitamin d (d2 + d3)", "vitamin d"),
}
NINJA_MICRONUTRIENT_KEYS = {
    "calcium_mg": "calcium_mg",
    "iron_mg": "iron_mg",
    "magnesium_mg": "magnesium_mg",
    "potassium_mg": "potassium_mg",
    "sodium_mg": "sodium_mg",
    "zinc_mg": "zinc_mg",
    "selenium_mcg": "selenium_mcg",
    "vitamin_c_mg": "vitamin_c_mg",
    "vitamin_b12_mcg": "vitamin_b12_mcg",
    "vitamin_d_mcg": "vitamin_d_mcg",
}


class NutritionProviderError(Exception):
    def __init__(self, message, *, status_code=502):
        super().__init__(str(message))
        self.status_code = status_code


class NutritionFoodImportService:
    """Search nutrition providers and convert their output into reviewable 100 g data."""

    @classmethod
    def search(cls, provider: str, query: str) -> list[dict]:
        query = " ".join(str(query or "").split())[:100]
        if len(query) < 2:
            raise NutritionProviderError(_("برای جستجو دست‌کم دو نویسه وارد کنید."), status_code=400)

        if provider == "usda":
            candidates = cls._search_usda(query)
        elif provider == "api_ninjas":
            candidates = cls._search_api_ninjas(query)
        else:
            raise NutritionProviderError(_("منبع انتخاب‌شده معتبر نیست."), status_code=400)

        from account.models import NutritionFoodItem

        for candidate in candidates:
            candidate["already_imported"] = NutritionFoodItem.objects.filter(
                external_source=provider,
                external_record_id=candidate["external_record_id"],
            ).exists()
        return candidates

    @classmethod
    def _search_usda(cls, query: str) -> list[dict]:
        api_key = str(getattr(settings, "USDA_FDC_API_KEY", "") or "").strip()
        if not api_key:
            raise NutritionProviderError(_("کلید USDA در تنظیمات سرور ثبت نشده است."), status_code=503)
        data = cls._get_json(
            USDA_SEARCH_URL,
            params={
                "api_key": api_key,
                "query": query,
                "pageSize": 8,
                "pageNumber": 1,
                "dataType": ["Foundation", "SR Legacy", "Survey", "Branded"],
            },
        )
        foods = data.get("foods", []) if isinstance(data, dict) else []
        results = []
        for food in foods[:8]:
            food_id = str(food.get("fdcId") or "").strip()
            description = str(food.get("description") or "").strip()
            if not food_id or not description:
                continue
            data_type = str(food.get("dataType") or "")
            candidate_token = signing.dumps(
                {"provider": "usda", "id": food_id, "data_type": data_type},
                salt=CANDIDATE_TOKEN_SALT,
            )
            results.append({
                "token": candidate_token,
                "external_record_id": food_id,
                "name_en": description[:120],
                "subtitle": " · ".join(
                    part for part in (data_type, str(food.get("brandOwner") or "").strip()) if part
                )[:160],
            })
        return results

    @classmethod
    def _search_api_ninjas(cls, query: str) -> list[dict]:
        api_key = str(getattr(settings, "API_NINJAS_KEY", "") or "").strip()
        enabled = bool(getattr(settings, "API_NINJAS_IMPORT_ENABLED", False))
        if not enabled:
            raise NutritionProviderError(_("واردسازی از API Ninjas تا تأیید مجوز استفاده در تنظیمات سرور غیرفعال است."), status_code=403)
        if not api_key:
            raise NutritionProviderError(_("کلید API Ninjas در تنظیمات سرور ثبت نشده است."), status_code=503)

        data = cls._get_json(
            API_NINJAS_URL,
            params={"query": query, "quantity": "100g"},
            headers={"X-Api-Key": api_key},
        )
        records = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
        results = []
        for record in records[:8]:
            try:
                normalized = cls._normalize_ninja_with_usda(record)
            except NutritionProviderError:
                continue
            candidate_payload = {
                "provider": "api_ninjas",
                "food": normalized,
            }
            token = signing.dumps(candidate_payload, salt=CANDIDATE_TOKEN_SALT, compress=True)
            results.append({
                "token": token,
                "external_record_id": normalized["external_record_id"],
                "name_en": normalized["name_en"],
                "subtitle": (
                    _("API Ninjas + USDA · مقدار استاندارد ۱۰۰ گرم")
                    if "USDA" in normalized.get("external_data_type", "")
                    else _("API Ninjas · مقدار استاندارد ۱۰۰ گرم")
                ),
            })
        return results

    @classmethod
    def preview(cls, candidate_token: str) -> dict:
        try:
            candidate = signing.loads(
                candidate_token,
                salt=CANDIDATE_TOKEN_SALT,
                max_age=TOKEN_MAX_AGE_SECONDS,
            )
        except (signing.BadSignature, signing.SignatureExpired):
            raise NutritionProviderError(_("نتیجه جستجو منقضی یا نامعتبر است؛ دوباره جستجو کنید."), status_code=400)

        provider = candidate.get("provider")
        candidate_food = candidate.get("food") if provider == "api_ninjas" else None
        candidate_record_id = str(
            candidate.get("id") if provider == "usda" else (candidate_food or {}).get("external_record_id", "")
        )
        if provider not in {"usda", "api_ninjas"}:
            raise NutritionProviderError(_("منبع این نتیجه در حال حاضر غیرفعال است."), status_code=403)

        from account.models import NutritionFoodItem

        if candidate_record_id and NutritionFoodItem.objects.filter(
            external_source=provider,
            external_record_id=candidate_record_id,
        ).exists():
            raise NutritionProviderError(_("این رکورد قبلاً وارد کتابخانه شده است."), status_code=409)

        if provider == "usda":
            preview = cls._get_usda_food(candidate.get("id"))
        elif provider == "api_ninjas" and bool(getattr(settings, "API_NINJAS_IMPORT_ENABLED", False)):
            preview = candidate_food
            if not isinstance(preview, dict):
                raise NutritionProviderError(_("اطلاعات نتیجه API Ninjas معتبر نیست."), status_code=400)
        else:
            raise NutritionProviderError(_("منبع این نتیجه در حال حاضر غیرفعال است."), status_code=403)

        import_payload = {
            key: preview[key]
            for key in ("external_source", "external_record_id", "external_data_type", "name_en", *NUTRIENT_IDS.keys())
        }
        import_payload["micronutrients"] = preview.get("micronutrients") or {}
        preview["import_token"] = signing.dumps(import_payload, salt=IMPORT_TOKEN_SALT, compress=True)
        return preview

    @classmethod
    def validate_import_token(cls, token: str) -> dict:
        try:
            payload = signing.loads(token, salt=IMPORT_TOKEN_SALT, max_age=TOKEN_MAX_AGE_SECONDS)
        except (signing.BadSignature, signing.SignatureExpired):
            raise NutritionProviderError(_("اطلاعات وارداتی منقضی یا نامعتبر است؛ نتیجه را دوباره انتخاب کنید."), status_code=400)

        if payload.get("external_source") not in {"usda", "api_ninjas"}:
            raise NutritionProviderError(_("منبع اطلاعات وارداتی معتبر نیست."), status_code=400)
        if payload["external_source"] == "api_ninjas" and not bool(
            getattr(settings, "API_NINJAS_IMPORT_ENABLED", False)
        ):
            raise NutritionProviderError(_("واردسازی از API Ninjas در تنظیمات سرور غیرفعال است."), status_code=403)
        if not payload.get("external_record_id"):
            raise NutritionProviderError(_("شناسه رکورد وارداتی موجود نیست."), status_code=400)
        return payload

    @classmethod
    def translate_to_persian(cls, text: str) -> str:
        # Keep line breaks so batch callers can map each translated line back to
        # its source food. Collapse whitespace within each line only.
        text = "\n".join(
            " ".join(line.split())
            for line in str(text or "").splitlines()
            if line.strip()
        )[:300]
        if not text:
            raise NutritionProviderError(_("نام انگلیسی برای ترجمه خالی است."), status_code=400)
        data = cls._get_translation_json(
            {"client": "gtx", "sl": "en", "tl": "fa", "dt": "t", "q": text}
        )
        try:
            chunks = data[0]
            translated = "".join(str(chunk[0]) for chunk in chunks if chunk and chunk[0])
        except (IndexError, KeyError, TypeError):
            translated = ""
        if not translated.strip():
            raise NutritionProviderError(_("سرویس ترجمه پاسخ قابل‌استفاده‌ای نداد."), status_code=502)
        return translated.strip()

    @staticmethod
    def _get_translation_json(params: dict):
        """Use urllib so Windows' configured network proxy is honored for translation."""
        query = urllib.parse.urlencode(params)
        request = urllib.request.Request(
            f"{GOOGLE_TRANSLATE_URL}?{query}",
            headers={"Accept": "application/json, text/plain, */*"},
        )
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise NutritionProviderError(
                    _("محدودیت درخواست سرویس ترجمه اعمال شده است؛ کمی بعد دوباره تلاش کنید."),
                    status_code=503,
                ) from None
            raise NutritionProviderError(
                _("ارتباط با سرویس ترجمه برقرار نشد."), status_code=502
            ) from None
        except (TimeoutError, socket.timeout):
            raise NutritionProviderError(
                _("اتصال به سرویس ترجمه به‌پایان‌زمان رسید."), status_code=504
            ) from None
        except urllib.error.URLError:
            raise NutritionProviderError(
                _("ارتباط با سرویس ترجمه برقرار نشد."), status_code=502
            ) from None
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise NutritionProviderError(
                _("پاسخ سرویس ترجمه قابل‌خواندن نیست."), status_code=502
            ) from None

    @classmethod
    def _get_usda_food(cls, fdc_id) -> dict:
        fdc_id = str(fdc_id or "").strip()
        if not fdc_id.isdigit():
            raise NutritionProviderError(_("شناسه USDA معتبر نیست."), status_code=400)
        api_key = str(getattr(settings, "USDA_FDC_API_KEY", "") or "").strip()
        if not api_key:
            raise NutritionProviderError(_("کلید USDA در تنظیمات سرور ثبت نشده است."), status_code=503)
        food = cls._get_json(USDA_FOOD_URL.format(fdc_id=fdc_id), params={"api_key": api_key})
        data_type = str(food.get("dataType") or "")
        serving_grams = None
        if data_type.lower() == "branded":
            unit = str(food.get("servingSizeUnit") or "").strip().lower()
            try:
                size = Decimal(str(food.get("servingSize")))
            except (InvalidOperation, TypeError):
                size = Decimal("0")
            if unit not in {"g", "gram", "grams"} or size <= 0:
                raise NutritionProviderError(_("واحد مصرف این رکورد برندشده به گرم قابل‌تبدیل نیست."), status_code=422)
            serving_grams = size
        raw_nutrients = food.get("foodNutrients") or []
        nutrient_values = cls._normalize_usda_nutrients(raw_nutrients, serving_grams=serving_grams)
        missing = [DISPLAY_NAMES[key] for key in NUTRIENT_IDS if key not in nutrient_values]
        if missing:
            raise NutritionProviderError(
                _("مقادیر این مواد در پاسخ منبع کامل نیست: %(items)s. این نتیجه را دستی تکمیل کنید.")
                % {"items": ", ".join(missing)},
                status_code=422,
            )
        return {
            "external_source": "usda",
            "external_record_id": fdc_id,
            "external_data_type": data_type[:40],
            "name_en": str(food.get("description") or "").strip()[:120],
            "serving_description": "100 g",
            "micronutrients": cls._normalize_usda_micronutrients(
                raw_nutrients, serving_grams=serving_grams
            ),
            **nutrient_values,
        }

    @classmethod
    def _normalize_usda_nutrients(cls, nutrients: list, *, serving_grams: Decimal | None = None) -> dict:
        selected = {}
        selected_priority = {}
        for row in nutrients:
            if not isinstance(row, dict):
                continue
            nutrient = row.get("nutrient") if isinstance(row.get("nutrient"), dict) else row
            number = str(nutrient.get("number") or nutrient.get("id") or nutrient.get("nutrientId") or "")
            name = re.sub(r"\s+", " ", str(nutrient.get("name") or row.get("nutrientName") or "").strip().lower())
            unit = str(nutrient.get("unitName") or row.get("unitName") or "").strip().lower()
            raw_amount = row.get("amount", row.get("value"))
            if raw_amount is None:
                raw_amount = row.get("nutrientValue")
            try:
                amount = Decimal(str(raw_amount))
            except (InvalidOperation, TypeError):
                continue
            for key, ids in NUTRIENT_IDS.items():
                name_matches = name in NUTRIENT_NAMES[key]
                if number not in ids and not name_matches:
                    continue
                if key == "calories_kcal" and unit in {"kj", "kilojoule", "kilojoules"}:
                    amount = amount / Decimal("4.184")
                if key == "calories_kcal":
                    priority = {"208": 5, "1008": 4, "957": 3, "958": 2}.get(number, 1)
                    if priority < selected_priority.get(key, 0):
                        continue
                    selected_priority[key] = priority
                if serving_grams is not None:
                    amount = amount * Decimal("100") / serving_grams
                selected[key] = _decimal_string(amount)
        return selected

    @classmethod
    def _normalize_usda_micronutrients(cls, nutrients: list, *, serving_grams: Decimal | None = None) -> dict:
        selected = {}
        for row in nutrients:
            if not isinstance(row, dict):
                continue
            nutrient = row.get("nutrient") if isinstance(row.get("nutrient"), dict) else row
            number = str(nutrient.get("number") or nutrient.get("id") or nutrient.get("nutrientId") or "")
            name = re.sub(r"\s+", " ", str(nutrient.get("name") or row.get("nutrientName") or "").strip().lower())
            raw_amount = row.get("amount", row.get("value"))
            if raw_amount is None:
                raw_amount = row.get("nutrientValue")
            try:
                amount = Decimal(str(raw_amount))
            except (InvalidOperation, TypeError):
                continue
            for key, ids in MICRONUTRIENT_IDS.items():
                if number not in ids and name not in MICRONUTRIENT_NAMES[key]:
                    continue
                if serving_grams is not None:
                    amount = amount * Decimal("100") / serving_grams
                selected[key] = _decimal_string(amount)
                break
        return selected

    @classmethod
    def _normalize_ninja(cls, record: dict) -> dict:
        if not isinstance(record, dict):
            raise NutritionProviderError(_("ساختار پاسخ API Ninjas معتبر نیست."))
        name = str(record.get("name") or "").strip()[:120]
        try:
            serving_grams = Decimal(str(record.get("serving_size_g") or 100))
        except (InvalidOperation, TypeError):
            serving_grams = Decimal("0")
        if serving_grams <= 0:
            raise NutritionProviderError(_("وزن مبنای نتیجه API Ninjas معتبر نیست."))
        mapping = {
            "calories_kcal": "calories",
            "protein_g": "protein_g",
            "carbs_g": "carbohydrates_total_g",
            "fat_g": "fat_total_g",
            "fiber_g": "fiber_g",
        }
        values = {}
        for output_name, input_name in mapping.items():
            try:
                amount = Decimal(str(record[input_name])) * Decimal("100") / serving_grams
            except (KeyError, InvalidOperation, TypeError):
                raise NutritionProviderError(_("API Ninjas همه مقادیر لازم را برنگرداند."), status_code=422)
            values[output_name] = _decimal_string(amount)
        micronutrients = {}
        for output_name, input_name in NINJA_MICRONUTRIENT_KEYS.items():
            raw_amount = record.get(input_name)
            if raw_amount in (None, ""):
                continue
            try:
                amount = Decimal(str(raw_amount)) * Decimal("100") / serving_grams
            except (InvalidOperation, TypeError):
                continue
            micronutrients[output_name] = _decimal_string(amount)
        fingerprint = json.dumps(
            {"name": name.casefold(), **values, "micronutrients": micronutrients},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return {
            "external_source": "api_ninjas",
            "external_record_id": "sha256:" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest(),
            "external_data_type": "nutritionitem",
            "name_en": name,
            "serving_description": "100 g",
            "micronutrients": micronutrients,
            **values,
        }

    @classmethod
    def _normalize_ninja_with_usda(cls, record: dict) -> dict:
        """Use USDA to complete API Ninjas responses that hide premium nutrients."""
        try:
            return cls._normalize_ninja(record)
        except NutritionProviderError:
            name = " ".join(str((record or {}).get("name") or "").split())[:120]
            if not name:
                raise

        data = cls._get_json(
            USDA_SEARCH_URL,
            params={
                "api_key": str(getattr(settings, "USDA_FDC_API_KEY", "") or "").strip(),
                "query": name,
                "pageSize": 12,
                "pageNumber": 1,
                "dataType": ["Foundation", "SR Legacy", "Survey"],
            },
        )
        foods = data.get("foods", []) if isinstance(data, dict) else []
        query_tokens = {token for token in re.findall(r"[a-z0-9]+", name.casefold()) if len(token) > 2}
        ranked_foods = sorted(
            (food for food in foods if isinstance(food, dict)),
            key=lambda food: len(
                query_tokens
                & {
                    token
                    for token in re.findall(
                        r"[a-z0-9]+", str(food.get("description") or "").casefold()
                    )
                    if len(token) > 2
                }
            ),
            reverse=True,
        )
        for food in ranked_foods:
            fdc_id = str(food.get("fdcId") or "").strip()
            if not fdc_id.isdigit():
                continue
            description_tokens = {
                token
                for token in re.findall(
                    r"[a-z0-9]+", str(food.get("description") or "").casefold()
                )
                if len(token) > 2
            }
            if query_tokens and len(query_tokens & description_tokens) / len(query_tokens) < 0.5:
                continue
            try:
                normalized = cls._get_usda_food(fdc_id)
            except NutritionProviderError:
                continue
            normalized.update(
                {
                    "external_source": "api_ninjas",
                    "external_record_id": f"usda-fallback:{fdc_id}",
                    "external_data_type": "API Ninjas + USDA FDC",
                    "name_en": name,
                }
            )
            return normalized
        raise NutritionProviderError(
            _("API Ninjas این ماده را برگرداند، اما USDA رکورد کامل و قابل‌تطبیقی پیدا نکرد.")
        )

    @staticmethod
    def _get_json(url: str, *, params: dict, headers: dict | None = None):
        try:
            response = requests.get(url, params=params, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS)
            if response.status_code == 429:
                raise NutritionProviderError(_("محدودیت درخواست منبع غذا اعمال شده است؛ کمی بعد دوباره تلاش کنید."), status_code=503)
            response.raise_for_status()
            return response.json()
        except NutritionProviderError:
            raise
        except requests.Timeout:
            raise NutritionProviderError(
                _("اتصال به منبع غذا یا ترجمه به‌پایان‌زمان رسید."), status_code=504
            ) from None
        except requests.RequestException:
            raise NutritionProviderError(
                _("ارتباط با منبع بیرونی برقرار نشد."), status_code=502
            ) from None
        except (ValueError, json.JSONDecodeError):
            raise NutritionProviderError(
                _("پاسخ منبع بیرونی قابل‌خواندن نیست."), status_code=502
            ) from None


def _decimal_string(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded < 0:
        rounded = Decimal("0.0")
    return format(rounded, ".1f")
