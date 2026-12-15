"""Coach-only HTTP adapters for the coach portal.

The adapters own coach routes, chrome and authorization mode. Shared domain
operations remain in their existing services; page data and mutations are
delegated to the corresponding portal handler where the behavior is identical.
"""

from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect
from django.urls import resolve, reverse
from django.utils.translation import gettext_lazy as _
from django.views import View
from django.shortcuts import render

from account import portal_mixins
from account.admin_portal import gym_views, views as admin_views
from account.profile import views as profile_views
from account.services.coach_subscription_service import CoachSubscriptionService

coach_subscription_service = CoachSubscriptionService()


class CoachPortalPageMixin:
    """Select the coach authorization scope and coach-only redirect targets."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        if not request.user.is_coach:
            if request.user.is_admin:
                return redirect("register:admin_search")
            return redirect("register:profile")

        feature = getattr(self, "subscription_feature_required", None)
        if feature and not coach_subscription_service.has_feature(request.user, feature):
            messages.warning(request, _("دسترسی این بخش با بسته فعلی شما فعال نیست. برای تمدید یا ارتقای پنل اقدام کنید."))
            return redirect("register:coach_subscription_renewal")

        request.portal_access_mode = "coach"
        response = super().dispatch(request, *args, **kwargs)
        location = response.get("Location")
        if response.status_code not in {301, 302, 303, 307, 308} or not location:
            return response

        parsed = urlsplit(location)
        try:
            match = resolve(parsed.path)
        except Exception:
            return response
        alias = portal_mixins.COACH_ROUTE_ALIASES.get(match.url_name)
        if alias is None:
            return response

        route_name, required_kwargs = alias
        route_kwargs = {
            name: match.kwargs[name]
            for name in required_kwargs
            if name in match.kwargs
        }
        new_path = reverse(f"register:{route_name}", kwargs=route_kwargs or None)
        response["Location"] = f"{new_path}{'?' + parsed.query if parsed.query else ''}"
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["coach_subscription"] = coach_subscription_service.get_active_subscription(self.request.user)
        context["coach_active_subscription"] = context["coach_subscription"] is not None
        context["coach_feature_flags"] = {
            feature: coach_subscription_service.has_feature(self.request.user, feature)
            for feature in coach_subscription_service.FEATURE_KEYS
        }
        return context


class CoachDashboardView(CoachPortalPageMixin, admin_views.CoachDashboardView):
    template_name = "coach_portal/dashboard.html"


class CoachSubscriptionRenewalView(LoginRequiredMixin, CoachPortalPageMixin, View):
    def get(self, request, *args, **kwargs):
        current_subscription = coach_subscription_service.get_active_subscription(request.user)
        return render(
            request,
            "coach_portal/subscription.html",
            {
                "active_section": "subscription",
                "portal_role": "coach",
                "coach_subscription": current_subscription,
                "displayed_subscription": current_subscription or request.user.coach_subscriptions.first(),
                "plans": list(coach_subscription_service.active_plans()),
            },
        )


class CoachAthleteCreateView(CoachPortalPageMixin, admin_views.CoachAthleteCreateView):
    template_name = "coach_portal/athlete_create.html"


class CoachHealthAlertSettingsView(CoachPortalPageMixin, admin_views.CoachHealthAlertSettingsView):
    pass


class CoachProfileView(CoachPortalPageMixin, admin_views.CoachProfileView):
    template_name = "coach_portal/profile.html"


class CoachExerciseSuggestionsView(CoachPortalPageMixin, admin_views.CoachExerciseSuggestionsView):
    template_name = "coach_portal/exercise_suggestions.html"
    subscription_feature_required = "movement_suggestions"


class CoachBlogPostsView(CoachPortalPageMixin, admin_views.CoachBlogPostsView):
    template_name = "coach_portal/blog.html"
    subscription_feature_required = "blog"


class CoachPasswordChangeView(CoachPortalPageMixin, admin_views.AdminPasswordChangeView):
    template_name = "coach_portal/change_password.html"


class CoachSelfAnalysisView(CoachPortalPageMixin, profile_views.ProfileAnalysisView):
    template_name = "coach_portal/self_analysis.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "is_coach_only": True,
                "portal_role": "coach",
                "active_section": "coach_analysis",
            }
        )
        return context


class CoachAthleteSearchView(CoachPortalPageMixin, admin_views.AdminSearchView):
    template_name = "coach_portal/search.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "can_add_athletes": self.request.user.has_coach_capability("coach_manage_athletes"),
                "can_view_athlete_health": self.request.user.has_coach_capability("coach_view_health_records"),
                "can_manage_athlete_programs": self.request.user.has_coach_capability("coach_manage_programs"),
            }
        )
        return context


class CoachAthleteHubView(CoachPortalPageMixin, admin_views.AdminUserHubView):
    template_name = "coach_portal/user_hub.html"


class CoachAthletePersonalInfoView(CoachPortalPageMixin, admin_views.AdminPersonalInfoView):
    template_name = "coach_portal/personal_info.html"


class CoachAthleteHealthView(CoachPortalPageMixin, admin_views.AdminHealthRecordView):
    template_name = "coach_portal/health_details.html"


class CoachAthleteHealthDeleteView(CoachPortalPageMixin, admin_views.AdminHealthRecordDeleteView):
    pass


class CoachAthleteHealthAudioView(CoachPortalPageMixin, admin_views.AdminHealthRecordAudioView):
    pass


class CoachAthleteCircumferenceView(CoachPortalPageMixin, admin_views.AdminCircumferenceView):
    template_name = "coach_portal/circumference.html"


class CoachAthleteCircumferenceEditView(CoachPortalPageMixin, admin_views.AdminCircumferenceEditView):
    template_name = "coach_portal/circumference.html"


class CoachAthleteCaliperView(CoachPortalPageMixin, admin_views.AdminCaliperView):
    template_name = "coach_portal/caliper.html"


class CoachAthleteCaliperEditView(CoachPortalPageMixin, admin_views.AdminCaliperEditView):
    template_name = "coach_portal/caliper.html"


class CoachAthleteMeasurementHistoryView(CoachPortalPageMixin, admin_views.AdminMeasurementHistoryView):
    template_name = "coach_portal/measurement_history.html"


class CoachAthleteAnalysisView(CoachPortalPageMixin, admin_views.AdminUserAnalysisView):
    template_name = "coach_portal/analysis.html"


class CoachAthleteNutritionView(CoachPortalPageMixin, admin_views.AdminNutritionPlanView):
    template_name = "coach_portal/nutrition_planner.html"
    subscription_feature_required = "auto_nutrition"


class CoachNutritionPlannerSearchView(CoachPortalPageMixin, admin_views.NutritionPlannerSearchView):
    template_name = "coach_portal/nutrition_planner_search.html"
    subscription_feature_required = "auto_nutrition"


class CoachNutritionPlannerUserSearchView(CoachPortalPageMixin, admin_views.NutritionPlannerUserSearchView):
    subscription_feature_required = "auto_nutrition"


class CoachAthleteSomatotypeView(CoachPortalPageMixin, admin_views.AdminSomatotypeAssessmentView):
    template_name = "coach_portal/somatotype_assessment.html"


class CoachAthleteUploadView(CoachPortalPageMixin, admin_views.AdminUploadView):
    template_name = "coach_portal/upload.html"
    hide_admin_chrome = False


class CoachAthleteFilesView(CoachPortalPageMixin, admin_views.AdminUserFilesView):
    template_name = "coach_portal/user_files.html"


class CoachAthleteFileDeleteView(CoachPortalPageMixin, admin_views.AdminUserFileDeleteView):
    pass


class CoachAthleteRequestsReadView(CoachPortalPageMixin, admin_views.AdminUserCoachRequestsReadView):
    pass


class CoachAthleteRequestDeleteView(CoachPortalPageMixin, admin_views.AdminUserCoachRequestDeleteView):
    pass


class CoachRequestMarkHandledView(CoachPortalPageMixin, admin_views.CoachRequestMarkHandledView):
    pass


class CoachTrainingRecommendationsView(CoachPortalPageMixin, admin_views.TrainingRecommendationQueueView):
    template_name = "coach_portal/training_recommendations.html"
    allow_coach_fallback = False


class CoachTrainingRecommendationReviewView(CoachPortalPageMixin, admin_views.TrainingRecommendationReviewView):
    allow_coach_fallback = False


class CoachAutomaticProgrammingView(CoachPortalPageMixin, gym_views.AutomaticProgrammingView):
    template_name = "coach_portal/gym/automatic_programming.html"
    allow_coach_fallback = False
    subscription_feature_required = "auto_workout"


class CoachProgramTemplateListView(CoachPortalPageMixin, gym_views.ProgramTemplateListView):
    template_name = "coach_portal/gym/program_templates.html"
    allow_coach_fallback = False
    subscription_feature_required = "auto_workout"


class CoachProgramTemplateFormView(CoachPortalPageMixin, gym_views.ProgramTemplateFormView):
    template_name = "coach_portal/gym/program_template_form.html"
    allow_coach_fallback = False
    subscription_feature_required = "auto_workout"


class CoachAthleteProgramListView(CoachPortalPageMixin, gym_views.AdminProgramListView):
    template_name = "coach_portal/gym/program_list.html"
    allow_coach_fallback = False


class CoachAthleteProgramFormView(CoachPortalPageMixin, gym_views.AdminProgramFormView):
    template_name = "coach_portal/gym/program_form.html"
    allow_coach_fallback = False


class CoachAthleteProgramCopyView(CoachPortalPageMixin, gym_views.AdminProgramCopyView):
    allow_coach_fallback = False


class CoachAthleteProgramDeleteView(CoachPortalPageMixin, gym_views.AdminProgramDeleteView):
    allow_coach_fallback = False


class CoachAthleteProgramPdfView(CoachPortalPageMixin, gym_views.AdminProgramPdfView):
    allow_coach_fallback = False


class CoachHealthAlertReviewView(CoachPortalPageMixin, admin_views.HealthAlertReviewView):
    pass


__all__ = [
    "CoachAthleteAnalysisView",
    "CoachAthleteCaliperView",
    "CoachAthleteCaliperEditView",
    "CoachAthleteCircumferenceView",
    "CoachAthleteCircumferenceEditView",
    "CoachAthleteFileDeleteView",
    "CoachAthleteFilesView",
    "CoachAthleteHealthAudioView",
    "CoachAthleteHealthDeleteView",
    "CoachAthleteHealthView",
    "CoachAthleteHubView",
    "CoachAthleteMeasurementHistoryView",
    "CoachAthleteNutritionView",
    "CoachAthletePersonalInfoView",
    "CoachAthleteProgramCopyView",
    "CoachAthleteProgramDeleteView",
    "CoachAthleteProgramFormView",
    "CoachAthleteProgramListView",
    "CoachAthleteProgramPdfView",
    "CoachAthleteRequestDeleteView",
    "CoachAthleteRequestsReadView",
    "CoachAthleteSearchView",
    "CoachAthleteSomatotypeView",
    "CoachAthleteUploadView",
    "CoachAutomaticProgrammingView",
    "CoachBlogPostsView",
    "CoachDashboardView",
    "CoachExerciseSuggestionsView",
    "CoachHealthAlertReviewView",
    "CoachHealthAlertSettingsView",
    "CoachPasswordChangeView",
    "CoachProfileView",
    "CoachProgramTemplateFormView",
    "CoachProgramTemplateListView",
    "CoachRequestMarkHandledView",
    "CoachSelfAnalysisView",
    "CoachTrainingRecommendationReviewView",
    "CoachTrainingRecommendationsView",
]
