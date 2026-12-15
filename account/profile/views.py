from __future__ import annotations

from datetime import date
from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.utils import timezone
from django.views import View
from django.views.generic import TemplateView

from account.admin_forms import DailyMoodForm, NutritionPreferenceProfileForm
from account.froms import (
    BloodGroupForm,
    BirthDateForm,
    CoachApplicationForm,
    CoachRequestForm,
    AthleteTrainingProfileForm,
    ProfileCoachSelectionForm,
    HeightForm,
    UserEditForm,
    WeightForm,
    validate_coach_request_file,
)
from account.models import (
    AthleteTrainingProfile,
    ClientDocumentPayment,
    CoachApplication,
    CoachSubscriptionPlan,
    NutritionPreferenceProfile,
    WorkoutProgramPayment,
)
from account.portal_mixins import UserPortalRequiredMixin, is_coach_only, user_portal_required
from account.services.coach_application_service import CoachApplicationService
from account.services.coach_subscription_service import CoachSubscriptionService
from account.services.coach_request_service import CoachRequestService
from account.services.gym_program_service import GymProgramService
from account.services.profile_service import ProfileService
from account.services.nutrition_guidance_service import NutritionGuidanceService
from account.services.mood_service import MoodService
from account.services.mood_reminder_service import MoodReminderService
from account.services.mood_supplement_service import MoodSupplementService
from account.services.psych_test_service import PsychTestService
from account.view_mixins import AccountPageMixin
from cart.exceptions import PaymentProviderException
from cart.models import Order
from cart.zarinpal import build_payment_callback_url
from home.models import SeriesModel


profile_service = ProfileService()
coach_request_service = CoachRequestService()
coach_application_service = CoachApplicationService()
coach_subscription_service = CoachSubscriptionService()
gym_program_service = GymProgramService()
mood_service = MoodService()
mood_reminder_service = MoodReminderService()
psych_test_service = PsychTestService()
mood_supplement_service = MoodSupplementService()


PROFILE_METRIC_CONFIG: dict[str, dict[str, Any]] = {
    "weight": {
        "field": "weight_kg",
        "form_field": "weight",
        "form_class": WeightForm,
        "template_name": "account/profile-metric-edit.html",
        "title": _("وزن"),
        "description": _("وزنتون رو به کیلوگرم وارد کنید."),
    },
    "height": {
        "field": "height_cm",
        "form_field": "height",
        "form_class": HeightForm,
        "template_name": "account/profile-metric-edit.html",
        "title": _("قد"),
        "description": _("قدتون رو به سانتی متر وارد کنید."),
    },
    "birth_date": {
        "field": "birth_date_jalali",
        "form_field": "birth_date",
        "form_class": BirthDateForm,
        "template_name": "account/profile-metric-edit.html",
        "title": _("تاریخ تولد"),
        "description": _("تاریخ تولدتون رو وارد کنید."),
    },
    "blood_group": {
        "field": "blood_group",
        "form_field": "blood_group",
        "form_class": BloodGroupForm,
        "template_name": "account/profile-blood-group.html",
        "title": _("گروه خونی"),
        "description": _("گروه خونی خود را انتخاب کنید."),
    },
}


class ProfileView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    """Dashboard page for the authenticated athlete."""

    template_name = "account/profile.html"
    active_section = "dashboard"
    account_title = _("پروفایل")
    account_description = _("اطلاعات حساب و وضعیت بدن خود را در یک نگاه مدیریت کنید.")

    def post(self, request, *args, **kwargs):
        notification_key = request.POST.get("notification_key", "")
        profile_service.dismiss_profile_notification(
            user=request.user,
            notification_key=notification_key,
        )
        return redirect("register:profile")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(profile_service.get_dashboard_context(self.request.user))
        context["profile_body_composition"] = profile_service.get_dashboard_body_composition_data(
            self.request.user
        )
        return context


