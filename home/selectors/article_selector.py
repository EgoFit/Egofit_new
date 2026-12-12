from __future__ import annotations

from django.db.models import Count, Prefetch, Q

from home.constants import HOME_LATEST_BLOG_LIMIT, HOME_RELATED_ARTICLE_LIMIT
from home.models import ArticleBlogModel, BlogSubCategory, CategoryBlog


class ArticleSelector:
    @staticmethod
    def get_latest_blogs(limit: int = HOME_LATEST_BLOG_LIMIT):
        return (
            ArticleBlogModel.objects.filter(publication_status=ArticleBlogModel.PublicationStatus.APPROVED)
            .select_related("author", "language_kinds")
            .order_by("-id")[:limit]
        )

    @staticmethod
    def get_blog_categories():
        public_subcategories = BlogSubCategory.objects.annotate(
            public_article_count=Count(
                "articles",
                filter=Q(articles__publication_status=ArticleBlogModel.PublicationStatus.APPROVED),
                distinct=True,
            )
        ).filter(public_article_count__gt=0).order_by("sort_order", "id")
        return (
            CategoryBlog.objects.annotate(
                public_article_count=Count(
                    "article_categories",
                    filter=Q(article_categories__publication_status=ArticleBlogModel.PublicationStatus.APPROVED),
                    distinct=True,
                )
            )
            .prefetch_related(Prefetch("subcategories", queryset=public_subcategories))
            .order_by("id")
        )

    @staticmethod
    def get_blog_subcategories():
        from home.models import BlogSubCategory

        return BlogSubCategory.objects.select_related("category").order_by("category_id", "sort_order", "id")

    @staticmethod
    def get_blog_queryset(category: str | None = None, subcategory: str | None = None):
        queryset = (
            ArticleBlogModel.objects.filter(publication_status=ArticleBlogModel.PublicationStatus.APPROVED)
            .select_related("author", "language_kinds")
            .order_by("-id")
        )
        if category:
            queryset = queryset.filter(language_kinds__slug=category)
        if subcategory:
            queryset = queryset.filter(subcategory__slug=subcategory)
            if category:
                queryset = queryset.filter(subcategory__category__slug=category)
        return queryset

    @staticmethod
    def get_article_by_slug(slug: str):
        return ArticleBlogModel.objects.filter(
            publication_status=ArticleBlogModel.PublicationStatus.APPROVED
        ).select_related("author", "language_kinds").get(slug=slug)

    @staticmethod
    def get_related_articles(article, limit: int = HOME_RELATED_ARTICLE_LIMIT):
        return (
            ArticleBlogModel.objects.filter(publication_status=ArticleBlogModel.PublicationStatus.APPROVED)
            .select_related("author", "language_kinds")
            .exclude(id=article.id)
            .order_by("-id")[:limit]
        )
