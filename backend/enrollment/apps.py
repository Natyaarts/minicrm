from django.apps import AppConfig


class EnrollmentConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'enrollment'
    verbose_name = 'Enrollment workflow'

    def ready(self):
        from . import signals  # noqa: F401  (connects the receivers)