class ProfileMoodView(AccountPageMixin, UserPortalRequiredMixin, View):
    template_name = "account/profile-mood.html"
    active_section = "mood"
    account_title = _("روحیات و خلق‌وخو")
    account_description = _("روند احساسات و وضعیت روزانه خود را ثبت و دنبال کنید.")

    def get(self, request):
        entry, heart_rate_entry = mood_service.get_entry_bundle(request.user)
        form = DailyMoodForm(initial=mood_service.get_form_initial(entry, heart_rate_entry))
        return render(request, self.template_name, self._context(request, form))

    def post(self, request):
        form = DailyMoodForm(request.POST)
        if form.is_valid():
            mood_service.save_entry(request.user, form.cleaned_data)
            messages.success(request, _("روحیات امروز شما با موفقیت ثبت شد."))
            return redirect("register:profile_mood")
        return render(request, self.template_name, self._context(request, form))

    def _context(self, request, form):
        context = mood_service.get_dashboard_context(request.user)
        context.update({
            "form": form,
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
        })
        context.update(mood_reminder_service.get_page_context(self.request.user))
        context["psych_suggestions"] = psych_test_service.get_suggestions(self.request.user, mood_only=True)
        context["mood_supplement_suggestions"] = mood_supplement_service.get_suggestions(self.request.user)
        return context


class ProfileAnalysisView(AccountPageMixin, LoginRequiredMixin, TemplateView):
    """Body-composition analysis page; formulas remain owned by ProfileService."""

    template_name = "account/profile-analysis.html"
    active_section = "analysis"
    account_title = _("آنالیز")
    account_description = _("شاخص‌های بدنی و گزارش‌های روزانه را از اینجا بررسی کنید.")
    login_url = "/accounts/register/"

    def dispatch(self, request, *args, **kwargs):
        if (
            request.user.is_authenticated
            and request.user.is_coach
            and not request.user.is_admin
            and getattr(request, "portal_access_mode", None) != "coach"
        ):
            return redirect("register:coach_profile_analysis")
        if (
            request.user.is_authenticated
            and request.user.is_admin
            and getattr(request, "portal_access_mode", None) != "coach"
        ):
            return redirect("register:admin_search")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        coach_view = is_coach_only(self.request.user)
        context.update({
            "is_coach_only": coach_view,
            "portal_role": "coach" if coach_view else "user",
            "active_section": "coach_analysis" if coach_view else self.active_section,
        })
        context.update(profile_service.get_dashboard_context(self.request.user))
        context.update(
            profile_service.get_analysis_context(
                self.request.user,
                metric=self.request.GET.get("metric"),
                start=self.request.GET.get("start"),
                end=self.request.GET.get("end"),
                date=self.request.GET.get("date"),
                body_fat_formula=self.request.GET.get("body_fat_formula"),
            )
        )
        selected_body_fat_formula = context.get("analysis_selected_body_fat_formula")
        start = self.request.GET.get("start")
        end = self.request.GET.get("end")
        context.update(
            profile_service.get_analysis_dashboard_data(
                self.request.user,
                body_fat_formula=selected_body_fat_formula,
                start=start,
                end=end,
            )
        )
        context["analysis_metric_series"] = profile_service.get_analysis_metric_series(
            self.request.user,
            body_fat_formula=selected_body_fat_formula,
            start=start,
            end=end,
        )
        context.update(profile_service.get_performance_chart_data(self.request.user))
        context["somatotype_assessments"] = list(self.request.user.somatotype_assessments.all()[:20])
        context["somatotype_assessment"] = context["somatotype_assessments"][0] if context["somatotype_assessments"] else None
        context["somatotype_chart_data"] = _somatotype_chart_data(context["somatotype_assessment"])
        context["nutrition_preferences"] = getattr(self.request.user, "nutrition_preferences", None)
        context["can_view_nutrition_private_notes"] = coach_view
        context["nutrition_guidance"] = NutritionGuidanceService.build(
            self.request.user,
            body_composition=context.get("analysis_body_composition"),
            somatotype=context.get("somatotype_assessment"),
        )
        return context


def _somatotype_chart_data(assessment):
    if assessment is None or not assessment.is_complete:
        return None
    return {
        "labels": [_("اندومورفی"), _("مزومورفی"), _("اکتومورفی")],
        "values": [
            float(assessment.endomorphy or 0),
            float(assessment.mesomorphy or 0),
            float(assessment.ectomorphy or 0),
        ],
    }


