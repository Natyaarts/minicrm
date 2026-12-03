import logging

from django.apps import AppConfig


class UsersConfig(AppConfig):
    name = 'users'

    def ready(self):
        from django.conf import settings

        # Login nonces must be visible to every worker process; a per-process cache breaks that.
        backend = settings.CACHES.get('default', {}).get('BACKEND', '')
        if not settings.DEBUG and backend.endswith('LocMemCache'):
            logging.getLogger(__name__).warning(
                'Credential encryption: the default cache is LocMemCache, which is per process. '
                'Login nonces need a shared cache: set REDIS_URL in production.'
            )
