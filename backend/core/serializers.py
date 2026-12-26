# Core App Serializers
from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.apps import apps
from django.db import transaction as db_transaction
from django.db.models import Sum, Count
from .models import Program, SubProgram, Course, Batch, Student, Transaction, Document, SyllabusPart, ClassSession, Attendance, BatchResource, Exam, ExamResult, Question, QuestionOption, StudentSubmission, MonthlyPayment, StudentTeacherHandover, normalize_phone_number, StudentFeedback
from .validators import validate_student_document_file, validate_batch_resource_file
from django.utils import timezone
from datetime import timedelta

User = get_user_model()

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'role', 'phone_number', 'first_name', 'last_name')

class ProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = Program
        fields = ('id', 'name', 'description', 'slug', 'require_payment', 'registration_fee', 'is_active')

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name cannot be blank.")
        qs = Program.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("A program with this name already exists.")
        return value

class SubProgramSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubProgram
        fields = '__all__'

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Name cannot be blank.")
        return value

    def validate(self, attrs):
        program = attrs.get('program', getattr(self.instance, 'program', None))
        name = attrs.get('name', getattr(self.instance, 'name', None))

        if program and name:
            qs = SubProgram.objects.filter(program=program, name__iexact=name)
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'name': 'A sub-program with this name already exists in this program.'}
                )
        return attrs

class CourseSerializer(serializers.ModelSerializer):
    class Meta:
        model = Course
        fields = '__all__'

class SubProgramHierarchySerializer(serializers.ModelSerializer):
    courses = CourseSerializer(many=True, read_only=True)
    class Meta:
        model = SubProgram
        fields = ('id', 'name', 'courses', 'require_payment', 'registration_fee')

class ProgramHierarchySerializer(serializers.ModelSerializer):
    sub_programs = SubProgramHierarchySerializer(many=True, read_only=True)
    class Meta:
        model = Program
        fields = ('id', 'name', 'description', 'slug', 'sub_programs', 'require_payment', 'registration_fee', 'is_active')

class SyllabusPartSerializer(serializers.ModelSerializer):
    class Meta:
        model = SyllabusPart
        fields = '__all__'

class AttendanceSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source='student.first_name', read_only=True)
    student_crm_id = serializers.CharField(source='student.crm_student_id', read_only=True)
    class Meta:
        model = Attendance
        fields = '__all__'

class BatchResourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = BatchResource
        fields = '__all__'

    def validate_file(self, value):
        if value:
            return validate_batch_resource_file(value)
        return value

class StudentSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StudentSubmission
        fields = ['id', 'exam', 'student', 'start_time', 'end_time', 'is_submitted', 'answers_json', 'score']

class QuestionOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionOption
        fields = ['id', 'option_text', 'is_correct']

class QuestionSerializer(serializers.ModelSerializer):
    options = QuestionOptionSerializer(many=True, required=False)
    
    class Meta:
        model = Question
        fields = ['id', 'text', 'question_type', 'marks', 'options']

    def create(self, validated_data):
        options_data = validated_data.pop('options', [])
        question = Question.objects.create(**validated_data)
        for option_data in options_data:
            QuestionOption.objects.create(question=question, **option_data)
        return question

class ExamResultSerializer(serializers.ModelSerializer):
    student_name = serializers.CharField(source='student.first_name', read_only=True)
    class Meta:
        model = ExamResult
        fields = '__all__'

class ExamSerializer(serializers.ModelSerializer):
    results = ExamResultSerializer(many=True, read_only=True)
    questions = QuestionSerializer(many=True, read_only=True)
    pass_percentage = serializers.SerializerMethodField()
    
    class Meta:
        model = Exam
        fields = ['id', 'title', 'exam_type', 'description', 'date', 'total_marks', 'passing_marks', 'is_published', 'pass_percentage', 'results', 'questions']

    def get_pass_percentage(self, obj):
        results = obj.results.all()
        if not results:
            return 0
        passed = results.filter(marks_obtained__gte=obj.passing_marks, is_present=True).count()
        return round((passed / results.count()) * 100, 2)

class ClassSessionSerializer(serializers.ModelSerializer):
    attendances = AttendanceSerializer(many=True, read_only=True)
    class Meta:
        model = ClassSession
        fields = '__all__'

from .models import BatchAssignmentHistory

