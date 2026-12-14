from urllib.parse import parse_qs, urlparse

from django.test import TestCase
from django.urls import reverse

import jdatetime

from apps.accounts.models import User
from apps.clubs.models import City, Club, ClubMembership, Organization, OrganizationMembership, Province, Sport
from apps.students.models import ClassGroup, Enrollment, Shift, Student
from .models import Expense, FeeDue, Payment


class FinanceTenantAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        province = Province.objects.create(name='استان آزمایشی')
        city = City.objects.create(name='شهر آزمایشی', province=province)

        cls.organization_a = Organization.objects.create(
            name='مجموعه الف', slug='org-a'
        )
        cls.organization_b = Organization.objects.create(
            name='مجموعه ب', slug='org-b'
        )
        cls.club_a = Club.objects.create(
            organization=cls.organization_a,
            name='شعبه الف',
            province=province,
            city=city,
        )
        cls.club_b = Club.objects.create(
            organization=cls.organization_b,
            name='شعبه ب',
            province=province,
            city=city,
        )

        cls.manager_a = User.objects.create_user(
            phone='09120000001',
            password='test-password',
            first_name='مدیر',
            last_name='الف',
            is_club_manager=True,
        )
        cls.manager_b = User.objects.create_user(
            phone='09120000002',
            password='test-password',
            first_name='مدیر',
            last_name='ب',
            is_club_manager=True,
        )
        OrganizationMembership.objects.create(
            user=cls.manager_a, organization=cls.organization_a, role='manager'
        )
        OrganizationMembership.objects.create(
            user=cls.manager_b, organization=cls.organization_b, role='manager'
        )

        student_user = User.objects.create_user(
            phone='09120000003',
            password='test-password',
            first_name='هنرجوی',
            last_name='الف',
        )
        cls.student = Student.objects.create(
            user=student_user, club=cls.club_a, student_code='TEST-001'
        )
        cls.other_student_user = User.objects.create_user(
            phone='09120000004',
            password='test-password',
            first_name='هنرجوی',
            last_name='ب',
        )
        cls.other_student = Student.objects.create(
            user=cls.other_student_user, club=cls.club_b, student_code='TEST-002'
        )

        cls.payment = Payment.objects.create(
            student=cls.other_student,
            amount=100000,
            payment_date=jdatetime.date(1405, 1, 10),
            month='1405/01',
        )
        cls.expense = Expense.objects.create(
            club=cls.club_b,
            title='هزینه شعبه ب',
            amount=50000,
            expense_date=jdatetime.date(1405, 1, 10),
        )
        cls.fee_due = FeeDue.objects.create(
            student=cls.other_student,
            month='1405/01',
            amount=100000,
            is_paid=False,
        )

    def create_branch_manager(self):
        user = User.objects.create_user(
            phone='09129998881', password='test-password',
            first_name='مدیر', last_name='شعبه', is_club_manager=True,
        )
        ClubMembership.objects.create(user=user, club=self.club_a, role='manager')
        return user

    def test_debtor_branch_filter_shows_only_selected_authorized_branch(self):
        second_branch = Club.objects.create(
            organization=self.organization_a, name='شعبه دوم الف',
            province=self.club_a.province, city=self.club_a.city,
        )
        student_user = User.objects.create_user(
            phone='09120000055', password='test-password',
            first_name='هنرجوی', last_name='شعبه دوم',
        )
        second_student = Student.objects.create(
            user=student_user, club=second_branch, student_code='TEST-055',
        )
        sport = Sport.objects.create(name='رشته فیلتر شعبه')
        first_group = ClassGroup.objects.create(club=self.club_a, sport=sport, name='کلاس اول')
        second_group = ClassGroup.objects.create(club=second_branch, sport=sport, name='کلاس دوم')
        first_shift = Shift.objects.create(
            class_group=first_group, name='شیفت اول', days='saturday',
            start_time='09:00', end_time='10:00',
        )
        second_shift = Shift.objects.create(
            class_group=second_group, name='شیفت دوم', days='saturday',
            start_time='10:00', end_time='11:00',
        )
        Enrollment.objects.create(student=self.student, shift=first_shift, monthly_fee=300000)
        Enrollment.objects.create(student=second_student, shift=second_shift, monthly_fee=400000)
        branch_manager = self.create_branch_manager()
        ClubMembership.objects.create(user=branch_manager, club=second_branch, role='manager')
        self.client.force_login(branch_manager)
        month = f'{jdatetime.date.today().year}/{jdatetime.date.today().month:02d}'

        response = self.client.get(
            reverse('finance:debtor_list'), {'month': month, 'branch': second_branch.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual([student.pk for student in response.context['debtors']], [second_student.pk])
        self.assertEqual(response.context['selected_club'], second_branch)

        shift_filtered = self.client.get(
            reverse('finance:debtor_list'),
            {'month': month, 'branch': second_branch.pk, 'shift': second_shift.pk},
        )
        self.assertEqual(
            [student.pk for student in shift_filtered.context['debtors']],
            [second_student.pk],
        )
        self.assertEqual(shift_filtered.context['selected_shift'], second_shift)

        mismatched_shift = self.client.get(
            reverse('finance:debtor_list'),
            {'month': month, 'branch': second_branch.pk, 'shift': first_shift.pk},
        )
        self.assertEqual(list(mismatched_shift.context['debtors']), [])
        self.assertTrue(mismatched_shift.context['invalid_shift_filter'])

        forbidden = self.client.get(
            reverse('finance:debtor_list'), {'month': month, 'branch': self.club_b.pk}
        )
        self.assertEqual(list(forbidden.context['debtors']), [])
        self.assertTrue(forbidden.context['invalid_club_filter'])

    def test_debtor_search_matches_full_name_and_persian_phone_digits(self):
        sport = Sport.objects.create(name='رشته جستجو')
        class_group = ClassGroup.objects.create(
            club=self.club_a, sport=sport, name='کلاس جستجو',
        )
        shift = Shift.objects.create(
            class_group=class_group, name='شیفت جستجو', days='saturday',
            start_time='09:00', end_time='10:00',
        )
        Enrollment.objects.create(student=self.student, shift=shift, monthly_fee=500000)
        self.client.force_login(self.manager_a)
        month = f'{jdatetime.date.today().year}/{jdatetime.date.today().month:02d}'

        by_full_name = self.client.get(
            reverse('finance:debtor_list'), {'month': month, 'q': 'هنرجوی الف'}
        )
        self.assertEqual(by_full_name.status_code, 200)
        self.assertContains(by_full_name, 'هنرجوی الف')
        self.assertEqual(by_full_name.context['search_query'], 'هنرجوی الف')

        by_phone = self.client.get(
            reverse('finance:debtor_list'), {'month': month, 'q': '۰۹۱۲۰۰۰۰۰۰۳'}
        )
        self.assertContains(by_phone, 'هنرجوی الف')

    def test_debt_details_include_all_unpaid_months_since_active_enrollment(self):
        today = jdatetime.date.today()
        current_index = today.year * 12 + today.month - 1
        start_year, start_month_zero = divmod(current_index - 2, 12)
        paid_year, paid_month_zero = divmod(current_index - 1, 12)
        sport = Sport.objects.create(name='رشته بدهی')
        class_group = ClassGroup.objects.create(club=self.club_a, sport=sport, name='کلاس بدهی')
        shift = Shift.objects.create(
            class_group=class_group, name='شیفت بدهی', days='saturday',
            start_time='09:00', end_time='10:00',
        )
        Enrollment.objects.create(
            student=self.student, shift=shift,
            enrolled_at=jdatetime.date(start_year, start_month_zero + 1, 1),
            monthly_fee=500000,
        )
        paid_month = f'{paid_year}/{paid_month_zero + 1:02d}'
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=500000,
            payment_date=jdatetime.date(paid_year, paid_month_zero + 1, 10),
            month=paid_month,
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:debtor_list'),
            {'month': f'{today.year}/{today.month:02d}'},
        )
        debtor = next(item for item in response.context['debtors'] if item.pk == self.student.pk)
        self.assertEqual(
            debtor.unpaid_months,
            [f'{start_year}/{start_month_zero + 1:02d}', f'{today.year}/{today.month:02d}'],
        )

    def test_branch_manager_can_follow_up_fees_but_cannot_open_financial_ledgers(self):
        branch_manager = self.create_branch_manager()
        self.client.force_login(branch_manager)

        self.assertEqual(self.client.get(reverse('finance:debtor_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('finance:report')).status_code, 403)
        self.assertEqual(self.client.get(reverse('finance:report_export')).status_code, 403)
        self.assertEqual(self.client.get(reverse('finance:payment_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('finance:payment_add')).status_code, 403)
        self.assertEqual(self.client.get(reverse('finance:expense_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('finance:expense_add')).status_code, 403)

    def test_branch_manager_can_record_tuition_for_an_accessible_student(self):
        branch_manager = self.create_branch_manager()
        self.client.force_login(branch_manager)
        today = jdatetime.date.today()

        response = self.client.post(
            reverse('finance:fee_add', args=[self.student.pk]),
            {'month': f'{today.year}/{today.month:02d}', 'amount': '65000'},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(FeeDue.objects.filter(
            student=self.student, month=f'{today.year}/{today.month:02d}', is_paid=True
        ).exists())
        self.assertEqual(
            Payment.objects.filter(student=self.student, amount=65000).count(), 1
        )

    def test_quick_fee_payment_returns_to_debtor_search_and_month(self):
        today = jdatetime.date.today()
        month = f'{today.year}/{today.month:02d}'
        self.client.force_login(self.manager_a)

        response = self.client.post(
            reverse('finance:fee_add', args=[self.student.pk]),
            {
                'month': month,
                'amount': '70000',
                'return_to': 'debtor_list',
                'return_month': month,
                'return_q': 'هنرجوی الف',
                'return_branch': str(self.club_a.pk),
                'return_shift': '123',
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url.split('?', 1)[0], reverse('finance:debtor_list'))
        query = parse_qs(urlparse(response.url).query)
        self.assertEqual(query['month'], [month])
        self.assertEqual(query['q'], ['هنرجوی الف'])
        self.assertEqual(query['branch'], [str(self.club_a.pk)])
        self.assertEqual(query['shift'], ['123'])

    def test_branch_manager_cannot_edit_or_delete_fee_records(self):
        branch_manager = self.create_branch_manager()
        self.client.force_login(branch_manager)

        self.assertEqual(self.client.post(
            reverse('finance:fee_edit', args=[self.fee_due.pk]), {'amount': '1'}
        ).status_code, 403)
        self.assertEqual(self.client.post(
            reverse('finance:fee_delete', args=[self.fee_due.pk])
        ).status_code, 403)

    def test_manager_cannot_open_payment_from_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:payment_edit', args=[self.payment.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_manager_cannot_delete_payment_from_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.post(
            reverse('finance:payment_delete', args=[self.payment.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Payment.objects.filter(pk=self.payment.pk).exists())

    def test_manager_cannot_open_expense_from_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:expense_edit', args=[self.expense.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_manager_cannot_delete_expense_from_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.post(
            reverse('finance:expense_delete', args=[self.expense.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Expense.objects.filter(pk=self.expense.pk).exists())

    def test_manager_cannot_edit_fee_due_for_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.post(
            reverse('finance:fee_edit', args=[self.fee_due.pk]),
            {'amount': '200000', 'month': '1405/02'},
        )

        self.assertEqual(response.status_code, 404)
        self.fee_due.refresh_from_db()
        self.assertEqual(self.fee_due.amount, 100000)

    def test_manager_cannot_delete_fee_due_for_another_organization(self):
        self.client.force_login(self.manager_a)

        response = self.client.post(
            reverse('finance:fee_delete', args=[self.fee_due.pk])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(FeeDue.objects.filter(pk=self.fee_due.pk).exists())

    def test_manager_cannot_add_fee_for_student_from_another_organization(self):
        self.client.force_login(self.manager_a)
        payment_count = Payment.objects.count()

        response = self.client.post(
            reverse('finance:fee_add', args=[self.other_student.pk]),
            {'month': '1405/02', 'amount': '100000'},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Payment.objects.count(), payment_count)
        self.assertFalse(
            FeeDue.objects.filter(student=self.other_student, month='1405/02').exists()
        )

    def test_platform_owner_can_create_business_finance_records(self):
        owner = User.objects.create_user(
            phone='09120000005', password='test-password', is_super_manager=True
        )
        self.client.force_login(owner)

        response = self.client.post(reverse('finance:payment_add'), {
            'student': self.student.pk, 'amount': '5000',
            'payment_date': '1405/01/12', 'month': '1405/01',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(Payment.objects.order_by('-pk').first().club_id, self.student.club_id)

    def test_manager_can_access_payment_in_their_own_organization(self):
        own_payment = Payment.objects.create(
            student=self.student,
            amount=75000,
            payment_date=jdatetime.date(1405, 1, 11),
            month='1405/01',
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:payment_edit', args=[own_payment.pk])
        )

        self.assertEqual(response.status_code, 200)

    def test_report_summarizes_selected_period_and_managed_scope(self):
        today = jdatetime.date.today()
        income_user = User.objects.create_user(
            phone='09120000007', password='test-password',
            first_name='هنرجوی', last_name='پرداخت‌کننده',
        )
        income_student = Student.objects.create(
            user=income_user, club=self.club_a, student_code='REPORT-INCOME-001',
        )
        Payment.objects.create(
            student=income_student,
            amount=125000,
            payment_date=today,
            month=f'{today.year}/{today.month:02d}',
        )
        Expense.objects.create(
            club=self.club_a,
            title='هزینه گزارش',
            amount=25000,
            expense_date=today,
            category='rent',
        )
        sport = Sport.objects.create(name='رشته گزارش مالی')
        class_group = ClassGroup.objects.create(
            club=self.club_a, sport=sport, name='کلاس گزارش مالی'
        )
        shift = Shift.objects.create(
            class_group=class_group, name='شیفت گزارش مالی', days='saturday',
            start_time='09:00', end_time='10:00',
        )
        Enrollment.objects.create(
            student=self.student, shift=shift, monthly_fee=50000, enrolled_at=today,
        )
        FeeDue.objects.create(
            student=self.student,
            month=f'{today.year}/{today.month:02d}',
            amount=50000,
            is_paid=False,
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(reverse('finance:report'), {'period': '6'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_income'], 125000)
        self.assertEqual(response.context['total_expense'], 25000)
        self.assertEqual(response.context['balance'], 100000)
        self.assertEqual(response.context['unpaid_due_amount'], 50000)
        self.assertEqual(response.context['period_months'], 6)
        self.assertEqual(len(response.context['chart_months']), 6)
        self.assertEqual(response.context['expense_categories'][0]['total'], 25000)
        self.assertEqual(response.context['payment_methods'][0]['percentage'], 100.0)
        self.assertEqual(response.context['current_income'], 125000)

    def test_month_comparison_compares_equal_elapsed_days(self):
        today = jdatetime.date.today()
        current_start = jdatetime.date(today.year, today.month, 1)
        if today.month == 1:
            previous_start = jdatetime.date(today.year - 1, 12, 1)
        else:
            previous_start = jdatetime.date(today.year, today.month - 1, 1)
        previous_days = (current_start - previous_start).days
        previous_cutoff = previous_start + jdatetime.timedelta(days=min(today.day, previous_days))
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=2000,
            payment_date=today, month=f'{today.year}/{today.month:02d}',
        )
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=1000,
            payment_date=previous_start, month=f'{previous_start.year}/{previous_start.month:02d}',
        )
        if previous_cutoff < current_start:
            Payment.objects.create(
                student=self.student, club=self.club_a, amount=10000,
                payment_date=previous_cutoff,
                month=f'{previous_start.year}/{previous_start.month:02d}',
            )
        self.client.force_login(self.manager_a)

        response = self.client.get(reverse('finance:report'), {'period': '6'})

        self.assertEqual(response.context['current_income'], 2000)
        self.assertEqual(response.context['previous_income'], 1000)
        self.assertEqual(response.context['income_change']['kind'], 'percent')
        self.assertEqual(response.context['income_change']['percentage'], 100.0)

    def test_extreme_month_growth_is_shown_as_multiple_and_amount_delta(self):
        today = jdatetime.date.today()
        previous_month_start = (
            jdatetime.date(today.year - 1, 12, 1)
            if today.month == 1
            else jdatetime.date(today.year, today.month - 1, 1)
        )
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=900,
            payment_date=today, month=f'{today.year}/{today.month:02d}',
        )
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=30,
            payment_date=previous_month_start,
            month=f'{previous_month_start.year}/{previous_month_start.month:02d}',
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(reverse('finance:report'), {'period': '6'})

        self.assertEqual(response.context['income_change']['kind'], 'multiple')
        self.assertEqual(response.context['income_change']['multiple'], 30.0)
        self.assertEqual(response.context['income_change']['difference'], 870)

    def test_manager_cannot_filter_report_to_an_unmanaged_branch(self):
        today = jdatetime.date.today()
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=7000,
            payment_date=today, month=f'{today.year}/{today.month:02d}',
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:report'), {'period': '6', 'club': self.club_b.pk}
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['selected_club'])
        self.assertEqual(response.context['total_income'], 7000)

    def test_platform_owner_can_filter_report_and_export_by_branch(self):
        today = jdatetime.date.today()
        Payment.objects.create(
            student=self.student, club=self.club_a, amount=10000,
            payment_date=today, month=f'{today.year}/{today.month:02d}',
            description='دریافتی شعبه الف',
        )
        Payment.objects.create(
            student=self.other_student, club=self.club_b, amount=20000,
            payment_date=today, month=f'{today.year}/{today.month:02d}',
            description='دریافتی شعبه ب',
        )
        owner = User.objects.create_user(
            phone='09120000006', password='test-password', is_super_manager=True
        )
        self.client.force_login(owner)

        response = self.client.get(
            reverse('finance:report'), {'period': '6', 'club': self.club_b.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_club'], self.club_b)
        self.assertEqual(response.context['total_income'], 20000)

        export = self.client.get(
            reverse('finance:report_export'), {'period': '6', 'club': self.club_b.pk}
        )
        content = export.content.decode('utf-8-sig')
        self.assertIn('دریافتی شعبه ب', content)
        self.assertNotIn('دریافتی شعبه الف', content)

    def test_reposting_fee_updates_its_receipt_instead_of_duplicating_income(self):
        today = jdatetime.date.today()
        month = f'{today.year}/{today.month:02d}'
        paid_at = f'{today.year}/{today.month:02d}/{today.day:02d}'
        self.client.force_login(self.manager_a)
        payment_count_before = Payment.objects.count()
        post_data = {'month': month, 'amount': '80000', 'paid_at': paid_at}

        first_response = self.client.post(
            reverse('finance:fee_add', args=[self.student.pk]), post_data
        )
        second_response = self.client.post(
            reverse('finance:fee_add', args=[self.student.pk]), post_data
        )

        self.assertEqual(first_response.status_code, 302)
        self.assertEqual(second_response.status_code, 302)
        self.assertEqual(Payment.objects.count(), payment_count_before + 1)
        self.assertEqual(
            Payment.objects.filter(
                student=self.student, month=month, description=f'شهریه {month}'
            ).count(),
            1,
        )

    def test_report_export_is_csv_and_respects_tenant_scope(self):
        today = jdatetime.date.today()
        Payment.objects.create(
            student=self.student,
            amount=32000,
            payment_date=today,
            month=f'{today.year}/{today.month:02d}',
            description='پرداخت مجموعه الف',
        )
        self.client.force_login(self.manager_a)

        response = self.client.get(
            reverse('finance:report_export'), {'period': '12'}
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('text/csv'))
        content = response.content.decode('utf-8-sig')
        self.assertIn('پرداخت مجموعه الف', content)
        self.assertNotIn('هنرجوی ب', content)
        self.assertNotIn('هزینه شعبه ب', content)
