from django.test import TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from core.models import Student, Program
from crm.models import LeadInteraction

User = get_user_model()


class LeadCountAndFilterAuditTestCase(TestCase):
    """
    Comprehensive test suite auditing lead counts and filtering logic across:
    - StudentViewSet (GET /api/students/)
    - DashboardStatsView (GET /api/crm/dashboard-stats/)
    - MarketingDashboardView (GET /api/crm/marketing-dashboard/)
    - CampaignSerializer / CampaignViewSet.report (GET /api/crm/campaigns/ and /report/)
    - StudentViewSet.export_leads_csv (GET /api/students/export_leads_csv/)
    """

    def setUp(self):
        from datetime import datetime, timedelta
        from django.utils import timezone
        from core.models import SubProgram, Course
        from .models import Campaign, PipelineStage

        self.stage_new, _ = PipelineStage.objects.get_or_create(
            name='New Lead', defaults={'order': 1, 'is_default': True}
        )
        self.stage_followup, _ = PipelineStage.objects.get_or_create(
            name='Follow-up', defaults={'order': 2}
        )
        self.stage_payment, _ = PipelineStage.objects.get_or_create(
            name='Payment Pending', defaults={'order': 3}
        )
        self.stage_converted, _ = PipelineStage.objects.get_or_create(
            name='Converted', defaults={'order': 4}
        )
        self.stage_dropped, _ = PipelineStage.objects.get_or_create(
            name='Dropped', defaults={'order': 5}
        )

        self.admin = User.objects.create_user(
            username='admin_lead_audit',
            email='admin_lead_audit@example.com',
            password='password123',
            role='SUPER_ADMIN',
            first_name='Super',
            last_name='Admin',
        )
        self.bde1 = User.objects.create_user(
            username='bde1_lead_audit',
            email='bde1_lead_audit@example.com',
            password='password123',
            role='SALES',
            sales_section='REGULAR',
            first_name='Priya',
            last_name='Sharma',
        )
        self.bde2 = User.objects.create_user(
            username='bde2_lead_audit',
            email='bde2_lead_audit@example.com',
            password='password123',
            role='SALES',
            sales_section='CAREER_ACADEMY',
            first_name='Rahul',
            last_name='Verma',
        )

        self.prog1 = Program.objects.create(name='Bharatanatyam Program')
        self.prog2 = Program.objects.create(name='Kathak Career Academy')
        self.subprog1 = SubProgram.objects.create(program=self.prog1, name='Beginner Level')
        self.subprog2 = SubProgram.objects.create(program=self.prog2, name='Diploma Track')
        self.course1 = Course.objects.create(sub_program=self.subprog1, name='Bharatanatyam 101', fee_amount=5000)
        self.course2 = Course.objects.create(sub_program=self.subprog2, name='Kathak Diploma', fee_amount=15000)

        self.camp1 = Campaign.objects.create(name='Meta Summer Campaign', section='REGULAR', budget=10000)
        self.camp2 = Campaign.objects.create(name='Google Career Campaign', section='CAREER_ACADEMY', budget=20000)

        self.today = timezone.now().date()
        self.yesterday = self.today - timedelta(days=1)
        self.five_days_ago = self.today - timedelta(days=5)

        def create_lead(
            idx,
            first_name,
            last_name,
            mobile,
            email,
            program,
            sub_program,
            course,
            campaign,
            section,
            assigned_to,
            status_val,
            created_day,
            is_active=True,
            with_interaction=False,
        ):
            u = User.objects.create_user(username=f'lead_u_{idx}', role='STUDENT', email=email)
            s = Student.objects.create(
                user=u,
                crm_student_id=f'LEAD-LA-{idx:03d}',
                first_name=first_name,
                last_name=last_name,
                mobile=mobile,
                email=email,
                program_type=program,
                sub_program=sub_program,
                course=course,
                campaign=campaign,
                sales_section=section,
                assigned_to=assigned_to,
                lead_status=str(status_val),
                is_active=is_active,
            )
            dt = timezone.make_aware(datetime.combine(created_day, datetime.min.time()) + timedelta(hours=10))
            Student.objects.filter(id=s.id).update(created_at=dt)
            s.refresh_from_db()
            if with_interaction:
                LeadInteraction.objects.create(
                    student=s,
                    author=assigned_to or self.admin,
                    interaction_type='CALL',
                    call_direction='OUTGOING',
                    call_status='CONNECTED',
                    call_duration=90,
                    notes='Initial call',
                )
            return s

        self.create_lead = create_lead

        # Create a rich dataset of leads:
        # 1. Active NEW lead: BDE1, Camp1, Prog1/Sub1/Course1, REGULAR, Today, Contacted=False
        self.l1 = create_lead(
            1, 'Ananya', 'Rao', '9000000001', 'ananya@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            self.bde1, self.stage_new.id, self.today, is_active=True, with_interaction=False,
        )
        # 2. Active NEW lead (with legacy enum 'NEW'): BDE1, Camp1, Prog1/Sub1/Course1, REGULAR, Today, Contacted=True
        self.l2 = create_lead(
            2, 'Bhavya', 'Nair', '9000000002', 'bhavya@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            self.bde1, 'NEW', self.today, is_active=True, with_interaction=True,
        )
        # 3. Active FOLLOW_UP lead: BDE1, Camp1, Prog1/Sub1/Course1, REGULAR, Yesterday, Contacted=True
        self.l3 = create_lead(
            3, 'Chitra', 'Menon', '9000000003', 'chitra@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            self.bde1, self.stage_followup.id, self.yesterday, is_active=True, with_interaction=True,
        )
        # 4. Active PAYMENT_PENDING lead: BDE2, Camp2, Prog2/Sub2/Course2, CAREER_ACADEMY, Yesterday, Contacted=True
        self.l4 = create_lead(
            4, 'Deepak', 'Patel', '9000000004', 'deepak@example.com',
            self.prog2, self.subprog2, self.course2, self.camp2, 'CAREER_ACADEMY',
            self.bde2, self.stage_payment.id, self.yesterday, is_active=True, with_interaction=True,
        )
        # 5. Active Unassigned NEW lead (Organic / no campaign): None, None, Prog2/Sub2/Course2, CAREER_ACADEMY, Today
        self.l5 = create_lead(
            5, 'Esha', 'Gupta', '9000000005', 'esha@example.com',
            self.prog2, self.subprog2, self.course2, None, 'CAREER_ACADEMY',
            None, self.stage_new.id, self.today, is_active=True, with_interaction=False,
        )
        # 6. Active CONVERTED lead: BDE1, Camp1, Prog1/Sub1/Course1, REGULAR, 5 days ago, Contacted=True
        self.l6 = create_lead(
            6, 'Farhan', 'Khan', '9000000006', 'farhan@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            self.bde1, self.stage_converted.id, self.five_days_ago, is_active=True, with_interaction=True,
        )
        # 7. Active DROPPED lead: BDE2, Camp2, Prog2/Sub2/Course2, CAREER_ACADEMY, 5 days ago, Contacted=False
        self.l7 = create_lead(
            7, 'Gauri', 'Joshi', '9000000007', 'gauri@example.com',
            self.prog2, self.subprog2, self.course2, self.camp2, 'CAREER_ACADEMY',
            self.bde2, self.stage_dropped.id, self.five_days_ago, is_active=True, with_interaction=False,
        )
        # 8. Active Unresolved legacy status lead ('99999'): BDE2, Camp2, Prog2, CAREER_ACADEMY, Today
        self.l8 = create_lead(
            8, 'Harish', 'Iyer', '9000000008', 'harish@example.com',
            self.prog2, self.subprog2, self.course2, self.camp2, 'CAREER_ACADEMY',
            self.bde2, '99999', self.today, is_active=True, with_interaction=False,
        )
        # 9. DUPLICATE lead (must be excluded from normal counts, isolated when lead_status=DUPLICATE)
        self.l_dup = create_lead(
            9, 'Ananya', 'Rao Dup', '9000000001', 'ananya_dup@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            None, 'DUPLICATE', self.today, is_active=True, with_interaction=False,
        )
        # 10. Trashed / inactive lead (is_active=False, excluded from active lead counts, shown in Trash)
        self.l_trash = create_lead(
            10, 'Trashed', 'Lead', '9000000010', 'trash@example.com',
            self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
            self.bde1, self.stage_new.id, self.today, is_active=False, with_interaction=False,
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

    def test_overall_lead_counts_and_dashboard_to_list_consistency(self):
        """
        Verifies:
        1. Total active non-duplicate leads = 8 (l1..l8), excluding l_dup and l_trash.
        2. Every DashboardStatsView card count matches the exact StudentViewSet count for the corresponding drill-down filter:
           - total_leads (8) == GET /api/students/?is_active=true
           - fresh_leads (3: l1, l2, l5) == GET /api/students/?fresh=true&hide_converted=true&hide_dropped=true
           - assigned_leads (5 open assigned: l1, l2, l3, l4, l8) == GET /api/students/?assigned_to=assigned&hide_converted=true&hide_dropped=true
           - unassigned_leads (1 open unassigned: l5) == GET /api/students/?assigned_to=unassigned&hide_converted=true&hide_dropped=true
           - contacted_leads (3 open contacted: l2, l3, l4) == GET /api/students/?contacted=true&hide_converted=true&hide_dropped=true
           - converted_leads (1: l6) == GET /api/students/?lead_status=CONVERTED
           - dropped_leads (1: l7) == GET /api/students/?lead_status=DROPPED
           - each pipeline_stages slice (including unresolved_99999) matches GET /api/students/?lead_status=<slice_id>
        """
        dash = self.client.get('/api/crm/dashboard-stats/').data

        self.assertEqual(dash['total_leads'], 8)
        self.assertEqual(self.client.get('/api/students/?is_active=true').data['count'], 8)

        self.assertEqual(dash['fresh_leads'], 3)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&fresh=true&hide_converted=true&hide_dropped=true').data['count'],
            dash['fresh_leads'],
        )

        self.assertEqual(dash['assigned_leads'], 5)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&assigned_to=assigned&hide_converted=true&hide_dropped=true').data['count'],
            dash['assigned_leads'],
        )

        self.assertEqual(dash['unassigned_leads'], 1)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&assigned_to=unassigned&hide_converted=true&hide_dropped=true').data['count'],
            dash['unassigned_leads'],
        )

        self.assertEqual(dash['contacted_leads'], 3)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&contacted=true&hide_converted=true&hide_dropped=true').data['count'],
            dash['contacted_leads'],
        )

        self.assertEqual(dash['converted_leads'], 1)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&lead_status=CONVERTED').data['count'],
            dash['converted_leads'],
        )

        self.assertEqual(dash['dropped_leads'], 1)
        self.assertEqual(
            self.client.get('/api/students/?is_active=true&lead_status=DROPPED').data['count'],
            dash['dropped_leads'],
        )

        # Verify every pipeline stage bucket count in DashboardStatsView matches StudentViewSet drill-down
        stage_sum = 0
        for bucket in dash['pipeline_stages']:
            stage_id = bucket['id']
            expected_count = bucket['count']
            stage_sum += expected_count
            list_res = self.client.get(f'/api/students/?is_active=true&lead_status={stage_id}')
            self.assertEqual(list_res.status_code, 200)
            self.assertEqual(
                list_res.data['count'],
                expected_count,
                f"Pipeline stage bucket {stage_id} ({bucket['name']}) count mismatch",
            )
        self.assertEqual(stage_sum, dash['total_leads'])

    def test_individual_filters_accuracy(self):
        """
        Tests each individual filter on GET /api/students/:
        - Date filters (start_date, end_date, date_preset=today, yesterday)
        - BDE / assigned_to (bde1, bde2, assigned, unassigned)
        - Lead status / stage (New Lead stage ID, 'NEW', Follow-up, Payment Pending, Converted, Dropped, DUPLICATE, unresolved_99999)
        - Campaign (camp1, camp2, campaign_only=true)
        - Program, Sub-Program, Course
        - Section (REGULAR, CAREER_ACADEMY)
        - Hide converted (hide_converted=true)
        - Trash view (is_active=false)
        - Contacted filter (contacted=true, contacted=false)
        """
        today_str = str(self.today)
        yesterday_str = str(self.yesterday)

        # Date filters
        self.assertEqual(self.client.get(f'/api/students/?start_date={today_str}&end_date={today_str}').data['count'], 4)  # l1, l2, l5, l8
        self.assertEqual(self.client.get('/api/students/?date_preset=today').data['count'], 4)
        self.assertEqual(self.client.get('/api/students/?date_preset=yesterday').data['count'], 2)  # l3, l4

        # BDE / assigned_to filters
        self.assertEqual(self.client.get(f'/api/students/?assigned_to={self.bde1.id}').data['count'], 4)  # l1, l2, l3, l6
        self.assertEqual(self.client.get(f'/api/students/?assigned_to={self.bde2.id}').data['count'], 3)  # l4, l7, l8
        self.assertEqual(self.client.get('/api/students/?assigned_to=assigned').data['count'], 7)
        self.assertEqual(self.client.get('/api/students/?assigned_to=unassigned').data['count'], 1)  # l5

        # Stage filters (both numeric ID and legacy code must resolve identically)
        self.assertEqual(self.client.get(f'/api/students/?lead_status={self.stage_new.id}').data['count'], 3)  # l1, l2, l5
        self.assertEqual(self.client.get('/api/students/?lead_status=NEW').data['count'], 3)
        self.assertEqual(self.client.get('/api/students/?new_only=true').data['count'], 3)
        self.assertEqual(self.client.get('/api/students/?pipeline_only=true').data['count'], 5)  # 8 - 3 = 5
        self.assertEqual(self.client.get(f'/api/students/?lead_status={self.stage_followup.id}').data['count'], 1)  # l3
        self.assertEqual(self.client.get(f'/api/students/?lead_status={self.stage_payment.id}').data['count'], 1)  # l4
        self.assertEqual(self.client.get(f'/api/students/?lead_status={self.stage_converted.id}').data['count'], 1)  # l6
        self.assertEqual(self.client.get(f'/api/students/?lead_status={self.stage_dropped.id}').data['count'], 1)  # l7
        self.assertEqual(self.client.get('/api/students/?lead_status=DUPLICATE').data['count'], 1)  # l_dup
        self.assertEqual(self.client.get('/api/students/?lead_status=unresolved_99999').data['count'], 1)  # l8

        # Campaign filters
        self.assertEqual(self.client.get(f'/api/students/?campaign_id={self.camp1.id}').data['count'], 4)  # l1, l2, l3, l6
        self.assertEqual(self.client.get(f'/api/students/?campaign_id={self.camp2.id}').data['count'], 3)  # l4, l7, l8
        self.assertEqual(self.client.get('/api/students/?campaign_only=true').data['count'], 7)  # all except l5

        # Program / SubProgram / Course filters
        self.assertEqual(self.client.get(f'/api/students/?program={self.prog1.id}').data['count'], 4)
        self.assertEqual(self.client.get(f'/api/students/?program={self.prog2.id}').data['count'], 4)
        self.assertEqual(self.client.get(f'/api/students/?sub_program={self.subprog1.id}').data['count'], 4)
        self.assertEqual(self.client.get(f'/api/students/?course={self.course2.id}').data['count'], 4)

        # Sales section filters
        self.assertEqual(self.client.get('/api/students/?sales_section=REGULAR').data['count'], 4)
        self.assertEqual(self.client.get('/api/students/?sales_section=CAREER_ACADEMY').data['count'], 4)

        # Hide converted & Trash
        self.assertEqual(self.client.get('/api/students/?hide_converted=true').data['count'], 7)  # 8 - 1 (l6) = 7
        self.assertEqual(self.client.get('/api/students/?is_active=false').data['count'], 1)  # l_trash

        # Contacted filter
        self.assertEqual(self.client.get('/api/students/?contacted=true').data['count'], 3)  # l2, l3, l4 (open contacted)
        self.assertEqual(self.client.get('/api/students/?contacted=false').data['count'], 3)  # l1, l5, l8 (open uncontacted)

    def test_combined_filters_and_search_with_filters(self):
        """
        Verifies multi-filter intersections:
        - BDE + Date
        - BDE + Status
        - Campaign + Status
        - Program + BDE
        - Date + Campaign + Status + Section
        - Search alone (by name, phone, email, CRM ID, campaign name) and Search + Filters
        - Clearing search or filters restores full filtered count
        """
        today_str = str(self.today)
        yesterday_str = str(self.yesterday)

        # BDE1 + Today -> 2 leads (l1, l2)
        self.assertEqual(
            self.client.get(f'/api/students/?assigned_to={self.bde1.id}&start_date={today_str}&end_date={today_str}').data['count'],
            2,
        )

        # BDE1 + Status FOLLOW_UP -> 1 lead (l3)
        self.assertEqual(
            self.client.get(f'/api/students/?assigned_to={self.bde1.id}&lead_status={self.stage_followup.id}').data['count'],
            1,
        )

        # Campaign 1 + Status NEW -> 2 leads (l1, l2)
        self.assertEqual(
            self.client.get(f'/api/students/?campaign_id={self.camp1.id}&lead_status={self.stage_new.id}').data['count'],
            2,
        )

        # Program 1 + BDE1 + hide_converted=true -> 3 leads (l1, l2, l3; excludes converted l6)
        self.assertEqual(
            self.client.get(f'/api/students/?program={self.prog1.id}&assigned_to={self.bde1.id}&hide_converted=true').data['count'],
            3,
        )

        # Date (Yesterday) + Campaign 2 + Status PAYMENT_PENDING + Section CAREER_ACADEMY + BDE2 -> 1 lead (l4)
        multi_url = (
            f'/api/students/?start_date={yesterday_str}&end_date={yesterday_str}'
            f'&campaign_id={self.camp2.id}&lead_status={self.stage_payment.id}'
            f'&sales_section=CAREER_ACADEMY&assigned_to={self.bde2.id}&program={self.prog2.id}'
        )
        multi_res = self.client.get(multi_url)
        self.assertEqual(multi_res.status_code, 200)
        self.assertEqual(multi_res.data['count'], 1)
        self.assertEqual(multi_res.data['results'][0]['id'], self.l4.id)

        # Search by name, mobile, email, CRM ID, and campaign name
        self.assertEqual(self.client.get('/api/students/?search=Ananya').data['count'], 1)
        self.assertEqual(self.client.get('/api/students/?search=9000000004').data['count'], 1)
        self.assertEqual(self.client.get('/api/students/?search=chitra@example.com').data['count'], 1)
        self.assertEqual(self.client.get('/api/students/?search=LEAD-LA-005').data['count'], 1)
        self.assertEqual(self.client.get('/api/students/?search=Meta+Summer').data['count'], 4)  # Camp1 leads

        # Search + hide_converted=true must still hide converted leads (l6 Farhan)
        self.assertEqual(self.client.get('/api/students/?search=Farhan&hide_converted=true').data['count'], 0)
        self.assertEqual(self.client.get(f'/api/students/?search=Farhan&lead_status={self.stage_converted.id}').data['count'], 1)

        # Search + Campaign + BDE combination
        self.assertEqual(
            self.client.get(f'/api/students/?search=Bhavya&campaign_id={self.camp1.id}&assigned_to={self.bde1.id}').data['count'],
            1,
        )

        # Empty result when search or combined filters match nothing
        empty_res = self.client.get(f'/api/students/?search=NonExistentLeadXYZ&campaign_id={self.camp1.id}')
        self.assertEqual(empty_res.status_code, 200)
        self.assertEqual(empty_res.data['count'], 0)
        self.assertEqual(len(empty_res.data['results']), 0)

        # Resetting search / filters restores full count (8 total, 7 with hide_converted=true)
        self.assertEqual(self.client.get('/api/students/?hide_converted=true').data['count'], 7)
        self.assertEqual(self.client.get('/api/students/').data['count'], 8)

    def test_pagination_large_dataset_and_export_consistency(self):
        """
        Verifies:
        1. Large dataset (> 20 leads, e.g. 45 leads total):
           - Page 1, Page 2, and Page 3 all report the exact same `count = 45`.
           - Page 1 has 20 records, Page 2 has 20 records, Page 3 has 5 records.
           - Custom `page_size=10` and `page_size=10000` (used by KanbanBoard) return the exact total and records.
           - No duplicate lead IDs appear across pages, and the union of all pages equals `count`.
        2. CSV Export (`export_leads_csv`) exports all 45 matching records (not just page 1).
        """
        # We currently have 8 active non-duplicate leads. Add 37 more active leads under BDE1 & Camp1 -> 45 total.
        for i in range(11, 48):
            self.create_lead(
                i, f'BulkLead{i}', 'Test', f'91000000{i:02d}', f'bulk{i}@example.com',
                self.prog1, self.subprog1, self.course1, self.camp1, 'REGULAR',
                self.bde1, self.stage_new.id, self.today, is_active=True,
            )

        p1 = self.client.get('/api/students/?page=1').data
        p2 = self.client.get('/api/students/?page=2').data
        p3 = self.client.get('/api/students/?page=3').data

        self.assertEqual(p1['count'], 45)
        self.assertEqual(p2['count'], 45)
        self.assertEqual(p3['count'], 45)
        self.assertEqual(len(p1['results']), 20)
        self.assertEqual(len(p2['results']), 20)
        self.assertEqual(len(p3['results']), 5)

        all_ids = [r['id'] for r in p1['results']] + [r['id'] for r in p2['results']] + [r['id'] for r in p3['results']]
        self.assertEqual(len(all_ids), 45)
        self.assertEqual(len(set(all_ids)), 45)

        # Custom page_size=10000 (KanbanBoard)
        kanban_res = self.client.get('/api/students/?page_size=10000&hide_converted=true').data
        self.assertEqual(kanban_res['count'], 44)  # 45 - 1 converted (l6)
        self.assertEqual(len(kanban_res['results']), 44)

        # CSV export count matches filtered queryset count (41 leads in Camp1)
        csv_res = self.client.get(f'/api/students/export_leads_csv/?campaign_id={self.camp1.id}')
        self.assertEqual(csv_res.status_code, 200)
        csv_lines = [line for line in csv_res.content.decode('utf-8-sig').splitlines() if line.strip()]
        # 1 header row + 41 data rows (4 initial Camp1 leads + 37 added)
        self.assertEqual(len(csv_lines) - 1, 41)

    def test_role_isolation_and_invalid_filter_edge_cases(self):
        """
        Verifies:
        - Standard BDE role only counts and lists their own assigned leads (BDE1 -> 4 leads, BDE2 -> 3 leads).
        - Invalid non-numeric filter parameters (`program=abc`, `assigned_to=xyz`, `campaign_id=bad`) return 0 leads gracefully instead of HTTP 500.
        """
        # Standard BDE1 view
        self.client.force_authenticate(user=self.bde1)
        bde1_list = self.client.get('/api/students/').data
        bde1_dash = self.client.get('/api/crm/dashboard-stats/').data
        self.assertEqual(bde1_list['count'], 4)
        self.assertEqual(bde1_dash['total_leads'], 4)

        # Standard BDE2 view
        self.client.force_authenticate(user=self.bde2)
        bde2_list = self.client.get('/api/students/').data
        bde2_dash = self.client.get('/api/crm/dashboard-stats/').data
        self.assertEqual(bde2_list['count'], 3)
        self.assertEqual(bde2_dash['total_leads'], 3)

        # Edge cases: invalid non-numeric IDs return 200 with count=0
        self.client.force_authenticate(user=self.admin)
        for bad_query in ['program=invalid', 'sub_program=invalid', 'assigned_to=invalid_id', 'campaign_id=invalid']:
            res = self.client.get(f'/api/students/?{bad_query}')
            self.assertEqual(res.status_code, 200, f"Unexpected status on {bad_query}")
            self.assertEqual(res.data['count'], 0, f"Expected 0 count on {bad_query}")


