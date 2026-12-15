from __future__ import annotations

import jdatetime
import json
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import ListView, TemplateView

from account.admin_forms import (
    AdminBulkCoachAssignForm,
    AdminCaliperForm,
    AdminCoachApplicationReviewForm,
    AdminCircumferenceForm,
    AdminClientDocumentForm,
    AdminClientMediaForm,
    AdminCommentModerationForm,
    AdminExerciseSuggestionReviewForm,
    AdminPersonalInfoForm,
    AdminRoleSetForm,
    CoachSubscriptionGrantForm,
    CoachSubscriptionPlanForm,
    AdminCoachRoleToggleForm,
    AdminRoleToggleForm,
    AdminUserCoachForm,
    AdminUserCreateForm,
    CoachAthleteCreateForm,
    AdminHealthRecordForm,
    AdminHealthRecordAudioForm,
    AdminUserSearchForm,
    DailyMoodForm,
    SomatotypeAssessmentForm,
    NutritionPlanMetaForm,
)
from account.domain.nutrition_patterns import (
    PLANT_BASED_VARIANT_CHOICES,
    normalize_plant_based,
    plant_based_form_state,
    ui_pattern_choices,
)
from account.froms import (
    CoachApplicationForm,
    CoachProfileForm,
    CoachResumeEntryFormSet,
    CoachResumeProfileForm,
    ExerciseSuggestionForm,
    PasswordChanged,
)
from account.models import (
    AthleteHealthAlert,
    BirthdaySmsLog,
    BodyCircumferenceMeasurement,
    CaliperMeasurement,
    ClientDocument,
    ClientMedia,
    CoachApplication,
    CoachSubscriptionPlan,
    CoachResumeProfile,
    CoachRequest,
    ExerciseSuggestion,
    MoodReminderSubscription,
    MeasurementSource,
    TrainingAdjustmentRecommendation,
    User,
    UserHealthRecord,
    HealthRecordAudio,
    SomatotypeAssessment,
    NutritionPreferenceProfile,
    NutritionFoodItem,
    NutritionPlannerSettings,
    NutritionRecommendationPlan,
    WorkoutSetResult,
)
from home.models import ArticleBlogModel, Comment, CommentSectionModel, Reply
from home.forms import CoachBlogPostForm
from home.services.content_service import invalidate_blog_caches
from account.portal_mixins import (
    CoachPortalRequiredMixin,
    AdminRequiredMixin,
    StaffRequiredMixin,
    coach_roster_queryset,
    is_coach_only,
    redirect_legacy_coach_route,
    staff_portal_role,
)
from account.access_control import has_admin_permission, has_coach_capability
from account.selectors.user_selector import UserSelector
from account.services.admin_portal_service import AdminPortalService
from account.services.admin_financial_analytics_service import AdminFinancialAnalyticsService
from account.services.coach_application_service import CoachApplicationService
from account.services.coach_subscription_service import CoachSubscriptionService
from account.services.exercise_suggestion_service import ExerciseSuggestionService
from account.services.health_alert_service import HealthAlertService
from account.services.mood_service import MoodService
from account.services.notification_service import NotificationService
from account.services.somatotype_service import dominant_somatotype
from account.services.training_recommendation_review_service import TrainingRecommendationReviewService
from account.utils import normalize_digits

admin_portal_service = AdminPortalService()
coach_application_service = CoachApplicationService()
coach_subscription_service = CoachSubscriptionService()
exercise_suggestion_service = ExerciseSuggestionService()
health_alert_service = HealthAlertService()
mood_service = MoodService()

USER_LIST_SORT_OPTIONS = {
    "fullname": "fullname",
    "-fullname": "-fullname",
    "-id": "-id",
    "coach": "coach__fullname",
    "-coach": "-coach__fullname",
}


class AdminPageMixin(AdminRequiredMixin):
    active_section = "search"
    admin_permission_required = "access_admin_portal"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("active_section", self.active_section)
        context.setdefault("portal_role", "admin")
        context.setdefault("is_coach_only", False)
        context["coach_subscription_plans"] = list(coach_subscription_service.active_plans())
        return context


class StaffPageMixin(StaffRequiredMixin):
    """Shared chrome for pages both administrators and coaches may open.

    ``portal_role`` lets the templates hide administrator-only navigation and
    actions while keeping the same look and layout for coaches.
    """

    active_section = "search"
    admin_permission_required = "access_admin_portal"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("active_section", self.active_section)
        coach_mode = getattr(self.request, "portal_access_mode", None) == "coach"
        context["portal_role"] = "coach" if coach_mode else staff_portal_role(self.request.user)
        context["is_coach_only"] = coach_mode or is_coach_only(self.request.user)
        if self.request.user.is_admin and has_admin_permission(self.request.user, "manage_access_groups"):
            context["coach_subscription_plans"] = list(coach_subscription_service.active_plans())
        return context


