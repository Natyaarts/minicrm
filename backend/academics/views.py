"""
Academic Tasks API (mounted at /api/academics/).

Every object lookup goes through access.visible_tasks(), so an id outside the caller's scope is a 404 for the task
and for its comments, attachments and history. Module flags are checked by AcademicTasksPermission; per-task rules
(who may edit, delete, move status, delete an attachment) are checked here and answer 403 for visible tasks.
"""
import os
import uuid
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from . import access, history, notify
from .models import AcademicTask, AcademicTaskAttachment, AcademicTaskHistory
from .permissions import AcademicTasksPermission
from .serializers import (
    AcademicTaskAttachmentSerializer,
    AcademicTaskCommentSerializer,
    AcademicTaskCreateSerializer,
    AcademicTaskHistorySerializer,
    AcademicTaskSerializer,
    AcademicTaskUpdateSerializer,
    StatusChangeSerializer,
    UserBriefSerializer,
    validate_uploaded_files,
)

IST = ZoneInfo('Asia/Kolkata')
ORDERING_FIELDS = {'due_date', '-due_date', 'created_at', '-created_at', 'priority', '-priority',
                   'status', '-status', 'title', '-title'}
TRACKED_EDIT_FIELDS = ('title', 'description', 'priority')


def _csv(value):
    return [v.strip().upper() for v in (value or '').split(',') if v.strip()]


def _boundary(value, end=False):
    """'YYYY-MM-DD' -> start (or end) of that India day; a full datetime is used as-is."""
    if not value:
        return None
    dt = parse_datetime(value)
    if dt is not None:
        return dt if timezone.is_aware(dt) else timezone.make_aware(dt, IST)
    d = parse_date(value)
    if d is None:
        return None
    if end:
        return datetime.combine(d + timedelta(days=1), time.min, tzinfo=IST)
    return datetime.combine(d, time.min, tzinfo=IST)


def _uploaded_files(request):
    files = []
    for key in ('files', 'file', 'attachments'):
        files.extend(request.FILES.getlist(key))
    return files


def _safe_name(name):
    base = os.path.basename(name or '').strip() or 'file'
    return base[:255]


class AcademicTaskViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [AcademicTasksPermission]
    serializer_class = AcademicTaskSerializer

    # ---------------------------------------------------------------- helpers

    @property
    def access_cache(self):
        cache = getattr(self, '_access_cache', None)
        if cache is None:
            cache = self._access_cache = {}
        return cache

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['access_cache'] = self.access_cache
        return context

    def get_queryset(self):
        return (
            access.visible_tasks(self.request.user, self.access_cache)
            .select_related('assigned_to', 'assigned_by', 'completed_by')
            .annotate(attachment_count=Count('attachments', distinct=True),
                      comment_count=Count('comments', distinct=True))
        )

    def filter_queryset(self, queryset):
        if self.action != 'list':
            return queryset
        params = self.request.query_params
        user = self.request.user

        tab = (params.get('tab') or '').lower()
        if tab == 'assigned_to_me':
            queryset = queryset.filter(assigned_to=user)
        elif tab == 'created_by_me':
            queryset = queryset.filter(assigned_by=user)
        elif tab == 'my_team':
            level = access.access_level(user)
            if level == access.LEVEL_MANAGER:
                queryset = queryset.filter(assigned_to_id__in=access.subordinate_ids(user, self.access_cache))
            elif level != access.LEVEL_ADMIN:
                queryset = queryset.none()

        statuses = _csv(params.get('status'))
        if statuses:
            queryset = queryset.filter(status__in=statuses)
        priorities = _csv(params.get('priority'))
        if priorities:
            queryset = queryset.filter(priority__in=priorities)
        assigned_to = params.get('assigned_to')
        if assigned_to and assigned_to.isdigit():
            queryset = queryset.filter(assigned_to_id=int(assigned_to))
        group_id = params.get('group_id')
        if group_id:
            try:
                queryset = queryset.filter(group_id=uuid.UUID(group_id))
            except ValueError:
                queryset = queryset.none()
        if (params.get('overdue') or '').lower() in ('1', 'true', 'yes'):
            queryset = queryset.filter(status__in=AcademicTask.ACTIVE_STATUSES, due_date__lt=timezone.now())
        due_after = _boundary(params.get('due_after'))
        if due_after:
            queryset = queryset.filter(due_date__gte=due_after)
        due_before = _boundary(params.get('due_before'), end=True)
        if due_before:
            queryset = queryset.filter(due_date__lt=due_before)
        search = (params.get('search') or '').strip()
        if search:
            queryset = queryset.filter(
                Q(title__icontains=search) | Q(description__icontains=search)
                | Q(assigned_to__first_name__icontains=search) | Q(assigned_to__last_name__icontains=search)
                | Q(assigned_to__username__icontains=search)
            )

        ordering = params.get('ordering') or '-created_at'
        if ordering not in ORDERING_FIELDS:
            ordering = '-created_at'
        return queryset.order_by(ordering, '-id')

    def _read(self, task):
        task = self.get_queryset().get(pk=task.pk)
        return AcademicTaskSerializer(task, context=self.get_serializer_context()).data

    def _add_attachments(self, task, files_data):
        created = []
        for name, data in files_data:
            att = AcademicTaskAttachment(task=task, original_name=name, size=len(data),
                                         uploaded_by=self.request.user)
            att.file.save(name, ContentFile(data), save=True)
            history.record(task, self.request.user, AcademicTaskHistory.ACTION_ATTACHMENT_ADDED,
                           new={'attachment_id': att.pk, 'name': name, 'size': len(data)})
            created.append(att)
        return created

    @staticmethod
    def _read_files(files):
        out = []
        for f in files:
            f.seek(0)
            out.append((_safe_name(f.name), f.read()))
            f.seek(0)
        return out

    # ---------------------------------------------------------------- create / edit / delete

    def create(self, request, *args, **kwargs):
        if not access.can_create(request.user):
            raise PermissionDenied('You cannot create academic tasks.')
        serializer = AcademicTaskCreateSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        files = _uploaded_files(request)
        errors = validate_uploaded_files(files)
        if errors:
            return Response({'attachments': errors}, status=status.HTTP_400_BAD_REQUEST)
        files_data = self._read_files(files)

        data = serializer.validated_data
        group_id = uuid.uuid4()
        assignees = {u.pk: u for u in access.assignable_users(request.user, self.access_cache)
                     .filter(pk__in=data['assigned_to'])}
        created = []
        with transaction.atomic():
            for assignee_id in data['assigned_to']:
                task = AcademicTask.objects.create(
                    title=data['title'], description=data.get('description') or '',
                    priority=data['priority'], due_date=data.get('due_date'),
                    assigned_to=assignees[assignee_id], assigned_by=request.user, group_id=group_id,
                )
                history.record(task, request.user, AcademicTaskHistory.ACTION_CREATED, new={
                    'title': task.title, 'assigned_to': task.assigned_to_id, 'priority': task.priority,
                    'due_date': task.due_date, 'status': task.status,
                })
                self._add_attachments(task, files_data)
                notify.notify_assigned(task, request.user)
                created.append(task)

        return Response(
            {'group_id': str(group_id), 'tasks': [self._read(t) for t in created]},
            status=status.HTTP_201_CREATED,
        )

    def update(self, request, *args, **kwargs):
        task = self.get_object()
        if not access.can_edit_task(request.user, task, self.access_cache):
            raise PermissionDenied('You cannot edit this task.')
        serializer = AcademicTaskUpdateSerializer(task, data=request.data, partial=True,
                                                  context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)

        old = {f: getattr(task, f) for f in TRACKED_EDIT_FIELDS}
        old_due, old_assignee = task.due_date, task.assigned_to
        with transaction.atomic():
            task = serializer.save()
            edited_old = {f: v for f, v in old.items() if getattr(task, f) != v}
            if edited_old:
                history.record(task, request.user, AcademicTaskHistory.ACTION_UPDATED, old=edited_old,
                               new={f: getattr(task, f) for f in edited_old})
            if task.due_date != old_due:
                history.record(task, request.user, AcademicTaskHistory.ACTION_DUE_DATE_CHANGED,
                               old={'due_date': old_due}, new={'due_date': task.due_date})
            if task.assigned_to_id != old_assignee.pk:
                history.record(task, request.user, AcademicTaskHistory.ACTION_REASSIGNED,
                               old={'assigned_to': old_assignee.pk}, new={'assigned_to': task.assigned_to_id})
                notify.notify_assigned(task, request.user, reassigned=True)
        return Response(self._read(task))

    def partial_update(self, request, *args, **kwargs):
        return self.update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        task = self.get_object()
        if not access.can_delete_task(request.user, task):
            raise PermissionDenied('You cannot delete this task.')
        with transaction.atomic():
            task.is_deleted = True
            task.save(update_fields=['is_deleted', 'updated_at'])
            history.record(task, request.user, AcademicTaskHistory.ACTION_DELETED,
                           old={'is_deleted': False}, new={'is_deleted': True})
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ---------------------------------------------------------------- status

    @action(detail=True, methods=['post'], url_path='status')
    def set_status(self, request, pk=None):
        task = self.get_object()
        serializer = StatusChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target = serializer.validated_data['status']
        note = serializer.validated_data.get('completion_note', '')
        if target == task.status:
            return Response({'status': [f'The task is already {task.get_status_display()}.']},
                            status=status.HTTP_400_BAD_REQUEST)
        if target not in access.allowed_statuses(request.user, task, self.access_cache):
            raise PermissionDenied(f'You cannot move this task to {target}.')

        old_status = task.status
        with transaction.atomic():
            task.status = target
            if target == AcademicTask.STATUS_DONE:
                task.completed_at = timezone.now()
                task.completed_by = request.user
                if note:
                    task.completion_note = note
            elif old_status == AcademicTask.STATUS_DONE:
                task.completed_at = None
                task.completed_by = None
            task.save()
            new_values = {'status': target}
            if target == AcademicTask.STATUS_DONE and note:
                new_values['completion_note'] = note
            history.record(task, request.user, AcademicTaskHistory.ACTION_STATUS_CHANGED,
                           old={'status': old_status}, new=new_values)
            if target == AcademicTask.STATUS_DONE:
                notify.notify_done(task, request.user)
        return Response(self._read(task))

    # ---------------------------------------------------------------- comments

    @action(detail=True, methods=['get', 'post'], url_path='comments')
    def comments(self, request, pk=None):
        task = self.get_object()
        if request.method == 'GET':
            rows = task.comments.select_related('author')
            return Response(AcademicTaskCommentSerializer(rows, many=True).data)
        serializer = AcademicTaskCommentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            comment = serializer.save(task=task, author=request.user)
            notify.notify_comment(task, request.user, comment.content)
        return Response(AcademicTaskCommentSerializer(comment).data, status=status.HTTP_201_CREATED)

    # ---------------------------------------------------------------- attachments

    @action(detail=True, methods=['get', 'post'], url_path='attachments')
    def attachments(self, request, pk=None):
        task = self.get_object()
        context = self.get_serializer_context()
        if request.method == 'GET':
            rows = task.attachments.select_related('uploaded_by')
            return Response(AcademicTaskAttachmentSerializer(rows, many=True, context=context).data)
        files = _uploaded_files(request)
        if not files:
            return Response({'file': ['No file was uploaded.']}, status=status.HTTP_400_BAD_REQUEST)
        errors = validate_uploaded_files(files)
        if errors:
            return Response({'file': errors}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            created = self._add_attachments(task, self._read_files(files))
        return Response(AcademicTaskAttachmentSerializer(created, many=True, context=context).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get', 'delete'], url_path=r'attachments/(?P<att_id>[0-9]+)')
    def attachment_detail(self, request, pk=None, att_id=None):
        task = self.get_object()
        att = get_object_or_404(task.attachments.all(), pk=att_id)
        if request.method == 'GET':
            try:
                handle = att.file.open('rb')
            except (FileNotFoundError, OSError):
                raise Http404('File not found.')
            response = FileResponse(handle, as_attachment=True, filename=att.original_name or 'attachment',
                                    content_type='application/octet-stream')
            response['X-Content-Type-Options'] = 'nosniff'
            response['Content-Security-Policy'] = "default-src 'none'; sandbox"
            response['Cache-Control'] = 'private, no-store'
            return response

        if not access.can_delete_attachment(request.user, att):
            raise PermissionDenied('Only the uploader or an admin can delete this attachment.')
        name, att_pk = att.original_name, att.pk
        with transaction.atomic():
            storage, path = att.file.storage, att.file.name
            att.delete()
            history.record(task, request.user, AcademicTaskHistory.ACTION_ATTACHMENT_REMOVED,
                           old={'attachment_id': att_pk, 'name': name})
            transaction.on_commit(lambda: storage.delete(path) if path else None)
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ---------------------------------------------------------------- history

    @action(detail=True, methods=['get'], url_path='history')
    def history(self, request, pk=None):
        task = self.get_object()
        rows = task.history.select_related('actor')
        return Response(AcademicTaskHistorySerializer(rows, many=True).data)


class AssignableUsersView(APIView):
    """GET /api/academics/assignable-users/: only the users the caller may assign to (empty for TEACHER/MENTOR)."""
    permission_classes = [AcademicTasksPermission]

    def get(self, request):
        users = access.assignable_users(request.user).order_by('first_name', 'last_name', 'username')
        return Response(UserBriefSerializer(users, many=True).data)
