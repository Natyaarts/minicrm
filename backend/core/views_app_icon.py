"""SUPER_ADMIN page for festival app icons: /api/app-icon-schedules/ (list, create, update, delete, choices).
The public icon the mobile app reads is /api/app-config/ (AppConfigView); both use
AppIconSchedule.current_for_today()."""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from users.permissions import IsSuperAdminRole

from .models import AppIconSchedule
from .serializers import AppIconScheduleSerializer


class AppIconScheduleViewSet(viewsets.ModelViewSet):
    queryset = AppIconSchedule.objects.all().order_by('-start', '-id')
    serializer_class = AppIconScheduleSerializer
    permission_classes = [IsSuperAdminRole]
    pagination_class = None

    def get_serializer_context(self):
        context = super().get_serializer_context()
        # List only: one lookup for every row. Create/update build the serializer before saving, so they
        # must not get a precomputed id; the serializer then asks current_for_today() after the save.
        if self.action == 'list':
            current = AppIconSchedule.current_for_today()
            context['current_schedule_id'] = current.id if current else None
        return context

    @action(detail=False, methods=['get'])
    def choices(self, request):
        """Icons built into the app (model choices), so the ERP dropdown follows the model."""
        return Response([{'value': value, 'label': label} for value, label in AppIconSchedule.ICON_CHOICES])
