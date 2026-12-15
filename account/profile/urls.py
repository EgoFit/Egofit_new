from django.urls import path

from . import views
from . import mood_reminder_views
from . import health_alert_views
from . import psych_test_views

urlpatterns = [
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path("profile/mood/", views.ProfileMoodView.as_view(), name="profile_mood"),
    path("profile/psych-tests/", psych_test_views.PsychTestsView.as_view(), name="profile_psych_tests"),
    path(
        "profile/psych-tests/<slug:test_key>/",
        psych_test_views.PsychTestTakeView.as_view(),
        name="profile_psych_test_take",
    ),
    path(
        "profile/psych-tests/<slug:test_key>/dismiss/",
        psych_test_views.PsychTestDismissView.as_view(),
        name="profile_psych_test_dismiss",
    ),
    path("profile/mood/reminder/", mood_reminder_views.mood_reminder_api, name="mood_reminder_api"),
    path("profile/mood-reminder-sw.js", mood_reminder_views.mood_reminder_service_worker, name="mood_reminder_service_worker"),
    path("health-alerts/push/", health_alert_views.health_alert_push_api, name="health_alert_push_api"),
    path("health-alerts-sw.js", health_alert_views.health_alert_service_worker, name="health_alert_service_worker"),
    path("profile/analysis/", views.ProfileAnalysisView.as_view(), name="profile_analysis"),
    path("profile/nutrition-preferences/", views.NutritionPreferencesView.as_view(), name="profile_nutrition_preferences"),
    path("profile/training-preferences/", views.AthleteTrainingProfileView.as_view(), name="profile_training_preferences"),
    path("profile_courses/", views.ProfileCoursesView.as_view(), name="profile_course"),
    path("profile/coach/", views.ProfileCoachView.as_view(), name="profile_coach"),
    path(
        "profile/coach-application/",
        views.ProfileCoachApplicationView.as_view(),
        name="profile_coach_application",
    ),
    path("coach/subscription/checkout/", views.CoachSubscriptionCheckoutView.as_view(), name="coach_subscription_checkout"),
    path("coach/subscription/verify/", views.CoachSubscriptionVerifyView.as_view(), name="coach_subscription_verify"),
    path("profile_financial/", views.ProfileFinancialView.as_view(), name="profile_financial"),
    path("profile_comments/", views.ProfileCommentsView.as_view(), name="profile_comments"),
    path("profile_notifications/", views.ProfileNotificationsView.as_view(), name="profile_notifications"),
    path("profile_useredit/", views.edit_user_profile, name="profile_useredit"),
    path("profile/metric/<slug:metric>/", views.ProfileMetricEditView.as_view(), name="profile_metric_edit"),
    path("profile/weight/", views.ProfileMetricEditView.as_view(), {"metric": "weight"}, name="profile_weight_edit"),
    path("profile/height/", views.ProfileMetricEditView.as_view(), {"metric": "height"}, name="profile_height_edit"),
    path("profile/birth-date/", views.ProfileMetricEditView.as_view(), {"metric": "birth_date"}, name="profile_birth_date_edit"),
    path("profile/blood-group/", views.ProfileMetricEditView.as_view(), {"metric": "blood_group"}, name="profile_blood_group_edit"),
    path("add_course/<int:series_id>/", views.AddCourseToProfileView.as_view(), name="add_course_to_profile"),
]
