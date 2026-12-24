from rest_framework import serializers

from . import access
from .models import EnrollmentWorkflow, EnrollmentWorkflowHistory
from .notify import display_name, student_name
from .services import is_converted


def student_summary(s):
    """Student facts shown on the enrollment screens (also used by the Start-enrollment search)."""
    course = s.course or (s.batch.course if s.batch else None)
    return {
        'id': s.pk, 'name': student_name(s), 'crm_student_id': s.crm_student_id, 'mobile': s.mobile,
        'batch_id': s.batch_id, 'batch_name': s.batch.name if s.batch else None, 'is_active': s.is_active,
        'course_name': course.name if course else None,
        'program_name': s.program_type.name if s.program_type_id else None,
    }


def _user(user):
    if user is None:
        return None
    return {'id': user.pk, 'name': display_name(user), 'role': getattr(user, 'role', '')}


class EnrollmentWorkflowSerializer(serializers.ModelSerializer):
    stage_display = serializers.CharField(source='get_stage_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)
    student = serializers.SerializerMethodField()
    mentor = serializers.SerializerMethodField()
    current_primary_mentor = serializers.SerializerMethodField()
    mentor_contacted_by = serializers.SerializerMethodField()
    mentor_completed_by = serializers.SerializerMethodField()
    admin_contacted_by = serializers.SerializerMethodField()
    orientation_completed_by = serializers.SerializerMethodField()
    onboarding_completed_by = serializers.SerializerMethodField()
    cancelled_by = serializers.SerializerMethodField()
    is_student_converted = serializers.SerializerMethodField()
    allowed_moves = serializers.SerializerMethodField()

    class Meta:
        model = EnrollmentWorkflow
        fields = [
            'id', 'student', 'stage', 'stage_display', 'source', 'source_display', 'enrolled_at',
            'mentor', 'current_primary_mentor',
            'mentor_contacted_at', 'mentor_contacted_by', 'mentor_completed_at', 'mentor_completed_by',
            'admin_contacted_at', 'admin_contacted_by', 'orientation_completed_at', 'orientation_completed_by',
            'handed_over_at', 'onboarding_completed_at', 'onboarding_completed_by', 'cancelled_at', 'cancelled_by',
            'is_student_converted', 'allowed_moves', 'version', 'updated_at',
        ]
        read_only_fields = fields

    def _cache(self):
        return self.context.setdefault('access_cache', {})

    def get_student(self, obj):
        return student_summary(obj.student)

    def get_mentor(self, obj):
        return _user(obj.mentor)

    def get_current_primary_mentor(self, obj):
        batch = obj.student.batch
        return _user(batch.primary_mentor) if batch else None

    def get_mentor_contacted_by(self, obj):
        return _user(obj.mentor_contacted_by)

    def get_mentor_completed_by(self, obj):
        return _user(obj.mentor_completed_by)

    def get_admin_contacted_by(self, obj):
        return _user(obj.admin_contacted_by)

    def get_orientation_completed_by(self, obj):
        return _user(obj.orientation_completed_by)

    def get_onboarding_completed_by(self, obj):
        return _user(obj.onboarding_completed_by)

    def get_cancelled_by(self, obj):
        return _user(obj.cancelled_by)

    def get_is_student_converted(self, obj):
        return bool(obj.student.is_active and is_converted(obj.student, self._cache()))

    def get_allowed_moves(self, obj):
        request = self.context.get('request')
        if request is None:
            return []
        moves = access.allowed_moves(request.user, obj, self._cache())
        if not self.get_is_student_converted(obj):  # only an Admin cancel is left for these
            moves = {m for m in moves if m == EnrollmentWorkflow.STAGE_CANCELLED}
        return sorted(moves)


class EnrollmentHistorySerializer(serializers.ModelSerializer):
    actor = serializers.SerializerMethodField()
    action_display = serializers.CharField(source='get_action_display', read_only=True)

    class Meta:
        model = EnrollmentWorkflowHistory
        fields = ['id', 'action', 'action_display', 'from_stage', 'to_stage', 'note', 'details', 'actor',
                  'created_at']
        read_only_fields = fields

    def get_actor(self, obj):
        return _user(obj.actor) if obj.actor else {'id': None, 'name': 'System', 'role': ''}
