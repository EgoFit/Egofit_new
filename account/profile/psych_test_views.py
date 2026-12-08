from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext_lazy as _
from django.views import View

from account.portal_mixins import UserPortalRequiredMixin
from account.psychometric_data import get_definition
from account.services.psych_test_service import PsychTestService
from account.view_mixins import AccountPageMixin


psych_test_service = PsychTestService()


class PsychTestsView(AccountPageMixin, UserPortalRequiredMixin, View):
    """Landing page: available tests, latest results, history and suggestions."""

    template_name = "account/psych-tests.html"
    active_section = "psych"
    account_title = _("آزمون‌های سلامت روان")
    account_description = _("غربالگری‌های استاندارد روان‌شناختی را انجام دهید و روند نتایج خود را دنبال کنید.")

    def get(self, request):
        return render(request, self.template_name, self._context(request))

    def _context(self, request):
        context = psych_test_service.get_dashboard_context(request.user)
        context.update({
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
        })
        return context


class PsychTestTakeView(AccountPageMixin, UserPortalRequiredMixin, View):
    """Show one instrument's questions and score the submitted answers."""

    template_name = "account/psych-test-take.html"
    active_section = "psych"
    account_title = _("آزمون سلامت روان")
    account_description = _("به همهٔ سؤال‌ها پاسخ دهید؛ نتیجه بلافاصله برای شما ثبت می‌شود.")

    def get(self, request, test_key):
        definition = get_definition(test_key)
        if definition is None:
            raise Http404
        return render(request, self.template_name, self._context(request, definition))

    def post(self, request, test_key):
        definition = get_definition(test_key)
        if definition is None:
            raise Http404
        submitted_answers = self._submitted_answers(request, definition)
        try:
            result = psych_test_service.submit(request.user, test_key, submitted_answers)
        except ValidationError as exc:
            context = self._context(request, definition, submitted_answers=submitted_answers)
            context["form_errors"] = exc.messages
            return render(request, self.template_name, context)
        messages.success(
            request,
            _("نتیجهٔ آزمون {title} ثبت شد: {score} از {max_score} ({band}).").format(
                title=definition["short_title"],
                score=result.total_score,
                max_score=result.max_score,
                band=result.band_label,
            ),
        )
        return redirect("register:profile_psych_tests")

    @staticmethod
    def _submitted_answers(request, definition):
        """Read one answer field per item, with support for older repeated fields."""
        field_names = [f"answer_{index}" for index in range(definition["question_count"])]
        if any(field_name in request.POST for field_name in field_names):
            return [request.POST.get(field_name, "") for field_name in field_names]
        return request.POST.getlist("answer")

    def _context(self, request, definition, *, submitted_answers=None):
        context = {
            "definition": definition,
            "form_errors": [],
            "submitted_answers": submitted_answers or [],
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
        }
        return context


class PsychTestDismissView(UserPortalRequiredMixin, View):
    """Mute one test suggestion for a while."""

    def post(self, request, test_key):
        try:
            psych_test_service.mute_suggestion(request.user, test_key)
        except ValidationError:
            raise Http404
        messages.success(request, _("پیشنهاد این آزمون برای مدتی پنهان شد."))
        return redirect("register:profile_psych_tests")
