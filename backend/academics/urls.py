from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import AcademicTaskViewSet, AssignableUsersView

router = DefaultRouter()
router.register(r'tasks', AcademicTaskViewSet, basename='academic-task')

urlpatterns = [
    path('assignable-users/', AssignableUsersView.as_view(), name='academic-task-assignable-users'),
    path('', include(router.urls)),
]
