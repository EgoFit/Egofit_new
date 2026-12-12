from django.db import migrations
from django.db.models import Q


CATEGORY_DEFINITIONS = (
    (
        "psychology",
        "روان",
        "Psychology",
        "روان‌شناسی و ذهن",
        "Psychology & Mind",
        "psychology-mind",
    ),
    (
        "health",
        "مقالات",
        "Articles",
        "سلامت و تندرستی",
        "Health & Wellness",
        "health-wellness",
    ),
    (
        "bias",
        "سوگیری",
        "Bias",
        "خطاهای شناختی",
        "Cognitive Biases",
        "cognitive-biases",
    ),
    (
        "exercise",
        "خورده مطالب ورزشی",
        "Sports Trivia",
        "تمرین و علوم ورزشی",
        "Training & Sports Science",
        "training-sports-science",
    ),
    (
        "books",
        "خلاصه کتاب",
        "Book summary",
        "خلاصه کتاب‌های ورزشی",
        "Fitness Book Summaries",
        "fitness-book-summaries",
    ),
)


def _find_category(CategoryBlog, *, old_fa, old_en, new_slug, using):
    categories = CategoryBlog.objects.using(using)
    category = categories.filter(title_en__iexact=old_en).order_by("pk").first()
    if category is None:
        category = categories.filter(title_fa=old_fa).order_by("pk").first()
    if category is None:
        category = categories.filter(slug=new_slug).order_by("pk").first()
    return category


def _save_category(category, *, title_fa, title_en, slug):
    category.title = title_fa
    category.title_fa = title_fa
    category.title_en = title_en
    category.slug = slug
    category.save(update_fields=("title", "title_fa", "title_en", "slug"))
    return category


def _get_category(CategoryBlog, definition, *, using):
    _key, old_fa, old_en, title_fa, title_en, slug = definition
    category = _find_category(
        CategoryBlog,
        old_fa=old_fa,
        old_en=old_en,
        new_slug=slug,
        using=using,
    )
    if category is None:
        category = CategoryBlog.objects.using(using).create(
            title=title_fa,
            title_fa=title_fa,
            title_en=title_en,
            slug=slug,
        )
        return category
    return _save_category(category, title_fa=title_fa, title_en=title_en, slug=slug)


def _get_or_create_subcategory(
    BlogSubCategory,
    *,
    category,
    old_category=None,
    old_title_fa=None,
    old_title_en=None,
    title_fa,
    title_en,
    slug,
    sort_order,
    using,
):
    subcategories = BlogSubCategory.objects.using(using)
    subcategory = None
    if old_category is not None:
        source = subcategories.filter(category_id=old_category.pk)
        if old_title_en:
            subcategory = source.filter(title_en__iexact=old_title_en).order_by("pk").first()
        if subcategory is None and old_title_fa:
            subcategory = source.filter(title_fa=old_title_fa).order_by("pk").first()
    if subcategory is None:
        subcategory = subcategories.filter(category_id=category.pk, slug=slug).order_by("pk").first()
    if subcategory is None:
        subcategory = subcategories.create(
            category_id=category.pk,
            title=title_fa,
            title_fa=title_fa,
            title_en=title_en,
            slug=slug,
            sort_order=sort_order,
        )
        return subcategory

    subcategory.category_id = category.pk
    subcategory.title = title_fa
    subcategory.title_fa = title_fa
    subcategory.title_en = title_en
    subcategory.slug = slug
    subcategory.sort_order = sort_order
    subcategory.save(
        update_fields=("category", "title", "title_fa", "title_en", "slug", "sort_order")
    )
    return subcategory