class BatchAssignmentHistorySerializer(serializers.ModelSerializer):
    previous_mentor_name = serializers.SerializerMethodField()
    new_mentor_name = serializers.SerializerMethodField()
    assigned_by_name = serializers.SerializerMethodField()

    class Meta:
        model = BatchAssignmentHistory
        fields = ['id', 'batch', 'previous_mentor', 'new_mentor', 'assigned_by', 'assigned_at', 'reason', 
                  'previous_mentor_name', 'new_mentor_name', 'assigned_by_name']
        
    def get_previous_mentor_name(self, obj):
        return f"{obj.previous_mentor.first_name} {obj.previous_mentor.last_name}" if obj.previous_mentor else "None"

    def get_new_mentor_name(self, obj):
        return f"{obj.new_mentor.first_name} {obj.new_mentor.last_name}" if obj.new_mentor else "None"
        
    def get_assigned_by_name(self, obj):
        return f"{obj.assigned_by.first_name} {obj.assigned_by.last_name}" if obj.assigned_by else "System"

class BatchSerializer(serializers.ModelSerializer):
    student_count = serializers.SerializerMethodField()
    primary_mentor_details = UserSerializer(source='primary_mentor', read_only=True)
    secondary_mentors_details = UserSerializer(source='secondary_mentors', many=True, read_only=True)
    teacher_details = UserSerializer(source='teacher', read_only=True)
    course_name = serializers.CharField(source='course.name', read_only=True)
    sub_program_name = serializers.CharField(source='course.sub_program.name', read_only=True)
    syllabus_parts = SyllabusPartSerializer(many=True, read_only=True)
    resources = BatchResourceSerializer(many=True, read_only=True)
    exams = ExamSerializer(many=True, read_only=True)
    syllabus_progress = serializers.SerializerMethodField()
    
    class Meta:
        model = Batch
        fields = '__all__'
        
    def get_student_count(self, obj):
        return getattr(obj, 'student_count_annotated', obj.students.count())
        
    def get_syllabus_progress(self, obj):
        total = sum(part.weight_percentage for part in obj.syllabus_parts.all())
        completed = sum(part.weight_percentage for part in obj.syllabus_parts.all() if part.is_completed)
        if total > 0:
            return round((completed / total) * 100, 2)
        return 0

class TransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transaction
        fields = '__all__'

class DocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Document
        fields = '__all__'

    def validate_file(self, value):
        if value:
            return validate_student_document_file(value)
        return value

class StudentDynamicValueReadSerializer(serializers.ModelSerializer):
    field_label = serializers.CharField(source='field.label', read_only=True)
    field_group = serializers.CharField(source='field.field_group', read_only=True)
    class Meta:
        model = apps.get_model('forms_builder', 'StudentDynamicValue')
        fields = ('id', 'field_label', 'field_group', 'value', 'field')

class MonthlyPaymentSerializer(serializers.ModelSerializer):
    marked_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MonthlyPayment
        fields = '__all__'

    def get_marked_by_name(self, obj):
        if obj.marked_by:
            return f"{obj.marked_by.first_name} {obj.marked_by.last_name}".strip() or obj.marked_by.username
        return "System"

class StudentTeacherHandoverSerializer(serializers.ModelSerializer):
    previous_teacher_name = serializers.SerializerMethodField()
    current_teacher_name = serializers.SerializerMethodField()
    changed_by_name = serializers.SerializerMethodField()
    student_name = serializers.CharField(source='student.first_name', read_only=True)

    class Meta:
        model = StudentTeacherHandover
        fields = '__all__'

    def get_previous_teacher_name(self, obj):
        if obj.previous_teacher:
            return f"{obj.previous_teacher.first_name} {obj.previous_teacher.last_name}".strip() or obj.previous_teacher.username
        return "None"

    def get_current_teacher_name(self, obj):
        if obj.current_teacher:
            return f"{obj.current_teacher.first_name} {obj.current_teacher.last_name}".strip() or obj.current_teacher.username
        return "None"

    def get_changed_by_name(self, obj):
        if obj.changed_by:
            return f"{obj.changed_by.first_name} {obj.changed_by.last_name}".strip() or obj.changed_by.username
        return "System"

# Fields a request WITHOUT login may write on StudentSerializer: what the public admission form
# (frontend/src/pages/PublicApplicationForm.jsx) sends, plus the three applicant document uploads.
# transaction_details is NOT allowed: without login it would let anyone record a fake paid Transaction.
# (The form's multipart JSON string never created one anyway, so the form behaves the same.)
PUBLIC_FORM_WRITABLE_FIELDS = frozenset({
    'first_name', 'last_name', 'email', 'mobile', 'father_husband_name', 'mother_name', 'dob', 'gender',
    'marital_status', 'perm_address', 'perm_district', 'perm_state',
    'program_type', 'sub_program', 'course',
    'dynamic_values',
    'passport_photo', 'aadhar_card', 'marklist',
})


