from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import EnrollmentSettingsView, EnrollmentStaffSearchView, EnrollmentWorkflowViewSet

router = DefaultRouter()
router.register(r'workflows', EnrollmentWorkflowViewSet, basename='enrollment-workflow')

urlpatterns = [
    path('settings/', EnrollmentSettingsView.as_view(), name='enrollment-settings'),
    path('staff/', EnrollmentStaffSearchView.as_view(), name='enrollment-staff-search'),
    path('', include(router.urls)),
]
