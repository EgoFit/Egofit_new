from account.services.ai_workout_service import AIWorkoutService
from api.decorators import api_auth_required, api_endpoint, api_methods
from api.responses import ok


@api_endpoint
@api_methods("GET")
@api_auth_required
def workout_insights(request):
    return ok({"analysis": AIWorkoutService().analyze(request.user)})