class StaffUserMixin(StaffPageMixin):
    """Resolve ``target_user`` and forbid coaches from opening other athletes.

    A pure coach may only open the record of an athlete assigned to them; an
    administrator keeps unrestricted access.
    """

    admin_permission_required = "manage_users"
    coach_capability_required = "coach_view_assigned_athletes"
    allow_coach_fallback = True

    def dispatch(self, request, *args, **kwargs):
        coach_mode = getattr(request, "portal_access_mode", None) == "coach"
        if is_coach_only(request.user) and not coach_mode:
            return redirect_legacy_coach_route(request, kwargs)
        if request.user.is_admin and not coach_mode and not has_admin_permission(
            request.user, self.admin_permission_required
        ):
            raise PermissionDenied
        if coach_mode:
            if (
                self.coach_capability_required
                and not has_coach_capability(request.user, self.coach_capability_required)
            ):
                raise PermissionDenied
            request._coach_capability_checked = self.coach_capability_required
            request.portal_access_mode = "coach"
            self.target_user = get_object_or_404(
                User,
                pk=kwargs["user_id"],
                coach=request.user,
                is_active=True,
                is_admin=False,
                is_coach=False,
            )
        else:
            self.target_user = get_object_or_404(User, pk=kwargs["user_id"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["target_user"] = self.target_user
        return context


class AdminSearchView(StaffPageMixin, TemplateView):
    coach_capability_required = "coach_view_assigned_athletes"
    allow_coach_fallback = False
    template_name = "admin_portal/search.html"
    active_section = "search"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = (self.request.GET.get("query") or "").strip()
        form = AdminUserSearchForm(initial={"query": query})
        if getattr(self.request, "portal_access_mode", None) == "coach":
            context.update(
                {
                    "can_manage_users": False,
                    "can_manage_coaches": False,
                    "can_manage_health_records": False,
                    "can_manage_access_groups": False,
                }
            )
            roster = coach_roster_queryset(self.request.user).select_related("coach")
            if query:
                roster = UserSelector.search_clients(roster, query)
            context.update(
                {
                    "form": form,
                    "search_query": query,
                    "search_results": list(roster.order_by("fullname")[:50]),
                    "has_searched": bool(query),
                    "roster_count": coach_roster_queryset(self.request.user).count(),
                }
            )
            return context
        context.update(
            {
                "can_manage_users": has_admin_permission(self.request.user, "manage_users"),
                "can_manage_coaches": has_admin_permission(self.request.user, "manage_coaches"),
                "can_manage_health_records": has_admin_permission(self.request.user, "manage_health_records"),
                "can_manage_access_groups": has_admin_permission(self.request.user, "manage_access_groups"),
            }
        )
        can_manage_users = context["can_manage_users"]
        if can_manage_users:
            results = admin_portal_service.search_users(query=query) if query else []
            context.update(admin_portal_service.get_dashboard_context())
            if not context["can_manage_coaches"]:
                context.update(
                    {
                        "pending_coach_requests": [],
                        "pending_coach_requests_count": 0,
                        "unread_coach_requests_count": 0,
                    }
                )
        else:
            results = []
            context.update(
                {
                    "total_users": None,
                    "completed_profiles_count": None,
                    "admin_users": [],
                    "admin_users_count": 0,
                    "pending_coach_requests": [],
                    "pending_coach_requests_count": 0,
                    "unread_coach_requests_count": 0,
                    "birthday_users": [],
                }
            )
        context.update(
            {
                "form": form,
                "search_query": query,
                "search_results": results,
                "has_searched": bool(query and can_manage_users),
            }
        )
        context["health_alerts"] = (
            health_alert_service.get_alerts(self.request.user, unreviewed_only=True)
            if context["can_manage_health_records"]
            else []
        )
        context["health_alert_push_enabled"] = bool(
            context["can_manage_health_records"]
            and settings.WEBPUSH_VAPID_PUBLIC_KEY
            and settings.WEBPUSH_VAPID_PRIVATE_KEY
        )
        context["health_alert_vapid_public_key"] = (
            settings.WEBPUSH_VAPID_PUBLIC_KEY if context["can_manage_health_records"] else ""
        )
        context["health_alert_push_subscribed"] = (
            MoodReminderSubscription.objects.filter(user=self.request.user).exists()
            if context["can_manage_health_records"]
            else False
        )
        return context


class AdminUserListView(AdminPageMixin, ListView):
    admin_permission_required = "manage_users"
    model = User
    template_name = "admin_portal/user_list.html"
    context_object_name = "clients"
    active_section = "clients"
    paginate_by = 20

    def get_queryset(self):
        queryset = User.objects.select_related("coach")
        query = (self.request.GET.get("query") or "").strip()
        queryset = UserSelector.search_clients(queryset, query)
        sort = self.request.GET.get("sort") or "fullname"
        return queryset.order_by(USER_LIST_SORT_OPTIONS.get(sort, "fullname"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        search_query = (self.request.GET.get("query") or "").strip()
        context.update(
            {
                "form": AdminUserSearchForm(initial={"query": search_query}),
                "search_query": search_query,
                "current_sort": self.request.GET.get("sort") or "fullname",
            }
        )
        return context


class AdminUserCreateView(AdminPageMixin, View):
    admin_permission_required = "manage_users"
    template_name = "admin_portal/user_create.html"
    active_section = "clients"

    def get(self, request):
        return render(request, self.template_name, self._context(AdminUserCreateForm()))

    def post(self, request):
        form = AdminUserCreateForm(request.POST)
        if form.is_valid():
            user = admin_portal_service.create_user(form=form)
            messages.success(request, _("کاربر جدید با موفقیت اضافه شد."))
            return redirect("register:admin_circumference", user_id=user.pk)
        return render(request, self.template_name, self._context(form))

    def _context(self, form):
        return {
            "form": form,
            "active_section": self.active_section,
            "page_title": _("افزودن کاربر جدید"),
        }


class AdminUserDeleteView(AdminRequiredMixin, View):
    admin_permission_required = "manage_users"
    def post(self, request, user_id):
        target = get_object_or_404(User, pk=user_id, is_admin=False)
        success, error = admin_portal_service.delete_user(target)
        if success:
            messages.success(request, _("کاربر با موفقیت حذف شد."))
        else:
            messages.error(request, error)
        return redirect("register:admin_user_list")


class AdminUserMixin(AdminPageMixin):
    def dispatch(self, request, *args, **kwargs):
        self.target_user = get_object_or_404(User, pk=kwargs["user_id"])
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["target_user"] = self.target_user
        return context


class AdminUserHubView(StaffUserMixin, TemplateView):
    template_name = "admin_portal/user_hub.html"
    active_section = "records"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            admin_portal_service.get_user_summary_context(
                self.target_user,
                workout_record_query=self.request.GET.get("exercise"),
            )
        )
        actor = self.request.user
        coach_mode = getattr(self.request, "portal_access_mode", None) == "coach"
        can_view_health_records = has_coach_capability(
            actor, "coach_view_health_records"
        ) if coach_mode else has_admin_permission(actor, "manage_health_records")
        can_manage_programs = has_coach_capability(
            actor, "coach_manage_programs"
        ) if coach_mode else has_admin_permission(actor, "manage_training_programs")
        can_manage_coach_requests = has_coach_capability(
            actor, "coach_manage_athlete_requests"
        ) if coach_mode else has_admin_permission(actor, "manage_coaches")
        context.update(
            {
                "can_view_health_records": can_view_health_records,
                "can_manage_health_records": (
                    not coach_mode and has_admin_permission(actor, "manage_health_records")
                ),
                "can_manage_programs": can_manage_programs,
                "can_manage_access_groups": (
                    not coach_mode and has_admin_permission(actor, "manage_access_groups")
                ),
                "can_view_user_files": (
                    has_coach_capability(actor, "coach_view_health_records")
                    if coach_mode
                    else has_admin_permission(actor, "manage_users")
                ),
                "can_upload_user_files": (
                    has_coach_capability(actor, "coach_manage_programs")
                    if coach_mode
                    else has_admin_permission(actor, "manage_users")
                ),
                "can_manage_coach_requests": can_manage_coach_requests,
            }
        )
        if not can_view_health_records:
            context["latest_circumference"] = None
            context["latest_caliper"] = None
        if not context["can_view_user_files"]:
            context["latest_media"] = []
            context["latest_documents"] = []
        if not can_manage_coach_requests:
            context["coach_requests"] = []
            context["unread_coach_requests_count"] = 0
        if can_manage_programs:
            recommendation_service = TrainingRecommendationReviewService()
            context["training_recommendation_pending_count"] = recommendation_service.pending_group_queryset(
                actor,
                coach_scope=coach_mode,
            ).filter(user=self.target_user).count()
            recommendations = self.target_user.training_adjustment_recommendations
            context["training_recommendation_history_count"] = recommendations.exclude(
                status=TrainingAdjustmentRecommendation.Status.PENDING
            ).count()
        else:
            context["training_recommendation_pending_count"] = 0
            context["training_recommendation_history_count"] = 0
        context.update(self._intake_form_context(
            active_step=kwargs.get("intake_step", self.request.GET.get("intake_step", 1)),
            overrides=kwargs.get("intake_form_overrides") or {},
        ))
        context["intake_complete"] = self.request.GET.get("intake_complete") == "1"
        context["intake_expanded"] = (
            "intake_step" in self.request.GET or context["intake_complete"]
        )
        return context

    def _intake_form_context(self, *, active_step, overrides):
        try:
            active_step = int(active_step)
        except (TypeError, ValueError):
            active_step = 1
        if active_step not in range(1, 6):
            active_step = 1

        coach_mode = getattr(self.request, "portal_access_mode", None) == "coach"
        can_view_health = has_coach_capability(
            self.request.user, "coach_view_health_records"
        ) if coach_mode else has_admin_permission(self.request.user, "manage_health_records")
        can_upload = has_coach_capability(
            self.request.user, "coach_manage_programs"
        ) if coach_mode else has_admin_permission(self.request.user, "manage_users")

        forms = {}
        measurement_prefill = {}
        if can_view_health:
            forms["circumference"] = overrides.get("circumference") or AdminCircumferenceForm(
                instance=admin_portal_service.get_or_create_circumference(self.target_user)
            )
            forms["caliper"] = overrides.get("caliper") or AdminCaliperForm(
                instance=admin_portal_service.get_or_create_caliper(self.target_user)
            )
            measurement_dates, date_choices, measurement_prefill = _somatotype_measurement_sources(self.target_user)
            initial = {
                "measurement_source": "coach" if coach_mode else "admin",
            }
            selected_date = measurement_dates[0]["date_key"] if measurement_dates else None
            if selected_date:
                source_data = measurement_prefill[selected_date]
                from datetime import date

                initial["source_measurement_date"] = selected_date
                initial["measured_on"] = date.fromisoformat(source_data["measured_on"])
                initial.update(source_data["values"])
            forms["somatotype"] = overrides.get("somatotype") or SomatotypeAssessmentForm(
                initial=initial,
                measurement_date_choices=date_choices,
            )
            health_form = overrides.get("health") or AdminHealthRecordForm()
            if coach_mode:
                health_form.fields["category"].choices = tuple(
                    choice for choice in health_form.fields["category"].choices
                    if choice[0] in {
                        UserHealthRecord.CategoryChoices.INJURY,
                        UserHealthRecord.CategoryChoices.ABNORMALITY,
                    }
                )
                health_form.fields.pop("details", None)
                health_form.fields.pop("title", None)
            forms["health"] = health_form
            forms["audio"] = overrides.get("audio") or AdminHealthRecordAudioForm()

        if can_upload:
            forms["media"] = overrides.get("media") or AdminClientMediaForm()
            forms["document"] = overrides.get("document") or AdminClientDocumentForm()

        allowed_steps = [1, 2, 3, 5] if can_view_health else []
        if can_upload:
            allowed_steps.append(4)
        allowed_steps.sort()
        return {
            "intake_active_step": active_step,
            "intake_forms": forms,
            "intake_measurement_prefill": measurement_prefill,
            "intake_can_view_health": can_view_health,
            "intake_can_upload": can_upload,
            "intake_available_steps": allowed_steps,
            "intake_has_any_access": bool(allowed_steps),
        }

    @staticmethod
    def _intake_redirect(user_id, step):
        return redirect(f"{reverse('register:admin_user_hub', args=[user_id])}?intake_step={step}#admin-user-intake")

    @staticmethod
    def _has_measurement_values(form):
        return any(
            value not in (None, "")
            for name, value in form.cleaned_data.items()
            if name.endswith(("_cm", "_kg", "_mm"))
        )

    def _render_intake_error(self, step, **overrides):
        return self.render_to_response(self.get_context_data(
            intake_step=step,
            intake_form_overrides=overrides,
        ))

    def post(self, request, user_id):
        action = request.POST.get("intake_action", "")
        step = request.POST.get("intake_step", "1")
        coach_mode = getattr(request, "portal_access_mode", None) == "coach"
        can_view_health = has_coach_capability(
            request.user, "coach_view_health_records"
        ) if coach_mode else has_admin_permission(request.user, "manage_health_records")
        can_upload = has_coach_capability(
            request.user, "coach_manage_programs"
        ) if coach_mode else has_admin_permission(request.user, "manage_users")

        if action in {"save_circumference", "save_caliper", "save_somatotype", "save_health"} and not can_view_health:
            raise PermissionDenied
        if action in {"upload_media", "upload_document"} and not can_upload:
            raise PermissionDenied

        if action == "save_circumference":
            form = AdminCircumferenceForm(
                request.POST,
                instance=admin_portal_service.get_or_create_circumference(self.target_user),
            )
            if form.is_valid():
                if self._has_measurement_values(form):
                    admin_portal_service.save_circumference(
                        user=self.target_user,
                        form=form,
                        actor=request.user,
                        source=MeasurementSource.COACH if coach_mode else MeasurementSource.ADMIN,
                    )
                    messages.success(request, _("اندازه‌گیری محیط بدن ذخیره شد."))
                return self._intake_redirect(user_id, 2)
            return self._render_intake_error(1, circumference=form)

        if action == "save_caliper":
            form = AdminCaliperForm(
                request.POST,
                instance=admin_portal_service.get_or_create_caliper(self.target_user),
            )
            if form.is_valid():
                if self._has_measurement_values(form):
                    admin_portal_service.save_caliper(
                        user=self.target_user,
                        form=form,
                        actor=request.user,
                        source=MeasurementSource.COACH if coach_mode else MeasurementSource.ADMIN,
                    )
                    messages.success(request, _("اندازه‌گیری کالیپر ذخیره شد."))
                return self._intake_redirect(user_id, 3)
            return self._render_intake_error(2, caliper=form)

        if action == "save_somatotype":
            measurement_dates, date_choices, prefill_data = _somatotype_measurement_sources(self.target_user)
            post_data = request.POST.copy()
            selected_date = post_data.get("source_measurement_date")
            source_data = prefill_data.get(selected_date)
            if source_data:
                post_data["measured_on"] = source_data["measured_on"]
                for field_name, value in source_data["values"].items():
                    if not str(post_data.get(field_name) or "").strip():
                        post_data[field_name] = value
            form = SomatotypeAssessmentForm(post_data, measurement_date_choices=date_choices)
            if form.is_valid():
                if self._has_measurement_values(form):
                    assessment = form.save(commit=False)
                    assessment.user = self.target_user
                    assessment.recorded_by = request.user
                    assessment.measurement_source = "coach" if coach_mode else "admin"
                    if source_data:
                        from datetime import date

                        assessment.measured_on = date.fromisoformat(source_data["measured_on"])
                        assessment.source_circumference_measurement = BodyCircumferenceMeasurement.objects.filter(
                            pk=source_data["circumference_id"], user=self.target_user
                        ).first() if source_data["circumference_id"] else None
                        assessment.source_caliper_measurement = CaliperMeasurement.objects.filter(
                            pk=source_data["caliper_id"], user=self.target_user
                        ).first() if source_data["caliper_id"] else None
                    assessment.save()
                    messages.success(request, _("ارزیابی سوماتوتیپ ذخیره شد."))
                return self._intake_redirect(user_id, 4)
            return self._render_intake_error(3, somatotype=form)

        if action == "upload_media":
            form = AdminClientMediaForm(request.POST, request.FILES)
            if form.is_valid():
                if form.cleaned_data.get("image") or form.cleaned_data.get("video"):
                    admin_portal_service.save_media(user=self.target_user, uploaded_by=request.user, form=form)
                    messages.success(request, _("فایل رسانه‌ای ذخیره شد. برای افزودن مورد دیگر همین مرحله را ادامه دهید."))
                return self._intake_redirect(user_id, 4)
            return self._render_intake_error(4, media=form)

        if action == "upload_document":
            form = AdminClientDocumentForm(request.POST, request.FILES)
            if form.is_valid():
                admin_portal_service.save_document(user=self.target_user, uploaded_by=request.user, form=form)
                messages.success(request, _("فایل یا برنامه ذخیره شد. برای افزودن مورد دیگر همین مرحله را ادامه دهید."))
                return self._intake_redirect(user_id, 4)
            return self._render_intake_error(4, document=form)

        if action == "save_health":
            health_form = AdminHealthRecordForm(request.POST)
            audio_form = AdminHealthRecordAudioForm(request.POST, request.FILES)
            if coach_mode:
                health_form.fields["category"].choices = tuple(
                    choice for choice in health_form.fields["category"].choices
                    if choice[0] in {
                        UserHealthRecord.CategoryChoices.INJURY,
                        UserHealthRecord.CategoryChoices.ABNORMALITY,
                    }
                )
                health_form.fields.pop("details", None)
                health_form.fields.pop("title", None)
            if health_form.is_valid() and audio_form.is_valid():
                if coach_mode:
                    if health_form.cleaned_data.get("abnormality_type"):
                        health_form.instance.title = health_form.cleaned_data["abnormality_type"].name
                    else:
                        health_form.instance.title = dict(health_form.fields["category"].choices).get(
                            health_form.cleaned_data["category"], "سابقه تمرینی"
                        )
                with transaction.atomic():
                    record = admin_portal_service.save_health_record(user=self.target_user, form=health_form)
                    audio_file = audio_form.cleaned_data.get("audio")
                    if audio_file:
                        HealthRecordAudio.objects.create(
                            health_record=record,
                            uploaded_by=request.user,
                            file=audio_file,
                            content_type=(audio_file.content_type or "application/octet-stream")[:80],
                        )
                messages.success(request, _("سابقه سلامت ذخیره شد."))
                return redirect(f"{reverse('register:admin_user_hub', args=[user_id])}?intake_step=5&intake_complete=1#admin-user-intake")
            return self._render_intake_error(5, health=health_form, audio=audio_form)

        return self._intake_redirect(user_id, 1)


class TrainingRecommendationQueueView(StaffPageMixin, TemplateView):
    admin_permission_required = "manage_training_programs"
    coach_capability_required = "coach_manage_programs"
    allow_coach_fallback = False
    template_name = "admin_portal/training_recommendations.html"
    active_section = "recommendations"
    page_size = 25

    TABS = {"pending", "approved", "rejected", "merged", "archive"}

    @staticmethod
    def _apply_filters(queryset, query, user_id):
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        if query:
            queryset = queryset.filter(
                Q(user__fullname__icontains=query)
                | Q(user__phone__icontains=query)
                | Q(movement_name__icontains=query)
                | Q(exercise__name__icontains=query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        service = TrainingRecommendationReviewService()
        tab = self.request.GET.get("tab", "pending")
        if tab not in self.TABS:
            tab = "pending"
        query = " ".join((self.request.GET.get("q") or "").split())
        user_id = (self.request.GET.get("user") or "").strip()
        if not user_id.isdigit():
            user_id = ""

        coach_scope = getattr(self.request, "portal_access_mode", None) == "coach"
        visible = service.visible_queryset(self.request.user, coach_scope=coach_scope).select_related(
            "user", "exercise", "source_session", "reviewed_by", "superseded_by", "applied_to_program"
        )
        pending_groups = self._apply_filters(
            service.pending_group_queryset(self.request.user, coach_scope=coach_scope), query, user_id
        )
        pending_session_rows = (
            pending_groups.order_by()
            .values("source_session_id", "user_id")
            .annotate(
                pending_count=Count("pk"),
                representative_id=Max("pk"),
                user_name=Max("user__fullname"),
                user_phone=Max("user__phone"),
                session_started_at=Max("source_session__started_at"),
                session_duration_seconds=Max("source_session__duration_seconds"),
                session_difficulty=Max("source_session__difficulty"),
                program_title=Max("source_session__program__title"),
                program_day_name=Max("source_session__program_day__name"),
            )
            .order_by("-session_started_at", "-source_session_id")
        )
        history = self._apply_filters(
            visible.exclude(status=TrainingAdjustmentRecommendation.Status.PENDING), query, user_id
        )
        if tab == "pending":
            queryset = pending_session_rows
        elif tab == "approved":
            queryset = history.filter(status__in=service.APPROVED_STATUSES)
        elif tab == "rejected":
            queryset = history.filter(status=TrainingAdjustmentRecommendation.Status.REJECTED)
        elif tab == "merged":
            queryset = history.filter(status=TrainingAdjustmentRecommendation.Status.SUPERSEDED)
        else:
            queryset = history
        if tab != "pending":
            queryset = queryset.order_by("-created_at", "-pk")

        tabs = [
            {"key": "pending", "label": _("در انتظار"), "count": pending_session_rows.count()},
            {"key": "approved", "label": _("تأیید یا اصلاح‌شده"), "count": history.filter(status__in=service.APPROVED_STATUSES).count()},
            {"key": "rejected", "label": _("ردشده"), "count": history.filter(status=TrainingAdjustmentRecommendation.Status.REJECTED).count()},
            {"key": "merged", "label": _("ادغام‌شده"), "count": history.filter(status=TrainingAdjustmentRecommendation.Status.SUPERSEDED).count()},
            {"key": "archive", "label": _("همهٔ سوابق"), "count": history.count()},
        ]
        for item in tabs:
            item["url"] = self._page_url(item["key"], query, user_id, 1)
        paginator = Paginator(queryset, self.page_size)
        selected_id = (self.request.GET.get("selected") or "").strip()
        selected = None
        selected_session_row = None
        if tab == "pending":
            if selected_id.isdigit():
                selected_session_row = pending_session_rows.filter(representative_id=selected_id).first()
            if selected_session_row:
                ahead = pending_session_rows.filter(
                    Q(session_started_at__gt=selected_session_row["session_started_at"])
                    | Q(
                        session_started_at=selected_session_row["session_started_at"],
                        source_session_id__gt=selected_session_row["source_session_id"],
                    )
                ).count()
                requested_page = ahead // self.page_size + 1
            else:
                requested_page = self.request.GET.get("page", 1)
        else:
            selected = queryset.filter(pk=selected_id).first() if selected_id.isdigit() else None
            if selected:
                ahead = queryset.filter(
                    Q(created_at__gt=selected.created_at)
                    | Q(created_at=selected.created_at, pk__gt=selected.pk)
                ).count()
                requested_page = ahead // self.page_size + 1
            else:
                requested_page = self.request.GET.get("page", 1)
        page_obj = paginator.get_page(requested_page)
        if tab == "pending":
            if selected_session_row is None and page_obj.object_list:
                selected_session_row = page_obj.object_list[0]
            if selected_session_row:
                selected = pending_groups.filter(pk=selected_session_row["representative_id"]).first()
            for row in page_obj.object_list:
                row["queue_select_url"] = self._page_url(
                    tab, query, user_id, page_obj.number, row["representative_id"]
                )
        else:
            if selected is None:
                selected = page_obj.object_list[0] if page_obj.object_list else None
            for row in page_obj.object_list:
                row.queue_select_url = self._page_url(tab, query, user_id, page_obj.number, row.pk)
        selected_group = []
        selected_session_recommendations = []
        set_results = []
        if selected:
            if tab == "pending":
                selected_group = list(
                    service.pending_group_records(
                        self.request.user,
                        selected,
                        coach_scope=coach_scope,
                    )
                )
                selected_session_recommendations = list(
                    service.pending_group_queryset(self.request.user, coach_scope=coach_scope)
                    .filter(user_id=selected.user_id, source_session_id=selected.source_session_id)
                    .order_by("slot", "pk")
                )
                evidence_sessions = {}
                for item in selected_session_recommendations:
                    ids = set((item.evidence or {}).get("session_ids", []))
                    ids.add(selected.source_session_id)
                    evidence_sessions[(item.exercise_id, item.slot)] = ids
                all_session_ids = set().union(*evidence_sessions.values()) if evidence_sessions else set()
                all_exercise_ids = {exercise_id for exercise_id, _slot in evidence_sessions}
                evidence_results = list(
                    WorkoutSetResult.objects.filter(
                        session_id__in=all_session_ids,
                        exercise_id__in=all_exercise_ids,
                    ).select_related("session").order_by("-session__started_at", "-session_id", "set_number")
                )
                results_by_movement = {}
                for result in evidence_results:
                    results_by_movement.setdefault(
                        (result.exercise_id, result.slot, result.session_id), []
                    ).append(result)
                for item in selected_session_recommendations:
                    item.recent_set_results = [
                        result
                        for session_id in evidence_sessions[(item.exercise_id, item.slot)]
                        for result in results_by_movement.get((item.exercise_id, item.slot, session_id), [])
                    ]
            else:
                selected_group = [selected]
            session_ids = {selected.source_session_id}
            for item in selected_group:
                session_ids.update((item.evidence or {}).get("session_ids", []))
            set_results = list(
                WorkoutSetResult.objects.filter(
                    session_id__in=session_ids,
                    exercise_id=selected.exercise_id,
                    slot=selected.slot,
                )
                .select_related("session")
                .order_by("-session__started_at", "-session_id", "set_number")
            )

        context.update(
            {
                "page_title": _("صف بازبینی پیشنهادهای تمرین"),
                "recommendation_tab": tab,
                "recommendation_tabs": tabs,
                "recommendation_rows": page_obj.object_list,
                "recommendation_page": page_obj,
                "selected_recommendation": selected,
                "selected_recommendation_group": selected_group,
                "selected_session_recommendations": selected_session_recommendations,
                "selected_set_results": set_results,
                "selected_is_pending": bool(
                    selected
                    and tab == "pending"
                    and selected.status == TrainingAdjustmentRecommendation.Status.PENDING
                ),
                "selected_can_override_automatic": bool(
                    selected
                    and selected.decision_source == TrainingAdjustmentRecommendation.DecisionSource.AUTOMATION
                    and selected.status in service.APPROVED_STATUSES
                    and selected.applied_to_program_id is None
                ),
                "search_query": query,
                "user_filter": user_id,
                "queue_filter_action": self.request.path,
                "queue_previous_url": self._page_url(tab, query, user_id, page_obj.previous_page_number()) if page_obj.has_previous() else "",
                "queue_next_url": self._page_url(tab, query, user_id, page_obj.next_page_number()) if page_obj.has_next() else "",
            }
        )
        return context

    def _page_url(self, tab, query, user_id, page, selected=None):
        params = {"tab": tab, "page": page}
        if query:
            params["q"] = query
        if user_id:
            params["user"] = user_id
        if selected:
            params["selected"] = selected
        route_name = (
            "coach_training_recommendations"
            if getattr(self.request, "portal_access_mode", None) == "coach"
            else "admin_training_recommendations"
        )
        return f"{reverse(f'register:{route_name}')}?{urlencode(params)}"


class TrainingRecommendationReviewView(StaffPageMixin, View):
    """Review the latest pending recommendation and archive older duplicates."""

    admin_permission_required = "manage_training_programs"
    coach_capability_required = "coach_manage_programs"
    allow_coach_fallback = False

    def post(self, request, recommendation_id, user_id=None):
        service = TrainingRecommendationReviewService()
        coach_scope = getattr(request, "portal_access_mode", None) == "coach"
        visible = service.visible_queryset(request.user, coach_scope=coach_scope)
        if user_id is not None:
            get_object_or_404(visible, pk=recommendation_id, user_id=user_id)

        from account.services.training_data_service import TrainingDataService

        try:
            coach_note = (request.POST.get("coach_note") or "").strip()
            if request.POST.get("review_scope") == "session":
                anchor = get_object_or_404(visible, pk=recommendation_id)
                session_recommendations = service.pending_group_queryset(
                    request.user,
                    coach_scope=coach_scope,
                ).filter(user_id=anchor.user_id, source_session_id=anchor.source_session_id)
                decisions = {}
                for item in session_recommendations:
                    action = request.POST.get(f"action_{item.pk}") or ""
                    reviewed_load = None
                    if action == "approve":
                        reviewed_load = TrainingDataService._decimal(
                            request.POST.get(f"reviewed_load_{item.pk}"),
                            f"reviewed_load_{item.pk}",
                        )
                    decisions[item.pk] = {"action": action, "reviewed_load": reviewed_load}
                reviewed_items, merged_count = service.review_session(
                    staff_user=request.user,
                    recommendation_id=recommendation_id,
                    decisions=decisions,
                    coach_note=coach_note,
                    coach_scope=coach_scope,
                )
                reviewed_count = len(reviewed_items)
            else:
                status = request.POST.get("status")
                reviewed_load = TrainingDataService._decimal(
                    request.POST.get("reviewed_load_kg"), "reviewed_load_kg"
                )
                _recommendation, merged_count = service.review(
                    staff_user=request.user,
                    recommendation_id=recommendation_id,
                    status=status,
                    reviewed_load=reviewed_load,
                    coach_note=coach_note,
                    coach_scope=coach_scope,
                )
                reviewed_count = 1
        except TrainingAdjustmentRecommendation.DoesNotExist:
            return get_object_or_404(visible, pk=recommendation_id)
        except ValidationError as exc:
            message = exc.messages[0] if getattr(exc, "messages", None) else str(exc)
            messages.error(request, message)
            return self._redirect_to_queue(request, selected_id=recommendation_id)

        if merged_count:
            messages.success(
                request,
                _("بازبینی %(count)s حرکت جلسه ثبت شد؛ پیشنهادهای قدیمی‌تر همین حرکت‌ها به سوابق پیوند خوردند.")
                % {"count": reviewed_count},
            )
        else:
            messages.success(
                request,
                _("بازبینی %(count)s حرکت جلسه ثبت شد و از صف انتظار خارج شد.") % {"count": reviewed_count},
            )

        if request.POST.get("override_automatic") == "1":
            return self._redirect_to_queue(request, selected_id=recommendation_id, tab="archive")

        remaining = service.pending_group_queryset(
            request.user,
            coach_scope=getattr(request, "portal_access_mode", None) == "coach",
        )
        query = " ".join((request.POST.get("q") or "").split())
        user_filter = (request.POST.get("user") or "").strip()
        if user_filter.isdigit():
            remaining = remaining.filter(user_id=user_filter)
        if query:
            remaining = remaining.filter(
                Q(user__fullname__icontains=query)
                | Q(user__phone__icontains=query)
                | Q(movement_name__icontains=query)
                | Q(exercise__name__icontains=query)
            )
        next_session = (
            remaining.order_by()
            .values("source_session_id")
            .annotate(
                representative_id=Max("pk"),
                session_started_at=Max("source_session__started_at"),
            )
            .order_by("-session_started_at", "-source_session_id")
            .first()
        )
        return self._redirect_to_queue(
            request,
            selected_id=next_session["representative_id"] if next_session else None,
            tab="pending",
        )

    @staticmethod
    def _redirect_to_queue(request, *, selected_id=None, tab="pending"):
        params = {"tab": tab}
        query = " ".join((request.POST.get("q") or "").split())
        user_filter = (request.POST.get("user") or "").strip()
        if query:
            params["q"] = query
        if user_filter.isdigit():
            params["user"] = user_filter
        if selected_id:
            params["selected"] = selected_id
        route_name = (
            "register:coach_training_recommendations"
            if getattr(request, "portal_access_mode", None) == "coach"
            else "register:admin_training_recommendations"
        )
        return redirect(f"{reverse(route_name)}?{urlencode(params)}")


class AdminUserFilesView(StaffUserMixin, TemplateView):
    admin_permission_required = "manage_users"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/user_files.html"
    active_section = "records"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "client_documents": self.target_user.client_documents.select_related("uploaded_by").all(),
                "client_media": self.target_user.client_media.select_related("uploaded_by").all(),
                "can_delete_user_files": (
                    has_coach_capability(self.request.user, "coach_manage_programs")
                    if getattr(self.request, "portal_access_mode", None) == "coach"
                    else has_admin_permission(self.request.user, "manage_users")
                ),
                "can_upload_user_files": (
                    has_coach_capability(self.request.user, "coach_manage_programs")
                    if getattr(self.request, "portal_access_mode", None) == "coach"
                    else has_admin_permission(self.request.user, "manage_users")
                ),
                "page_title": _("فایل‌های کاربر"),
            }
        )
        return context


class AdminUserFileDeleteView(StaffUserMixin, View):
    admin_permission_required = "manage_users"
    coach_capability_required = "coach_manage_programs"
    def post(self, request, user_id, file_kind, pk):
        if file_kind == "document":
            instance = get_object_or_404(ClientDocument, pk=pk, user=self.target_user)
            admin_portal_service.delete_client_document(document=instance)
        elif file_kind == "media":
            instance = get_object_or_404(ClientMedia, pk=pk, user=self.target_user)
            admin_portal_service.delete_client_media(media=instance)
        else:
            return JsonResponse({"detail": "نوع فایل معتبر نیست."}, status=404)
        messages.success(request, _("فایل با موفقیت حذف شد."))
        return redirect("register:admin_user_files", user_id=self.target_user.pk)


class AdminUserCoachRequestsReadView(StaffUserMixin, View):
    admin_permission_required = "manage_coaches"
    coach_capability_required = "coach_manage_athlete_requests"
    def post(self, request, user_id):
        count = admin_portal_service.mark_pending_coach_requests_read(user=self.target_user)
        return JsonResponse({"marked_read": count})


class AdminUserCoachRequestDeleteView(StaffUserMixin, View):
    admin_permission_required = "manage_coaches"
    coach_capability_required = "coach_manage_athlete_requests"
    def post(self, request, user_id, pk):
        coach_request = get_object_or_404(CoachRequest, pk=pk, user=self.target_user)
        admin_portal_service.delete_coach_request(coach_request=coach_request)
        messages.success(request, _("پیام کاربر با موفقیت حذف شد."))
        return redirect("register:admin_user_hub", user_id=self.target_user.pk)


class AdminPersonalInfoView(StaffUserMixin, View):
    admin_permission_required = "manage_users"
    coach_capability_required = "coach_manage_athletes"
    template_name = "admin_portal/personal_info.html"
    active_section = "records"

    def get(self, request, user_id):
        form = AdminPersonalInfoForm(instance=self.target_user)
        return render(request, self.template_name, self._context(form))

    def post(self, request, user_id):
        form = AdminPersonalInfoForm(request.POST, instance=self.target_user)
        if form.is_valid():
            with transaction.atomic():
                form.save()
                form.save_training_profile()
            messages.success(request, _("اطلاعات شخصی با موفقیت ثبت شد."))
            return redirect("register:admin_user_hub", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form))

    def _context(self, form):
        return {
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ثبت اطلاعات شخصی"),
        }


class AdminHealthRecordView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/health_details.html"
    active_section = "records"

    def get(self, request, user_id, pk=None):
        instance = get_object_or_404(UserHealthRecord, pk=pk, user=self.target_user) if pk else None
        form = AdminHealthRecordForm(instance=instance)
        self._scope_coach_form(form)
        return render(request, self.template_name, self._context(form, instance))

    def post(self, request, user_id, pk=None):
        instance = get_object_or_404(UserHealthRecord, pk=pk, user=self.target_user) if pk else None
        form = AdminHealthRecordForm(request.POST, instance=instance)
        self._scope_coach_form(form)
        if form.is_valid():
            if getattr(request, "portal_access_mode", None) == "coach":
                if form.cleaned_data.get("abnormality_type"):
                    form.instance.title = form.cleaned_data["abnormality_type"].name
                else:
                    form.instance.title = dict(form.fields["category"].choices).get(form.cleaned_data["category"], "سابقه تمرینی")
            admin_portal_service.save_health_record(user=self.target_user, form=form)
            messages.success(request, _("اطلاعات سلامت کاربر با موفقیت ثبت شد."))
            return redirect("register:admin_health", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form, instance))

    def _context(self, form, instance=None):
        context = admin_portal_service.get_user_health_context(self.target_user)
        context["health_records"] = list(
            self.target_user.health_records.prefetch_related("audio_recordings").all()
        )
        coach_scoped = getattr(self.request, "portal_access_mode", None) == "coach"
        if coach_scoped:
            context["health_records"] = [
                record for record in context["health_records"]
                if record.status == UserHealthRecord.Status.ACTIVE
                and record.category in {UserHealthRecord.CategoryChoices.INJURY, UserHealthRecord.CategoryChoices.ABNORMALITY}
            ]
            context["mood_entries"] = []
            context["heart_rate_entries"] = []
            context["mood_chart_data"] = {}
        context.update({
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ثبت آسیب‌ها و جزئیات"),
            "is_edit": bool(instance),
            "edit_pk": instance.pk if instance else None,
            "coach_scoped_health": coach_scoped,
            "has_health_title_field": "title" in form.fields,
        })
        return context

    def _scope_coach_form(self, form):
        if getattr(self.request, "portal_access_mode", None) != "coach":
            return
        form.fields["category"].choices = tuple(
            choice for choice in form.fields["category"].choices
            if choice[0] in {UserHealthRecord.CategoryChoices.INJURY, UserHealthRecord.CategoryChoices.ABNORMALITY}
        )
        form.fields.pop("details", None)
        form.fields.pop("title", None)


class AdminHealthRecordDeleteView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    def post(self, request, user_id, pk):
        queryset = UserHealthRecord.objects.filter(user=self.target_user)
        if getattr(request, "portal_access_mode", None) == "coach":
            queryset = queryset.filter(category__in=(UserHealthRecord.CategoryChoices.INJURY, UserHealthRecord.CategoryChoices.ABNORMALITY))
        record = get_object_or_404(queryset, pk=pk)
        record.delete()
        messages.success(request, _("سابقه سلامت حذف شد."))
        return redirect("register:admin_health", user_id=self.target_user.pk)


class AdminHealthRecordAudioView(StaffRequiredMixin, View):
    """Stream a health-record recording from private storage after a portal check."""

    def get(self, request, user_id, audio_id):
        target_user = get_object_or_404(User, pk=user_id)
        coach_mode = getattr(request, "portal_access_mode", None) == "coach"
        if coach_mode:
            if target_user.coach_id != request.user.pk or not target_user.is_active:
                raise PermissionDenied
            if not (
                has_coach_capability(request.user, "coach_view_health_records")
                or has_coach_capability(request.user, "coach_use_automatic_programming")
            ):
                raise PermissionDenied
        elif not (
            has_admin_permission(request.user, "manage_health_records")
            or has_admin_permission(request.user, "manage_training_programs")
        ):
            raise PermissionDenied

        recordings = HealthRecordAudio.objects.select_related("health_record", "health_record__user")
        if coach_mode:
            recordings = recordings.filter(
                health_record__status=UserHealthRecord.Status.ACTIVE,
                health_record__category__in=(
                    UserHealthRecord.CategoryChoices.INJURY,
                    UserHealthRecord.CategoryChoices.ABNORMALITY,
                ),
            )
        recording = get_object_or_404(
            recordings,
            pk=audio_id,
            health_record__user=target_user,
        )
        content_type = (recording.content_type or "audio/webm").split(";", 1)[0]
        file_size = recording.file.size
        range_header = request.headers.get("Range", "")
        file_handle = recording.file.open("rb")
        if range_header:
            unit, separator, value = range_header.partition("=")
            first, dash, last = value.partition("-")
            if unit != "bytes" or not separator or not dash or "," in value or not (first or last):
                file_handle.close()
                response = HttpResponse(status=416)
                response["Content-Range"] = f"bytes */{file_size}"
                response["Accept-Ranges"] = "bytes"
                return response
            try:
                if not first:
                    suffix_size = int(last)
                    start = max(file_size - suffix_size, 0)
                    end = file_size - 1
                else:
                    start = int(first)
                    end = min(int(last), file_size - 1) if last else file_size - 1
            except ValueError:
                start, end = file_size, file_size - 1
            if start < 0 or start >= file_size or end < start:
                file_handle.close()
                response = HttpResponse(status=416)
                response["Content-Range"] = f"bytes */{file_size}"
                response["Accept-Ranges"] = "bytes"
                return response
            file_handle.seek(start)

            def stream_range():
                remaining = end - start + 1
                try:
                    while remaining:
                        chunk = file_handle.read(min(64 * 1024, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                        yield chunk
                finally:
                    file_handle.close()

            response = StreamingHttpResponse(stream_range(), status=206, content_type=content_type)
            response._resource_closers.append(file_handle.close)
            response["Content-Length"] = str(end - start + 1)
            response["Content-Range"] = f"bytes {start}-{end}/{file_size}"
        else:
            response = FileResponse(file_handle, content_type=content_type)
            response["Content-Length"] = str(file_size)
        response["Accept-Ranges"] = "bytes"
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class AdminCircumferenceView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/circumference.html"
    active_section = "records"

    def get(self, request, user_id):
        instance = admin_portal_service.get_or_create_circumference(self.target_user)
        form = AdminCircumferenceForm(instance=instance)
        return render(request, self.template_name, self._context(form))

    def post(self, request, user_id):
        instance = admin_portal_service.get_or_create_circumference(self.target_user)
        form = AdminCircumferenceForm(request.POST, instance=instance)
        if form.is_valid():
            admin_portal_service.save_circumference(
                user=self.target_user,
                form=form,
                actor=self.request.user,
                source=MeasurementSource.ADMIN,
            )
            messages.success(request, _("اندازه‌گیری محیط بدن ثبت شد."))
            return redirect("register:admin_user_hub", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form))

    def _context(self, form):
        return {
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ثبت اندازه‌گیری محیط بدن"),
            "is_edit": False,
        }


class AdminCircumferenceEditView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/circumference.html"
    active_section = "records"

    def get(self, request, user_id, pk):
        instance = get_object_or_404(BodyCircumferenceMeasurement, pk=pk, user=self.target_user)
        form = AdminCircumferenceForm(instance=instance)
        return render(request, self.template_name, self._context(form, instance))

    def post(self, request, user_id, pk):
        instance = get_object_or_404(BodyCircumferenceMeasurement, pk=pk, user=self.target_user)
        form = AdminCircumferenceForm(request.POST, instance=instance)
        if form.is_valid():
            admin_portal_service.update_circumference(form=form)
            messages.success(request, _("اندازه‌گیری به‌روزرسانی شد."))
            return redirect("register:admin_measurement_history", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form, instance))

    def _context(self, form, instance):
        return {
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ویرایش اندازه‌گیری"),
            "is_edit": True,
            "edit_pk": instance.pk,
        }


class AdminCaliperView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/caliper.html"
    active_section = "records"

    def get(self, request, user_id):
        instance = admin_portal_service.get_or_create_caliper(self.target_user)
        form = AdminCaliperForm(instance=instance)
        return render(request, self.template_name, self._context(form))

    def post(self, request, user_id):
        instance = admin_portal_service.get_or_create_caliper(self.target_user)
        form = AdminCaliperForm(request.POST, instance=instance)
        if form.is_valid():
            admin_portal_service.save_caliper(
                user=self.target_user,
                form=form,
                actor=self.request.user,
                source=MeasurementSource.ADMIN,
            )
            messages.success(request, _("اندازه‌گیری کالیپر ثبت شد."))
            return redirect("register:admin_user_hub", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form))

    def _context(self, form):
        return {
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ثبت کالیپر (Caliper)"),
            "is_edit": False,
        }


