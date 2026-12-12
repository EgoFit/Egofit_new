from django.urls import path , include
from . import settings
from .error_views import custom_bad_request, custom_page_not_found, custom_permission_denied, custom_server_error
from .media_views import ResilientMediaView, private_coach_resume_not_found
from account.admin_site import full_admin_site

urlpatterns = [
    path('api/v1/', include('api.urls')),
    path('Mpannel/', full_admin_site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
    path('media-files/<path:path>', ResilientMediaView.as_view(), name='resilient-media'),
    path(f'{settings.MEDIA_URL.lstrip("/")}coach_applications/resumes/<path:path>', private_coach_resume_not_found, name='private-coach-resume-media-block'),
    path(f'{settings.MEDIA_URL.lstrip("/")}coach-resumes/<path:path>', private_coach_resume_not_found, name='private-coach-resume-upload-media-block'),
    path('', include('home.urls')),
    path('accounts/', include('account.urls')),
    path('accounts/', include(('account.urls', 'account'), namespace='account')),
    path('cart/', include('cart.urls')),

]
if settings.DEBUG:
    urlpatterns.append(
        path(
            f'{settings.MEDIA_URL.lstrip("/")}<path:path>',
            ResilientMediaView.as_view(),
            name='debug-media',
        )
    )

handler404 = custom_page_not_found
handler400 = custom_bad_request
handler403 = custom_permission_denied
handler500 = custom_server_error
