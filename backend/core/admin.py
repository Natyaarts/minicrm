from django.contrib import admin
from .models import Program, SubProgram, Course, Batch, Student, Transaction, Document

@admin.register(Program)
class ProgramAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug')
    search_fields = ('name',)

@admin.register(SubProgram)
class SubProgramAdmin(admin.ModelAdmin):
    list_display = ('name', 'program')
    list_filter = ('program',)
    search_fields = ('name',)

@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('name', 'sub_program', 'fee_amount')
    list_filter = ('sub_program',)
    search_fields = ('name',)

@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ('name', 'course', 'start_date', 'end_date', 'primary_mentor')
    list_filter = ('course', 'start_date')
    search_fields = ('name',)

@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ('first_name', 'last_name', 'crm_student_id', 'assigned_to', 'lead_status', 'sales_section', 'campaign', 'program_type', 'is_active')
    list_filter = ('lead_status', 'assigned_to', 'sales_section', 'campaign', 'program_type', 'sub_program', 'course', 'is_active')
    list_editable = ('assigned_to', 'lead_status', 'sales_section')
    search_fields = ('first_name', 'last_name', 'crm_student_id', 'email', 'mobile')
    raw_id_fields = ('user',)

    def save_model(self, request, obj, form, change):
        # Owner changes made in the admin (form or list_editable) are logged with source 'admin'
        obj._ownership_source = 'admin'
        obj._ownership_changed_by = request.user
        super().save_model(request, obj, form, change)

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ('transaction_id', 'student', 'amount', 'date')
    search_fields = ('transaction_id', 'student__first_name', 'student__last_name')

@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('student', 'document_type', 'uploaded_at')
    list_filter = ('document_type',)
    search_fields = ('student__first_name', 'student__last_name')

from .models import Exam, Question, QuestionOption, StudentSubmission

@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    list_display = ('title', 'batch', 'exam_type', 'date', 'is_published')
    list_filter = ('exam_type', 'is_published', 'batch')

@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ('text', 'exam', 'question_type', 'marks')
    list_filter = ('exam', 'question_type')

@admin.register(QuestionOption)
class QuestionOptionAdmin(admin.ModelAdmin):
    list_display = ('option_text', 'question', 'is_correct')
    list_filter = ('is_correct',)

@admin.register(StudentSubmission)
class StudentSubmissionAdmin(admin.ModelAdmin):
    list_display = ('student', 'exam', 'score', 'is_submitted')
    list_filter = ('exam', 'is_submitted')


from django import forms
from .models import AppIconSchedule


class AppIconScheduleForm(forms.ModelForm):
    class Meta:
        model = AppIconSchedule
        fields = '__all__'

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start'), cleaned.get('end')
        if start and end and start > end:
            raise forms.ValidationError('Start date must be on or before the end date.')
        return cleaned


@admin.register(AppIconSchedule)
class AppIconScheduleAdmin(admin.ModelAdmin):
    form = AppIconScheduleForm
    list_display = ('icon', 'start', 'end')