class AdminCaliperEditView(StaffUserMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/caliper.html"
    active_section = "records"

    def get(self, request, user_id, pk):
        instance = get_object_or_404(CaliperMeasurement, pk=pk, user=self.target_user)
        form = AdminCaliperForm(instance=instance)
        return render(request, self.template_name, self._context(form, instance))

    def post(self, request, user_id, pk):
        instance = get_object_or_404(CaliperMeasurement, pk=pk, user=self.target_user)
        form = AdminCaliperForm(request.POST, instance=instance)
        if form.is_valid():
            admin_portal_service.update_caliper(form=form)
            messages.success(request, _("اندازه‌گیری به‌روزرسانی شد."))
            return redirect("register:admin_measurement_history", user_id=self.target_user.pk)
        return render(request, self.template_name, self._context(form, instance))

    def _context(self, form, instance):
        return {
            "form": form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "page_title": _("ویرایش اندازه‌گیری"),
            "is_edit": True,
            "edit_pk": instance.pk,
        }


def _measurement_date_label(record) -> str:
    if record.measured_at_jalali:
        return record.measured_at_jalali
    local = timezone.localtime(record.measured_at or record.recorded_at)
    return jdatetime.datetime.fromgregorian(datetime=local).strftime("%Y/%m/%d")


def _measurement_date_iso(label: str, record) -> str:
    normalized = normalize_digits(str(label or "")).strip().replace("-", "/")
    try:
        parts = [int(part) for part in normalized.split("/")]
        if len(parts) == 3 and 1300 <= parts[0] <= 1600:
            return jdatetime.date(*parts).togregorian().isoformat()
        if len(parts) == 3:
            from datetime import date

            return date(*parts).isoformat()
    except (TypeError, ValueError):
        pass
    return timezone.localtime(record.measured_at or record.recorded_at).date().isoformat()


def _somatotype_measurement_sources(user):
    """Group saved tape and skinfold records into selectable assessment dates."""
    circumference_map = {
        "height_cm": "height_cm",
        "weight_kg": "weight_kg",
        "humerus_breadth_cm": "elbow_width_cm",
        "femur_breadth_cm": "knee_width_cm",
        "flexed_arm_girth_cm": "arm_flexed_cm",
        "calf_girth_cm": "calf_cm",
    }
    caliper_map = {
        "triceps_skinfold_mm": "triceps_mm",
        "subscapular_skinfold_mm": "subscapular_mm",
        # The legacy form's "سه‌تیغ خاصره" field is the requested supraspinale source.
        "supraspinale_skinfold_mm": "suprailiac_mm",
        "medial_calf_skinfold_mm": "calf_mm",
    }
    grouped = {}

    def add_records(records, record_type, field_map):
        for record in records:
            date_label = _measurement_date_label(record)
            date_key = _measurement_date_iso(date_label, record)
            bundle = grouped.setdefault(
                date_key,
                {
                    "date_key": date_key,
                    "date_label": date_label,
                    "measured_on": date_key,
                    "values": {},
                    "circumference_id": None,
                    "caliper_id": None,
                    "sources": set(),
                },
            )
            if record_type == "circumference":
                if bundle["circumference_id"] is None:
                    bundle["circumference_id"] = record.pk
            else:
                if bundle["caliper_id"] is None:
                    bundle["caliper_id"] = record.pk
            bundle["sources"].add(record_type)
            for target_field, source_field in field_map.items():
                value = getattr(record, source_field, None)
                if value is not None and target_field not in bundle["values"]:
                    bundle["values"][target_field] = str(value)

    add_records(
        user.circumference_records.only(
            "id", "measured_at", "recorded_at", "measured_at_jalali", *circumference_map.values()
        ).order_by("-measured_at", "-pk"),
        "circumference",
        circumference_map,
    )
    add_records(
        user.caliper_records.only(
            "id", "measured_at", "recorded_at", "measured_at_jalali", *caliper_map.values()
        ).order_by("-measured_at", "-pk"),
        "caliper",
        caliper_map,
    )

    items = list(grouped.values())
    items.sort(key=lambda item: item["date_key"], reverse=True)
    for item in items:
        source_labels = []
        if "circumference" in item["sources"]:
            source_labels.append(str(_("دورسنجی")))
        if "caliper" in item["sources"]:
            source_labels.append(str(_("کالیپر")))
        item["label"] = f"{item['date_label']} — {' + '.join(source_labels)}"
        item["sources"] = source_labels

    choices = [(item["date_key"], item["label"]) for item in items]
    prefill_data = {
        item["date_key"]: {
            "measured_on": item["measured_on"],
            "values": item["values"],
            "circumference_id": item["circumference_id"],
            "caliper_id": item["caliper_id"],
            "sources": item["sources"],
        }
        for item in items
    }
    return items, choices, prefill_data


class AdminMeasurementHistoryView(StaffUserMixin, TemplateView):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/measurement_history.html"
    active_section = "records"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        entries = [
            {
                "kind": "circumference",
                "label": _("اندازه‌گیری محیط بدن"),
                "date": _measurement_date_label(record),
                "edit_url": reverse(
                    "register:coach_athlete_circumference_edit"
                    if getattr(self.request, "portal_access_mode", None) == "coach"
                    else "register:admin_circumference_edit",
                    args=[self.target_user.pk, record.pk],
                ),
            }
            for record in self.target_user.circumference_records.all()
        ] + [
            {
                "kind": "caliper",
                "label": _("اندازه‌گیری کالیپر"),
                "date": _measurement_date_label(record),
                "edit_url": reverse(
                    "register:coach_athlete_caliper_edit"
                    if getattr(self.request, "portal_access_mode", None) == "coach"
                    else "register:admin_caliper_edit",
                    args=[self.target_user.pk, record.pk],
                ),
            }
            for record in self.target_user.caliper_records.all()
        ]
        entries.sort(key=lambda item: item["date"], reverse=True)
        context["measurement_entries"] = entries
        return context


@method_decorator(never_cache, name="dispatch")
class AdminUserAnalysisView(StaffUserMixin, TemplateView):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/analysis.html"
    active_section = "analysis"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            admin_portal_service.get_analysis_context(
                self.target_user,
                metric=self.request.GET.get("metric"),
                start=self.request.GET.get("start"),
                end=self.request.GET.get("end"),
                circ_date=self.request.GET.get("circ_date"),
                body_fat_formula=self.request.GET.get("body_fat_formula"),
                use_full_chart_range=True,
            )
        )
        selected_body_fat_formula = context.get("analysis_selected_body_fat_formula")
        start = self.request.GET.get("start")
        end = self.request.GET.get("end")
        context.update(
            admin_portal_service.get_analysis_dashboard_data(
                self.target_user,
                body_fat_formula=selected_body_fat_formula,
                start=start,
                end=end,
            )
        )
        context["analysis_metric_series"] = admin_portal_service.get_analysis_metric_series(
            self.target_user,
            body_fat_formula=selected_body_fat_formula,
            start=start,
            end=end,
        )
        context["page_title"] = self.target_user.fullname
        context["somatotype_assessment_url"] = reverse(
            "register:coach_athlete_somatotype"
            if getattr(self.request, "portal_access_mode", None) == "coach"
            else "register:admin_somatotype",
            args=[self.target_user.pk],
        )
        context["somatotype_assessments"] = list(self.target_user.somatotype_assessments.all()[:20])
        context["somatotype_assessment"] = (
            context["somatotype_assessments"][0] if context["somatotype_assessments"] else None
        )
        assessment = context["somatotype_assessment"]
        context["somatotype_dominant"] = dominant_somatotype(assessment)
        context["somatotype_chart_data"] = (
            {
                "labels": [_("اندومورفی"), _("مزومورفی"), _("اکتومورفی")],
                "values": [
                    float(assessment.endomorphy or 0),
                    float(assessment.mesomorphy or 0),
                    float(assessment.ectomorphy or 0),
                ],
            }
            if assessment is not None and assessment.is_complete
            else None
        )
        context["nutrition_preferences"] = NutritionPreferenceProfile.objects.filter(
            user=self.target_user
        ).first()
        from account.services.nutrition_guidance_service import NutritionGuidanceService

        context["nutrition_guidance"] = NutritionGuidanceService.build(
            self.target_user,
            body_composition=context.get("analysis_body_composition"),
            somatotype=context.get("somatotype_assessment"),
        )
        nutrition_route = "register:coach_nutrition_planner_user" if getattr(self.request, "portal_access_mode", "") == "coach" else "register:admin_nutrition_planner_user"
        context["nutrition_plan_editor_url"] = reverse(nutrition_route, args=[self.target_user.pk])
        return context


