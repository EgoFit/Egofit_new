from django.urls import path

from api.v1.ai import views

urlpatterns = [
    path("ai/workout-insights/", views.workout_insights, name="ai_workout_insights"),
]
