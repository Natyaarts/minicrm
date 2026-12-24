"""Part A: a request WITHOUT login may write only the public admission form's fields on POST /api/students/."""
import datetime
import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Batch, Course, Program, Student, SubProgram, Transaction
from core.serializers import PUBLIC_FORM_WRITABLE_FIELDS
from crm.utils import get_canonical_converted_stage_id, get_canonical_new_lead_stage_id
from notifications.models import Notification

User = get_user_model()


class PublicFormAllowlistTests(TestCase):
    def setUp(self):
        cache.clear()  # anonymous throttle counters
        self.client = APIClient()
        self.program = Program.objects.create(name='Allowlist Program')
        self.sub = SubProgram.objects.create(program=self.program, name='Allowlist Sub')
        self.course = Course.objects.create(sub_program=self.sub, name='Allowlist Course')
        self.mentor = User.objects.create_user(username='al_mentor', password='x', role='MENTOR')
        self.sales = User.objects.create_user(username='al_sales', password='x', role='SALES')
        self.admin = User.objects.create_user(username='al_admin', password='x', role='ADMIN')
        self.super_admin = User.objects.create_user(username='al_super', password='x', role='SUPER_ADMIN')
        self.batch = Batch.objects.create(name='Allowlist Batch', course=self.course,
                                          start_date=datetime.date(2026, 1, 1), primary_mentor=self.mentor)
        self.converted_id = get_canonical_converted_stage_id()
        self.new_id = get_canonical_new_lead_stage_id()

    def _hostile_payload(self, mobile):
        return {
            'program_type': self.program.id,
            'first_name': 'Hostile',
            'last_name': 'Applicant',
            'mobile': mobile,
            'lead_status': self.converted_id,
            'batch': self.batch.id,
            'academic_status': 'DISCONTINUED',
            'is_active': 'false',
            'assigned_to': self.sales.id,
            'total_fee': '50000',
            'paid_fee': '50000',
            'welcome_sent': 'true',
            'lead_quality': 'QUALITY',
            'cre_update': 'internal note',
            'lms_student_id': 'LMS-1',
        }

    def test_anonymous_post_with_converted_and_batch_is_saved_as_new_lead(self):
        res = self.client.post('/api/students/', self._hostile_payload('9800000001'), format='multipart')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        student = Student.objects.get(pk=res.data['id'])
        self.assertEqual(student.lead_status, self.new_id)
        self.assertIsNone(student.batch_id)
        self.assertEqual(student.academic_status, 'ACTIVE')
        self.assertTrue(student.is_active)
        self.assertIsNone(student.assigned_to_id)
        self.assertEqual(student.total_fee, 0)
        self.assertEqual(student.paid_fee, 0)
        self.assertFalse(student.welcome_sent)
        self.assertEqual(student.lead_quality, 'UNKNOWN')
        self.assertFalse(student.cre_update)
        self.assertFalse(student.lms_student_id)
        # The applicant's own details are still saved
        self.assertEqual(student.first_name, 'Hostile')
        self.assertEqual(student.program_type, self.program)

    def test_normal_public_submission_still_works(self):
        payload = {
            'program_type': self.program.id,
            'first_name': 'Meera',
            'last_name': 'Nair',
            'email': 'meera.nair@example.com',
            'mobile': '9800000002',
            'father_husband_name': 'Raghav',
            'mother_name': 'Lata',
            'dob': '2001-02-03',
            'gender': 'Female',
            'marital_status': 'Single',
            'perm_address': '12 Temple Road',
            'perm_district': 'Thrissur',
            'perm_state': 'Kerala',
            'sub_program': self.sub.id,
            'course': self.course.id,
            'is_active': 'true',
            'dynamic_values': json.dumps({}),
            'transaction_details': json.dumps({'transaction_id': 'pay_TEST123', 'amount': '500'}),
        }
        res = self.client.post('/api/students/', payload, format='multipart')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        student = Student.objects.get(pk=res.data['id'])
        self.assertEqual(student.first_name, 'Meera')
        self.assertEqual(student.email, 'meera.nair@example.com')
        self.assertEqual(student.father_husband_name, 'Raghav')
        self.assertEqual(student.mother_name, 'Lata')
        self.assertEqual(str(student.dob), '2001-02-03')
        self.assertEqual(student.perm_state, 'Kerala')
        self.assertEqual(student.sub_program, self.sub)
        self.assertEqual(student.course, self.course)
        self.assertTrue(student.is_active)
        self.assertEqual(student.lead_status, self.new_id)
        # The form still sends transaction_details; it is now ignored without login (it never created one before either).
        self.assertFalse(Transaction.objects.filter(student=student).exists())

    def test_anonymous_duplicate_is_still_rejected(self):
        first = self.client.post('/api/students/', self._hostile_payload('9800000003'), format='multipart')
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        cache.clear()
        second = self.client.post('/api/students/', self._hostile_payload('9800000003'), format='multipart')
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)

    def test_anonymous_json_fake_transaction_is_ignored(self):
        payload = {'program_type': self.program.id, 'first_name': 'Fake', 'last_name': 'Payer', 'mobile': '9800000006',
                   'transaction_details': {'transaction_id': 'FAKE', 'amount': '99999'}}
        res = self.client.post('/api/students/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        self.assertTrue(Student.objects.filter(pk=res.data['id']).exists())
        self.assertFalse(Transaction.objects.exists())
        self.assertFalse(Notification.objects.filter(title='Payment Received').exists())

    def test_staff_json_transaction_is_unchanged(self):
        self.client.force_authenticate(self.super_admin)
        payload = {'program_type': self.program.id, 'first_name': 'Staff', 'last_name': 'Payer', 'mobile': '9800000007',
                   'transaction_details': {'transaction_id': 'UTR1', 'amount': '2500'}}
        res = self.client.post('/api/students/', payload, format='json')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        tx = Transaction.objects.get(student_id=res.data['id'])
        self.assertEqual((tx.transaction_id, str(tx.amount)), ('UTR1', '2500.00'))
        self.assertTrue(Notification.objects.filter(user=self.admin, title='Payment Received').exists())

    def test_staff_creation_is_unchanged(self):
        self.client.force_authenticate(self.super_admin)
        payload = self._hostile_payload('9800000004')
        payload['is_active'] = 'true'
        res = self.client.post('/api/students/', payload, format='multipart')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        student = Student.objects.get(pk=res.data['id'])
        self.assertEqual(student.lead_status, self.converted_id)
        self.assertEqual(student.batch_id, self.batch.id)
        self.assertEqual(student.academic_status, 'DISCONTINUED')
        self.assertEqual(student.assigned_to_id, self.sales.id)
        self.assertEqual(str(student.total_fee), '50000.00')
        self.assertEqual(student.cre_update, 'internal note')

    def test_sales_creation_is_unchanged(self):
        # SALES: own lead auto-assigned (perform_create), assigned_to read-only as before, other fields writable
        self.client.force_authenticate(self.sales)
        payload = self._hostile_payload('9800000005')
        payload['is_active'] = 'true'
        payload['assigned_to'] = self.admin.id
        res = self.client.post('/api/students/', payload, format='multipart')
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        student = Student.objects.get(pk=res.data['id'])
        self.assertEqual(student.assigned_to_id, self.sales.id)
        self.assertEqual(student.lead_status, self.converted_id)
        self.assertEqual(student.batch_id, self.batch.id)

    def test_allowlist_has_no_internal_fields(self):
        for name in ('transaction_details', 'lead_status', 'batch', 'academic_status', 'is_active', 'assigned_to', 'campaign',
                     'total_fee', 'paid_fee', 'fee_due_date', 'duplicate_of', 'user', 'crm_student_id',
                     'welcome_sent', 'lead_quality', 'cre_update', 'sales_section', 'meta_lead_id'):
            self.assertNotIn(name, PUBLIC_FORM_WRITABLE_FIELDS)
