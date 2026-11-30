from django.urls import path

from . import views


urlpatterns = [
    path("coach/", views.CoachDashboardView.as_view(), name="coach_dashboard"),
    path("coach/athletes/add/", views.CoachAthleteCreateView.as_view(), name="coach_athlete_add"),
    path("coach/health-alerts/settings/", views.CoachHealthAlertSettingsView.as_view(), name="coach_health_alert_settings"),
    path("coach/profile/", views.CoachProfileView.as_view(), name="coach_profile"),
    path("coach/exercise-suggestions/", views.CoachExerciseSuggestionsView.as_view(), name="coach_exercise_suggestions"),
    path("coach/blog/", views.CoachBlogPostsView.as_view(), name="coach_blog"),
]