# Display order for plan rows: main meals stay in contiguous blocks and the
# workout snacks sit between blocks (never inside a main-meal block).
_MEAL_DISPLAY_ORDER = {
    "breakfast": 0,
    "pre_workout": 1,
    "lunch": 2,
    "post_workout": 3,
    "dinner": 4,
    "snack": 5,
    "snack_2": 5,
    "snack_3": 5,
}


def _plan_row_sort_key(item):
    if isinstance(item, dict):
        day = item.get("day_number") or 1
        meal = item.get("meal") or ""
    else:
        day = item.day_number or 1
        meal = item.meal or ""
    return (day, _MEAL_DISPLAY_ORDER.get(str(meal).strip().lower(), 99))


class AdminNutritionPlanView(StaffUserMixin, View):
    """Coach/admin editor for automatic and manually curated nutrition plans."""

    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/nutrition_planner.html"
    active_section = "nutrition_planner"
    PLANNER_SETTING_KEYS = (
        "title",
        "goal",
        "energy_goal",
        "dietary_pattern",
        "plant_based_variant",
        "fasting_base_pattern",
        "fasting_protocol",
        "ketogenic_protocol",
        "meals_per_day",
        "snacks_per_day",
        "training_time",
        "budget_level",
        "calorie_adjustment",
        "days_count",
        "eating_window_start",
        "preferred_food_ids",
        "disliked_food_ids",
    )

    def _draft(self):
        return (
            NutritionRecommendationPlan.objects.filter(
                user=self.target_user,
                status=NutritionRecommendationPlan.Status.DRAFT,
            )
            .prefetch_related("items__food")
            .order_by("-updated_at", "-pk")
            .first()
        )

    def _context(self, form, draft, items=None, active_day=None, planner_settings_override=None):
        from account.services.nutrition_guidance_service import NutritionGuidanceService
        from account.services.nutrition_plan_service import NutritionPlanService
        from account.services.supplement_service import SupplementRecommendationService

        analysis = admin_portal_service.get_analysis_context(self.target_user)
        guidance = NutritionGuidanceService.build(
            self.target_user,
            body_composition=analysis.get("analysis_body_composition"),
            somatotype=self.target_user.somatotype_assessments.first(),
        )
        preferences = getattr(self.target_user, "nutrition_preferences", None)
        is_coach = getattr(self.request, "portal_access_mode", "") == "coach"
        planner_settings = self._planner_settings(preferences, draft, planner_settings_override)
        food_pattern = planner_settings.get("dietary_pattern") or "none"
        if food_pattern == "fasting":
            food_pattern = planner_settings.get("fasting_base_pattern") or "none"
        food_pattern = normalize_plant_based(
            food_pattern, planner_settings.get("plant_based_variant")
        ) or "none"
        foods = list(NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name"))
        foods = [
            food for food in foods
            if NutritionGuidanceService.food_matches_pattern(food, food_pattern)
        ]
        vegan_example_foods = [
            food for food in NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name")
            if NutritionGuidanceService.food_matches_pattern(food, NutritionPreferenceProfile.Pattern.VEGAN)
        ][:12] if not is_coach and food_pattern in {
            NutritionPreferenceProfile.Pattern.VEGETARIAN,
            NutritionPreferenceProfile.Pattern.VEGAN,
        } else []
        mediterranean_example_foods = [
            food for food in NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name")
            if NutritionGuidanceService.food_matches_pattern(
                food, NutritionPreferenceProfile.Pattern.MEDITERRANEAN
            )
        ][:12] if not is_coach and food_pattern == NutritionPreferenceProfile.Pattern.MEDITERRANEAN else []
        high_protein_example_foods = [
            food for food in NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name")
            if NutritionGuidanceService.food_matches_pattern(
                food, NutritionPreferenceProfile.Pattern.HIGH_PROTEIN
            )
        ][:12] if not is_coach and food_pattern == NutritionPreferenceProfile.Pattern.HIGH_PROTEIN else []
        paleo_example_foods = [
            food for food in NutritionFoodItem.objects.filter(is_active=True, is_reviewed=True).order_by("name")
            if NutritionGuidanceService.food_matches_pattern(
                food, NutritionPreferenceProfile.Pattern.PALEO
            )
        ][:12] if not is_coach and food_pattern == NutritionPreferenceProfile.Pattern.PALEO else []
        planner_foods = list(
            NutritionFoodItem.objects.filter(
                is_active=True,
                is_reviewed=True,
                auto_plan_status=NutritionFoodItem.AutoPlanStatus.APPROVED,
            ).exclude(plan_role__in=("", NutritionFoodItem.PlanRole.EXCLUDED)).order_by("name")
        )
        selectable_food_ids = {str(food.pk) for food in planner_foods}
        for key in ("preferred_food_ids", "disliked_food_ids"):
            selected_ids = planner_settings.get(key) or []
            if not isinstance(selected_ids, (list, tuple)):
                selected_ids = []
            planner_settings[key] = [
                str(food_id)
                for food_id in selected_ids
                if str(food_id) in selectable_food_ids
            ]
        if items is None:
            display_items = list(draft.items.all()) if draft else []
            for item in display_items:
                item.meal = NutritionPlanService.compatible_meal_for_food(item.food, item.meal)
        else:
            foods_by_id = {str(food.pk): food for food in foods}
            display_items = [
                {
                    "food_id": item.get("food_id") or "",
                    "day_number": item.get("day_number") or 1,
                    "name_snapshot": item.get("name") or "",
                    "amount_text": item.get("amount") or "",
                    "grams": item.get("grams"),
                    "meal": NutritionPlanService.compatible_meal_for_food(
                        foods_by_id.get(str(item.get("food_id") or "")),
                        item.get("meal") or "lunch",
                    ),
                    "meal_time": item.get("meal_time") or "",
                    "calories_kcal": item.get("calories_kcal") or 0,
                    "protein_g": item.get("protein_g") or 0,
                    "carbs_g": item.get("carbs_g") or 0,
                    "fat_g": item.get("fat_g") or 0,
                    "fiber_g": item.get("fiber_g"),
                    "sugar_alcohols_g": item.get("sugar_alcohols_g"),
                    "note": item.get("note") or "",
                    "macros_source": item.get("macros_source") or "manual",
                }
                for item in items
            ]
        display_items = sorted(display_items, key=_plan_row_sort_key)
        try:
            requested_day = active_day
            if requested_day is None:
                requested_day = self.request.POST.get("day_number") if self.request.method == "POST" else self.request.GET.get("day")
            active_day = int(requested_day or 1)
        except (TypeError, ValueError):
            active_day = 1
        max_days = draft.days_count if draft else 1
        active_day = max(1, min(active_day, max_days))
        food_library = [
            {
                "id": food.pk,
                "name": food.name,
                "description": food.note or food.serving_description or "",
                "amount": food.serving_description or "",
                "serving_grams": float(food.serving_grams) if food.serving_grams is not None else None,
                "nutrition_basis": food.nutrition_basis,
                "calories": float(food.calories_kcal),
                "protein": float(food.protein_g),
                "carbs": float(food.carbs_g),
                "fat": float(food.fat_g),
                "fiber": float(food.fiber_g) if food.fiber_g is not None else None,
                "sugar_alcohols": float(food.sugar_alcohols_g) if food.sugar_alcohols_g is not None else None,
                "meal": NutritionPlanService.default_meal_for_food(food),
                "meal_slots": list(food.meal_slots or []),
                "meal_groups": NutritionPlanService.meal_groups_for_food(food),
                "meal_values": NutritionPlanService.meal_values_for_food(food),
                "role_ranks": {
                    group: NutritionPlanService.food_role_rank(food, group)
                    for group in NutritionPlanService.MEAL_GROUPS
                },
                "plan_role": food.plan_role or "",
                "plan_role_label": food.get_plan_role_display() if food.plan_role else _("سایر"),
            }
            for food in foods
        ]
        return {
            "target_user": self.target_user,
            "athlete_fasting_preference": (
                {
                    "protocol_label": preferences.get_fasting_protocol_display(),
                    "window_start": preferences.preferred_eating_window_start.strftime("%H:%M")
                    if preferences.preferred_eating_window_start else None,
                    "window_end": preferences.preferred_eating_window_end.strftime("%H:%M")
                    if preferences.preferred_eating_window_end else None,
                }
                if preferences and preferences.fasting_protocol else None
            ),
            "form": form,
            "draft": draft,
            "items": display_items,
            "food_library_json": food_library,
            "active_day": active_day,
            "safety_acknowledged": bool(
                self.request.POST.get("safety_acknowledged") == "on"
                or (draft and draft.safety_acknowledged_at)
            ),
            "medical_review": self._medical_review_status(draft),
            "day_numbers": range(1, (draft.days_count if draft else 1) + 1),
            "library_foods": foods,
            "vegan_example_foods": vegan_example_foods,
            "mediterranean_example_foods": mediterranean_example_foods,
            "high_protein_example_foods": high_protein_example_foods,
            "paleo_example_foods": paleo_example_foods,
            "library_foods_are_pattern_filtered": food_pattern not in {
                "", NutritionPreferenceProfile.Pattern.NO_PREFERENCE, NutritionPreferenceProfile.Pattern.OTHER,
            },
            "published_plan": NutritionRecommendationPlan.objects.filter(
                user=self.target_user,
                status=NutritionRecommendationPlan.Status.PUBLISHED,
            ).prefetch_related("items").order_by("-published_at", "-pk").first(),
            "targets": guidance["targets"],
            "meal_choices": [
                ("breakfast", _("صبحانه")),
                ("lunch", _("ناهار")),
                ("dinner", _("شام")),
                ("snack", _("میان‌وعده")),
                ("snack_2", _("میان‌وعدهٔ دوم")),
                ("snack_3", _("میان‌وعدهٔ سوم")),
                ("pre_workout", _("قبل از تمرین")),
                ("post_workout", _("بعد از تمرین")),
            ],
            "meal_group_choices": [
                ("breakfast", _("صبحانه")),
                ("lunch", _("ناهار")),
                ("dinner", _("شام")),
                ("snack", _("میان‌وعده‌ها")),
            ],
            "active_section": "nutrition_planner",
            "portal_page_title": _("برنامه‌ریزی غذایی خودکار"),
            "preferences": preferences,
            "planner_settings": planner_settings,
            "planner_foods": planner_foods,
            "nutrition_goals": NutritionPreferenceProfile.Goal.choices,
            "energy_goals": NutritionPreferenceProfile.EnergyGoal.choices,
            "dietary_patterns": ui_pattern_choices(),
            "plant_based_variants": PLANT_BASED_VARIANT_CHOICES,
            "fasting_protocols": NutritionPreferenceProfile.FastingProtocol.choices,
            "ketogenic_protocols": NutritionPreferenceProfile.KetogenicProtocol.choices,
            "training_times": NutritionPreferenceProfile.TrainingTime.choices,
            "budget_levels": NutritionPreferenceProfile.BudgetLevel.choices,
            "calorie_adjustments": (
                ("none", _("بدون تعدیل")), ("minus_500", _("۵۰۰- کیلوکالری")),
                ("minus_1000", _("۱۰۰۰- کیلوکالری")), ("minus_20", _("۲۰٪- از TDEE")),
                ("plus_500", _("۵۰۰+ کیلوکالری")), ("plus_1000", _("۱۰۰۰+ کیلوکالری")),
                ("plus_20", _("۲۰٪+ از TDEE")),
            ),
            "target_preview": self._target_preview(planner_settings),
            "supplement_catalog": SupplementRecommendationService.manual_catalog_for_athlete(self.target_user),
            "plan_supplements": (
                SupplementRecommendationService.serialize_nutrition_items(draft)
                if draft
                else []
            ),
        }

    def _planner_settings(self, preferences, draft, override=None):
        preferred_food_ids = []
        disliked_food_ids = []
        if preferences:
            preferred_food_ids = list(preferences.preferred_foods.values_list("pk", flat=True))
            disliked_food_ids = list(preferences.disliked_food_items.values_list("pk", flat=True))
        stored_pattern = getattr(preferences, "dietary_pattern", "") or "none"
        dietary_pattern, plant_based_variant = plant_based_form_state(stored_pattern)
        fasting_base_pattern, _fasting_variant = plant_based_form_state(stored_pattern)
        if (
            fasting_base_pattern not in NutritionPreferenceProfile.Pattern.values
            or fasting_base_pattern == NutritionPreferenceProfile.Pattern.OTHER
        ):
            if fasting_base_pattern != "plant_based":
                fasting_base_pattern = "none"
        if preferences and preferences.fasting_protocol:
            dietary_pattern = "fasting"
        settings = {
            "title": "",
            "goal": getattr(preferences, "goal", "") or NutritionPreferenceProfile.Goal.GENERAL,
            "energy_goal": getattr(preferences, "energy_goal", "") or "",
            "dietary_pattern": dietary_pattern,
            "plant_based_variant": plant_based_variant,
            "fasting_base_pattern": fasting_base_pattern,
            "fasting_protocol": getattr(preferences, "fasting_protocol", "") or "",
            "ketogenic_protocol": getattr(preferences, "ketogenic_protocol", "") or "skd",
            "meals_per_day": getattr(preferences, "meals_per_day", None) or 3,
            "snacks_per_day": (
                preferences.snacks_per_day
                if preferences and preferences.snacks_per_day is not None
                else 1
            ),
            "training_time": getattr(preferences, "training_time", "") or "none",
            "budget_level": getattr(preferences, "budget_level", "") or "medium",
            "calorie_adjustment": "",
            "days_count": (
                draft.days_count
                if draft and draft.source == NutritionRecommendationPlan.Source.AUTOMATIC
                else 7
            ),
            "eating_window_start": (
                preferences.preferred_eating_window_start.strftime("%H:%M")
                if preferences and preferences.preferred_eating_window_start else "09:00"
            ),
            "preferred_food_ids": preferred_food_ids,
            "disliked_food_ids": disliked_food_ids,
        }
        saved = NutritionPlannerSettings.objects.filter(
            athlete=self.target_user,
            responsible=self.request.user,
        ).first()
        if saved and isinstance(saved.settings, dict):
            settings.update(saved.settings)
        else:
            # Older plans have no staff-specific settings row. Reuse a plan's
            # snapshot only for the staff member who created it.
            previous_plan = None
            if draft and draft.source == NutritionRecommendationPlan.Source.AUTOMATIC:
                if draft.created_by_id == self.request.user.pk:
                    previous_plan = draft
            if previous_plan is None:
                previous_plan = NutritionRecommendationPlan.objects.filter(
                    user=self.target_user,
                    source=NutritionRecommendationPlan.Source.AUTOMATIC,
                    created_by=self.request.user,
                ).order_by("-updated_at", "-pk").first()
            if previous_plan and isinstance(previous_plan.generation_settings, dict):
                settings.update(previous_plan.generation_settings)
        if override is not None:
            settings.update(override)
        return {key: settings[key] for key in self.PLANNER_SETTING_KEYS if key in settings}

    def _target_preview(self, planner_settings):
        from account.services.nutrition_autoplan_service import NutritionAutoPlanService

        settings = {
            key: planner_settings.get(key, "")
            for key in (
                "dietary_pattern",
                "plant_based_variant",
                "fasting_base_pattern",
                "goal",
                "energy_goal",
                "ketogenic_protocol",
                "training_time",
                "calorie_adjustment",
            )
        }
        try:
            return NutritionAutoPlanService.resolve_targets(self.target_user, settings)
        except ValidationError as exc:
            return {"error": "; ".join(exc.messages)}

    def _save_planner_settings(self, responsible, settings):
        snapshot = {key: settings.get(key, "") for key in self.PLANNER_SETTING_KEYS}
        for key in ("preferred_food_ids", "disliked_food_ids"):
            selected_ids = settings.get(key) or []
            snapshot[key] = (
                [str(food_id) for food_id in selected_ids]
                if isinstance(selected_ids, (list, tuple))
                else []
            )
        NutritionPlannerSettings.objects.update_or_create(
            athlete=self.target_user,
            responsible=responsible,
            defaults={"settings": snapshot},
        )

    def _meta_form(self, draft):
        initial = {
            "title": draft.title if draft else _("برنامه تغذیه %(name)s") % {"name": self.target_user.fullname},
            "ketogenic_protocol": draft.ketogenic_protocol if draft else "",
            "fasting_protocol": draft.fasting_protocol if draft else "",
            "eating_window_start": draft.eating_window_start if draft else None,
            "eating_window_end": draft.eating_window_end if draft else None,
            "workout_time": draft.workout_time if draft else None,
            "athlete_note": draft.athlete_note if draft else "",
            "internal_note": draft.internal_note if draft else "",
            "valid_from": draft.valid_from if draft else None,
            "valid_to": draft.valid_to if draft else None,
        }
        return NutritionPlanMetaForm(initial=initial)

    def _medical_review_status(self, draft):
        from account.services.nutrition_autoplan_service import NutritionAutoPlanService

        return NutritionAutoPlanService.medical_review_status(self.target_user, draft)

    def get(self, request, user_id):
        if getattr(request.resolver_match, "url_name", "") in {"admin_nutrition_plan", "coach_athlete_nutrition"}:
            return redirect(self._planner_url(self.target_user.pk, request))
        draft = self._draft()
        return render(request, self.template_name, self._context(self._meta_form(draft), draft))

    def post(self, request, user_id):
        from account.services.nutrition_plan_service import NutritionPlanService
        from account.services.nutrition_autoplan_service import NutritionAutoPlanService

        if getattr(request.resolver_match, "url_name", "") in {"admin_nutrition_plan", "coach_athlete_nutrition"}:
            return redirect(self._planner_url(self.target_user.pk, request))

        action = request.POST.get("action", "save")
        if action in {"generate", "regenerate_day"}:
            settings = self._generation_settings(request)
            if action == "regenerate_day":
                draft = self._draft()
                if draft is None or draft.source != NutritionRecommendationPlan.Source.AUTOMATIC:
                    messages.error(request, _("برای بازتولید یک روز، ابتدا برنامهٔ خودکار بسازید."))
                    return redirect(self._planner_url(self.target_user.pk, request))
                settings = {
                    **(draft.generation_settings or {}),
                    "days_count": draft.days_count,
                    "only_day": request.POST.get("day_number"),
                }
            try:
                with transaction.atomic():
                    NutritionAutoPlanService.generate(user=self.target_user, settings=settings, actor=request.user)
                    if action == "generate":
                        self._save_planner_settings(request.user, settings)
                messages.success(request, _("پیش‌نویس برنامهٔ تغذیه ساخته شد؛ پیش از انتشار آن را بازبینی کنید."))
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
                if action == "generate":
                    draft = self._draft()
                    return render(
                        request,
                        self.template_name,
                        self._context(
                            self._meta_form(draft),
                            draft,
                            planner_settings_override=settings,
                        ),
                    )
            return redirect(self._planner_url(self.target_user.pk, request))

        if request.POST.get("action") == "archive":
            published = NutritionRecommendationPlan.objects.filter(
                user=self.target_user,
                status=NutritionRecommendationPlan.Status.PUBLISHED,
            ).order_by("-published_at", "-pk").first()
            if published is not None:
                NutritionPlanService.archive(plan=published)
                messages.success(request, _("برنامه تغذیه بایگانی شد."))
            return redirect(self._planner_url(self.target_user.pk, request))

        draft = self._draft()
        form = NutritionPlanMetaForm(request.POST)
        try:
            items = self._parse_items(request)
            supplements = self._parse_supplements(request)
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return render(request, self.template_name, self._context(form, draft, items=[]))
        if not form.is_valid():
            return render(request, self.template_name, self._context(form, draft, items=items))
        try:
            plan = NutritionPlanService.save_plan(
                user=self.target_user,
                data={
                    **form.cleaned_data,
                    "items": items,
                    "supplements": supplements,
                    "source": draft.source if draft else NutritionRecommendationPlan.Source.MANUAL,
                    "days_count": draft.days_count if draft else 1,
                    "generation_settings": draft.generation_settings if draft else {},
                    "targets_snapshot": draft.targets_snapshot if draft else {},
                    "generation_warnings": draft.generation_warnings if draft else [],
                    "safety_acknowledged": request.POST.get("safety_acknowledged") == "on",
                },
                instance=draft,
                actor=request.user,
            )
            if action == "publish":
                NutritionPlanService.publish(
                    plan=plan,
                    actor=request.user,
                    medical_review_acknowledged=request.POST.get("medical_review_acknowledged") == "on",
                    medical_review_fingerprint=request.POST.get("medical_review_fingerprint", ""),
                )
                messages.success(request, _("برنامه تغذیه منتشر شد و برای ورزشکار نمایش داده می‌شود."))
            else:
                messages.success(request, _("پیش‌نویس برنامه تغذیه ذخیره شد."))
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
            return render(request, self.template_name, self._context(form, draft, items=items))
        return redirect(self._planner_url(self.target_user.pk, request, day=request.POST.get("day_number", 1)))

    @staticmethod
    def _planner_url(user_id, request, day=None):
        route = "register:coach_nutrition_planner_user" if getattr(request, "portal_access_mode", "") == "coach" else "register:admin_nutrition_planner_user"
        query = {"user": user_id}
        if day not in (None, ""):
            try:
                query["day"] = max(1, int(day))
            except (TypeError, ValueError):
                query["day"] = 1
        return f"{reverse(route, args=[user_id])}?{urlencode(query)}"

    @staticmethod
    def _generation_settings(request):
        pattern = request.POST.get("dietary_pattern", "none")
        return {
            "title": request.POST.get("title", "").strip(),
            "goal": request.POST.get("goal", ""),
            "energy_goal": request.POST.get("energy_goal", ""),
            "dietary_pattern": pattern,
            "plant_based_variant": request.POST.get("plant_based_variant", ""),
            "fasting_base_pattern": request.POST.get("fasting_base_pattern", "none"),
            "fasting_protocol": request.POST.get("fasting_protocol", "") if pattern == "fasting" else "",
            "ketogenic_protocol": request.POST.get("ketogenic_protocol", "skd"),
            "meals_per_day": request.POST.get("meals_per_day", 3),
            "snacks_per_day": request.POST.get("snacks_per_day", 1),
            "training_time": request.POST.get("training_time", "none"),
            "budget_level": request.POST.get("budget_level", "medium"),
            "calorie_adjustment": request.POST.get("calorie_adjustment", ""),
            "days_count": request.POST.get("days_count", 7),
            "eating_window_start": request.POST.get("eating_window_start", ""),
            "preferred_food_ids": request.POST.getlist("preferred_food_ids"),
            "disliked_food_ids": request.POST.getlist("disliked_food_ids"),
        }

    @staticmethod
    def _parse_supplements(request):
        encoded = request.POST.get("supplements_json")
        if not encoded:
            return []
        try:
            parsed = json.loads(encoded)
        except (TypeError, ValueError):
            raise ValidationError(_("ساختار مکمل‌های برنامه نامعتبر است."))
        if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
            raise ValidationError(_("ساختار مکمل‌های برنامه نامعتبر است."))
        return parsed

    @staticmethod
    def _parse_items(request):
        encoded_items = request.POST.get("items_json")
        if encoded_items:
            try:
                parsed_items = json.loads(encoded_items)
            except (TypeError, ValueError):
                parsed_items = None
            if isinstance(parsed_items, list) and all(isinstance(item, dict) for item in parsed_items):
                if len(parsed_items) > 2000:
                    raise ValidationError(_("تعداد ردیف‌های برنامه نمی‌تواند بیش از ۲۰۰۰ باشد."))
                return parsed_items

        names = request.POST.getlist("item_name")
        if len(names) > 2000:
            raise ValidationError(_("تعداد ردیف‌های برنامه نمی‌تواند بیش از ۲۰۰۰ باشد."))
        amounts = request.POST.getlist("item_amount")
        meals = request.POST.getlist("item_meal")
        calories = request.POST.getlist("item_calories")
        proteins = request.POST.getlist("item_protein")
        carbs = request.POST.getlist("item_carbs")
        fats = request.POST.getlist("item_fat")
        fibers = request.POST.getlist("item_fiber")
        sugar_alcohols = request.POST.getlist("item_sugar_alcohols")
        meal_times = request.POST.getlist("item_meal_time")
        notes = request.POST.getlist("item_note")
        food_ids = request.POST.getlist("item_food_id")
        days = request.POST.getlist("item_day_number")
        grams = request.POST.getlist("item_grams")

        def at(values, index, default=""):
            return values[index] if index < len(values) else default

        items = []
        for index, name in enumerate(names):
            if not (name or "").strip():
                continue
            items.append({
                "food_id": at(food_ids, index) or None,
                "day_number": at(days, index, 1) or 1,
                "name": name,
                "amount": at(amounts, index),
                "grams": at(grams, index),
                "meal": at(meals, index) or "lunch",
                "meal_time": at(meal_times, index),
                "calories_kcal": at(calories, index) or 0,
                "protein_g": at(proteins, index) or 0,
                "carbs_g": at(carbs, index) or 0,
                "fat_g": at(fats, index) or 0,
                "fiber_g": at(fibers, index),
                "sugar_alcohols_g": at(sugar_alcohols, index),
                "note": at(notes, index),
            })
        return items


class NutritionPlannerSearchView(StaffPageMixin, TemplateView):
    """Athlete picker page for the shared admin and coach nutrition planner."""

    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/nutrition_planner_search.html"
    active_section = "nutrition_planner"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        query = (self.request.GET.get("q") or "").strip()[:100]
        if getattr(self.request, "portal_access_mode", "") == "coach":
            athletes = coach_roster_queryset(self.request.user)
            url_name = "register:coach_nutrition_planner_user"
            search_endpoint = "register:coach_nutrition_planner_search"
        else:
            athletes = User.objects.filter(is_active=True, is_admin=False, is_coach=False)
            url_name = "register:admin_nutrition_planner_user"
            search_endpoint = "register:admin_nutrition_planner_search"
        context.update({
            "query": query,
            "search_results": list(UserSelector.search_clients(athletes, query).order_by("fullname")[:40]) if query else [],
            "planner_user_url_name": url_name,
            "planner_search_endpoint": reverse(search_endpoint),
            "active_section": "nutrition_planner",
            "portal_page_title": _("برنامه‌ریزی غذایی خودکار"),
        })
        return context


class NutritionPlannerUserSearchView(StaffPageMixin, View):
    """Scoped JSON search used by the planner autocomplete."""

    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"

    def get(self, request):
        query = (request.GET.get("q") or "").strip()[:100]
        if len(query) < 2:
            return JsonResponse({"results": []})
        if getattr(request, "portal_access_mode", "") == "coach":
            athletes = coach_roster_queryset(request.user)
            route = "register:coach_nutrition_planner_user"
        else:
            athletes = User.objects.filter(is_active=True, is_admin=False, is_coach=False)
            route = "register:admin_nutrition_planner_user"
        results = UserSelector.search_clients(athletes, query).order_by("fullname")[:20]
        return JsonResponse({"results": [
            {"id": athlete.pk, "name": athlete.fullname, "email": athlete.email, "phone": athlete.phone, "url": reverse(route, args=[athlete.pk])}
            for athlete in results
        ]})


class AdminSomatotypeAssessmentView(StaffUserMixin, View):
    """Record protocol-verified Heath–Carter data for a permitted athlete."""

    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_view_health_records"
    template_name = "admin_portal/somatotype_assessment.html"
    active_section = "analysis"

    def get(self, request, user_id, pk=None):
        instance = get_object_or_404(SomatotypeAssessment, pk=pk, user=self.target_user) if pk else None
        measurement_dates, date_choices, prefill_data = _somatotype_measurement_sources(self.target_user)
        source = "coach" if getattr(request, "portal_access_mode", None) == "coach" else "admin"
        initial = {"measurement_source": source}
        selected_date = None
        if instance is not None:
            for source_record in (instance.source_circumference_measurement, instance.source_caliper_measurement):
                if source_record is not None:
                    selected_date = _measurement_date_iso(_measurement_date_label(source_record), source_record)
                    break
        elif measurement_dates:
            selected_date = measurement_dates[0]["date_key"]
        if selected_date in prefill_data:
            source_data = prefill_data[selected_date]
            initial["source_measurement_date"] = selected_date
            if instance is None:
                from datetime import date

                initial["measured_on"] = date.fromisoformat(source_data["measured_on"])
                initial.update(source_data["values"])
        form = SomatotypeAssessmentForm(
            instance=instance,
            initial=initial,
            measurement_date_choices=date_choices,
        )
        return render(
            request,
            self.template_name,
            self._context(form, instance, measurement_dates, prefill_data),
        )

    def post(self, request, user_id, pk=None):
        instance = get_object_or_404(SomatotypeAssessment, pk=pk, user=self.target_user) if pk else None
        measurement_dates, date_choices, prefill_data = _somatotype_measurement_sources(self.target_user)
        post_data = request.POST.copy()
        selected_date = post_data.get("source_measurement_date")
        selected_source = prefill_data.get(selected_date)
        if selected_source:
            post_data["measured_on"] = selected_source["measured_on"]
            for field_name, value in selected_source["values"].items():
                if not str(post_data.get(field_name) or "").strip():
                    post_data[field_name] = value
        form = SomatotypeAssessmentForm(
            post_data,
            instance=instance,
            measurement_date_choices=date_choices,
        )
        if form.is_valid():
            assessment = form.save(commit=False)
            assessment.user = self.target_user
            assessment.recorded_by = request.user
            assessment.measurement_source = (
                "coach" if getattr(request, "portal_access_mode", None) == "coach" else "admin"
            )
            selected_date = form.cleaned_data.get("source_measurement_date")
            source_data = prefill_data.get(selected_date)
            if source_data:
                from datetime import date

                assessment.measured_on = date.fromisoformat(source_data["measured_on"])
                assessment.source_circumference_measurement = BodyCircumferenceMeasurement.objects.filter(
                    pk=source_data["circumference_id"], user=self.target_user
                ).first() if source_data["circumference_id"] else None
                assessment.source_caliper_measurement = CaliperMeasurement.objects.filter(
                    pk=source_data["caliper_id"], user=self.target_user
                ).first() if source_data["caliper_id"] else None
            else:
                assessment.source_circumference_measurement = None
                assessment.source_caliper_measurement = None
            assessment.save()
            messages.success(request, _("ارزیابی سوماتوتیپ ذخیره شد."))
            return redirect("register:admin_somatotype", user_id=self.target_user.pk)
        return render(
            request,
            self.template_name,
            self._context(form, instance, measurement_dates, prefill_data),
        )

    def _context(self, form, instance=None, measurement_dates=None, prefill_data=None):
        if measurement_dates is None or prefill_data is None:
            measurement_dates, date_choices, prefill_data = _somatotype_measurement_sources(self.target_user)
            form.fields["source_measurement_date"].choices = (
                (("", _("انتخاب تاریخ (اختیاری)")),) + tuple(date_choices)
            )
        return {
            "form": form,
            "instance": instance,
            "target_user": self.target_user,
            "assessments": self.target_user.somatotype_assessments.all()[:20],
            "measurement_dates": measurement_dates,
            "measurement_prefill_data": prefill_data,
            "auto_fill_on_load": not form.is_bound and instance is None,
            "active_section": self.active_section,
            "portal_role": staff_portal_role(self.request.user),
            "page_title": _("ثبت ارزیابی Heath–Carter"),
        }


class AdminCoachManagementView(AdminPageMixin, View):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_management.html"
    active_section = "coaches"

    def get(self, request):
        query = (request.GET.get("query") or "").strip()
        return render(request, self.template_name, self._context(query=query))

    def post(self, request):
        action = request.POST.get("action")
        if action == "bulk_assign":
            form = AdminBulkCoachAssignForm(request.POST)
            if form.is_valid():
                coach = form.cleaned_data["coach"]
                count = admin_portal_service.assign_coach_to_all(coach)
                messages.success(
                    request,
                    _("مربی «%(coach)s» برای %(count)s کاربر تنظیم شد.") % {"coach": coach.fullname, "count": count},
                )
                return self._redirect_to_search(request)
            return render(
                request,
                self.template_name,
                self._context(query=request.POST.get("query", ""), bulk_form=form),
            )

        if action == "update_user":
            user_id = request.POST.get("user_id")
            target = get_object_or_404(User, pk=user_id, is_admin=False, is_coach=False)
            form = AdminUserCoachForm(request.POST)
            if form.is_valid():
                admin_portal_service.assign_coach_to_user(target, form.cleaned_data.get("coach"))
                messages.success(
                    request,
                    _("مربی کاربر «%(name)s» به‌روزرسانی شد.") % {"name": target.fullname},
                )
            else:
                messages.error(request, _("انتخاب مربی معتبر نیست."))
            return self._redirect_to_search(request)

        if action == "set_automatic_programming":
            coach = get_object_or_404(
                User,
                pk=request.POST.get("coach_id"),
                is_coach=True,
                is_admin=False,
            )
            enabled_value = request.POST.get("enabled")
            if enabled_value not in {"0", "1"}:
                messages.error(request, _("وضعیت دسترسی معتبر نیست."))
                return self._redirect_to_search(request)
            coach.can_use_automatic_programming = enabled_value == "1"
            coach.save(update_fields=["can_use_automatic_programming"])
            status = _("فعال") if coach.can_use_automatic_programming else _("غیرفعال")
            messages.success(
                request,
                _("دسترسی برنامه‌ریزی خودکار برای مربی «%(name)s» %(status)s شد.")
                % {"name": coach.fullname, "status": status},
            )
            return self._redirect_to_search(request)

        return self._redirect_to_search(request)

    def _redirect_to_search(self, request):
        query = " ".join(str(request.POST.get("query", "")).split())
        url = reverse("register:admin_coach_management")
        if query:
            url = f"{url}?{urlencode({'query': query})}"
        return redirect(url)

    def _context(self, query="", bulk_form=None):
        context = admin_portal_service.get_coach_management_context(query=query)
        if bulk_form is not None:
            context["bulk_form"] = bulk_form
        context.update(
            {
                "active_section": self.active_section,
                "page_title": _("مدیریت مربیان"),
            }
        )
        return context


def _coach_resume_editor_context(coach, *, request=None, user_form=None, resume_form=None, entry_formset=None):
    profile, _created = CoachResumeProfile.objects.get_or_create(user=coach)
    return {
        "form": user_form or CoachProfileForm(instance=coach),
        "resume_form": resume_form or CoachResumeProfileForm(instance=profile),
        "entry_formset": entry_formset or CoachResumeEntryFormSet(instance=profile),
        "coach": coach,
        "active_section": "coaches" if request and getattr(request, "portal_access_mode", "") == "admin" else "coach_profile",
        "is_coach_only": not bool(request and getattr(request, "portal_access_mode", "") == "admin"),
        "portal_role": "admin" if request and getattr(request, "portal_access_mode", "") == "admin" else "coach",
        "page_title": _("ویرایش رزومه مربی"),
    }


class AdminCoachResumeView(AdminPageMixin, View):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_resume_form.html"
    active_section = "coaches"

    def get_coach(self, user_id):
        return get_object_or_404(User, pk=user_id, is_coach=True, is_admin=False)

    def get(self, request, user_id):
        coach = self.get_coach(user_id)
        context = _coach_resume_editor_context(coach, request=request)
        context["is_coach_only"] = False
        context["page_title"] = _("ویرایش رزومه %(name)s") % {"name": coach.fullname}
        return render(request, self.template_name, context)

    def post(self, request, user_id):
        coach = self.get_coach(user_id)
        profile, _created = CoachResumeProfile.objects.get_or_create(user=coach)
        user_form = CoachProfileForm(request.POST, request.FILES, instance=coach)
        resume_form = CoachResumeProfileForm(request.POST, instance=profile)
        entry_formset = CoachResumeEntryFormSet(request.POST, instance=profile)
        forms_valid = user_form.is_valid()
        forms_valid = resume_form.is_valid() and forms_valid
        forms_valid = entry_formset.is_valid() and forms_valid
        if forms_valid:
            with transaction.atomic():
                user_form.save()
                resume_form.save()
                entry_formset.save()
            messages.success(request, _("رزومه مربی به‌روزرسانی شد."))
            return redirect("register:admin_coach_resume", user_id=coach.pk)

        context = _coach_resume_editor_context(
            coach, request=request, user_form=user_form, resume_form=resume_form, entry_formset=entry_formset
        )
        context["is_coach_only"] = False
        context["page_title"] = _("ویرایش رزومه %(name)s") % {"name": coach.fullname}
        return render(request, self.template_name, context)


class AdminCoachApplicationResumeView(AdminPageMixin, View):
    admin_permission_required = "manage_coaches"

    def get(self, request, application_id):
        application = get_object_or_404(CoachApplication, pk=application_id)
        if not application.resume:
            raise Http404("Resume not found")
        try:
            resume_file = application.resume.open("rb")
        except (OSError, ValueError):
            raise Http404("Resume not found")
        response = FileResponse(
            resume_file,
            as_attachment=True,
            filename=f"coach-resume-{application.pk}.pdf",
            content_type="application/pdf",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class AdminPasswordChangeView(StaffPageMixin, PasswordChangeView):
    form_class = PasswordChanged
    template_name = "admin_portal/change_password.html"
    success_url = reverse_lazy("register:admin_search")
    active_section = "settings"

    def form_valid(self, form):
        response = super().form_valid(form)
        update_session_auth_hash(self.request, form.user)
        messages.success(self.request, _("رمز عبور شما با موفقیت تغییر کرد."))
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = _("تغییر رمز عبور")
        return context


class AdminUploadView(StaffUserMixin, View):
    admin_permission_required = "manage_users"
    coach_capability_required = "coach_manage_programs"
    template_name = "admin_portal/upload.html"
    active_section = "search"
    hide_admin_chrome = True

    def get(self, request, user_id):
        return render(request, self.template_name, self._context(AdminClientMediaForm(), AdminClientDocumentForm()))

    def post(self, request, user_id):
        upload_kind = request.POST.get("upload_kind")

        if upload_kind == "document":
            document_form = AdminClientDocumentForm(request.POST, request.FILES)
            media_form = AdminClientMediaForm()
            if document_form.is_valid():
                admin_portal_service.save_document(user=self.target_user, uploaded_by=request.user, form=document_form)
                messages.success(request, _("برنامه/فایل با موفقیت آپلود شد."))
                return redirect("register:admin_user_hub", user_id=self.target_user.pk)
        else:
            media_form = AdminClientMediaForm(request.POST, request.FILES)
            document_form = AdminClientDocumentForm()
            if media_form.is_valid():
                if not media_form.cleaned_data.get("image") and not media_form.cleaned_data.get("video"):
                    media_form.add_error(None, _("حداقل یک فایل تصویر یا ویدیو انتخاب کنید."))
                else:
                    admin_portal_service.save_media(user=self.target_user, uploaded_by=request.user, form=media_form)
                    messages.success(request, _("فایل با موفقیت آپلود شد."))
                    return redirect("register:admin_search")

        return render(request, self.template_name, self._context(media_form, document_form))

    def _context(self, media_form, document_form):
        return {
            "form": media_form,
            "document_form": document_form,
            "target_user": self.target_user,
            "active_section": self.active_section,
            "hide_admin_chrome": self.hide_admin_chrome,
            "page_title": _("آپلود فایل"),
        }


class AdminRoleToggleView(AdminRequiredMixin, View):
    admin_permission_required = "manage_access_groups"
    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id)
        form = AdminRoleToggleForm(request.POST)
        if form.is_valid():
            try:
                admin_portal_service.toggle_admin_role(
                    actor=request.user,
                    target=target_user,
                    make_admin=form.cleaned_data["is_admin"],
                )
                messages.success(request, _("نقش کاربر به‌روزرسانی شد."))
            except ValueError as exc:
                messages.error(request, str(exc))
        return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")


class AdminCoachRoleToggleView(AdminRequiredMixin, View):
    admin_permission_required = "manage_access_groups"
    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id)
        form = AdminCoachRoleToggleForm(request.POST)
        if form.is_valid():
            try:
                make_coach = form.cleaned_data["is_coach"]
                with transaction.atomic():
                    if make_coach and not target_user.is_coach:
                        plan = form.cleaned_data.get("subscription_plan") or coach_subscription_service.default_admin_grant_plan()
                        if plan is None:
                            raise ValueError("ابتدا یک بسته فعال برای پنل مربی تعریف کنید.")
                        admin_portal_service.toggle_coach_role(actor=request.user, target=target_user, make_coach=True)
                        coach_subscription_service.grant_free(
                            user=target_user,
                            plan=plan,
                            actor=request.user,
                            reason=form.cleaned_data.get("grant_reason") or "اعطای رایگان از طریق تغییر نقش توسط ادمین",
                        )
                    else:
                        admin_portal_service.toggle_coach_role(
                            actor=request.user,
                            target=target_user,
                            make_coach=make_coach,
                        )
                        if not make_coach:
                            coach_subscription_service.revoke_active_subscriptions(target_user)
                messages.success(request, _("نقش مربی کاربر به‌روزرسانی شد."))
            except ValueError as exc:
                messages.error(request, str(exc))
        return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")


