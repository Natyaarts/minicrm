"""
Campaign "Add Lead Manually": POST /api/crm/campaigns/{id}/add_lead/ and GET .../add_lead_options/.
Allowed: Super Admin, Head - Sales, Sales Team Lead. Everyone else 403.
"""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Program, Student
from crm.models import Campaign, LeadInteraction
from crm.utils import can_add_manual_campaign_lead, is_sales_team_lead
from hrms.models import Department, Designation, EmployeeProfile

User = get_user_model()


def add_url(campaign):
    return f'/api/crm/campaigns/{campaign.id}/add_lead/'


OPTIONS_URL = '/api/crm/campaigns/add_lead_options/'


class ManualCampaignLeadTests(TestCase):
    def setUp(self):
        cache.clear()  # DRF throttle counters live in the LocMem cache

    @classmethod
    def setUpTestData(cls):
        self = cls  # created once per class (users without passwords: no slow hashing)
        self.prog_regular = Program.objects.create(name='Natya', slug='natya')
        self.prog_ca = Program.objects.create(name='Natya Career Academy', slug='nca')

        sales = Department.objects.create(name='Sales')
        marketing = Department.objects.create(name='Marketing')
        d_head = Designation.objects.create(name='Head - Sales', department=sales, permission_role='SALES')
        d_tl = Designation.objects.create(name='Sales - Team Lead', department=sales, permission_role='SALES')
        d_mgr = Designation.objects.create(name='Sales Manager', department=sales, permission_role='SALES')
        d_bde = Designation.objects.create(name='BDE', department=sales, permission_role='SALES')
        d_mkt_tl = Designation.objects.create(name='Team Lead', department=marketing, permission_role='EMPLOYEE')

        self.superadmin = User.objects.create_user(username='super', role='SUPER_ADMIN')
        self.django_su = User.objects.create_superuser(username='djsu', email='su@x.io', password=None)
        self.admin = User.objects.create_user(username='admin', role='ADMIN')
        self.marketer = User.objects.create_user(username='marketer', role='MARKETER')
        self.mentor = User.objects.create_user(username='mentor', role='MENTOR')
        self.student_user = User.objects.create_user(username='stud', role='STUDENT')

        self.head = cls.make_user('head', 'SALES', d_head)
        self.tl = cls.make_user('tl', 'SALES', d_tl, reports_to=self.head)
        self.tl_regular = cls.make_user('tl_reg', 'SALES', d_tl, section='REGULAR')
        self.manager = cls.make_user('mgr', 'SALES', d_mgr)  # check_is_sales_manager True, but not allowed here
        self.mkt_tl = cls.make_user('mkt_tl', 'SALES', d_mkt_tl)  # "team lead" but not in a sales department
        self.bde_reg = cls.make_user('bde_reg', 'SALES', d_bde, reports_to=self.tl, section='REGULAR')
        self.bde_ca = cls.make_user('bde_ca', 'SALES', d_bde, reports_to=self.tl, section='CAREER_ACADEMY')
        self.bde_both = cls.make_user('bde_both', 'SALES', d_bde, reports_to=self.tl, section='BOTH')
        self.bde_outside = cls.make_user('bde_out', 'SALES', d_bde, section='REGULAR')  # not in tl's team
        self.bde_reg_team2 = cls.make_user('bde_reg2', 'SALES', d_bde, reports_to=self.tl_regular, section='REGULAR')
        self.bde_inactive = cls.make_user('bde_off', 'SALES', d_bde, reports_to=self.tl, section='REGULAR')
        self.bde_inactive.is_active = False
        self.bde_inactive.save()

        self.camp_reg = Campaign.objects.create(name='Regular FB', section='REGULAR', platform='FACEBOOK')
        self.camp_ca = Campaign.objects.create(name='CA Walk-in', section='CAREER_ACADEMY', platform='WALKIN')
        self.camp_both = Campaign.objects.create(name='Both Google', section='BOTH', platform='GOOGLE')
        self.camp_paused = Campaign.objects.create(name='Paused', section='REGULAR', status='PAUSED')
        self.camp_done = Campaign.objects.create(name='Done', section='REGULAR', status='COMPLETED')
        self.camp_sheet = Campaign.objects.create(name='Sheet', section='REGULAR', google_spreadsheet_id='abc',
                                                  google_sheet_name='Sheet1', google_auto_sync=True)

    @staticmethod
    def make_user(username, role, designation, reports_to=None, section='BOTH'):
        user = User.objects.create_user(username=username, role=role, sales_section=section,
                                        first_name=username.title())
        profile = EmployeeProfile.objects.get(user=user)  # created by the hrms post_save signal
        profile.department = designation.department
        profile.designation = designation
        profile.reporting_to = reports_to.hrms_profile if reports_to else None
        profile.save()
        return User.objects.get(pk=user.pk)

    def client_for(self, user):
        api = APIClient()
        api.force_authenticate(user)
        return api

    def payload(self, **overrides):
        data = {
            'section': 'REGULAR', 'first_name': 'Ravi', 'last_name': 'Kumar', 'country_code': '+91',
            'phone': '98765 43210', 'email': 'ravi@gmail.com', 'city': 'Kochi', 'course': 'Bharatanatyam',
            'assigned_to': self.bde_reg.id, 'note': 'Walked in on Sunday',
        }
        data.update(overrides)
        return data

    def post(self, user, campaign=None, **overrides):
        cache.clear()  # loops send many writes: keep the existing 5/sec write-burst throttle out of the way
        return self.client_for(user).post(add_url(campaign or self.camp_reg), self.payload(**overrides), format='json')

    # ------------------------------------------------------------ access

    def test_helpers(self):
        self.assertTrue(is_sales_team_lead(self.tl))
        self.assertFalse(is_sales_team_lead(self.mkt_tl))
        self.assertFalse(is_sales_team_lead(self.manager))
        for u in (self.superadmin, self.django_su, self.head, self.tl):
            self.assertTrue(can_add_manual_campaign_lead(u), u.username)
        for u in (self.admin, self.marketer, self.mentor, self.student_user, self.manager, self.mkt_tl, self.bde_reg):
            self.assertFalse(can_add_manual_campaign_lead(u), u.username)

    def test_allowed_roles_can_add(self):
        for i, user in enumerate((self.superadmin, self.django_su, self.head, self.tl)):
            res = self.post(user, phone=f'98765000{i:02d}', email=f'x{i}@gmail.com')
            self.assertEqual(res.status_code, 201, (user.username, res.content))

    def test_refused_roles_get_403_and_nothing_is_created(self):
        before = Student.objects.count()
        for user in (self.admin, self.marketer, self.mentor, self.student_user, self.manager, self.mkt_tl, self.bde_reg):
            res = self.post(user)
            self.assertEqual(res.status_code, 403, (user.username, res.content))
            res = self.client_for(user).get(OPTIONS_URL)
            self.assertEqual(res.status_code, 403, user.username)
        self.assertEqual(Student.objects.count(), before)

    def test_anonymous_refused(self):
        res = APIClient().post(add_url(self.camp_reg), self.payload(), format='json')
        self.assertIn(res.status_code, (401, 403))

    def test_user_payload_flag(self):
        for user, expected in ((self.superadmin, True), (self.head, True), (self.tl, True),
                               (self.admin, False), (self.marketer, False), (self.bde_reg, False)):
            res = self.client_for(user).get('/api/auth/me/')
            self.assertEqual(res.status_code, 200)
            self.assertIs(res.json()['can_add_manual_lead'], expected, user.username)

    # ------------------------------------------------------------ the created lead

    def test_lead_fields_created_by_and_note(self):
        res = self.post(self.head)
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        lead = Student.objects.get(crm_student_id=body['crm_id'])
        self.assertEqual(body['assigned_to'], self.bde_reg.id)
        self.assertEqual(body['assigned_to_name'], 'Bde_Reg')
        self.assertEqual(lead.mobile, '+919876543210')
        self.assertEqual(lead.email, 'ravi@gmail.com')
        self.assertEqual(lead.campaign, self.camp_reg)
        self.assertEqual(lead.sales_section, 'REGULAR')
        self.assertEqual(lead.program_type, self.prog_regular)
        self.assertEqual(lead.assigned_to, self.bde_reg)
        self.assertEqual(lead.created_by, self.head)
        self.assertEqual(lead.perm_city, 'Kochi')
        self.assertEqual(lead.lms_course_names, 'Bharatanatyam')
        self.assertEqual(lead.cre_update, 'Walked in on Sunday')
        self.assertTrue(lead.crm_student_id.startswith('NATYA-'))
        self.assertNotEqual(lead.lead_status, 'DUPLICATE')
        self.assertFalse(lead.user.has_usable_password())
        self.assertEqual(lead.user.role, 'STUDENT')
        self.assertTrue(LeadInteraction.objects.filter(student=lead, author=self.head, interaction_type='NOTE',
                                                       notes='Added manually by Head.').exists())

    def test_never_reuses_existing_user_account(self):
        # A staff account whose username equals the lead's email must not be attached to the lead
        User.objects.create_user(username='ravi@gmail.com', role='EMPLOYEE')
        res = self.post(self.superadmin)
        self.assertEqual(res.status_code, 201, res.content)
        lead = Student.objects.get(crm_student_id=res.json()['crm_id'])
        self.assertTrue(lead.user.username.startswith('manual_'))
        self.assertEqual(User.objects.filter(username='ravi@gmail.com').first().role, 'EMPLOYEE')

    def test_no_meta_event_and_no_admin_notification(self):
        from notifications.models import Notification
        from crm.models import MetaConversionEvent
        m_before = MetaConversionEvent.objects.count()
        self.assertEqual(self.post(self.superadmin).status_code, 201)
        self.assertEqual(MetaConversionEvent.objects.count(), m_before)
        self.assertFalse(Notification.objects.filter(user__role__in=['ADMIN', 'SUPER_ADMIN']).exists())
        # The existing lead_assignment_notification signal still tells the assigned BDE (same as imports)
        self.assertEqual(list(Notification.objects.values_list('user_id', 'title')), [(self.bde_reg.id, 'New Lead Assigned')])

    def test_appears_in_leads_table_and_campaign_count(self):
        res = self.post(self.superadmin)
        lead_id = res.json()['id']
        rows = self.client_for(self.superadmin).get('/api/students/', {'campaign_only': 'true', 'page_size': 100}).json()
        rows = rows['results'] if isinstance(rows, dict) else rows
        row = next(r for r in rows if r['id'] == lead_id)
        self.assertEqual(row['created_by_name'], 'super')  # no first/last name: username
        self.assertEqual(row['created_by'], self.superadmin.id)
        camp = self.client_for(self.superadmin).get(f'/api/crm/campaigns/{self.camp_reg.id}/').json()
        self.assertEqual(camp['lead_count'], 1)

    # ------------------------------------------------------------ created_by cannot be set or changed

    def test_created_by_is_read_only_everywhere(self):
        res = self.post(self.head, created_by=self.admin.id)
        lead = Student.objects.get(crm_student_id=res.json()['crm_id'])
        self.assertEqual(lead.created_by, self.head)  # client value ignored

        api = self.client_for(self.superadmin)
        res = api.patch(f'/api/students/{lead.id}/', {'created_by': self.admin.id}, format='json')
        self.assertIn(res.status_code, (200, 400))
        res = api.put(f'/api/students/{lead.id}/', {'first_name': 'Ravi', 'program_type': self.prog_regular.id,
                                                   'created_by': self.admin.id}, format='json')
        lead.refresh_from_db()
        self.assertEqual(lead.created_by, self.head)

        # POST students/ cannot set it either
        res = api.post('/api/students/', {'first_name': 'Other', 'mobile': '9811111111', 'program_type': self.prog_regular.id,
                                          'created_by': self.admin.id}, format='json')
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIsNone(Student.objects.get(mobile='+919811111111').created_by)

    # ------------------------------------------------------------ section and campaign

    def test_each_section(self):
        res = self.post(self.superadmin, campaign=self.camp_ca, section='CAREER_ACADEMY', assigned_to=self.bde_ca.id)
        self.assertEqual(res.status_code, 201, res.content)
        lead = Student.objects.get(crm_student_id=res.json()['crm_id'])
        self.assertEqual(lead.sales_section, 'CAREER_ACADEMY')
        self.assertEqual(lead.program_type, self.prog_ca)

    def test_both_campaign_saves_chosen_section(self):
        res = self.post(self.superadmin, campaign=self.camp_both, section='CAREER_ACADEMY', assigned_to=self.bde_both.id)
        self.assertEqual(res.status_code, 201, res.content)
        lead = Student.objects.get(crm_student_id=res.json()['crm_id'])
        self.assertEqual(lead.sales_section, 'CAREER_ACADEMY')
        self.assertEqual(lead.campaign, self.camp_both)

    def test_section_both_or_invalid_rejected(self):
        for section in ('BOTH', '', 'XYZ'):
            res = self.post(self.superadmin, section=section)
            self.assertEqual(res.status_code, 400, section)

    def test_mismatched_campaign_rejected(self):
        res = self.post(self.superadmin, campaign=self.camp_ca, section='REGULAR')
        self.assertEqual(res.status_code, 400)
        self.assertIn('campaign', res.json())

    def test_paused_and_completed_campaigns_rejected(self):
        for camp in (self.camp_paused, self.camp_done):
            res = self.post(self.superadmin, campaign=camp)
            self.assertEqual(res.status_code, 400, camp.name)
            self.assertIn('campaign', res.json())

    def test_sheet_linked_campaign_allowed(self):
        self.assertEqual(self.post(self.superadmin, campaign=self.camp_sheet).status_code, 201)

    def test_user_limited_to_one_section(self):
        # tl_regular: sales_section REGULAR
        res = self.post(self.tl_regular, campaign=self.camp_both, section='CAREER_ACADEMY', assigned_to=self.bde_reg_team2.id)
        self.assertEqual(res.status_code, 403)
        # The other section's campaign is outside the existing section scope: 404
        res = self.post(self.tl_regular, campaign=self.camp_ca, section='CAREER_ACADEMY')
        self.assertEqual(res.status_code, 404)
        res = self.post(self.tl_regular, assigned_to=self.bde_reg_team2.id)
        self.assertEqual(res.status_code, 201, res.content)

        opts = self.client_for(self.tl_regular).get(OPTIONS_URL).json()
        self.assertEqual(opts['locked_section'], 'REGULAR')
        self.assertEqual([s['value'] for s in opts['sections']], ['REGULAR'])
        res = self.client_for(self.tl_regular).get(OPTIONS_URL, {'lead_section': 'CAREER_ACADEMY'})
        self.assertEqual(res.status_code, 403)

    def test_options_campaigns_and_walkin_default(self):
        opts = self.client_for(self.superadmin).get(OPTIONS_URL).json()
        self.assertIsNone(opts['locked_section'])
        self.assertEqual(opts['campaigns'], [])

        opts = self.client_for(self.superadmin).get(OPTIONS_URL, {'lead_section': 'REGULAR'}).json()
        names = {c['name'] for c in opts['campaigns']}
        self.assertEqual(names, {'Regular FB', 'Both Google', 'Sheet'})  # no paused / completed / CA
        self.assertIsNone(opts['default_campaign_id'])  # no WALKIN in REGULAR
        bde_ids = {b['id'] for b in opts['bdes']}
        self.assertIn(self.bde_reg.id, bde_ids)
        self.assertIn(self.bde_both.id, bde_ids)
        self.assertNotIn(self.bde_ca.id, bde_ids)
        self.assertNotIn(self.bde_inactive.id, bde_ids)

        opts = self.client_for(self.superadmin).get(OPTIONS_URL, {'lead_section': 'CAREER_ACADEMY'}).json()
        self.assertEqual(opts['default_campaign_id'], self.camp_ca.id)
        self.assertEqual(next(c for c in opts['campaigns'] if c['id'] == self.camp_ca.id)['platform_display'], 'Walk-in / Offline')

    def test_two_walkins_no_default(self):
        Campaign.objects.create(name='CA Walk-in 2', section='CAREER_ACADEMY', platform='WALKIN')
        opts = self.client_for(self.superadmin).get(OPTIONS_URL, {'lead_section': 'CAREER_ACADEMY'}).json()
        self.assertIsNone(opts['default_campaign_id'])

    # ------------------------------------------------------------ BDE

    def test_mismatched_bde_rejected(self):
        res = self.post(self.superadmin, assigned_to=self.bde_ca.id)  # CA-only BDE on a REGULAR lead
        self.assertEqual(res.status_code, 400)
        self.assertIn('assigned_to', res.json())

    def test_inactive_or_non_sales_assignee_rejected(self):
        for target in (self.bde_inactive, self.admin, self.mentor):
            res = self.post(self.superadmin, assigned_to=target.id)
            self.assertEqual(res.status_code, 400, target.username)

    def test_bde_working_in_both_sections_allowed(self):
        self.assertEqual(self.post(self.superadmin, assigned_to=self.bde_both.id).status_code, 201)

    def test_assignee_required(self):
        self.assertEqual(self.post(self.superadmin, assigned_to='').status_code, 400)

    def test_team_lead_outside_team_rejected(self):
        res = self.post(self.tl, assigned_to=self.bde_outside.id)
        self.assertEqual(res.status_code, 403)
        self.assertFalse(Student.objects.filter(mobile='+919876543210').exists())
        opts = self.client_for(self.tl).get(OPTIONS_URL, {'lead_section': 'REGULAR'}).json()
        ids = {b['id'] for b in opts['bdes']}
        self.assertIn(self.bde_reg.id, ids)
        self.assertIn(self.bde_both.id, ids)
        self.assertNotIn(self.bde_outside.id, ids)

    def test_head_can_assign_outside_any_team(self):
        self.assertEqual(self.post(self.head, assigned_to=self.bde_outside.id).status_code, 201)

    # ------------------------------------------------------------ auto-assign

    def test_auto_assign_picks_valid_bde(self):
        self.camp_reg.auto_assign_to.set([self.bde_reg, self.bde_outside])
        picked = set()
        for i in range(3):
            res = self.post(self.superadmin, assigned_to='auto', phone=f'90000000{i:02d}', email='')
            self.assertEqual(res.status_code, 201, res.content)
            picked.add(res.json()['assigned_to'])
        self.assertEqual(picked, {self.bde_reg.id, self.bde_outside.id})

    def test_auto_assign_skips_wrong_section_reps(self):
        self.camp_reg.auto_assign_to.set([self.bde_ca, self.bde_reg])
        for i in range(3):
            res = self.post(self.superadmin, assigned_to='auto', phone=f'90000001{i:02d}', email='')
            self.assertEqual(res.json()['assigned_to'], self.bde_reg.id)

    def test_auto_assign_not_for_team_lead(self):
        self.camp_reg.auto_assign_to.set([self.bde_reg])
        self.assertEqual(self.post(self.tl, assigned_to='auto').status_code, 403)
        opts = self.client_for(self.tl).get(OPTIONS_URL, {'lead_section': 'REGULAR'}).json()
        self.assertFalse(opts['can_auto_assign'])
        self.assertFalse(any(c['auto_assign_available'] for c in opts['campaigns']))

    def test_auto_assign_unavailable_without_list_or_on_both_campaign(self):
        self.assertEqual(self.post(self.superadmin, assigned_to='auto').status_code, 400)  # empty list
        self.camp_both.auto_assign_to.set([self.bde_both, self.bde_ca])
        res = self.post(self.superadmin, campaign=self.camp_both, assigned_to='auto')
        self.assertEqual(res.status_code, 400)
        self.camp_both.refresh_from_db()
        self.assertIsNone(self.camp_both.last_assigned_bde)  # round-robin pointer untouched
        opts = self.client_for(self.head).get(OPTIONS_URL, {'lead_section': 'REGULAR'}).json()
        self.assertFalse(next(c for c in opts['campaigns'] if c['id'] == self.camp_both.id)['auto_assign_available'])

    # ------------------------------------------------------------ duplicates

    def test_duplicate_phone(self):
        first = self.post(self.superadmin)
        dup = self.post(self.superadmin, email='other@gmail.com', phone='9876543210')
        self.assertEqual(dup.status_code, 409)
        body = dup.json()
        self.assertEqual(body['error'], 'Already exists')
        self.assertEqual(body['crm_id'], first.json()['crm_id'])
        self.assertEqual(body['owner'], 'Bde_Reg')
        self.assertEqual(Student.objects.filter(mobile='+919876543210').count(), 1)
        self.assertFalse(Student.objects.filter(lead_status='DUPLICATE').exists())

    def test_duplicate_email(self):
        self.post(self.superadmin)
        dup = self.post(self.superadmin, phone='9123456780', email='RAVI@gmail.com')
        self.assertEqual(dup.status_code, 409)
        self.assertFalse(Student.objects.filter(mobile='+919123456780').exists())

    def test_duplicate_of_imported_lead_without_owner(self):
        lead_user = User.objects.create_user(username='imp', role='STUDENT')
        Student.objects.create(user=lead_user, crm_student_id='IMP-1', program_type=self.prog_regular,
                               mobile='+971501234567')
        dup = self.post(self.superadmin, country_code='+971', phone='50 123 4567', email='')
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json()['crm_id'], 'IMP-1')
        self.assertIsNone(dup.json()['owner'])

    # ------------------------------------------------------------ duplicate message details

    def test_duplicate_matched_field_phone(self):
        self.post(self.superadmin)
        body = self.post(self.superadmin, email='other@gmail.com', phone='098765 43210').json()
        self.assertEqual(body['matched_field'], 'phone')

    def test_duplicate_matched_field_email(self):
        self.post(self.superadmin)
        body = self.post(self.superadmin, phone='9123456780', email=' RAVI@Gmail.com ').json()
        self.assertEqual(body['matched_field'], 'email')

    def test_duplicate_matched_field_phone_and_email(self):
        self.post(self.superadmin)
        body = self.post(self.superadmin).json()  # same phone and same email
        self.assertEqual(body['matched_field'], 'phone_and_email')

    def test_duplicate_visible_lead_has_status_and_lead_id(self):
        first = self.post(self.superadmin).json()
        dup = self.post(self.head, email='other@gmail.com')
        self.assertEqual(dup.status_code, 409)
        body = dup.json()
        self.assertTrue(body['can_view'])
        self.assertFalse(body['deleted'])
        self.assertEqual(body['lead_id'], first['id'])
        self.assertEqual(body['status'], 'New Lead')
        self.assertEqual(body['owner'], 'Bde_Reg')
        # The lead the "View existing lead" button opens is reachable through the normal endpoint
        self.assertEqual(self.client_for(self.head).get(f"/api/students/{first['id']}/").status_code, 200)

    def test_duplicate_not_visible_has_no_status_or_lead_id(self):
        # Existing Career Academy lead owned by a CA BDE: outside tl_regular's (REGULAR) scope
        first = self.post(self.superadmin, campaign=self.camp_ca, section='CAREER_ACADEMY',
                          assigned_to=self.bde_ca.id, email='').json()
        dup = self.post(self.tl_regular, assigned_to=self.bde_reg_team2.id, email='')
        self.assertEqual(dup.status_code, 409)
        body = dup.json()
        self.assertFalse(body['can_view'])
        self.assertNotIn('status', body)
        self.assertNotIn('lead_id', body)
        self.assertEqual(set(body), {'error', 'matched_field', 'crm_id', 'owner', 'deleted', 'can_view'})
        self.assertEqual(body['crm_id'], first['crm_id'])
        self.assertEqual(body['owner'], 'Bde_Ca')
        self.assertEqual(body['matched_field'], 'phone')
        # and the lead really is hidden from that user
        self.assertEqual(self.client_for(self.tl_regular).get(f"/api/students/{first['id']}/").status_code, 404)

    def test_duplicate_of_deleted_lead(self):
        first = self.post(self.superadmin).json()
        Student.objects.filter(pk=first['id']).update(is_active=False)  # soft-deleted (in trash)
        dup = self.post(self.superadmin, email='')
        self.assertEqual(dup.status_code, 409)
        body = dup.json()
        self.assertTrue(body['deleted'])
        self.assertFalse(body['can_view'])
        self.assertNotIn('status', body)
        self.assertNotIn('lead_id', body)
        self.assertEqual(body['crm_id'], first['crm_id'])
        self.assertEqual(body['owner'], 'Bde_Reg')
        lead = Student.objects.get(pk=first['id'])
        self.assertFalse(lead.is_active)  # not restored
        self.assertEqual(Student.objects.count(), 1)  # nothing created

    def test_duplicate_creates_nothing_and_keeps_round_robin(self):
        self.camp_reg.auto_assign_to.set([self.bde_reg, self.bde_outside])
        self.post(self.superadmin, assigned_to='auto')
        self.camp_reg.refresh_from_db()
        pointer = self.camp_reg.last_assigned_bde_id
        users_before, students_before = User.objects.count(), Student.objects.count()
        notes_before = LeadInteraction.objects.count()
        self.assertEqual(self.post(self.superadmin, assigned_to='auto').status_code, 409)
        self.camp_reg.refresh_from_db()
        self.assertEqual(self.camp_reg.last_assigned_bde_id, pointer)
        self.assertEqual((User.objects.count(), Student.objects.count(), LeadInteraction.objects.count()),
                         (users_before, students_before, notes_before))

    # ------------------------------------------------------------ phone numbers

    def test_foreign_numbers_saved_with_country_code(self):
        cases = [('+971', '50 123 4567', '+971501234567'),
                 ('+1', '(202) 555-0123', '+12025550123'),
                 ('+44', '07911 123456', '+447911123456'),
                 ('91', '098765-43211', '+919876543211')]
        for i, (cc, phone, expected) in enumerate(cases):
            res = self.post(self.superadmin, country_code=cc, phone=phone, email='')
            self.assertEqual(res.status_code, 201, (cc, phone, res.content))
            self.assertEqual(Student.objects.get(crm_student_id=res.json()['crm_id']).mobile, expected)

    def test_invalid_phone_numbers(self):
        cases = [('+91', '12345'), ('+91', '919876543210'), ('+91', 'abc9876543'), ('+91', ''),
                 ('', '9876543210'), ('+0', '9876543210'), ('+12345', '9876543210'),
                 ('+44', '123'), ('+65', '81234567')]  # +65 + 8 digits would be re-normalized to +91...
        for cc, phone in cases:
            res = self.post(self.superadmin, country_code=cc, phone=phone, email='')
            self.assertEqual(res.status_code, 400, (cc, phone, res.content))
        self.assertEqual(Student.objects.count(), 0)

    def test_invalid_email_and_missing_first_name(self):
        self.assertEqual(self.post(self.superadmin, email='not-an-email').status_code, 400)
        self.assertEqual(self.post(self.superadmin, first_name='  ').status_code, 400)
        self.assertEqual(self.post(self.superadmin, first_name='x' * 51).status_code, 400)
