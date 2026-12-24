"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/auth/', include('users.urls')),
    path('api/forms/', include('forms_builder.urls')),
    path('api/integrations/', include('integrations.urls')),
    path('api/notifications/', include('notifications.urls')),
    path('api/hrms/', include('hrms.urls')),
    path('api/payroll/', include('payroll.urls')),
    path('api/leaves/', include('leaves.urls')),
    path('api/finance/', include('finance.urls')),
    path('api/crm/', include('crm.urls')),
    path('api/telephony/', include('telephony.urls')),
    path('api/academics/', include('academics.urls')),
    path('api/enrollment/', include('enrollment.urls')),
    path('api/', include('core.urls')),
]

from core.media_views import safe_media_serve
from django.urls import re_path

urlpatterns += [
    re_path(r'^api/media/(?P<path>.*)$', safe_media_serve, {'document_root': settings.MEDIA_ROOT}),
    re_path(r'^media/(?P<path>.*)$', safe_media_serve, {'document_root': settings.MEDIA_ROOT}),
]

# Global HTTP Error Handlers (VA-005 Remediation)
handler400 = 'core.error_views.custom_bad_request_view'
handler403 = 'core.error_views.custom_permission_denied_view'
handler404 = 'core.error_views.custom_page_not_found_view'
handler500 = 'core.error_views.custom_server_error_view'
