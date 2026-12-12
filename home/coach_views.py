from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, ListView

from home.selectors.coach_resume_selector import (
    active_public_resume_users_queryset,
    get_active_public_resume_users_queryset,
)


class CoachResumeListView(ListView):
    template_name = "home/coach_resume_list.html"
    context_object_name = "coaches"
    paginate_by = 12

    def get_queryset(self):
        return active_public_resume_users_queryset()


class CoachResumeDetailView(DetailView):
    template_name = "home/coach_resume_detail.html"
    context_object_name = "coach"
    pk_url_kwarg = "coach_id"

    def get_queryset(self):
        return get_active_public_resume_users_queryset()

    def get_object(self, queryset=None):
        return get_object_or_404(self.get_queryset() if queryset is None else queryset, pk=self.kwargs[self.pk_url_kwarg])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = getattr(self.object, "public_resume", None)
        entries = list(profile.entries.all()) if profile else []
        context["resume_profile"] = profile
        context["is_admin_resume"] = self.object.is_admin
        context["has_resume_content"] = bool(
            self.object.biography
            or entries
            or (
                profile
                and (
                    profile.specialties
                    or profile.training_approach
                    or profile.experience_years is not None
                    or profile.website_url
                    or profile.linkedin_url
                    or profile.telegram_url
                )
            )
        )
        context["entry_sections"] = [
            {"kind": kind, "title": title, "entries": [entry for entry in entries if entry.kind == kind]}
            for kind, title in (
                ("education", _("تحصیلات")),
                ("experience", _("سوابق کاری")),
                ("certification", _("گواهی‌ها و مدارک")),
                ("achievement", _("دستاوردها")),
            )
        ]
        return context