class StudentSerializer(serializers.ModelSerializer):
    # Field to accept dynamic values as a JSON string or dict
    dynamic_values = serializers.JSONField(required=False, write_only=True)
    # Transactions and Documents can be handled separately if complex, but let's try to include transaction info
    transaction_details = serializers.DictField(required=False, write_only=True)
    
    # Explicit file fields for uploads
    passport_photo = serializers.FileField(write_only=True, required=False)
    aadhar_card = serializers.FileField(write_only=True, required=False)
    marklist = serializers.FileField(write_only=True, required=False) # For accumulated marklists or single file

    # Read-only nested fields for display
    program_name = serializers.CharField(source='program_type.name', read_only=True)
    program_slug = serializers.CharField(source='program_type.slug', read_only=True)
    sub_program_name = serializers.CharField(source='sub_program.name', read_only=True)
    course_name = serializers.CharField(source='course.name', read_only=True)
    batch_name = serializers.CharField(source='batch.name', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    lms_course_names = serializers.CharField(read_only=True)
    campaign_name = serializers.CharField(source='campaign.name', read_only=True)
    created_at = serializers.DateTimeField(source='user.date_joined', read_only=True)
    
    # Assignment
    assigned_to_name = serializers.SerializerMethodField()
    teacher_name = serializers.SerializerMethodField()
    mentor_name = serializers.SerializerMethodField()
    is_new_admission = serializers.SerializerMethodField()
    status_category = serializers.SerializerMethodField()
    original_campaign_name = serializers.SerializerMethodField()
    original_assigned_bde = serializers.SerializerMethodField()
    # Who typed the lead in by hand (Campaign "Add Lead Manually"). Read-only: the model field is
    # editable=False, set only by crm.services.manual_lead; a value sent by a client is ignored.
    created_by = serializers.PrimaryKeyRelatedField(read_only=True)
    created_by_name = serializers.SerializerMethodField()

    # Resolved Lead Status metadata
    lead_status_display = serializers.SerializerMethodField()
    lead_stage_id = serializers.SerializerMethodField()
    is_lead_status_resolved = serializers.SerializerMethodField()
    # True when the requesting user reaches this lead only through working access (open task, not the owner,
    # outside their team/section): the web edit form then allows status and notes only. Read-only.
    working_access_only = serializers.SerializerMethodField()
    
    # Detail lists for read
    dynamic_values_list = StudentDynamicValueReadSerializer(source='dynamic_values', many=True, read_only=True)
    documents_list = DocumentSerializer(source='documents', many=True, read_only=True)
    transactions_list = TransactionSerializer(source='transactions', many=True, read_only=True)
    monthly_payments_list = MonthlyPaymentSerializer(source='monthly_payments', many=True, read_only=True)
    teacher_handovers_list = StudentTeacherHandoverSerializer(source='teacher_handovers', many=True, read_only=True)

    def validate_passport_photo(self, value):
        if value:
            return validate_student_document_file(value)
        return value

    def validate_aadhar_card(self, value):
        if value:
            return validate_student_document_file(value)
        return value

    def validate_marklist(self, value):
        if value:
            return validate_student_document_file(value)
        return value

    def validate(self, attrs):
        request = self.context.get('request')
        if request and request.FILES:
            for key, file_obj in request.FILES.items():
                if key.startswith('dynamic_file_'):
                    validate_student_document_file(file_obj)
        return attrs
    
    # Financial fields
    total_paid = serializers.SerializerMethodField()
    total_due = serializers.SerializerMethodField()
    monthly_payment_months = serializers.SerializerMethodField()


    # Follow-up info (annotated in StudentViewSet.get_queryset)
    last_feedback_date = serializers.DateField(read_only=True)
    last_feedback_status = serializers.CharField(read_only=True)
    next_followup_date = serializers.DateField(read_only=True)
    

    # Read-only numeric IDs for frontend sync
    program_type_id = serializers.IntegerField(source='program_type.id', read_only=True)
    sub_program_id = serializers.IntegerField(source='sub_program.id', read_only=True, allow_null=True)
    course_id = serializers.IntegerField(source='course.id', read_only=True, allow_null=True)
    batch_id = serializers.IntegerField(source='batch.id', read_only=True, allow_null=True)


    class Meta:
        model = Student
        fields = '__all__'
        read_only_fields = ('user', 'crm_student_id')
        extra_kwargs = {
            'is_active': {'default': True},
            'lead_status': {'allow_blank': True, 'required': False},
        }

    def get_fields(self):
        fields = super().get_fields()
        # Only managers / admins / superadmins may change a lead's owner. For other logged-in users
        # assigned_to is read-only: a value they send is ignored (StudentViewSet.perform_create still
        # assigns a SALES user's own new lead to them via serializer.save(assigned_to=...)).
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and 'assigned_to' in fields:
            from crm.utils import check_is_sales_manager
            if not check_is_sales_manager(user):
                fields['assigned_to'].read_only = True
        # Public admission form (request without login): only the fields that form sends are writable. Every
        # other field (lead_status, batch, academic_status, is_active, assignment, fee and internal fields) is
        # read-only here, so a value sent is ignored and create() saves the lead as New Lead.
        if request is not None and not (user is not None and user.is_authenticated):
            for name, field in fields.items():
                if name not in PUBLIC_FORM_WRITABLE_FIELDS:
                    field.read_only = True
        return fields

    def get_total_paid(self, obj):
        return obj.transactions.aggregate(total=Sum('amount'))['total'] or 0

    def get_assigned_to_name(self, obj):
        if obj.assigned_to:
            return f"{obj.assigned_to.first_name} {obj.assigned_to.last_name}".strip() or obj.assigned_to.username
        return None

    def get_created_by_name(self, obj):
        # No query when created_by_id is empty (almost every lead); StudentViewSet select_relates created_by
        if not obj.created_by_id:
            return None
        creator = obj.created_by
        return f"{creator.first_name} {creator.last_name}".strip() or creator.username

    def get_teacher_name(self, obj):
        if obj.batch and obj.batch.teacher:
            return f"{obj.batch.teacher.first_name} {obj.batch.teacher.last_name}".strip() or obj.batch.teacher.username
        return "Not Assigned"


    def get_mentor_name(self, obj):
        batch = obj.batch
        if batch and batch.primary_mentor:
            m = batch.primary_mentor
            return f"{m.first_name} {m.last_name}".strip() or m.username
        return None

    def get_is_new_admission(self, obj):
        joined = obj.user.date_joined if obj.user_id else None
        return bool(joined and joined >= timezone.now() - timedelta(days=30))

    def get_status_category(self, obj):
        return 'NEW_ADMISSION' if self.get_is_new_admission(obj) else None

    def _get_original_lead(self, obj):
        if hasattr(obj, '_cached_original_lead'):
            return obj._cached_original_lead

        if (getattr(obj, 'lead_status', '') or '').upper() != 'DUPLICATE':
            obj._cached_original_lead = None
            return None

        candidate = getattr(obj, 'duplicate_of', None)
        visited = {obj.id} if getattr(obj, 'id', None) else set()
        while candidate is not None and candidate.id not in visited:
            visited.add(candidate.id)
            if (getattr(candidate, 'lead_status', '') or '').upper() != 'DUPLICATE':
                obj._cached_original_lead = candidate
                return candidate
            candidate = getattr(candidate, 'duplicate_of', None)

        obj._cached_original_lead = None
        return None

    def get_original_campaign_name(self, obj):
        if (getattr(obj, 'lead_status', '') or '').upper() != 'DUPLICATE':
            return None
        original = self._get_original_lead(obj)
        if original and getattr(original, 'campaign', None) and getattr(original.campaign, 'name', None):
            return original.campaign.name
        return None

    def _find_related_lead_owner(self, obj):
        """
        Owner of another active, non-duplicate lead for the same person, for a duplicate whose linked original
        gives no owner: a sibling (same duplicate_of) first, then a phone match, then an email match. Oldest lead
        first, with the same normalization as crm.services.deduplication.lookup_existing_student().
        """
        from crm.services.deduplication import _get_phone_variants, normalize_lead_email, normalize_lead_phone

        owned_leads = (
            Student.objects.filter(is_active=True, assigned_to__isnull=False)
            .exclude(lead_status__iexact='DUPLICATE')
            .select_related('assigned_to')
            .order_by('id')
        )
        lead = None
        if obj.duplicate_of_id:
            lead = owned_leads.filter(duplicate_of_id=obj.duplicate_of_id).first()
        if not lead:
            phone_variants = _get_phone_variants(normalize_lead_phone(obj.mobile))
            if phone_variants:
                lead = owned_leads.filter(mobile__in=phone_variants).first()
        if not lead:
            clean_email = normalize_lead_email(obj.email)
            if clean_email:
                lead = owned_leads.filter(email__iexact=clean_email).first()
        return lead.assigned_to if lead else None

    def get_original_assigned_bde(self, obj):
        if (getattr(obj, 'lead_status', '') or '').upper() != 'DUPLICATE':
            return None
        original = self._get_original_lead(obj)
        assignee = getattr(original, 'assigned_to', None)
        if not assignee and hasattr(original, 'task_items'):
            task_item = original.task_items.select_related('assigned_to', 'task__assigned_to').order_by('-id').first()
            if task_item:
                assignee = task_item.assigned_to or (task_item.task.assigned_to if task_item.task else None)
        if not assignee:
            assignee = self._find_related_lead_owner(obj)
        if assignee:
            return f"{assignee.first_name} {assignee.last_name}".strip() or assignee.username
        return None


    def get_total_due(self, obj):
        course_fee = obj.course.fee_amount if obj.course else 0
        paid = self.get_total_paid(obj)
        return max(0, course_fee - paid)

    def get_monthly_payment_months(self, obj):
        return [p.month.strftime('%Y-%m-%d') for p in obj.monthly_payments.all()]

    def _get_status_resolver(self):
        request = self.context.get('request')
        if request is not None:
            if not hasattr(request, '_lead_status_resolver'):
                from crm.utils import LeadStatusResolver
                request._lead_status_resolver = LeadStatusResolver()
            return request._lead_status_resolver

        if '_lead_status_resolver' not in self.context:
            from crm.utils import LeadStatusResolver
            self.context['_lead_status_resolver'] = LeadStatusResolver()
        return self.context['_lead_status_resolver']

    def _get_resolved_status(self, obj):
        if not hasattr(obj, '_cached_resolved_status'):
            resolver = self._get_status_resolver()
            obj._cached_resolved_status = resolver.resolve(getattr(obj, 'lead_status', None))
        return obj._cached_resolved_status

    def get_lead_status_display(self, obj):
        resolved = self._get_resolved_status(obj)
        return resolved.stage_name

    def get_working_access_only(self, obj):
        return obj.pk in (self.context.get('working_access_only_ids') or ())

    def get_lead_stage_id(self, obj):
        resolved = self._get_resolved_status(obj)
        if resolved.stage_id is not None:
            try:
                return int(resolved.stage_id)
            except (ValueError, TypeError):
                return resolved.stage_id
        return None

    def get_is_lead_status_resolved(self, obj):
        resolved = self._get_resolved_status(obj)
        return resolved.is_resolved

    def validate(self, attrs):
        # Enforce that DUPLICATE leads can never receive an assigned_to value
        target_status = attrs.get('lead_status', getattr(self.instance, 'lead_status', None))
        target_assigned_to = attrs.get('assigned_to', getattr(self.instance, 'assigned_to', None))

        if str(target_status).upper() == 'DUPLICATE' and target_assigned_to is not None and attrs.get('assigned_to') is not None:
            raise serializers.ValidationError({
                "assigned_to": "Duplicate leads cannot be assigned to any sales representative."
            })
        return attrs

    def create(self, validated_data):
        dynamic_values = validated_data.pop('dynamic_values', None)
        transaction_details = validated_data.pop('transaction_details', None)
        passport_photo = validated_data.pop('passport_photo', None)
        aadhar_card = validated_data.pop('aadhar_card', None)
        marklist = validated_data.pop('marklist', None)
        
        # Extract core fields from dynamic values if missing
        if dynamic_values:
            dyn_dict = {}
            if isinstance(dynamic_values, str):
                import json
                try:
                    dyn_dict = json.loads(dynamic_values)
                except Exception:
                    dyn_dict = {}
            elif isinstance(dynamic_values, dict):
                dyn_dict = dynamic_values

            DynamicField = apps.get_model('forms_builder', 'DynamicField')
            for f_id, f_val in dyn_dict.items():
                if not f_val or not str(f_val).strip():
                    continue
                try:
                    f_obj = DynamicField.objects.get(id=f_id)
                    lbl = f_obj.label.lower().strip()
                    if ('full name' in lbl or lbl == 'name') and (not validated_data.get('first_name') or validated_data.get('first_name') in ['Student', '']):
                        parts = str(f_val).strip().split(' ', 1)
                        validated_data['first_name'] = parts[0]
                        if len(parts) > 1 and parts[1]:
                            validated_data['last_name'] = parts[1]
                        elif not validated_data.get('last_name'):
                            validated_data['last_name'] = ''
                    elif ('mobile' in lbl or 'phone' in lbl or 'contact' in lbl) and not validated_data.get('mobile'):
                        validated_data['mobile'] = normalize_phone_number(f_val)
                    elif 'email' in lbl and not validated_data.get('email'):
                        validated_data['email'] = str(f_val).strip().lower()
                    elif ('dob' in lbl or 'date of birth' in lbl) and not validated_data.get('dob'):
                        try:
                            validated_data['dob'] = str(f_val).split('T')[0]
                        except Exception:
                            pass
                    elif 'gender' in lbl and not validated_data.get('gender'):
                        validated_data['gender'] = str(f_val).strip()
                    elif 'marital' in lbl and not validated_data.get('marital_status'):
                        validated_data['marital_status'] = str(f_val).strip()
                    elif ('father' in lbl) and not validated_data.get('father_husband_name'):
                        validated_data['father_husband_name'] = str(f_val).strip()
                    elif ('mother' in lbl) and not validated_data.get('mother_name'):
                        validated_data['mother_name'] = str(f_val).strip()
                    elif ('address' in lbl or 'permanent address' in lbl) and not validated_data.get('perm_address'):
                        validated_data['perm_address'] = str(f_val).strip()
                    elif 'district' in lbl and not validated_data.get('perm_district'):
                        validated_data['perm_district'] = str(f_val).strip()
                    elif 'state' in lbl and not validated_data.get('perm_state'):
                        validated_data['perm_state'] = str(f_val).strip()
                except (DynamicField.DoesNotExist, ValueError):
                    pass

        with db_transaction.atomic():
            from crm.services.deduplication import (
                acquire_lead_creation_lock,
                lookup_existing_student,
                normalize_lead_phone,
                normalize_lead_email,
            )
            acquire_lead_creation_lock()

            # 1. Normalize and check duplicates
            email = validated_data.get('email')
            mobile = validated_data.get('mobile')
            program = validated_data.get('program_type')
            is_nsdc = bool(
                program and (
                    getattr(program, 'slug', '') == 'nsdc'
                    or 'nsdc' in getattr(program, 'name', '').lower()
                    or 'national skill development' in getattr(program, 'name', '').lower()
                )
            )
            
            clean_phone = normalize_lead_phone(mobile)
            clean_em = normalize_lead_email(email)
            if clean_phone:
                validated_data['mobile'] = clean_phone
            if clean_em:
                validated_data['email'] = clean_em

            # Centralized duplicate check
            dup_student, dup_reason = lookup_existing_student(mobile=clean_phone or mobile, email=clean_em or email)
            if dup_student and not is_nsdc:
                raise serializers.ValidationError({
                    "mobile": f"A student or lead record already exists with these contact details (CRM ID: {dup_student.crm_student_id})."
                })

            username = clean_em if clean_em else (f"user_{clean_phone}" if clean_phone else f"student_{Student.objects.count() + 1}")
            
            # Check if user exists
            if User.objects.filter(username=username).exists():
                user = User.objects.get(username=username)
                if hasattr(user, 'student_profile'):
                    if is_nsdc:
                        # For NSDC application by an existing student, generate a distinct user account
                        # to preserve 1-to-1 relationship with the new NSDC application
                        import uuid
                        unique_suffix = uuid.uuid4().hex[:8]
                        nsdc_username = f"nsdc_{clean_phone or clean_em or 'student'}_{unique_suffix}"
                        user = User.objects.create_user(
                            username=nsdc_username,
                            email=clean_em or '',
                            first_name=validated_data.get('first_name', ''),
                            last_name=validated_data.get('last_name', '')
                        )
                        user.set_password('welcome123')
                        user.role = 'STUDENT'
                        user.save()
                    else:
                        raise serializers.ValidationError({"mobile": "An application has already been submitted for this mobile number/email."})
            else:
                user = User.objects.create_user(
                    username=username, 
                    email=clean_em or '',
                    first_name=validated_data.get('first_name', ''),
                    last_name=validated_data.get('last_name', '')
                )
                user.set_password('welcome123') # Default password
                user.role = 'STUDENT'
                user.save()

            # 2. Generate CRM ID
            crm_id = Student.generate_next_crm_id()
            
            # 3. Create Student
            raw_status = str(validated_data.get('lead_status') or '').strip()
            if not raw_status or raw_status.upper() in ['NEW', 'NEW LEAD', 'DEFAULT']:
                from crm.utils import get_canonical_new_lead_stage_id
                validated_data['lead_status'] = get_canonical_new_lead_stage_id()

            student = Student.objects.create(user=user, crm_student_id=crm_id, **validated_data)
            
            # If this is an NSDC application for an existing student, record interaction on original student
            if is_nsdc and dup_student:
                try:
                    from crm.services.deduplication import record_reengagement_interaction
                    record_reengagement_interaction(
                        student=dup_student,
                        source_name="NSDC Application Form",
                        notes=f"Student submitted a new NSDC Application (Application ID: {crm_id})."
                    )
                except Exception as e:
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.warning(f"Could not log NSDC submission on existing student: {e}")

            # 4. Handle Documents (Legacy & Dynamic)
            Document = apps.get_model('core', 'Document')
            DynamicField = apps.get_model('forms_builder', 'DynamicField')
            
            # Legacy fields
            if passport_photo:
                Document.objects.create(student=student, document_type='Passport Photo', file=passport_photo)
            if aadhar_card:
                Document.objects.create(student=student, document_type='Aadhar Card', file=aadhar_card)
            if marklist:
                Document.objects.create(student=student, document_type='Marklist', file=marklist)

            # Dynamic fields (from request.FILES)
            request = self.context.get('request')
            if request and request.FILES:
                for key, file_obj in request.FILES.items():
                    if key.startswith('dynamic_file_'):
                        try:
                            field_id = key.split('_')[-1]
                            field_obj = DynamicField.objects.get(id=field_id)
                            Document.objects.create(
                                student=student, 
                                document_type=field_obj.label, 
                                file=file_obj
                            )
                        except:
                            pass

            # 5. Handle Dynamic Values
            if dynamic_values:
                StudentDynamicValue = apps.get_model('forms_builder', 'StudentDynamicValue')
                DynamicField = apps.get_model('forms_builder', 'DynamicField')
                
                # Check directly if it's a dict, otherwise try parsing if string (frontend might send stringified JSON)
                if isinstance(dynamic_values, str):
                    import json
                    try:
                        dynamic_values = json.loads(dynamic_values)
                    except:
                        dynamic_values = {}

                for field_id, value in dynamic_values.items():
                    try:
                        field_obj = DynamicField.objects.get(id=field_id)
                        StudentDynamicValue.objects.create(
                            student=student,
                            field=field_obj,
                            value=value
                        )
                    except DynamicField.DoesNotExist:
                        pass
            
            # 6. Handle Transaction
            if transaction_details:
                # Same check for stringified JSON
                if isinstance(transaction_details, str):
                    import json
                    try:
                        transaction_details = json.loads(transaction_details)
                    except:
                        transaction_details = {}
                        
                Transaction.objects.create(student=student, **transaction_details)

        return student

    def update(self, instance, validated_data):
        dynamic_values = validated_data.pop('dynamic_values', None)

        # Preserve existing lead_status if an update payload omits or sends a blank/null lead_status
        if 'lead_status' in validated_data:
            raw_lead_status = validated_data.get('lead_status')
            cleaned_lead_status = str(raw_lead_status).strip() if raw_lead_status is not None else ''
            if not cleaned_lead_status:
                validated_data.pop('lead_status', None)
            else:
                validated_data['lead_status'] = cleaned_lead_status
        
        # Update core student fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Update User fields if first_name, last_name, email or mobile changed
        user = instance.user
        updated_user = False
        if 'first_name' in validated_data:
            user.first_name = validated_data['first_name']
            updated_user = True
        if 'last_name' in validated_data:
            user.last_name = validated_data['last_name']
            updated_user = True
        if 'email' in validated_data:
            user.email = validated_data['email']
            updated_user = True
        if updated_user:
            user.save()

        # Handle Files from request.FILES
        request = self.context.get('request')
        if request and request.FILES:
            Document = apps.get_model('core', 'Document')
            DynamicField = apps.get_model('forms_builder', 'DynamicField')
            
            for key, file_obj in request.FILES.items():
                if key.startswith('dynamic_file_'):
                    try:
                        field_id = key.split('_')[-1]
                        field_obj = DynamicField.objects.get(id=field_id)
                        
                        # Use update_or_create logic based on document_type
                        Document.objects.update_or_create(
                            student=instance,
                            document_type=field_obj.label,
                            defaults={'file': file_obj}
                        )
                    except Exception as e:
                        print(f"Error updating dynamic file: {e}")

        # Handle Dynamic Values Update
        if dynamic_values:
            StudentDynamicValue = apps.get_model('forms_builder', 'StudentDynamicValue')
            DynamicField = apps.get_model('forms_builder', 'DynamicField')
            
            if isinstance(dynamic_values, str):
                import json
                try:
                    dynamic_values = json.loads(dynamic_values)
                except:
                    dynamic_values = {}

            for field_id, value in dynamic_values.items():
                try:
                    field_obj = DynamicField.objects.get(id=field_id)
                    # Update if exists, otherwise create
                    val_obj, created = StudentDynamicValue.objects.get_or_create(
                        student=instance,
                        field=field_obj,
                        defaults={'value': value}
                    )
                    if not created:
                        val_obj.value = value
                        val_obj.save()
                except DynamicField.DoesNotExist:
                    pass

        return instance


class KanbanCardSerializer(serializers.ModelSerializer):
    """
    Read-only card payload for the Sales Kanban board (GET /api/students/board/).

    Only the fields KanbanBoard.jsx renders. Names and sources match StudentSerializer,
    and the method fields reuse StudentSerializer's own implementations, so the values
    are identical to what /api/students/ returns for the same student.
    Needs select_related('user', 'program_type', 'course', 'campaign', 'assigned_to').
    """
    program_name = serializers.CharField(source='program_type.name', read_only=True)
    course_name = serializers.CharField(source='course.name', read_only=True)
    campaign_name = serializers.CharField(source='campaign.name', read_only=True)
    created_at = serializers.DateTimeField(source='user.date_joined', read_only=True)
    assigned_to_name = serializers.SerializerMethodField()
    lead_status_display = serializers.SerializerMethodField()
    lead_stage_id = serializers.SerializerMethodField()

    class Meta:
        model = Student
        fields = (
            'id', 'first_name', 'last_name', 'crm_student_id',
            'program_name', 'course_name', 'preferred_contact_time', 'campaign_name',
            'assigned_to_name', 'created_at',
            'lead_status', 'lead_stage_id', 'lead_status_display',
        )
        read_only_fields = fields

    get_assigned_to_name = StudentSerializer.get_assigned_to_name
    _get_status_resolver = StudentSerializer._get_status_resolver
    _get_resolved_status = StudentSerializer._get_resolved_status
    get_lead_status_display = StudentSerializer.get_lead_status_display
    get_lead_stage_id = StudentSerializer.get_lead_stage_id


class StudentFeedbackSerializer(serializers.ModelSerializer):
    mentor_name = serializers.SerializerMethodField()
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    type_display = serializers.CharField(source='get_feedback_type_display', read_only=True)

    class Meta:
        model = StudentFeedback
        fields = ['id', 'student', 'mentor', 'mentor_name', 'feedback_date', 'feedback_type', 'type_display',
                  'status', 'status_display', 'feedback', 'next_followup_date',
                  'customer_number', 'call_direction', 'call_status', 'call_duration',
                  'start_time', 'end_time', 'audio_recording', 'recording_url',
                  'mobile_call_id', 'interaction', 'created_at']
        read_only_fields = ['mentor', 'student', 'interaction']

    def get_mentor_name(self, obj):
        m = obj.mentor
        return (f"{m.first_name} {m.last_name}".strip() or m.username) if m else 'System'

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # Absolute URLs (null when empty), same approach as the Sales LeadInteraction serializer
        audio_url = recording_absolute_url(self.context.get('request'), obj)
        data['audio_recording'] = audio_url if obj.audio_recording else None
        data['recording_url'] = audio_url
        return data


def recording_absolute_url(request, feedback):
    """Absolute URL of a StudentFeedback recording (uploaded file first, then external URL), or None."""
    url = None
    if feedback.audio_recording:
        try:
            url = feedback.audio_recording.url
        except Exception:
            url = None
    if not url:
        url = feedback.recording_url or None
    if url and request is not None and not url.lower().startswith(('http://', 'https://')):
        url = request.build_absolute_uri(url)
    return url

    

from .models import AppIconSchedule

_NOT_LOADED = object()


class AppIconScheduleSerializer(serializers.ModelSerializer):
    """ERP page (SUPER_ADMIN). is_active_now marks only the row /api/app-config/ serves today
    (AppIconSchedule.current_for_today). For lists the view passes that row's id in context as
    'current_schedule_id' (one lookup, not one per row); otherwise it is looked up here."""
    is_active_now = serializers.SerializerMethodField()

    class Meta:
        model = AppIconSchedule
        fields = ['id', 'icon', 'start', 'end', 'note', 'is_active_now']

    def get_is_active_now(self, obj):
        current_id = self.context.get('current_schedule_id', _NOT_LOADED)
        if current_id is _NOT_LOADED:
            current = AppIconSchedule.current_for_today()
            current_id = current.id if current else None
        return obj.id == current_id

    def validate(self, attrs):
        start = attrs.get('start', getattr(self.instance, 'start', None))
        end = attrs.get('end', getattr(self.instance, 'end', None))
        if start and end and start > end:
            raise serializers.ValidationError({'end': 'End date must be on or after the start date.'})
        return attrs
