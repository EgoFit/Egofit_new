"""Stable view imports for coach routes.

The implementations remain in the legacy shared portal view module for now;
coach URL ownership and imports live here so future coach features can move
without changing public route names.
"""

from account.admin_portal.views import (
    CoachAthleteCreateView,
    CoachBlogPostsView,
    CoachDashboardView,
    CoachExerciseSuggestionsView,
    CoachHealthAlertSettingsView,
    CoachProfileView,
)

__all__ = [
    "CoachAthleteCreateView",
    "CoachBlogPostsView",
    "CoachDashboardView",
    "CoachExerciseSuggestionsView",
    "CoachHealthAlertSettingsView",
    "CoachProfileView",
]
