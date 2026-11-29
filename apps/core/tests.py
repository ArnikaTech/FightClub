from datetime import timedelta

import jdatetime
from django.test import RequestFactory, TestCase

from apps.accounts.models import User
from apps.clubs.models import City, Club, ClubMembership, Organization, OrganizationMembership, Province
from apps.students.models import Attendance, Student
from .context_processors import site_settings


class TenantNavigationMetricTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        province = Province.objects.create(name='استان ناوبری')
        city = City.objects.create(name='شهر ناوبری', province=province)
        cls.organization_a = Organization.objects.create(name='مجموعه الف', slug='nav-org-a')
        cls.organization_b = Organization.objects.create(name='مجموعه ب', slug='nav-org-b')
        cls.branch_a = Club.objects.create(
            organization=cls.organization_a, name='شعبه الف', province=province, city=city
        )
        cls.branch_b = Club.objects.create(
            organization=cls.organization_b, name='شعبه ب', province=province, city=city
        )
        cls.manager = User.objects.create_user(
            phone='09123330001', password='test-password', first_name='مدیر', last_name='الف'
        )
        OrganizationMembership.objects.create(
            user=cls.manager, organization=cls.organization_a, role='manager'
        )
        own_user = User.objects.create_user(
            phone='09123330002', password='test-password', first_name='هنرجو', last_name='خودی'
        )
        foreign_user = User.objects.create_user(
            phone='09123330003', password='test-password', first_name='هنرجو', last_name='مجموعه دیگر'
        )
        today = jdatetime.date.today()
        cls.own_student = Student.objects.create(
            user=own_user, club=cls.branch_a, student_code='NAV-OWN', birth_date=today
        )
        cls.foreign_student = Student.objects.create(
            user=foreign_user, club=cls.branch_b, student_code='NAV-OTHER', birth_date=today
        )
        for day_offset in (1, 2, 3):
            attendance_date = today - timedelta(days=day_offset)
            Attendance.objects.create(
                student=cls.own_student, date=attendance_date, status='absent'
            )
            Attendance.objects.create(
                student=cls.foreign_student, date=attendance_date, status='absent'
            )

    def test_manager_navigation_counts_only_their_organization(self):
        request = RequestFactory().get('/')
        request.user = self.manager
        request.active_organization_id = None

        context = site_settings(request)

        self.assertEqual(context['critical_count'], 1)
        self.assertEqual(context['birthday_count'], 1)
        # In the current implementation, missing insurance is counted as expired.
        self.assertEqual(context['expired_insurance'], 1)

    def test_branch_manager_navigation_counts_only_their_assigned_branch(self):
        branch_manager = User.objects.create_user(
            phone='09123330004', password='test-password', first_name='مدیر', last_name='شعبه'
        )
        ClubMembership.objects.create(
            user=branch_manager, club=self.branch_a, role='manager'
        )
        request = RequestFactory().get('/')
        request.user = branch_manager
        request.active_organization_id = None

        context = site_settings(request)

        self.assertEqual(context['critical_count'], 1)
        self.assertEqual(context['birthday_count'], 1)
        self.assertEqual(context['expired_insurance'], 1)