class NutritionPreferencesView(AccountPageMixin, UserPortalRequiredMixin, View):
    template_name = "account/profile-nutrition-preferences.html"
    active_section = "nutrition_preferences"
    account_title = _("ترجیحات غذایی")
    account_description = _("هدف و ترجیحات غذایی را برای گفت‌وگو با مربی ثبت کنید.")

    def get(self, request):
        profile = NutritionPreferenceProfile.objects.filter(user=request.user).first()
        return render(request, self.template_name, self._context(
            request, NutritionPreferenceProfileForm(instance=profile)
        ))

    def post(self, request):
        profile, _created = NutritionPreferenceProfile.objects.get_or_create(user=request.user)
        form = NutritionPreferenceProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, _("ترجیحات غذایی ذخیره شد."))
            return redirect("register:profile_nutrition_preferences")
        return render(request, self.template_name, self._context(request, form))

    def _context(self, request, form):
        profile = getattr(request.user, "nutrition_preferences", None)
        somatotype = request.user.somatotype_assessments.first()
        analysis_context = profile_service.get_analysis_context(request.user)
        guidance = NutritionGuidanceService.build(
            request.user,
            body_composition=analysis_context.get("analysis_body_composition"),
            somatotype=somatotype,
        )
        return {
            "form": form,
            "nutrition_preview": {
                "targets": guidance["targets"],
                "food_count": len(guidance["foods"]),
                "somatotype": guidance["somatotype"],
                "has_manual_plan": bool(guidance["manual_plan"]),
                "updated_at": profile.updated_at if profile else None,
            },
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
        }


class ProfileCoachView(AccountPageMixin, UserPortalRequiredMixin, View):
    """Create and update the athlete's coach request."""

    template_name = "account/profile-coach.html"
    active_section = "coach"
    account_title = _("مربی شما")
    account_description = _("در این بخش اطلاعات مربی اختصاصی و مسیر پیگیری برنامه نمایش داده می‌شود.")

    def _get_pending(self, user):
        return coach_request_service.get_pending_for_user(user).first()

    def _build_context(self, *, form=None, pending=None, coach_selection_form=None):
        user = self.request.user
        pending = pending if pending is not None else self._get_pending(user)
        return {
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
            "coach": user.coach,
            # Do not pass the class-level queryset directly: template truthiness
            # evaluation caches it and can hide coaches created in later
            # requests (including the test DB and newly activated coaches).
            "coaches": ProfileCoachSelectionForm.base_fields["coach"].queryset.all(),
            "coach_selection_form": coach_selection_form or ProfileCoachSelectionForm(
                initial={"coach": user.coach_id}
            ),
            "pending_request": pending,
            "attachments": list(pending.attachments.all()) if pending else [],
            "form": form or CoachRequestForm(instance=pending),
        }

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, self._build_context())

    def post(self, request, *args, **kwargs):
        pending = self._get_pending(request.user)
        if request.POST.get("action") == "select_coach":
            selection_form = ProfileCoachSelectionForm(request.POST)
            if selection_form.is_valid():
                coach = selection_form.cleaned_data["coach"]
                coach_request_service.assign_coach(user=request.user, coach=coach)
                messages.success(
                    request,
                    _("مربی شما انتخاب شد؛ درخواست‌های در انتظار نیز برای این مربی نمایش داده می‌شوند."),
                )
                return redirect("register:profile_coach")
            return render(
                request,
                self.template_name,
                self._build_context(pending=pending, coach_selection_form=selection_form),
            )

        form = CoachRequestForm(request.POST, instance=pending)
        files = request.FILES.getlist("attachments")
        file_errors: list[str] = []
        for uploaded in files:
            try:
                validate_coach_request_file(uploaded)
            except ValidationError as exc:
                file_errors.extend(exc.messages)
        if form.is_valid() and not file_errors:
            coach_request_service.save_request(user=request.user, form=form, files=files)
            messages.success(
                request,
                _("درخواست شما به‌روزرسانی شد.") if pending else _("درخواست شما برای مربی ثبت شد."),
            )
            return redirect("register:profile_coach")
        for error in file_errors:
            messages.error(request, error)
        return render(request, self.template_name, self._build_context(form=form, pending=pending))


