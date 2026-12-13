from __future__ import annotations

import re
import time
import unicodedata
import urllib.parse
import hashlib
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import requests
from lxml import html as lxml_html

from account.models import NutritionFoodItem


BASE_URL = "https://ooma.org"
GROUP_URL = BASE_URL + "/Foodstuffs/Groups/{slug}"
DETAIL_URL = BASE_URL + "/Foodstuffs/Details/{slug}"
REQUEST_TIMEOUT_SECONDS = 20
REQUEST_ATTEMPTS = 3
DEFAULT_DELAY_SECONDS = 0.3
USER_AGENT = "EgoFitNutritionImporter/1.0 (+https://ooma.org public food data)"
DETAIL_LINK_PREFIX = "/Foodstuffs/Details/"
EVIDENCE_SOURCE = "ooma.org"

GROUPS = (
    {
        "key": "salad",
        "label": "سالاد ها",
        "slug": "سالاد-ها",
        "category": NutritionFoodItem.Category.VEGETABLE,
        "plan_role": NutritionFoodItem.PlanRole.VEGETABLE,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "nimroo",
        "label": "نیمرو ها",
        "slug": "نیمرو-ها",
        "category": NutritionFoodItem.Category.PROTEIN,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "polo",
        "label": "پلو ها",
        "slug": "پلو-ها",
        "category": NutritionFoodItem.Category.CARBOHYDRATE,
        "plan_role": NutritionFoodItem.PlanRole.CARBOHYDRATE,
        "meal_slots": ["breakfast", "lunch", "dinner"],
    },
    {
        "key": "macaroni",
        "label": "ماکارونی ها",
        "slug": "ماکارونی-ها",
        "category": NutritionFoodItem.Category.CARBOHYDRATE,
        "plan_role": NutritionFoodItem.PlanRole.CARBOHYDRATE,
        "meal_slots": ["breakfast", "lunch", "dinner"],
    },
    {
        "key": "khoresht",
        "label": "خورشت ها",
        "slug": "خورشت-ها",
        "category": NutritionFoodItem.Category.PROTEIN,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "ash",
        "label": "آش ها",
        "slug": "آش-ها",
        "category": NutritionFoodItem.Category.LEGUME,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "soup",
        "label": "سوپ ها",
        "slug": "سوپ-ها",
        "category": NutritionFoodItem.Category.MIXED,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "kabab",
        "label": "کباب ها",
        "slug": "کباب-ها",
        "category": NutritionFoodItem.Category.PROTEIN,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
    {
        "key": "dessert",
        "label": "دسر ها",
        "slug": "دسر-ها",
        "category": NutritionFoodItem.Category.OTHER,
        "plan_role": NutritionFoodItem.PlanRole.SNACK,
        "meal_slots": ["snack"],
    },
    {
        "key": "cereals",
        "label": "غلات",
        "slug": "غلات",
        "category": NutritionFoodItem.Category.CARBOHYDRATE,
        "plan_role": NutritionFoodItem.PlanRole.CARBOHYDRATE,
        "meal_slots": ["breakfast", "lunch", "dinner"],
    },
    {
        "key": "legumes",
        "label": "حبوبات",
        "slug": "حبوبات",
        "category": NutritionFoodItem.Category.LEGUME,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner", "snack"],
    },
    {
        "key": "dairy",
        "label": "لبنیات",
        "slug": "لبنیات",
        "category": NutritionFoodItem.Category.DAIRY,
        "plan_role": NutritionFoodItem.PlanRole.DAIRY,
        "meal_slots": ["breakfast", "snack"],
    },
    {
        "key": "beverages",
        "label": "نوشیدنی ها",
        "slug": "نوشیدنی-ها",
        "category": NutritionFoodItem.Category.BEVERAGE,
        "plan_role": NutritionFoodItem.PlanRole.BEVERAGE,
        "meal_slots": ["breakfast", "snack"],
    },
    {
        "key": "dried_fruits",
        "label": "خشکبار",
        "slug": "خشکبار",
        "category": NutritionFoodItem.Category.FRUIT,
        "plan_role": NutritionFoodItem.PlanRole.FRUIT,
        "meal_slots": ["snack"],
    },
    {
        "key": "nuts",
        "label": "مغزیجات",
        "slug": "مغزیجات",
        "category": NutritionFoodItem.Category.FAT,
        "plan_role": NutritionFoodItem.PlanRole.FAT,
        "meal_slots": ["snack"],
    },
    {
        "key": "meats",
        "label": "گوشت ها",
        "slug": "گوشت-ها",
        "category": NutritionFoodItem.Category.PROTEIN,
        "plan_role": NutritionFoodItem.PlanRole.PROTEIN,
        "meal_slots": ["lunch", "dinner"],
    },
)

MACRO_FIELDS = {
    "انرژی (کالری)": "calories_kcal",
    "کربوهیدرات": "carbs_g",
    "پروتئین": "protein_g",
    "چربی": "fat_g",
    "فیبر": "fiber_g",
}
MICRONUTRIENT_FIELDS = {
    "ویتامین A": "vitamin_a_mcg",
    "ویتامین D": "vitamin_d_mcg",
    "ویتامین E": "vitamin_e_mg",
    "ویتامین K": "vitamin_k_mcg",
    "ویتامین C": "vitamin_c_mg",
    "تیامین (B1)": "vitamin_b1_mg",
    "ریبوفلاوین (B2)": "vitamin_b2_mg",
    "نیاسین (B3)": "vitamin_b3_mg",
    "کولین (B4)": "choline_b4_mg",
    "پانتوتنیک اسید (B5)": "vitamin_b5_mg",
    "ویتامین B6": "vitamin_b6_mg",
    "فولات (B9)": "folate_b9_mcg",
    "ویتامین B12": "vitamin_b12_mcg",
    "کلسیم": "calcium_mg",
    "آهن": "iron_mg",
    "منیزیم": "magnesium_mg",
    "فسفر": "phosphorus_mg",
    "پتاسیم": "potassium_mg",
    "سدیم": "sodium_mg",
    "روی": "zinc_mg",
    "مس": "copper_mg",
    "منگنز": "manganese_mg",
    "سلنیم": "selenium_mcg",
}
MICRONUTRIENT_LABEL_ALIASES = {
    "سلنیوم": "selenium_mcg",
    "تیامین": "vitamin_b1_mg",
    "ریبوفلاوین": "vitamin_b2_mg",
    "نیاسین": "vitamin_b3_mg",
    "پانتوتنیکاسید": "vitamin_b5_mg",
    "فولات": "folate_b9_mcg",
    "ویتامینb1": "vitamin_b1_mg",
    "ویتامینb2": "vitamin_b2_mg",
    "ویتامینb3": "vitamin_b3_mg",
    "ویتامینb4": "choline_b4_mg",
    "ویتامینb5": "vitamin_b5_mg",
    "ویتامینb9": "folate_b9_mcg",
}
MICRONUTRIENT_UNITS = {
    "vitamin_a_mcg": "mcg",
    "vitamin_d_mcg": "mcg",
    "vitamin_e_mg": "mg",
    "vitamin_k_mcg": "mcg",
    "vitamin_c_mg": "mg",
    "vitamin_b1_mg": "mg",
    "vitamin_b2_mg": "mg",
    "vitamin_b3_mg": "mg",
    "choline_b4_mg": "mg",
    "vitamin_b5_mg": "mg",
    "vitamin_b6_mg": "mg",
    "folate_b9_mcg": "mcg",
    "vitamin_b12_mcg": "mcg",
    "calcium_mg": "mg",
    "iron_mg": "mg",
    "magnesium_mg": "mg",
    "phosphorus_mg": "mg",
    "potassium_mg": "mg",
    "sodium_mg": "mg",
    "zinc_mg": "mg",
    "copper_mg": "mg",
    "manganese_mg": "mg",
    "selenium_mcg": "mcg",
}
REQUIRED_MACROS = (
    ("calories_kcal", "انرژی"),
    ("protein_g", "پروتئین"),
    ("carbs_g", "کربوهیدرات"),
    ("fat_g", "چربی"),
)

EXCLUSION_KEYWORDS = (
    ("dairy", ("ماست", "شیر", "پنیر", "خامه", "کشک", "دوغ", "بستنی", "کره", "سرشیر")),
    ("gluten", ("ماکارونی", "رشته", "نان", "اسپاگتی", "لازانیا", "آرد", "ویفر", "کیک", "بیسکویت", "پاستا", "سمولینا")),
    ("nuts", ("گردو", "بادام", "پسته", "فندق", "کنجد", "بادام زمینی", "هسته")),
    ("eggs", ("تخم مرغ", "نیمرو", "املت", "مایونز")),
    ("poultry", ("مرغ", "جوجه", "بوقلمون", "اردک", "غاز", "بلدرچین", "کبک")),
    ("red_meat", ("گوشت", "گوسفند", "گوساله", "گاو", "گاو میش", "بره", "بز", "گوزن", "کباب", "استیک", "چرخ کرده", "فیله", "ماهیچه")),
    ("fish", ("ماهی", "سالمون", "قزل", "ساردین", "کیلکا", "تن", "کپور")),
    ("shellfish", ("میگو", "صدف", "خرچنگ")),
    ("legumes", ("عدس", "لوبیا", "نخود", "باقلا", "ماش", "لپه")),
    ("soy", ("سویا",)),
    ("pork", ("خوک", "ژامبون")),
)

MASS_UNIT_FACTORS = {
    "g": Decimal("1"),
    "mg": Decimal("0.001"),
    "mcg": Decimal("0.000001"),
}
UNIT_KINDS = {
    "کیلوکالری": "kcal",
    "kcal": "kcal",
    "گرم": "g",
    "g": "g",
    "میلیگرم": "mg",
    "mg": "mg",
    "میکروگرم": "mcg",
    "mcg": "mcg",
    "µg": "mcg",
    "ug": "mcg",
}
B12_FIELD = "vitamin_b12_mcg"


class OomaFoodImportError(Exception):
    """Raised when an ooma.org page cannot be fetched or parsed."""


class OomaPageFetchError(OomaFoodImportError):
    """Raised when an ooma.org page cannot be downloaded."""


class OomaFoodImportService:
    """Fetch Persian dish nutrition data from ooma.org group and detail pages."""

    @classmethod
    def fetch_group(cls, group: dict, *, delay: float = DEFAULT_DELAY_SECONDS) -> list[dict]:
        """Return the ``{"slug", "name"}`` foods listed on a group page."""
        url = GROUP_URL.format(slug=urllib.parse.quote(group["slug"], safe=""))
        return cls.parse_group(cls._fetch(url, delay=delay))

    @classmethod
    def build_food(cls, *, name: str, slug: str, group: dict, delay: float = DEFAULT_DELAY_SECONDS) -> dict:
        """Return the first variant from a food detail page for compatibility."""
        return cls.build_food_variants(name=name, slug=slug, group=group, delay=delay)[0]

    @classmethod
    def build_food_variants(
        cls, *, name: str, slug: str, group: dict, delay: float = DEFAULT_DELAY_SECONDS
    ) -> list[dict]:
        """Return one pending library record for every complete preparation state."""
        url = DETAIL_URL.format(slug=urllib.parse.quote(slug, safe=""))
        variants = cls.parse_detail_variants(cls._fetch(url, delay=delay))
        tags = cls._exclusions(name, group)
        plan_role = (
            NutritionFoodItem.PlanRole.EXCLUDED
            if cls._is_alcoholic_beverage(name, group)
            else group["plan_role"]
        )
        payloads = []
        for index, parsed in enumerate(variants, start=1):
            macros = parsed["macros"]
            variant_title = parsed.get("variant_title") or name
            variant_name = variant_title if len(variants) > 1 else name
            variant_name = " ".join(variant_name.split())[:120]
            payloads.append({
                "name": variant_name,
                "name_en": "",
                "category": group["category"],
                "plan_role": plan_role,
                "meal_slots": list(group["meal_slots"]),
                "dietary_patterns": cls._dietary_patterns(tags),
                "exclusion_tags": tags,
                "cost_tier": cls._cost_tier(tags, group),
                "goal_tags": [],
                "serving_description": "100 g",
                "serving_grams": Decimal("100"),
                "nutrition_basis": NutritionFoodItem.NutritionBasis.PER_100_G,
                "calories_kcal": macros["calories_kcal"],
                "protein_g": macros["protein_g"],
                "carbs_g": macros["carbs_g"],
                "fat_g": macros["fat_g"],
                "fiber_g": macros.get("fiber_g", Decimal("0")),
                "micronutrients": {
                    field: _decimal_string(value, decimal_places=4)
                    for field, value in parsed["micronutrients"].items()
                },
                "note": (variant_title if len(variants) > 1 else parsed["note"])[:240],
                "evidence_sources": f"{EVIDENCE_SOURCE}: {url} (per 100 g)",
                "source": NutritionFoodItem.Source.IMPORT,
                "external_source": "ooma",
                "external_record_id": cls._external_record_id(slug, parsed, len(variants), index),
                "external_data_type": f"ooma: {group['label']}"[:40],
                "is_active": False,
                "is_reviewed": False,
                "auto_plan_status": NutritionFoodItem.AutoPlanStatus.PENDING,
            })
        return payloads

    @classmethod
    def parse_group(cls, content: str) -> list[dict]:
        tree = lxml_html.fromstring(content)
        anchors = tree.xpath("//div[contains(@class, 'tagcloud')]//a[starts-with(@href, '/Foodstuffs/Details/')]")
        if not anchors:
            anchors = tree.xpath("//a[starts-with(@href, '/Foodstuffs/Details/')]")
        foods: list[dict] = []
        seen: set[str] = set()
        for anchor in anchors:
            href = urllib.parse.unquote(anchor.get("href") or "")
            if not href.startswith(DETAIL_LINK_PREFIX):
                continue
            slug = href[len(DETAIL_LINK_PREFIX):].strip("/")
            name = cls._clean_text(anchor.text_content())
            if not slug or not name or slug in seen:
                continue
            seen.add(slug)
            foods.append({"slug": slug, "name": name[:120]})
        return foods

    @classmethod
    def parse_detail(cls, content: str) -> dict:
        """Parse the first nutrition state (retained for existing callers)."""
        return cls.parse_detail_variants(content)[0]

    @classmethod
    def parse_detail_variants(cls, content: str) -> list[dict]:
        """Parse separate tables for each state, such as raw and cooked."""
        tree = lxml_html.fromstring(content)
        wrappers = tree.xpath(
            "//div[contains(concat(' ', normalize-space(@class), ' '), ' span6 ')][.//table]"
        )
        table_groups = wrappers or [tree]
        parsed_variants = []
        for wrapper in table_groups:
            macros: dict[str, Decimal] = {}
            micronutrients: dict[str, Decimal] = {}
            tables = [wrapper] if wrapper.tag.lower() == "table" else wrapper.xpath(".//table")
            captions = tables[0].xpath("./caption") if tables else []
            caption = cls._clean_text(captions[0].text_content()) if captions else ""
            variant_title = re.sub(r"^جدول\s*ارزش\s*غذایی\s*", "", caption).strip()
            rows = (
                wrapper.xpath(".//tr")
                if wrapper.tag.lower() == "table"
                else wrapper.xpath(".//table//tr")
            )
            for row in rows:
                cells = row.xpath("./td")
                if len(cells) < 2:
                    continue
                label = cls._clean_text(cells[0].text_content())
                number, unit = cls._parse_cell(cells[1].text_content())
                if number is None:
                    continue
                field = MACRO_FIELDS.get(label)
                if field:
                    amount = cls._normalize_amount(field, number, unit)
                    if amount is not None:
                        macros[field] = amount
                    continue
                field = cls._micronutrient_field(label)
                if field:
                    amount = cls._normalize_amount(field, number, unit)
                    if amount is not None:
                        micronutrients[field] = amount

            missing = [label for key, label in REQUIRED_MACROS if key not in macros]
            if missing:
                raise OomaFoodImportError(
                    "incomplete nutrition table; missing: " + ", ".join(missing)
                )
            parsed_variants.append({
                "macros": macros,
                "micronutrients": micronutrients,
                "note": cls._extract_note(tree)[:240],
                "variant_title": variant_title,
            })
        if not parsed_variants:
            raise OomaFoodImportError("no nutrition tables found")
        return parsed_variants

    @classmethod
    def _micronutrient_field(cls, label: str) -> str | None:
        if label in MICRONUTRIENT_FIELDS:
            return MICRONUTRIENT_FIELDS[label]
        if label in MICRONUTRIENT_LABEL_ALIASES:
            return MICRONUTRIENT_LABEL_ALIASES[label]
        label_key = cls._label_key(label)
        for source_label, field in MICRONUTRIENT_FIELDS.items():
            if cls._label_key(source_label) == label_key:
                return field
        for source_label, field in MICRONUTRIENT_LABEL_ALIASES.items():
            if cls._label_key(source_label) == label_key:
                return field
        return None

    @staticmethod
    def _label_key(value: str) -> str:
        normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
        normalized = normalized.replace("ي", "ی").replace("ك", "ک").replace("ـ", "")
        normalized = re.sub(r"[\u064b-\u065f\u0670\u200c\u200f\ufeff]", "", normalized)
        return "".join(character for character in normalized if character.isalnum())

    @staticmethod
    def normalize_identity(value: str) -> str:
        """Normalize Persian/Arabic spelling and punctuation for duplicate checks."""
        normalized = unicodedata.normalize("NFKC", str(value or "")).casefold()
        normalized = normalized.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
        normalized = normalized.replace("ۀ", "ه").replace("ـ", "")
        normalized = re.sub(r"[\u064b-\u065f\u0670\u200c\u200f\ufeff]", "", normalized)
        tokens = []
        current = []
        for character in normalized:
            if character.isalnum():
                current.append(character)
            elif current:
                tokens.append("".join(current))
                current = []
        if current:
            tokens.append("".join(current))
        return " ".join(tokens)

    @staticmethod
    def _external_record_id(slug: str, parsed: dict, variant_count: int, index: int) -> str:
        if variant_count == 1:
            return " ".join(slug.split())[:80]
        identity = f"{slug}|{parsed.get('variant_title') or index}"
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        return f"{slug[:57]}:v:{digest}"[:80]

    @classmethod
    def _fetch(cls, url: str, *, delay: float = DEFAULT_DELAY_SECONDS) -> str:
        if delay:
            time.sleep(delay)
        last_error: Exception | None = None
        for attempt in range(REQUEST_ATTEMPTS):
            try:
                response = requests.get(
                    url,
                    headers={"User-Agent": USER_AGENT},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                return response.content.decode("utf-8", errors="replace")
            except requests.RequestException as exc:
                last_error = exc
                response = getattr(exc, "response", None)
                status_code = getattr(response, "status_code", None)
                if status_code is not None and 400 <= status_code < 500 and status_code != 429:
                    break
                if attempt < REQUEST_ATTEMPTS - 1:
                    time.sleep(0.5 * (attempt + 1))
        raise OomaPageFetchError(f"could not fetch {url}: {last_error}")

    @staticmethod
    def _clean_text(value: str) -> str:
        return " ".join(str(value or "").replace("\u200c", " ").split())

    @classmethod
    def _parse_cell(cls, value: str) -> tuple[Decimal | None, str]:
        text = cls._clean_text(value)
        translation = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
        text = text.translate(translation)
        match = re.match(r"^([\d.,]+)\s*(.*)$", text)
        if not match:
            return None, ""
        try:
            number = Decimal(match.group(1).replace(",", ""))
        except InvalidOperation:
            return None, ""
        return number, cls._clean_text(match.group(2))

    @staticmethod
    def _unit_kind(unit: str) -> str:
        return UNIT_KINDS.get(unit.replace(" ", ""), unit.replace(" ", ""))

    @classmethod
    def _normalize_amount(cls, field: str, number: Decimal, unit: str) -> Decimal | None:
        kind = cls._unit_kind(unit)
        if field == "calories_kcal":
            return number if kind == "kcal" else None
        if field == B12_FIELD:
            # ooma labels B12 as mg but the library field stores µg (FDA convention);
            # the numeric value itself matches the µg expectation, so keep it as-is.
            return number
        if kind not in MASS_UNIT_FACTORS:
            return None
        grams = number * MASS_UNIT_FACTORS[kind]
        target = (
            "g" if field.endswith("_g")
            else MICRONUTRIENT_UNITS.get(field)
            or ("mg" if field.endswith("_mg") else "mcg")
        )
        return grams / MASS_UNIT_FACTORS[target]

    @classmethod
    def _extract_note(cls, tree) -> str:
        texts = tree.xpath("//div[contains(@class, 'PurpleBox')]//text()")
        text = cls._clean_text(" ".join(texts))
        match = re.search(r"\(([^)]+)\)", text)
        return match.group(1).strip() if match else ""

    @classmethod
    def _exclusions(cls, name: str, group: dict) -> list[str]:
        normalized = cls._clean_text(name)
        tokens = {token for token in re.split(r"[^\w\u0600-\u06FF]+", normalized) if token}
        tags: list[str] = []
        for tag, keywords in EXCLUSION_KEYWORDS:
            for keyword in keywords:
                candidate = cls._clean_text(keyword)
                matched = candidate in normalized if " " in candidate else candidate in tokens
                if matched and tag not in tags:
                    tags.append(tag)
        if "fish" in tags and "اردک" in tokens and "poultry" in tags:
            tags.remove("poultry")
        if group["key"] in {"kabab", "meats"} and not {"red_meat", "poultry", "fish", "shellfish"} & set(tags):
            tags.append("red_meat")
        return tags

    @classmethod
    def _is_alcoholic_beverage(cls, name: str, group: dict) -> bool:
        if group["key"] != "beverages":
            return False
        normalized = cls.normalize_identity(name)
        if "بدون الکل" in normalized or "غیر الکلی" in normalized:
            return False
        return any(
            keyword in normalized
            for keyword in ("الکلی", "آبجو", "شراب", "ودکا", "ویسکی", "با خلوص الکل")
        )

    @staticmethod
    def _dietary_patterns(tags: list[str]) -> list[str]:
        tag_set = set(tags)
        if {"red_meat", "poultry", "pork"} & tag_set:
            return ["omnivore"]
        if {"fish", "shellfish"} & tag_set:
            return ["omnivore", "pescatarian", "mediterranean"]
        if {"dairy", "eggs"} & tag_set:
            return ["omnivore", "vegetarian", "pescatarian", "mediterranean"]
        return ["omnivore", "vegetarian", "vegan", "pescatarian", "mediterranean"]

    @staticmethod
    def _cost_tier(tags: list[str], group: dict) -> str:
        if group["key"] == "kabab" or {"red_meat", "fish", "shellfish"} & set(tags):
            return NutritionFoodItem.CostTier.HIGH
        if group["key"] in {"ash", "soup"} or "legumes" in tags:
            return NutritionFoodItem.CostTier.LOW
        return NutritionFoodItem.CostTier.MEDIUM


def _decimal_string(value: Decimal, *, decimal_places: int = 1) -> str:
    quantum = Decimal("1").scaleb(-decimal_places)
    rounded = value.quantize(quantum, rounding=ROUND_HALF_UP)
    if rounded < 0:
        rounded = Decimal("0")
    text = format(rounded, f".{decimal_places}f").rstrip("0").rstrip(".")
    return text or "0"
