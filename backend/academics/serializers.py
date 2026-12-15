import os

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from . import access
from .models import AcademicTask, AcademicTaskAttachment, AcademicTaskComment, AcademicTaskHistory
from .notify import display_name
from .storage import MAX_FILES_PER_UPLOAD, validate_attachment_file


def _name(user):
    return display_name(user) if user is not None else None


class UserBriefSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    username = serializers.CharField(read_only=True)
    name = serializers.SerializerMethodField()
    role = serializers.CharField(read_only=True)

    def get_name(self, obj):
        return _name(obj)


class AcademicTaskSerializer(serializers.ModelSerializer):
    """Read representation. Includes what the CURRENT user may do with the task (UI hints; the API re-checks)."""
    assigned_to_name = serializers.SerializerMethodField()
    assigned_by_name = serializers.SerializerMethodField()
    completed_by_name = serializers.SerializerMethodField()
    is_overdue = serializers.SerializerMethodField()
    attachment_count = serializers.SerializerMethodField()
    comment_count = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = AcademicTask
        fields = [
            'id', 'group_id', 'title', 'description',
            'assigned_to', 'assigned_to_name', 'assigned_by', 'assigned_by_name',
            'status', 'priority', 'due_date', 'is_overdue',
            'completion_note', 'completed_at', 'completed_by', 'completed_by_name',
            'attachment_count', 'comment_count', 'created_at', 'updated_at', 'permissions',
        ]
        read_only_fields = fields

    def get_assigned_to_name(self, obj):
        return _name(obj.assigned_to)

    def get_assigned_by_name(self, obj):
        return _name(obj.assigned_by)

    def get_completed_by_name(self, obj):
        return _name(obj.completed_by)

    def get_is_overdue(self, obj):
        return bool(obj.due_date and obj.status in AcademicTask.ACTIVE_STATUSES and obj.due_date < timezone.now())

    def get_attachment_count(self, obj):
        value = getattr(obj, 'attachment_count', None)
        return value if value is not None else obj.attachments.count()

    def get_comment_count(self, obj):
        value = getattr(obj, 'comment_count', None)
        return value if value is not None else obj.comments.count()

    def get_permissions(self, obj):
        request = self.context.get('request')
        if request is None:
            return {}
        cache = self.context.get('access_cache')
        user = request.user
        return {
            'can_edit': access.can_edit_task(user, obj, cache),
            'can_delete': access.can_delete_task(user, obj),
            'allowed_statuses': sorted(access.allowed_statuses(user, obj, cache)),
        }


class _AssigneeValidationMixin:
    def _allowed_assignees(self):
        request = self.context['request']
        return access.assignable_users(request.user, self.context.get('access_cache'))

    def _check_assignees(self, ids):
        allowed = set(self._allowed_assignees().filter(pk__in=ids).values_list('pk', flat=True))
        rejected = [i for i in ids if i not in allowed]
        if rejected:
            raise serializers.ValidationError(
                f"You cannot assign tasks to these users: {', '.join(str(i) for i in rejected)}. "
                "Only academic staff you are allowed to assign to can receive a task."
            )


class AcademicTaskCreateSerializer(_AssigneeValidationMixin, serializers.Serializer):
    """POST body. assigned_by / status / group_id / role in the body are not fields here, so they are ignored."""
    title = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default='')
    priority = serializers.ChoiceField(choices=AcademicTask.PRIORITY_CHOICES, default='MEDIUM')
    due_date = serializers.DateTimeField(required=False, allow_null=True, default=None)
    assigned_to = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False,
                                        max_length=100)

    def to_internal_value(self, data):
        # Multipart forms send assigned_to as repeated keys; JSON may send a single id instead of a list
        if hasattr(data, 'getlist'):
            plain = {k: data.get(k) for k in data.keys()}
            plain['assigned_to'] = data.getlist('assigned_to')
            data = plain
        elif isinstance(data, dict) and data.get('assigned_to') is not None \
                and not isinstance(data.get('assigned_to'), (list, tuple)):
            data = {**data, 'assigned_to': [data['assigned_to']]}
        return super().to_internal_value(data)

    def validate_assigned_to(self, value):
        ids = list(dict.fromkeys(value))  # de-duplicate, keep order
        self._check_assignees(ids)
        return ids


class AcademicTaskUpdateSerializer(_AssigneeValidationMixin, serializers.ModelSerializer):
    """PATCH body. Status is changed only through tasks/{id}/status/; assigned_by is never writable."""

    class Meta:
        model = AcademicTask
        fields = ['title', 'description', 'priority', 'due_date', 'assigned_to']
        extra_kwargs = {'assigned_to': {'required': False}}

    def validate_assigned_to(self, value):
        if value is not None and (self.instance is None or value.pk != self.instance.assigned_to_id):
            self._check_assignees([value.pk])
        return value


class StatusChangeSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=AcademicTask.STATUS_CHOICES)
    completion_note = serializers.CharField(required=False, allow_blank=True, default='', max_length=5000)


class AcademicTaskCommentSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()

    class Meta:
        model = AcademicTaskComment
        fields = ['id', 'task', 'author', 'author_name', 'content', 'created_at']
        read_only_fields = ['id', 'task', 'author', 'author_name', 'created_at']

    def get_author_name(self, obj):
        return _name(obj.author)

    def validate_content(self, value):
        value = (value or '').strip()
        if not value:
            raise serializers.ValidationError('Comment cannot be empty.')
        if len(value) > 5000:
            raise serializers.ValidationError('Comment is too long (max 5000 characters).')
        return value


class AcademicTaskAttachmentSerializer(serializers.ModelSerializer):
    """No file URL is exposed: downloads go through tasks/{id}/attachments/{att_id}/."""
    uploaded_by_name = serializers.SerializerMethodField()
    can_delete = serializers.SerializerMethodField()

    class Meta:
        model = AcademicTaskAttachment
        fields = ['id', 'task', 'original_name', 'size', 'uploaded_by', 'uploaded_by_name', 'uploaded_at',
                  'can_delete']
        read_only_fields = fields

    def get_uploaded_by_name(self, obj):
        return _name(obj.uploaded_by)

    def get_can_delete(self, obj):
        request = self.context.get('request')
        return bool(request) and access.can_delete_attachment(request.user, obj)


class AcademicTaskHistorySerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()
    action_label = serializers.CharField(source='get_action_display', read_only=True)

    class Meta:
        model = AcademicTaskHistory
        fields = ['id', 'action', 'action_label', 'actor', 'actor_name', 'old_values', 'new_values', 'created_at']
        read_only_fields = fields

    def get_actor_name(self, obj):
        return _name(obj.actor)


def validate_uploaded_files(files):
    """Validate a list of uploaded files (type, content, size). Returns a list of error strings (empty = ok)."""
    if len(files) > MAX_FILES_PER_UPLOAD:
        return [f"At most {MAX_FILES_PER_UPLOAD} files per upload."]
    errors = []
    for f in files:
        try:
            validate_attachment_file(f)
        except DjangoValidationError as exc:
            name = os.path.basename(getattr(f, 'name', '') or 'file')
            errors.append(f"{name}: {' '.join(exc.messages)}")
    return errors