class ProfileMetricEditView(AccountPageMixin, UserPortalRequiredMixin, View):
    """Edit one of the allowlisted profile metrics."""

    template_name = "account/profile-metric-edit.html"
    active_section = "dashboard"
    hide_account_chrome = True

    def dispatch(self, request, *args, **kwargs):
        self.metric = kwargs.get("metric")
        self.metric_config = PROFILE_METRIC_CONFIG.get(self.metric)
        if self.metric_config is None:
            return redirect("register:profile")
        self.template_name = self.metric_config["template_name"]
        self.account_title = self.metric_config["title"]
        self.account_description = self.metric_config["description"]
        return super().dispatch(request, *args, **kwargs)

    def _build_form(self, *, data=None):
        form_class = self.metric_config["form_class"]
        field_name = self.metric_config["field"]
        form_field_name = self.metric_config["form_field"]
        initial_value = getattr(self.request.user, field_name, None)
        initial = {form_field_name: initial_value} if initial_value is not None else None
        if self.metric in {"weight", "height"}:
            initial = {**(initial or {}), "measured_at": timezone.localdate()}
        return form_class(data=data, initial=initial)

    def _get_form_context(self, form):
        form_field_name = self.metric_config["form_field"]
        field = form[form_field_name]
        context = {
            "form": form,
            "field": field,
            "field_label": self.metric_config["title"],
            "metric": self.metric,
            "metric_config": self.metric_config,
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
            "hide_account_chrome": self.hide_account_chrome,
        }
        if self.metric == "birth_date":
            import jdatetime

            current_year = jdatetime.date.today().year
            initial_value = (
                form[form_field_name].value()
                or getattr(self.request.user, self.metric_config["field"], None)
                or ""
            )
            initial_value = str(initial_value)
            parts = initial_value.split("/") if initial_value else []
            context.update(
                {
                    "birth_year": parts[0] if len(parts) == 3 else "",
                    "birth_month": parts[1] if len(parts) == 3 else "",
                    "birth_day": parts[2] if len(parts) == 3 else "",
                    "birth_year_choices": range(current_year, 1299, -1),
                    "birth_month_choices": range(1, 13),
                    "birth_day_choices": range(1, 32),
                }
            )
        return context

    def get(self, request, *args, **kwargs):
        form = self._build_form()
        return render(request, self.template_name, self._get_form_context(form))

    def post(self, request, *args, **kwargs):
        form = self._build_form(data=request.POST)
        if form.is_valid():
            field_name = self.metric_config["field"]
            value = form.cleaned_data[self.metric_config["form_field"]]
            metadata = {
                name: form.cleaned_data.get(name)
                for name in ("measured_at", "measurement_method", "protocol_version")
                if name in form.cleaned_data
            }
            profile_service.update_profile_metric(
                user=request.user,
                field_name=field_name,
                value=value,
                **metadata,
            )
            messages.success(request, _("اطلاعات پروفایل با موفقیت به‌روزرسانی شد."))
            return redirect("register:profile")
        return render(request, self.template_name, self._get_form_context(form))


class AthleteTrainingProfileView(AccountPageMixin, UserPortalRequiredMixin, View):
    template_name = "account/profile-training-preferences.html"
    active_section = "workout"
    account_title = _("ترجیحات تمرینی")
    account_description = _("هدف، زمان‌بندی، تجربه و تجهیزات تمرین را تنظیم کنید.")

    def get(self, request):
        instance = AthleteTrainingProfile.objects.filter(user=request.user).first()
        form = AthleteTrainingProfileForm(instance=instance)
        return render(request, self.template_name, {"form": form})

    def post(self, request):
        instance = AthleteTrainingProfile.objects.filter(user=request.user).first()
        form = AthleteTrainingProfileForm(request.POST, instance=instance)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.user = request.user
            profile.save()
            form.save_m2m()
            messages.success(request, _("ترجیحات تمرینی ذخیره شد."))
            return redirect("register:profile_training_preferences")
        return render(request, self.template_name, {"form": form})

class ProfileCoursesView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-courses.html"
    active_section = "courses"
    account_title = _("دوره‌های من")
    account_description = _("آخرین دوره‌هایی که به آن‌ها دسترسی دارید را ببینید.")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["items"] = profile_service.get_learning_courses(self.request.user)
        return context