class KanbanBoardEndpointTestCase(TestCase):
    """
    GET /api/students/board/ must give the same columns and counts that KanbanBoard.jsx
    used to compute by loading /api/students/?page_size=10000 and grouping in the browser.
    """

    def setUp(self):
        from datetime import date
        from core.models import SubProgram, Course, Batch
        from .models import Campaign, PipelineStage

        self.s_new = PipelineStage.objects.create(name='New Lead', order=1, is_default=True)
        self.s_follow = PipelineStage.objects.create(name='Follow-up', order=2)
        self.s_pay = PipelineStage.objects.create(name='Payment Pending', order=3)
        self.s_conv = PipelineStage.objects.create(name='Converted', order=4)
        self.s_drop = PipelineStage.objects.create(name='Dropped', order=5)

        self.admin = User.objects.create_user(username='kb_admin', password='x', role='SUPER_ADMIN')
        self.sales = User.objects.create_user(username='kb_sales', password='x', role='SALES',
                                              first_name='Priya', last_name='Sharma')
        self.sales2 = User.objects.create_user(username='kb_sales2', password='x', role='SALES')
        self.mentor = User.objects.create_user(username='kb_mentor', password='x', role='MENTOR')

        self.prog = Program.objects.create(name='KB Program')
        self.sub = SubProgram.objects.create(program=self.prog, name='KB Sub')
        self.course = Course.objects.create(sub_program=self.sub, name='KB Course', fee_amount=1000)
        self.camp = Campaign.objects.create(name='KB Campaign', section='REGULAR', budget=0)
        self.batch = Batch.objects.create(name='KB Batch', course=self.course, start_date=date.today(),
                                          primary_mentor=self.mentor)
        self.other_batch = Batch.objects.create(name='KB Other', course=self.course, start_date=date.today())

        self._idx = 0
        statuses = [
            (self.s_new.id, self.sales, None), ('NEW', self.sales, None), ('new lead', self.sales2, None),
            (self.s_follow.id, self.sales, None), ('FOLLOW_UP', self.sales2, None), ('Follow-up', self.sales, None),
            (self.s_pay.id, self.sales2, None), ('PAYMENT_PENDING', self.sales, None),
            (self.s_conv.id, self.sales, self.batch), ('CONVERTED', self.sales2, self.batch),
            ('ENROLLED', None, self.other_batch), (self.s_conv.id, self.sales2, self.other_batch),
            (self.s_drop.id, self.sales, None), ('LOST', None, None),
            ('99999', self.sales, None), ('SOMETHING_ODD', self.sales2, None), ('', None, None),
            ('DUPLICATE', None, None),
        ]
        for status_val, assignee, batch in statuses:
            self.make_lead(status_val, assignee, batch)
        self.make_lead(self.s_new.id, self.sales, None, is_active=False)
        self.make_lead(self.s_follow.id, self.sales, None, first_name='Ravi', last_name='Rao')
        self.make_lead(self.s_conv.id, self.sales, self.batch, first_name='Meera', last_name='Rao')

        self.client = APIClient()

    def make_lead(self, status_val, assignee=None, batch=None, is_active=True, first_name=None, last_name='Lead'):
        self._idx += 1
        i = self._idx
        u = User.objects.create_user(username=f'kb_lead_{i}', role='STUDENT')
        s = Student.objects.create(
            user=u, crm_student_id=f'KB-{i:04d}', first_name=first_name or f'Lead{i}', last_name=last_name,
            mobile=f'98{i:08d}', email=f'kb{i}@example.com', program_type=self.prog, sub_program=self.sub,
            course=self.course, campaign=self.camp, assigned_to=assignee, batch=batch, is_active=is_active,
            preferred_contact_time='Evening',
        )
        # Store the raw status exactly as given (bypasses save() normalisation)
        Student.objects.filter(pk=s.pk).update(lead_status=str(status_val))
        return s

    # --- helpers -----------------------------------------------------------

    def old_client_grouping(self, query):
        """Replicates KanbanBoard.jsx before this change: full list + browser-side matching."""
        stages = self.client.get('/api/crm/stages/').data
        stages = sorted(stages.get('results', stages) if isinstance(stages, dict) else stages,
                        key=lambda s: s['order'])
        res = self.client.get(f'/api/students/?{query}&page_size=10000')
        self.assertEqual(res.status_code, 200)
        leads = res.data['results']
        counts, mapped = {}, set()
        for stage in stages:
            sid = str(stage['id']).strip()
            sname = (stage['name'] or '').strip().lower()
            matched = []
            for lead in leads:
                raw = (lead.get('lead_status') or '').strip()
                display = lead.get('lead_status_display')
                if ((lead.get('lead_stage_id') is not None and str(lead['lead_stage_id']) == sid)
                        or (display and display.strip().lower() == sname)
                        or (raw and raw == sid)
                        or (raw and raw.lower() == sname)):
                    matched.append(lead)
            counts[sid] = len(matched)
            mapped.update(l['id'] for l in matched)
        unresolved = [l for l in leads if l['id'] not in mapped]
        return counts, len(unresolved), leads

    def board(self, query='', **extra):
        params = '&'.join([query] + [f'{k}={v}' for k, v in extra.items()]).strip('&')
        res = self.client.get(f'/api/students/board/?is_active=true&{params}')
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def assert_board_matches_old(self, user, query):
        self.client.force_authenticate(user=user)
        old_counts, old_unresolved, leads = self.old_client_grouping(f'is_active=true&{query}')
        data = self.board(query)
        new_counts = {k: v['count'] for k, v in data['stages'].items()}
        self.assertEqual(new_counts, old_counts, f'{user.username} {query!r}')
        self.assertEqual(data['unresolved']['count'], old_unresolved, f'{user.username} {query!r}')
        self.assertEqual(data['total'], len(leads), f'{user.username} {query!r}')
        return data

    # --- tests -------------------------------------------------------------

    def test_counts_match_old_client_grouping_for_each_role_and_filter(self):
        queries = [
            '',
            'hide_converted=true',
            f'lead_status={self.s_follow.id}',
            f'lead_status={self.s_conv.id}',
            'search=Rao',
            'hide_converted=true&search=Rao',
            f'assigned_to={self.sales.id}',
        ]
        for user in (self.admin, self.sales, self.mentor):
            for query in queries:
                self.assert_board_matches_old(user, query)

    def test_role_scoping_is_the_same_as_list(self):
        # Sales sees only own leads; mentor only converted students in own batches
        self.client.force_authenticate(user=self.sales)
        data = self.board()
        all_cards = [c for col in data['stages'].values() for c in col['cards']] + data['unresolved']['cards']
        self.assertTrue(all_cards)
        self.assertTrue(all(c['assigned_to_name'] == 'Priya Sharma' for c in all_cards))

        self.client.force_authenticate(user=self.mentor)
        data = self.board()
        self.assertEqual(data['total'], 3)  # two converted leads + Meera in the mentor's batch
        self.assertEqual(data['stages'][str(self.s_conv.id)]['count'], 3)

        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get('/api/students/board/').status_code, (401, 403))

    def test_card_fields_match_student_serializer(self):
        self.client.force_authenticate(user=self.admin)
        list_rows = {r['id']: r for r in self.client.get('/api/students/?page_size=10000').data['results']}
        data = self.board()
        fields = ['id', 'first_name', 'last_name', 'crm_student_id', 'program_name', 'course_name',
                  'preferred_contact_time', 'campaign_name', 'assigned_to_name', 'created_at',
                  'lead_status', 'lead_stage_id', 'lead_status_display']
        cards = [c for col in data['stages'].values() for c in col['cards']] + data['unresolved']['cards']
        self.assertEqual(len(cards), data['total'])
        for card in cards:
            self.assertEqual(sorted(card.keys()), sorted(fields))
            for f in fields:
                self.assertEqual(card[f], list_rows[card['id']][f], f)

    def test_cards_capped_ordered_and_load_more_has_no_duplicates(self):
        for _ in range(7):
            self.make_lead(self.s_pay.id, self.sales)
        self.client.force_authenticate(user=self.admin)
        key = str(self.s_pay.id)
        expected_ids = [s.id for s in Student.objects.filter(
            is_active=True, lead_status__in=[key, 'PAYMENT_PENDING']).order_by('-id')]
        self.assertEqual(len(expected_ids), 9)

        data = self.board(limit=3)
        column = data['stages'][key]
        self.assertEqual(column['count'], 9)
        self.assertEqual([c['id'] for c in column['cards']], expected_ids[:3])
        for col in data['stages'].values():
            self.assertLessEqual(len(col['cards']), 3)

        seen = [c['id'] for c in column['cards']]
        for offset in (3, 6):
            page = self.board(stage=key, offset=offset, limit=3)
            self.assertEqual(page['count'], 9)
            self.assertEqual([c['id'] for c in page['cards']], expected_ids[offset:offset + 3])
            seen += [c['id'] for c in page['cards']]
        self.assertEqual(seen, expected_ids)
        self.assertEqual(len(set(seen)), len(seen))
        self.assertEqual(self.board(stage=key, offset=9, limit=3)['cards'], [])

        unresolved = self.board(stage='unresolved', limit=100)
        self.assertEqual(unresolved['count'], self.board()['unresolved']['count'])
        self.assertEqual(len(unresolved['cards']), unresolved['count'])

        # limit is clamped to 1..100, bad values fall back to 50
        self.assertEqual(len(self.board(stage=key, limit=0)['cards']), 1)
        self.assertEqual(len(self.board(stage=key, limit='abc')['cards']), 9)
        self.assertEqual(self.board(stage='424242')['count'], 0)

    def test_query_count_does_not_grow_with_students(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        Student.objects.all().delete()
        stage_ids = [self.s_new.id, self.s_follow.id, self.s_pay.id, self.s_conv.id, self.s_drop.id]
        self.client.force_authenticate(user=self.admin)

        def add(n):
            for i in range(n):
                self.make_lead(stage_ids[i % len(stage_ids)], self.sales)

        def measure():
            with CaptureQueriesContext(connection) as ctx:
                data = self.board()
            return len(ctx.captured_queries), data['total']

        add(5)
        q5, total5 = measure()
        add(45)
        q50, total50 = measure()
        self.assertEqual((total5, total50), (5, 50))
        self.assertEqual(q5, q50)

    def test_shared_stage_name_is_not_double_counted(self):
        """
        Known difference from the old browser grouping: when two stages share a name,
        the old board counted a lead in both columns (display-name match). The board
        endpoint puts each lead in exactly one column; a raw status equal to the shared
        name is ambiguous and goes to unresolved.
        """
        from .models import PipelineStage
        twin = PipelineStage.objects.create(name='Follow-up', order=6)
        self.client.force_authenticate(user=self.admin)
        old_counts, old_unresolved, leads = self.old_client_grouping('is_active=true')
        data = self.board()
        new_total = sum(c['count'] for c in data['stages'].values()) + data['unresolved']['count']
        self.assertEqual(new_total, data['total'])  # no double counting
        self.assertEqual(data['total'], len(leads))
        self.assertEqual(data['stages'][str(twin.id)]['count'], 0)
        self.assertGreater(old_counts[str(twin.id)], 0)  # old grouping double-counted here