def reorganize_blog_taxonomy(apps, schema_editor):
    using = schema_editor.connection.alias
    CategoryBlog = apps.get_model("home", "CategoryBlog")
    BlogSubCategory = apps.get_model("home", "BlogSubCategory")
    ArticleBlogModel = apps.get_model("home", "ArticleBlogModel")

    categories = {
        definition[0]: _get_category(CategoryBlog, definition, using=using)
        for definition in CATEGORY_DEFINITIONS
    }

    subcategories = {
        "decision": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["psychology"],
            title_fa="تصمیم‌گیری و اقتصاد رفتاری",
            title_en="Decision Making & Behavioral Economics",
            slug="behavioral-decision-making",
            sort_order=1,
            using=using,
        ),
        "neuroscience": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["psychology"],
            old_category=categories["health"],
            old_title_fa="عصب",
            old_title_en="Neroune",
            title_fa="مغز و علوم اعصاب",
            title_en="Neuroscience",
            slug="neuroscience",
            sort_order=2,
            using=using,
        ),
        "nutrition": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["health"],
            title_fa="تغذیه و سلامت روده",
            title_en="Nutrition & Gut Health",
            slug="nutrition-gut-health",
            sort_order=1,
            using=using,
        ),
        "sleep": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["health"],
            old_category=categories["health"],
            old_title_fa="خواب",
            old_title_en="Sleep",
            title_fa="خواب و ریکاوری",
            title_en="Sleep & Recovery",
            slug="sleep-recovery",
            sort_order=2,
            using=using,
        ),
        "bias": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["bias"],
            old_category=categories["bias"],
            old_title_fa="چه هست",
            old_title_en="What",
            title_fa="سوگیری‌های شناختی",
            title_en="Cognitive Biases",
            slug="cognitive-biases",
            sort_order=1,
            using=using,
        ),
        "exercise": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["exercise"],
            old_category=categories["exercise"],
            old_title_fa="فیزیولوژی",
            old_title_en="Physiology",
            title_fa="شدت و تواتر تمرین",
            title_en="Training Frequency & Intensity",
            slug="training-frequency-intensity",
            sort_order=1,
            using=using,
        ),
        "book": _get_or_create_subcategory(
            BlogSubCategory,
            category=categories["books"],
            old_category=categories["books"],
            old_title_fa="فعال سازی عضلانی مینی مالیست",
            old_title_en="Minimalist Muscle Activation",
            title_fa="فعال‌سازی عضلانی به روش مینیمالیستی",
            title_en="Minimalist Muscle Activation",
            slug="minimalist-muscle-activation",
            sort_order=1,
            using=using,
        ),
    }

    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__startswith="هزینه فرصت") | Q(title__startswith="هزینه فرصت")
    ).update(language_kinds_id=categories["psychology"].pk, subcategory_id=subcategories["decision"].pk)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="سوگیری") | Q(title__contains="سوگیری")
    ).update(language_kinds_id=categories["bias"].pk, subcategory_id=subcategories["bias"].pk)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="ورزش پرفشار") | Q(title__contains="ورزش پرفشار")
    ).update(language_kinds_id=categories["exercise"].pk, subcategory_id=subcategories["exercise"].pk)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="میکروبیوم") | Q(title__contains="میکروبیوم")
    ).update(language_kinds_id=categories["health"].pk, subcategory_id=subcategories["nutrition"].pk)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="اضطراب") | Q(title__contains="اضطراب")
    ).update(language_kinds_id=categories["psychology"].pk, subcategory_id=subcategories["neuroscience"].pk)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__startswith="خلاصه کتاب فعال سازی عضلانی مینی مالیست فصل")
        | Q(title__startswith="خلاصه کتاب فعال سازی عضلانی مینی مالیست فصل")
    ).update(language_kinds_id=categories["books"].pk, subcategory_id=subcategories["book"].pk)