class ProfileDocumentsView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-plans.html"
    active_section = "plans"
    account_title = _("برنامه‌های من")
    account_description = _("فایل‌ها و برنامه‌هایی که مربی برای شما ارسال کرده است.")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["documents"] = self.request.user.client_documents.all()
        context["paid_document_ids"] = set(
            ClientDocumentPayment.objects.filter(
                user=self.request.user,
                status=ClientDocumentPayment.Status.PAID,
            ).values_list("document_id", flat=True)
        )
        context["workout_programs"] = gym_program_service.get_program_queryset().filter(
            user=self.request.user,
            is_published=True,
        )
        context["paid_workout_program_ids"] = set(
            WorkoutProgramPayment.objects.filter(
                user=self.request.user,
                status=WorkoutProgramPayment.Status.PAID,
            ).values_list("program_id", flat=True)
        )
        return context


class AddCourseToProfileView(UserPortalRequiredMixin, View):
    def post(self, request, series_id):
        series = get_object_or_404(SeriesModel, id=series_id, free=True)
        profile_service.add_free_course_to_profile(user=request.user, series_id=series_id, series=series)
        return redirect("home:series_episodes", pk=series_id)


class ProfileFinancialView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-financial.html"
    active_section = "financial"
    account_title = _("مالی و سفارش‌ها")
    account_description = _("وضعیت پرداخت‌ها و سفارش‌های ثبت شده را بررسی کنید.")
    page_size = 12

    @staticmethod
    def _parse_filter_date(value):
        value = (value or "").strip()
        if not value:
            return None, None
        try:
            return date.fromisoformat(value), None
        except ValueError:
            return None, _("تاریخ را با قالب سال-ماه-روز وارد کنید.")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        raw_from_date = (self.request.GET.get("from_date") or "").strip()
        raw_to_date = (self.request.GET.get("to_date") or "").strip()
        start_date, start_error = self._parse_filter_date(raw_from_date)
        end_date, end_error = self._parse_filter_date(raw_to_date)
        filter_errors = [error for error in (start_error, end_error) if error]
        if start_date and end_date and start_date > end_date:
            start_date = end_date = None
            filter_errors.append(_("تاریخ شروع باید پیش از تاریخ پایان باشد."))

        requested_status = (self.request.GET.get("status") or "").strip()
        status_values = dict(Order.PaymentStatus.choices)
        if requested_status and requested_status not in status_values:
            requested_status = ""
            filter_errors.append(_("وضعیت سفارش انتخاب‌شده معتبر نیست."))

        summary = profile_service.get_order_summary(
            self.request.user,
            start_date=start_date,
            end_date=end_date,
        )
        page = Paginator(
            profile_service.get_orders(
                self.request.user,
                start_date=start_date,
                end_date=end_date,
                status=requested_status,
            ),
            self.page_size,
        ).get_page(self.request.GET.get("page"))

        context["orders_page"] = page
        context["orders"] = page.object_list
        context["order_summary"] = summary
        context["order_status_choices"] = Order.PaymentStatus.choices
        context["order_filter_from_date"] = raw_from_date
        context["order_filter_to_date"] = raw_to_date
        context["order_filter_status"] = requested_status
        context["order_filter_errors"] = filter_errors
        return context


class ProfileCommentsView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-comments.html"
    active_section = "comments"
    account_title = _("دیدگاه‌های من")
    account_description = _("آخرین تعامل‌های شما با دوره‌ها در این بخش نمایش داده می‌شود.")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["comments"] = profile_service.get_comments(self.request.user)
        return context


class ProfileNotificationsView(AccountPageMixin, UserPortalRequiredMixin, TemplateView):
    template_name = "account/profile-notifications.html"
    active_section = "notifications"
    account_title = _("اعلان‌ها")
    account_description = _("اعلان‌های سیستم و درخواست‌های جدید را از اینجا دنبال کنید.")

    def post(self, request, *args, **kwargs):
        notification_key = request.POST.get("notification_key")
        if notification_key:
            profile_service.dismiss_profile_notification(
                user=request.user,
                notification_key=notification_key,
            )
            return redirect("register:profile_notifications")

        course_id = request.POST.get("course_id")
        course = get_object_or_404(SeriesModel, id=course_id)
        profile_service.create_course_request_notification(user=request.user, course=course)
        messages.success(request, _("درخواست شما ثبت شد."))
        return redirect("register:profile_notifications")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["notifications"] = profile_service.get_notifications_feed(self.request.user)
        return context