class CoachRequestMarkHandledView(StaffRequiredMixin, View):
    admin_permission_required = "manage_coaches"
    coach_capability_required = "coach_manage_athlete_requests"
    allow_coach_fallback = False
    def post(self, request, pk):
        queryset = CoachRequest.objects.select_related("user")
        if getattr(request, "portal_access_mode", None) == "coach":
            coach_request = get_object_or_404(queryset, pk=pk, user__coach=request.user)
        else:
            coach_request = get_object_or_404(queryset, pk=pk)
        admin_portal_service.mark_coach_request_handled(coach_request)
        messages.success(request, _("درخواست به‌عنوان بررسی‌شده علامت خورد."))
        next_url = request.POST.get("next") or reverse("register:admin_search")
        return redirect(next_url)


class CoachRequestPushMeasurementsView(AdminRequiredMixin, View):
    admin_permission_required = "manage_health_records"
    def post(self, request, pk):
        coach_request = get_object_or_404(CoachRequest, pk=pk)
        result = admin_portal_service.save_coach_request_to_database(
            coach_request=coach_request,
            uploaded_by=request.user,
        )
        saved_count = sum(bool(result[key]) for key in ("measurements", "caliper")) + result["health"] + result["attachments"]
        if saved_count:
            messages.success(request, _("اطلاعات این درخواست در جداول مرتبط ذخیره شد."))
        else:
            messages.info(request, _("اطلاعات این درخواست قبلاً ذخیره شده است یا داده‌ای برای ذخیره وجود ندارد."))
        next_url = request.POST.get("next") or reverse("register:admin_search")
        return redirect(next_url)


