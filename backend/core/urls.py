
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ProgramViewSet, SubProgramViewSet, CourseViewSet, 
    BatchViewSet, StudentViewSet, TransactionViewSet, DocumentViewSet,
    SyllabusPartViewSet, ClassSessionViewSet, AttendanceViewSet, BatchResourceViewSet,
    ExamViewSet, ExamResultViewSet, QuestionViewSet, DashboardStatsView, AnalyticsDetailView,
    StudentSubmissionViewSet, CalendarEventsView, StudentTeacherHandoverViewSet
)
from .bulk_views import BulkUploadView
from .views import AppConfigView
from .views_app_icon import AppIconScheduleViewSet
from .views_call_analytics import MentorCallAnalyticsView, MentorCallListView, MentorPendingStudentsView

router = DefaultRouter()
router.register(r'programs', ProgramViewSet, basename='core-program')
router.register(r'sub-programs', SubProgramViewSet, basename='core-subprogram')
router.register(r'courses', CourseViewSet, basename='core-course')
router.register(r'batches', BatchViewSet, basename='core-batch')
router.register(r'students', StudentViewSet, basename='core-student')
router.register(r'transactions', TransactionViewSet, basename='core-transaction')
router.register(r'documents', DocumentViewSet, basename='core-document')
router.register(r'syllabus-parts', SyllabusPartViewSet, basename='core-syllabus')
router.register(r'class-sessions', ClassSessionViewSet, basename='core-session')
router.register(r'attendances', AttendanceViewSet, basename='core-attendance')
router.register(r'batch-resources', BatchResourceViewSet, basename='core-resource')
router.register(r'exams', ExamViewSet, basename='core-exam')
router.register(r'exam-results', ExamResultViewSet, basename='core-result')
router.register(r'questions', QuestionViewSet, basename='core-question')
router.register(r'student-submissions', StudentSubmissionViewSet, basename='core-submission')
router.register(r'teacher-handovers', StudentTeacherHandoverViewSet, basename='core-teacher-handover')
router.register(r'app-icon-schedules', AppIconScheduleViewSet, basename='core-app-icon-schedule')


urlpatterns = [
    path('', include(router.urls)),
    path('dashboard-stats/', DashboardStatsView.as_view(), name='dashboard-stats'),
    path('analytics-details/', AnalyticsDetailView.as_view(), name='analytics-details'),
    path('calendar-events/', CalendarEventsView.as_view(), name='calendar-events'),
    path('bulk/upload-students/', BulkUploadView.as_view(), name='bulk-upload-students'),
    path('mentor-call-analytics/', MentorCallAnalyticsView.as_view(), name='mentor-call-analytics'),
    path('mentor-call-analytics/calls/', MentorCallListView.as_view(), name='mentor-call-analytics-calls'),
    path('mentor-call-analytics/pending-students/', MentorPendingStudentsView.as_view(),
         name='mentor-call-analytics-pending'),
    path('app-config/', AppConfigView.as_view(), name='app-config'),
]
