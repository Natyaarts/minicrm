"""Other screens that convert a student start the workflow too, when called with real login credentials."""
import datetime

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from crm.models import LeadInteraction
from enrollment.models import EnrollmentSettings, EnrollmentWorkflow as W
from enrollment.tests.base import EnrollmentTestBase
from telephony.models import SmartfloCall
from telephony.tests.base import TelephonyTestCase
from users.models import UserAuthToken

User = get_user_model()


class ConversionPathTests(EnrollmentTestBase):
    def test_mark_as_paid_starts(self):
        s = self.student(status='PAYMENT_PENDING', batch=self.batch, total_fee=100)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client_for(self.super_admin).post(f'/api/students/{s.pk}/mark_as_paid/')
        self.assertEqual(res.status_code, 200, res.content)
        s.refresh_from_db()
        self.assertEqual(s.lead_status, self.converted)
        wf = self.wf(s)
        self.assertEqual((wf.source, wf.created_by, wf.stage),
                         (W.SOURCE_CONVERSION, self.super_admin, W.STAGE_PENDING_MENTOR))

    def test_crm_interaction_create_with_pipeline_status_starts(self):
        s = self.student(batch=self.batch, assigned_to=self.sales)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client_for(self.sales).post('/api/crm/interactions/', {
                'student': s.pk, 'interaction_type': 'NOTE', 'notes': 'paid, joining',
                'pipeline_status': self.converted}, format='json')
        self.assertIn(res.status_code, (200, 201), res.content)
        s.refresh_from_db()
        self.assertEqual(s.lead_status, self.converted)
        self.assertEqual(self.wf(s).created_by, self.sales)

    def test_crm_interaction_update_with_pipeline_status_starts(self):
        s = self.student(batch=self.batch, assigned_to=self.sales)
        li = LeadInteraction.objects.create(student=s, author=self.sales, interaction_type='NOTE', notes='x')
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client_for(self.sales).patch(f'/api/crm/interactions/{li.pk}/',
                                                    {'pipeline_status': self.converted}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.wf(s).created_by, self.sales)


class TelephonyNotesPathTests(TelephonyTestCase):
    def test_call_notes_pipeline_status_starts(self):
        from core.models import Batch, Course, SubProgram
        from crm.utils import get_canonical_converted_stage_id
        mentor = User.objects.create_user(username='tel_mentor', password='x', role='MENTOR')
        sub = SubProgram.objects.create(program=self.program, name='S')
        course = Course.objects.create(sub_program=sub, name='C')
        batch = Batch.objects.create(name='TB', course=course, start_date=datetime.date(2026, 1, 1),
                                     primary_mentor=mentor)
        self.lead.batch = batch
        self.lead.save()
        es = EnrollmentSettings.load()
        es.go_live_at = timezone.now() - datetime.timedelta(hours=1)
        es.save()
        self.start_click_to_call(ref_id='R-ENR')
        call = SmartfloCall.objects.get(ref_id='R-ENR')
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {UserAuthToken.objects.create(user=self.sales).key}')
        converted = get_canonical_converted_stage_id()
        with self.captureOnCommitCallbacks(execute=True):
            res = client.post(f'/api/telephony/calls/{call.pk}/notes/',
                              {'notes': 'joined', 'pipeline_status': converted}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        wf = W.objects.get(student=self.lead)
        self.assertEqual((wf.created_by, wf.mentor, wf.stage), (self.sales, mentor, W.STAGE_PENDING_MENTOR))