class AdminNotificationsView(AdminPageMixin, TemplateView):
    admin_permission_required = "access_admin_portal"
    template_name = "admin_portal/notifications.html"
    active_section = "notifications"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        can_manage_users = has_admin_permission(self.request.user, "manage_users")
        can_manage_coaches = has_admin_permission(self.request.user, "manage_coaches")
        can_manage_health_records = has_admin_permission(self.request.user, "manage_health_records")
        can_moderate_content = has_admin_permission(self.request.user, "moderate_content")
        birthday_users = []
        if can_manage_users:
            admin_portal_service.send_pending_birthday_sms()
            today_jalali = jdatetime.date.today().strftime("%Y/%m/%d")
            sent_user_ids = set(
                BirthdaySmsLog.objects.filter(sent_on=today_jalali).values_list("user_id", flat=True)
            )
            birthday_users = [
                {"user": user, "sms_sent": user.pk in sent_user_ids}
                for user in admin_portal_service.get_birthday_users()
            ]
        context.update(
            {
                "can_manage_users": can_manage_users,
                "can_manage_coaches": can_manage_coaches,
                "can_manage_health_records": can_manage_health_records,
                "can_moderate_content": can_moderate_content,
                "pending_coach_requests": list(admin_portal_service.coach_request_service.get_pending_queryset()) if can_manage_coaches else [],
                "pending_coach_applications": list(coach_application_service.get_pending_queryset().select_related("user")[:10]) if can_manage_coaches else [],
                "pending_exercise_suggestions": list(exercise_suggestion_service.get_pending_queryset()[:10]) if can_manage_coaches else [],
                "birthday_users": birthday_users,
                "pending_opinions": list(
                    Comment.objects.filter(publication_status=Comment.PublicationStatus.PENDING)
                    .select_related("user")
                    .order_by("-id")
                ) if can_moderate_content else [],
                "pending_comments": list(
                    CommentSectionModel.objects.filter(publication_status=CommentSectionModel.PublicationStatus.PENDING)
                    .select_related("user", "series")
                    .order_by("-created_at")
                ) if can_moderate_content else [],
                "pending_articles": list(
                    ArticleBlogModel.objects.filter(
                        publication_status=ArticleBlogModel.PublicationStatus.PENDING
                    )
                    .select_related("author")
                    .order_by("-id")
                ) if can_moderate_content else [],
                "health_alerts": health_alert_service.get_alerts(self.request.user) if can_manage_health_records else [],
                "health_alert_push_enabled": bool(
                    can_manage_health_records and settings.WEBPUSH_VAPID_PUBLIC_KEY and settings.WEBPUSH_VAPID_PRIVATE_KEY
                ),
                "health_alert_vapid_public_key": settings.WEBPUSH_VAPID_PUBLIC_KEY if can_manage_health_records else "",
                "health_alert_push_subscribed": (
                    MoodReminderSubscription.objects.filter(user=self.request.user).exists()
                    if can_manage_health_records
                    else False
                ),
            }
        )
        return context