def restore_blog_taxonomy(apps, schema_editor):
    using = schema_editor.connection.alias
    CategoryBlog = apps.get_model("home", "CategoryBlog")
    BlogSubCategory = apps.get_model("home", "BlogSubCategory")
    ArticleBlogModel = apps.get_model("home", "ArticleBlogModel")

    categories = {}
    for key, old_fa, old_en, new_fa, new_en, new_slug in CATEGORY_DEFINITIONS:
        category = CategoryBlog.objects.using(using).filter(slug=new_slug).order_by("pk").first()
        if category is not None:
            categories[key] = category
            old_slug = {
                "psychology": "psychology",
                "health": "articles",
                "bias": "bias",
                "exercise": "sports-trivia",
                "books": "book-summary",
            }[key]
            _save_category(category, title_fa=old_fa, title_en=old_en, slug=old_slug)

    if len(categories) != len(CATEGORY_DEFINITIONS):
        return

    psychology = categories["psychology"]
    health = categories["health"]
    bias = categories["bias"]
    exercise = categories["exercise"]
    books = categories["books"]

    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__startswith="هزینه فرصت") | Q(title__startswith="هزینه فرصت")
    ).update(language_kinds_id=psychology.pk, subcategory_id=None)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="سوگیری") | Q(title__contains="سوگیری")
    ).update(language_kinds_id=bias.pk, subcategory_id=None)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="ورزش پرفشار")
        | Q(title__contains="ورزش پرفشار")
        | Q(title_fa__contains="میکروبیوم")
        | Q(title__contains="میکروبیوم")
    ).update(language_kinds_id=health.pk, subcategory_id=None)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__contains="اضطراب") | Q(title__contains="اضطراب")
    ).update(language_kinds_id=psychology.pk, subcategory_id=None)
    ArticleBlogModel.objects.using(using).filter(
        Q(title_fa__startswith="خلاصه کتاب فعال سازی عضلانی مینی مالیست فصل")
        | Q(title__startswith="خلاصه کتاب فعال سازی عضلانی مینی مالیست فصل")
    ).update(language_kinds_id=books.pk, subcategory_id=None)

    BlogSubCategory.objects.using(using).filter(
        category_id=psychology.pk, slug="behavioral-decision-making"
    ).delete()
    BlogSubCategory.objects.using(using).filter(
        category_id=health.pk, slug="nutrition-gut-health"
    ).delete()

    source_subcategories = (
        (
            "neuroscience",
            psychology,
            "مغز و علوم اعصاب",
            "Neuroscience",
            "عصب",
            "Neroune",
            health,
            "neroune",
            2,
        ),
        (
            "sleep-recovery",
            health,
            "خواب و ریکاوری",
            "Sleep & Recovery",
            "خواب",
            "Sleep",
            health,
            "sleep",
            1,
        ),
        (
            "cognitive-biases",
            bias,
            "سوگیری‌های شناختی",
            "Cognitive Biases",
            "چه هست",
            "What",
            bias,
            "what",
            1,
        ),
        (
            "training-frequency-intensity",
            exercise,
            "شدت و تواتر تمرین",
            "Training Frequency & Intensity",
            "فیزیولوژی",
            "Physiology",
            exercise,
            "physiology",
            0,
        ),
        (
            "minimalist-muscle-activation",
            books,
            "فعال‌سازی عضلانی به روش مینیمالیستی",
            "Minimalist Muscle Activation",
            "فعال سازی عضلانی مینی مالیست",
            "Minimalist Muscle Activation",
            books,
            "minimalist-muscle-activation",
            1,
        ),
    )
    for current_slug, current_category, current_fa, current_en, old_fa, old_en, old_category, old_slug, sort_order in source_subcategories:
        subcategory = BlogSubCategory.objects.using(using).filter(
            category_id=current_category.pk, slug=current_slug
        ).order_by("pk").first()
        if subcategory is None:
            continue
        subcategory.category_id = old_category.pk
        subcategory.title = old_fa
        subcategory.title_fa = old_fa
        subcategory.title_en = old_en
        subcategory.slug = old_slug
        subcategory.sort_order = sort_order
        subcategory.save(
            update_fields=("category", "title", "title_fa", "title_en", "slug", "sort_order")
        )


class Migration(migrations.Migration):
    dependencies = [
        ("home", "0116_seed_coach_resume_navigation_link"),
    ]

    operations = [migrations.RunPython(reorganize_blog_taxonomy, restore_blog_taxonomy)]