@user_portal_required
def edit_user_profile(request):
    if request.method == "POST":
        form = UserEditForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            profile_service.update_profile(form=form)
            messages.success(request, _("اطلاعات شما با موفقیت بروزرسانی شد."))
            return redirect("register:profile_useredit")
    else:
        form = UserEditForm(instance=request.user)

    return render(
        request,
        "account/profile-edit.html",
        {
            "form": form,
            "active_section": "edit",
            "account_title": _("ویرایش پروفایل"),
            "account_description": _("اطلاعات اصلی حساب کاربری خود را به‌روزرسانی کنید."),
        },
    )


class ProfileCoachApplicationView(AccountPageMixin, UserPortalRequiredMixin, View):
    """Athlete request to become a coach, reviewed by the administrator."""

    template_name = "account/profile-coach-application.html"
    active_section = "coach_application"
    account_title = _("درخواست مربی شدن")
    account_description = _(
        "با تکمیل این فرم، درخواست شما برای فعالیت به‌عنوان مربی برای ادمین ارسال می‌شود."
    )

    def _context(self, form=None):
        latest = coach_application_service.get_latest_for_user(self.request.user)
        return {
            "form": form or CoachApplicationForm(),
            "application": latest,
            "plans": list(coach_subscription_service.active_plans())
            if latest and latest.status == CoachApplication.Status.APPROVED and not self.request.user.is_coach
            else [],
            "active_section": self.active_section,
            "account_title": self.account_title,
            "account_description": self.account_description,
        }

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, self._context())

    def post(self, request, *args, **kwargs):
        form = CoachApplicationForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                coach_application_service.submit(user=request.user, form=form)
            except ValueError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, _("درخواست مربی شدن شما ثبت شد و در انتظار بررسی است."))
                return redirect("register:profile_coach_application")
        return render(request, self.template_name, self._context(form=form))


class CoachSubscriptionCheckoutView(LoginRequiredMixin, View):
    """Start a coach plan payment for an approved applicant or an existing coach."""

    login_url = "/accounts/register/"

    def post(self, request, *args, **kwargs):
        if request.user.is_admin and not request.user.is_coach:
            return redirect("register:admin_search")
        plan = get_object_or_404(CoachSubscriptionPlan, pk=request.POST.get("plan_id"), is_active=True)
        callback_url = build_payment_callback_url(request, url_name="register:coach_subscription_verify")
        try:
            result = coach_subscription_service.initiate_payment(
                user=request.user,
                plan=plan,
                callback_url=callback_url,
            )
        except ValueError:
            messages.error(request, _("برای خرید بسته، ابتدا درخواست مربیگری شما باید توسط ادمین تایید شود."))
            if request.user.is_coach:
                return redirect("register:coach_subscription_renewal")
            return redirect("register:profile_coach_application")
        except PaymentProviderException as exc:
            messages.error(request, str(exc))
            if request.user.is_coach:
                return redirect("register:coach_subscription_renewal")
            return redirect("register:profile_coach_application")
        return redirect(result.redirect_url)


class CoachSubscriptionVerifyView(View):
    """Verify the gateway callback and atomically activate the subscription."""

    def get(self, request, *args, **kwargs):
        authority = (request.GET.get("Authority") or "").strip()
        status = (request.GET.get("Status") or "").strip().upper()
        result = coach_subscription_service.verify_payment(authority=authority, status=status)
        if result.state in {"paid", "already_paid"} and result.payment:
            if request.user.is_authenticated and request.user.pk == result.payment.user_id:
                messages.success(request, _("پرداخت موفق بود و پنل مربی شما فعال شد."))
            return redirect("register:coach_dashboard")
        if result.payment and request.user.is_authenticated and request.user.pk == result.payment.user_id:
            messages.error(request, _("پرداخت تایید نشد. می‌توانید دوباره تلاش کنید."))
            if request.user.is_coach:
                return redirect("register:coach_subscription_renewal")
            return redirect("register:profile_coach_application")
        return redirect("register:register")