class AdminCommentModerationView(AdminRequiredMixin, View):
    admin_permission_required = "moderate_content"
    def post(self, request):
        kind = request.POST.get("kind")
        object_id = request.POST.get("object_id")
        form = AdminCommentModerationForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("عملیات دیدگاه معتبر نیست."))
            return redirect("register:admin_notifications")

        action = form.cleaned_data["action"]
        response_text = (form.cleaned_data.get("response") or "").strip()
        if kind == "opinion":
            item = get_object_or_404(Comment, pk=object_id)
            if action in {"approve", "reject"}:
                item.is_active = action == "approve"
                item.publication_status = Comment.PublicationStatus.APPROVED if action == "approve" else Comment.PublicationStatus.REJECTED
            if response_text:
                item.admin_response = response_text
                item.responded_at = timezone.now()
            item.save(update_fields=["is_active", "publication_status", "admin_response", "responded_at"])
        elif kind == "comment":
            item = get_object_or_404(CommentSectionModel, pk=object_id)
            if action in {"approve", "reject"}:
                item.is_active = action == "approve"
                item.publication_status = CommentSectionModel.PublicationStatus.APPROVED if action == "approve" else CommentSectionModel.PublicationStatus.REJECTED
                item.save(update_fields=["is_active", "publication_status"])
            if response_text:
                Reply.objects.create(comment=item, user=request.user, text=response_text, is_active=True)
        else:
            messages.error(request, _("نوع دیدگاه معتبر نیست."))
            return redirect("register:admin_notifications")

        messages.success(request, _("عملیات دیدگاه با موفقیت ثبت شد."))
        return redirect("register:admin_notifications")


class AdminRoleSetView(AdminRequiredMixin, View):
    """Assign admin / coach / athlete in one atomic action."""

    admin_permission_required = "manage_access_groups"

    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id)
        form = AdminRoleSetForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("نقش انتخاب‌شده معتبر نیست."))
            return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")

        role = form.cleaned_data["role"]
        if target_user.pk == request.user.pk and role != User.Role.ADMIN:
            messages.error(request, _("امکان حذف نقش ادمین از حساب خودتان وجود ندارد."))
            return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")
        if (
            target_user.is_admin
            and role != User.Role.ADMIN
            and User.objects.filter(is_admin=True).exclude(pk=target_user.pk).count() == 0
        ):
            messages.error(request, _("حداقل یک ادمین باید در سیستم باقی بماند."))
            return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")
        if (
            target_user.is_superuser
            and role != User.Role.ADMIN
            and not User.objects.filter(is_admin=True, is_superuser=True, is_active=True)
            .exclude(pk=target_user.pk)
            .exists()
        ):
            messages.error(request, _("حداقل یک ادمین کامل و فعال باید در سیستم باقی بماند."))
            return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")

        was_coach = target_user.is_coach
        plan = form.cleaned_data.get("subscription_plan")
        if role == User.Role.COACH and not was_coach and plan is None:
            plan = coach_subscription_service.default_admin_grant_plan()
        if role == User.Role.COACH and not was_coach and plan is None:
            messages.error(request, _("برای اعطای نقش مربی، ابتدا یک بسته فعال تعریف کنید."))
            return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")

        with transaction.atomic():
            target_user.set_role(role)
            update_fields = ["is_admin", "is_coach", "is_superuser"]
            if role != User.Role.COACH and target_user.can_use_automatic_programming:
                target_user.can_use_automatic_programming = False
                update_fields.append("can_use_automatic_programming")
            target_user.save(update_fields=update_fields)
            if role == User.Role.COACH and not was_coach:
                coach_subscription_service.grant_free(
                    user=target_user,
                    plan=plan,
                    actor=request.user,
                    reason=form.cleaned_data.get("grant_reason") or "اعطای رایگان از طریق تغییر نقش توسط ادمین",
                )
            elif role != User.Role.COACH and was_coach:
                coach_subscription_service.revoke_active_subscriptions(target_user)
            if role != User.Role.COACH:
                User.objects.filter(coach=target_user).update(coach=None)
        messages.success(request, _("نقش کاربر با موفقیت تغییر کرد."))
        return redirect(f"{reverse('register:admin_search')}?query={target_user.fullname}")


class AdminCoachSubscriptionPlansView(AdminPageMixin, TemplateView):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_subscription_plans.html"
    active_section = "coach_subscription_plans"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["plans"] = CoachSubscriptionPlan.objects.all()
        return context


class AdminCoachSubscriptionPlanEditView(AdminRequiredMixin, View):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_subscription_plan_form.html"

    def _render(self, request, form, plan=None):
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "plan": plan,
                "active_section": "coach_subscription_plans",
                "portal_role": "admin",
                "is_coach_only": False,
            },
        )

    def get(self, request, pk=None):
        plan = get_object_or_404(CoachSubscriptionPlan, pk=pk) if pk else None
        return self._render(request, CoachSubscriptionPlanForm(instance=plan), plan)

    def post(self, request, pk=None):
        plan = get_object_or_404(CoachSubscriptionPlan, pk=pk) if pk else None
        form = CoachSubscriptionPlanForm(request.POST, instance=plan)
        if form.is_valid():
            saved = form.save()
            messages.success(request, _("تنظیمات بسته ذخیره شد."))
            return redirect("register:admin_coach_subscription_plans")
        return self._render(request, form, plan)


class AdminCoachSubscriptionGrantView(AdminRequiredMixin, View):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_subscription_grant.html"

    def _render(self, request, target_user, form):
        return render(
            request,
            self.template_name,
            {
                "target_user": target_user,
                "form": form,
                "active_section": "coach_subscription_plans",
                "portal_role": "admin",
                "is_coach_only": False,
            },
        )

    def get(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id)
        return self._render(request, target_user, CoachSubscriptionGrantForm())

    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id)
        form = CoachSubscriptionGrantForm(request.POST)
        if form.is_valid():
            coach_subscription_service.grant_free(
                user=target_user,
                plan=form.cleaned_data["plan"],
                actor=request.user,
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, _("دسترسی مربی به‌صورت رایگان و زمان‌دار فعال شد."))
            return redirect("register:admin_user_hub", user_id=target_user.pk)
        return self._render(request, target_user, form)


class AdminCoachApplicationsView(AdminPageMixin, TemplateView):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/coach_applications.html"
    active_section = "coach_applications"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        status = (self.request.GET.get("status") or "").strip()
        queryset = coach_application_service.get_all_queryset()
        if status in CoachApplication.Status.values:
            queryset = queryset.filter(status=status)
        context.update(
            {
                "applications": list(queryset),
                "pending_count": coach_application_service.pending_count(),
                "active_status": status,
                "status_choices": CoachApplication.Status.choices,
                "review_form": AdminCoachApplicationReviewForm(),
            }
        )
        return context


class AdminCoachApplicationReviewView(AdminRequiredMixin, View):
    admin_permission_required = "manage_coaches"
    def post(self, request, pk):
        application = get_object_or_404(CoachApplication, pk=pk)
        form = AdminCoachApplicationReviewForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("اطلاعات بررسی معتبر نیست."))
            return redirect("register:admin_coach_applications")
        if form.cleaned_data["action"] == "approve":
            coach_application_service.approve(application=application, actor=request.user)
            messages.success(request, _("درخواست مربی شدن تایید شد."))
        else:
            coach_application_service.reject(
                application=application,
                actor=request.user,
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, _("درخواست رد شد و دلیل برای کاربر ارسال گردید."))
        return redirect("register:admin_coach_applications")


class AdminExerciseSuggestionsView(AdminPageMixin, TemplateView):
    admin_permission_required = "manage_coaches"
    template_name = "admin_portal/exercise_suggestions.html"
    active_section = "exercise_suggestions"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        status = (self.request.GET.get("status") or "").strip()
        queryset = exercise_suggestion_service.get_all_queryset()
        if status in ExerciseSuggestion.Status.values:
            queryset = queryset.filter(status=status)
        context.update(
            {
                "suggestions": list(queryset),
                "pending_count": exercise_suggestion_service.pending_count(),
                "active_status": status,
                "status_choices": ExerciseSuggestion.Status.choices,
                "review_form": AdminExerciseSuggestionReviewForm(),
            }
        )
        return context


class AdminExerciseSuggestionReviewView(AdminRequiredMixin, View):
    admin_permission_required = "manage_coaches"
    def post(self, request, pk):
        suggestion = get_object_or_404(ExerciseSuggestion, pk=pk)
        form = AdminExerciseSuggestionReviewForm(request.POST)
        if not form.is_valid():
            messages.error(request, _("اطلاعات بررسی معتبر نیست."))
            return redirect("register:admin_exercise_suggestions")
        if form.cleaned_data["action"] == "approve":
            exercise_suggestion_service.approve(suggestion=suggestion, actor=request.user)
            messages.success(request, _("پیشنهاد حرکت تایید شد."))
        else:
            exercise_suggestion_service.reject(
                suggestion=suggestion,
                actor=request.user,
                reason=form.cleaned_data["reason"],
            )
            messages.success(request, _("پیشنهاد رد شد و دلیل برای مربی ارسال گردید."))
        return redirect("register:admin_exercise_suggestions")


class AdminAnalyticsView(AdminPageMixin, TemplateView):
    """Site-wide people and financial analytics for the administrator."""

    admin_permission_required = "view_analytics"
    template_name = "admin_portal/analytics.html"
    active_section = "analytics"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        finance_date_error = ""
        try:
            financial_analytics = AdminFinancialAnalyticsService.dashboard_data(
                self.request.GET.get("from_date"),
                self.request.GET.get("to_date"),
            )
        except ValueError as exc:
            finance_date_error = str(exc)
            financial_analytics = AdminFinancialAnalyticsService.dashboard_data()
        athletes = User.objects.filter(is_admin=False, is_coach=False, is_active=True)
        coaches = User.objects.filter(is_coach=True, is_active=True)
        coach_rows = list(
            coaches.annotate(athlete_count=Count("athletes")).order_by("-athlete_count", "fullname")
        )
        max_athletes = max((coach.athlete_count for coach in coach_rows), default=0) or 1
        for coach in coach_rows:
            coach.bar_percent = round(coach.athlete_count * 100 / max_athletes, 1)
        context.update(
            {
                "total_athletes": athletes.count(),
                "total_coaches": coaches.count(),
                "total_admins": User.objects.filter(is_admin=True, is_active=True).count(),
                "assigned_athletes": athletes.filter(coach__isnull=False).count(),
                "unassigned_athletes": athletes.filter(coach__isnull=True).count(),
                "total_measurements": BodyCircumferenceMeasurement.objects.count(),
                "total_caliper": CaliperMeasurement.objects.count(),
                "coach_rows": coach_rows,
                "financial_analytics": financial_analytics,
                "finance_date_error": finance_date_error,
                "athlete_rows": list(
                    athletes.select_related("coach").order_by("-id")[:50]
                ),
            }
        )
        return context


class CoachDashboardView(CoachPortalRequiredMixin, TemplateView):
    coach_capability_required = "coach_view_assigned_athletes"
    template_name = "account/coach-dashboard.html"

    def post(self, request, *args, **kwargs):
        form = DailyMoodForm(request.POST)
        if form.is_valid():
            mood_service.save_entry(request.user, form.cleaned_data)
            messages.success(request, _("روحیات و ضربان قلب شما با موفقیت ثبت شد."))
            return redirect("register:coach_dashboard")
        return self.render_to_response(self.get_context_data(coach_mood_form=form))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        roster = coach_roster_queryset(self.request.user)
        athletes = list(roster.order_by("fullname")[:12])
        can_view_measurements = self.request.user.has_coach_capability("coach_view_health_records")
        if can_view_measurements and athletes:
            latest_by_user = {}
            for assessment in SomatotypeAssessment.objects.filter(
                user_id__in=[athlete.pk for athlete in athletes]
            ).order_by("user_id", "-measured_on", "-pk"):
                latest_by_user.setdefault(assessment.user_id, assessment)
            for athlete in athletes:
                athlete.latest_somatotype_assessment = latest_by_user.get(athlete.pk)
        mood_entry, heart_rate_entry = mood_service.get_entry_bundle(self.request.user)
        context.update(
            {
                "athletes": athletes,
                "can_view_athlete_measurements": can_view_measurements,
                "athlete_count": roster.count(),
                "active_section": "coach_dashboard",
                "is_coach_only": True,
                "portal_role": "coach",
                "pending_requests": CoachRequest.objects.filter(
                    user__coach=self.request.user,
                    status=CoachRequest.Status.PENDING,
                ).count(),
                "pending_request_items": list(
                    CoachRequest.objects.filter(
                        user__coach=self.request.user,
                        status=CoachRequest.Status.PENDING,
                    )
                    .select_related("user")
                    .prefetch_related("available_equipment")
                    .order_by("created_at")[:8]
                ),
                "suggestion_count": ExerciseSuggestion.objects.filter(
                    requested_by=self.request.user
                ).count(),
                "health_alerts": health_alert_service.get_alerts(
                    self.request.user,
                    unreviewed_only=True,
                ),
                "coach_health_alerts_enabled": health_alert_service.is_enabled_for_coach(self.request.user),
                "health_alert_push_enabled": bool(
                    settings.WEBPUSH_VAPID_PUBLIC_KEY and settings.WEBPUSH_VAPID_PRIVATE_KEY
                ),
                "health_alert_vapid_public_key": settings.WEBPUSH_VAPID_PUBLIC_KEY,
                "health_alert_push_subscribed": MoodReminderSubscription.objects.filter(
                    user=self.request.user
                ).exists(),
                "coach_mood_form": kwargs.get(
                    "coach_mood_form",
                    DailyMoodForm(initial=mood_service.get_form_initial(mood_entry, heart_rate_entry)),
                ),
                "coach_mood_chart_data": mood_service.get_chart_data(self.request.user),
                "coach_mood_entries": mood_service.get_entries(self.request.user),
                "coach_heart_rate_entries": mood_service.get_heart_rate_entries(self.request.user),
                "coach_paid_orders": UserSelector.get_paid_orders(self.request.user),
            }
        )
        return context


class CoachAthleteCreateView(CoachPortalRequiredMixin, View):
    coach_capability_required = "coach_manage_athletes"
    template_name = "admin_portal/coach_athlete_create.html"

    def _render(self, request, form):
        return render(
            request,
            self.template_name,
            {
                "form": form,
                "page_title": _("افزودن ورزشکار"),
                "portal_page_title": _("افزودن ورزشکار"),
                "active_section": "coach_dashboard",
                "portal_role": "coach",
                "is_coach_only": True,
            },
        )

    def get(self, request, *args, **kwargs):
        return self._render(request, CoachAthleteCreateForm())

    def post(self, request, *args, **kwargs):
        form = CoachAthleteCreateForm(request.POST)
        if form.is_valid():
            athlete = admin_portal_service.create_coach_athlete(form=form, coach=request.user)
            messages.success(request, _("ورزشکار با موفقیت به فهرست شاگردان شما اضافه شد."))
            return redirect("register:admin_user_hub", user_id=athlete.pk)
        return self._render(request, form)


class CoachHealthAlertSettingsView(CoachPortalRequiredMixin, View):
    coach_capability_required = "coach_manage_health_alerts"

    def post(self, request, *args, **kwargs):
        enabled = request.POST.get("enabled") == "true"
        health_alert_service.set_coach_enabled(request.user, enabled)
        messages.success(
            request,
            _("اعلان تغییرات شاگردان فعال شد.") if enabled else _("اعلان تغییرات شاگردان غیرفعال شد."),
        )
        return redirect("register:coach_dashboard")


class HealthAlertReviewView(StaffRequiredMixin, View):
    admin_permission_required = "manage_health_records"
    coach_capability_required = "coach_manage_health_alerts"
    allow_coach_fallback = False
    def post(self, request, pk, *args, **kwargs):
        queryset = AthleteHealthAlert.objects.filter(pk=pk, recipient=request.user)
        coach_mode = getattr(request, "portal_access_mode", None) == "coach"
        if coach_mode:
            queryset = queryset.filter(athlete__coach=request.user)
        updated = queryset.update(reviewed_at=timezone.now())
        if updated:
            messages.success(request, _("اعلان به‌عنوان بررسی‌شده ثبت شد."))
        next_url = request.POST.get("next", "")
        if url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(next_url)
        destination = "register:coach_dashboard" if coach_mode else "register:admin_notifications"
        return redirect(destination)


class CoachProfileView(CoachPortalRequiredMixin, View):
    template_name = "account/coach-profile.html"

    def get(self, request, *args, **kwargs):
        context = _coach_resume_editor_context(request.user, request=request)
        return render(
            request,
            self.template_name,
            context,
        )

    def post(self, request, *args, **kwargs):
        profile, _created = CoachResumeProfile.objects.get_or_create(user=request.user)
        form = CoachProfileForm(request.POST, request.FILES, instance=request.user)
        resume_form = CoachResumeProfileForm(request.POST, instance=profile)
        entry_formset = CoachResumeEntryFormSet(request.POST, instance=profile)
        forms_valid = form.is_valid()
        forms_valid = resume_form.is_valid() and forms_valid
        forms_valid = entry_formset.is_valid() and forms_valid
        if forms_valid:
            with transaction.atomic():
                form.save()
                resume_form.save()
                entry_formset.save()
            messages.success(request, _("پروفایل مربی به‌روزرسانی شد."))
            return redirect("register:coach_profile")
        context = _coach_resume_editor_context(
            request.user,
            request=request,
            user_form=form,
            resume_form=resume_form,
            entry_formset=entry_formset,
        )
        return render(
            request,
            self.template_name,
            context,
        )


class CoachExerciseSuggestionsView(CoachPortalRequiredMixin, View):
    template_name = "account/coach-exercise-suggestions.html"

    def _context(self, form=None):
        return {
            "form": form or ExerciseSuggestionForm(),
            "suggestions": list(exercise_suggestion_service.get_for_coach(self.request.user)),
            "active_section": "coach_suggestions",
            "is_coach_only": True,
            "portal_role": "coach",
        }

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, self._context())

    def post(self, request, *args, **kwargs):
        form = ExerciseSuggestionForm(request.POST, request.FILES)
        if form.is_valid():
            exercise_suggestion_service.submit(coach=request.user, form=form)
            messages.success(request, _("پیشنهاد حرکت برای ادمین ارسال شد."))
            return redirect("register:coach_exercise_suggestions")
        return render(request, self.template_name, self._context(form=form))


class CoachBlogPostsView(CoachPortalRequiredMixin, View):
    """Coach-authored blog posts; new submissions wait for admin approval."""

    template_name = "account/coach-blog.html"

    def _context(self, form=None):
        return {
            "form": form or CoachBlogPostForm(),
            "posts": list(
                ArticleBlogModel.objects.filter(author=self.request.user).order_by("-id")[:50]
            ),
            "active_section": "coach_blog",
            "is_coach_only": True,
            "portal_role": "coach",
        }

    def get(self, request, *args, **kwargs):
        return render(request, self.template_name, self._context())

    def post(self, request, *args, **kwargs):
        form = CoachBlogPostForm(request.POST, request.FILES)
        if form.is_valid():
            article = form.save(commit=False)
            article.author = request.user
            article.publication_status = ArticleBlogModel.PublicationStatus.PENDING
            article.author_description = request.user.biography or ""
            article.save()
            invalidate_blog_caches()
            messages.success(
                request,
                _("پست شما ثبت شد و پس از تایید ادمین در بلاگ سایت منتشر می‌شود."),
            )
            return redirect("register:coach_blog")
        return render(request, self.template_name, self._context(form=form))


class AdminArticleModerationView(AdminRequiredMixin, View):
    """Approve or reject coach-authored blog posts before publication."""

    admin_permission_required = "moderate_content"

    def post(self, request, pk):
        article = get_object_or_404(ArticleBlogModel, pk=pk)
        action = (request.POST.get("action") or "").strip()
        if action not in {"approve", "reject"}:
            messages.error(request, _("عملیات انتخاب‌شده معتبر نیست."))
            return redirect("register:admin_notifications")
        reason = (request.POST.get("reason") or "").strip()
        article.publication_status = (
            ArticleBlogModel.PublicationStatus.APPROVED
            if action == "approve"
            else ArticleBlogModel.PublicationStatus.REJECTED
        )
        article.save(update_fields=["publication_status"])
        invalidate_blog_caches()
        if article.author_id and not article.author.is_admin:
            if action == "approve":
                message_text = _("پست بلاگ «{title}» شما تایید و در سایت منتشر شد.").format(
                    title=article.title
                )
            else:
                message_text = _("پست بلاگ «{title}» شما رد شد.").format(title=article.title)
                if reason:
                    message_text = f"{message_text} {_('دلیل:')} {reason}"
            NotificationService().notify_athlete_news(
                article.author,
                title=str(_("نتیجه بررسی پست بلاگ")),
                message=str(message_text),
            )
        messages.success(
            request,
            _("پست بلاگ تایید و منتشر شد.")
            if action == "approve"
            else _("پست بلاگ رد شد."),
        )
        return redirect("register:admin_notifications")
