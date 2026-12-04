from datetime import time

from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.clubs.models import (
    City,
    Club,
    ClubMembership,
    Organization,
    Province,
    Sport,
)
from apps.students.models import ClassGroup, Shift, Student, StudentClub


@override_settings(AXES_FAILURE_LIMIT=3, AXES_COOLOFF_TIME=0.25)
class LoginRateLimitTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            phone='09129990000', password='Strong-pass-123',
            national_code='0012345678', first_name='Test', last_name='User',
        )
        self.login_url = reverse('accounts:login')

    def test_phone_and_national_code_login_are_supported(self):
        response = self.client.post(self.login_url, {
            'username': self.user.phone, 'password': 'Strong-pass-123',
        })
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)
        self.client.logout()

        response = self.client.post(self.login_url, {
            'username': self.user.national_code, 'password': 'Strong-pass-123',
        })
        self.assertRedirects(response, reverse('accounts:dashboard'), fetch_redirect_response=False)

    def test_lockout_uses_branded_page_and_retry_after_header(self):
        from apps.accounts.views import login_lockout_response

        response = login_lockout_response(RequestFactory().post(self.login_url))

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response['Retry-After'], '900')
        self.assertContains(response, 'ورود فعلاً متوقف شده', status_code=429)

    def test_repeated_bad_passwords_are_blocked(self):
        for _ in range(3):
            response = self.client.post(self.login_url, {
                'username': self.user.phone, 'password': 'wrong-password',
            })
            self.assertEqual(response.status_code, 200)

        response = self.client.post(self.login_url, {
            'username': self.user.phone, 'password': 'Strong-pass-123',
        })
        self.assertEqual(response.status_code, 429)


class DashboardOverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        province = Province.objects.create(name="استان آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        sport = Sport.objects.create(name="رشته آزمایش")

        organization_a = Organization.objects.create(
            name="مجموعه الف",
            slug="organization-a",
        )
        organization_b = Organization.objects.create(
            name="مجموعه ب",
            slug="organization-b",
        )

        cls.club_a = Club.objects.create(
            organization=organization_a,
            name="شعبه الف",
            province=province,
            city=city,
        )
        cls.club_b = Club.objects.create(
            organization=organization_a,
            name="شعبه ب",
            province=province,
            city=city,
        )
        cls.club_c = Club.objects.create(
            organization=organization_b,
            name="شعبه ج",
            province=province,
            city=city,
        )

        cls.manager_a = User.objects.create_user(
            phone="09120000001",
            password="test-pass",
            first_name="مدیر",
            last_name="الف",
            is_club_manager=True,
        )
        cls.manager_b = User.objects.create_user(
            phone="09120000002",
            password="test-pass",
            first_name="مدیر",
            last_name="ب",
            is_club_manager=True,
        )
        cls.super_manager = User.objects.create_user(
            phone="09120000003",
            password="test-pass",
            first_name="مدیر",
            last_name="کل",
            is_super_manager=True,
        )

        ClubMembership.objects.create(
            user=cls.manager_a,
            club=cls.club_a,
            role="manager",
        )
        ClubMembership.objects.create(
            user=cls.manager_a,
            club=cls.club_b,
            role="manager",
        )
        ClubMembership.objects.create(
            user=cls.manager_b,
            club=cls.club_c,
            role="manager",
        )

        cls.student_a = cls._create_student(
            "09121110001", "OV-001", cls.club_a, True
        )
        cls.student_b = cls._create_student(
            "09121110002", "OV-002", cls.club_b, True
        )
        cls.student_inactive = cls._create_student(
            "09121110003", "OV-003", cls.club_a, False
        )
        cls.student_other_tenant = cls._create_student(
            "09121110004", "OV-004", cls.club_c, True
        )
        cls.student_inactive_membership = cls._create_student(
            "09121110005", "OV-005", cls.club_c, True
        )

        # هنرجوی اول در هر دو شعبه عضویت دارد، اما باید فقط یک بار شمرده شود.
        StudentClub.objects.create(student=cls.student_a, club=cls.club_b)
        # عضویت غیرفعال در شعبه دیگر نباید باعث ورود هنرجو به آمار آن شعبه شود.
        StudentClub.objects.create(
            student=cls.student_inactive_membership,
            club=cls.club_a,
            is_active=False,
        )

        class_a = ClassGroup.objects.create(
            club=cls.club_a,
            sport=sport,
            name="کلاس الف",
            is_active=True,
        )
        class_b = ClassGroup.objects.create(
            club=cls.club_b,
            sport=sport,
            name="کلاس ب",
            is_active=True,
        )
        inactive_class = ClassGroup.objects.create(
            club=cls.club_b,
            sport=sport,
            name="کلاس غیرفعال",
            is_active=False,
        )
        class_c = ClassGroup.objects.create(
            club=cls.club_c,
            sport=sport,
            name="کلاس ج",
            is_active=True,
        )

        cls._create_shift(class_a, "شیفت الف")
        cls._create_shift(class_b, "شیفت ب")
        cls._create_shift(inactive_class, "شیفت کلاس غیرفعال")
        cls._create_shift(class_c, "شیفت ج")

    @classmethod
    def _create_student(cls, phone, student_code, club, is_active):
        user = User.objects.create_user(
            phone=phone,
            password="test-pass",
            first_name="هنرجو",
            last_name=student_code,
        )
        return Student.objects.create(
            user=user,
            club=club,
            student_code=student_code,
            is_active=is_active,
        )

    @staticmethod
    def _create_shift(class_group, name):
        return Shift.objects.create(
            class_group=class_group,
            name=name,
            days="saturday",
            start_time=time(8, 0),
            end_time=time(9, 0),
            is_active=True,
        )

    def test_manager_sees_only_assigned_branches_and_unique_students(self):
        self.client.force_login(self.manager_a)
        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["overview_stats"],
            {
                "branches": 2,
                "students_total": 3,
                "students_active": 2,
                "students_inactive": 1,
                "classes": 2,
                "shifts": 2,
            },
        )
        self.assertContains(response, "نمای کلی مجموعه")

    def test_manager_cannot_see_another_tenant_statistics(self):
        self.client.force_login(self.manager_b)
        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(
            response.context["overview_stats"],
            {
                "branches": 1,
                "students_total": 2,
                "students_active": 2,
                "students_inactive": 0,
                "classes": 1,
                "shifts": 1,
            },
        )

    def test_super_manager_can_filter_overview_by_selected_branch(self):
        self.client.force_login(self.super_manager)
        response = self.client.get(
            reverse("accounts:dashboard"),
            {"club_id": self.club_a.pk},
        )

        self.assertEqual(
            response.context["overview_stats"],
            {
                "branches": 1,
                "students_total": 2,
                "students_active": 1,
                "students_inactive": 1,
                "classes": 1,
                "shifts": 1,
                "income": 0,
                "expenses": 0,
            },
        )

    def test_super_manager_sees_all_tenants_without_branch_filter(self):
        self.client.force_login(self.super_manager)
        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(
            response.context["overview_stats"],
            {
                "branches": 3,
                "students_total": 5,
                "students_active": 4,
                "students_inactive": 1,
                "classes": 3,
                "shifts": 3,
                "income": 0,
                "expenses": 0,
            },
        )


class OrganizationRegistrationTests(TestCase):
    def test_manager_can_register_and_owns_only_new_organization(self):
        response = self.client.post(reverse('accounts:organization_register'), {
            'first_name': 'ندا', 'last_name': 'آزادی', 'phone': '09129999991',
            'organization_name': 'مجموعه تازه', 'password': 'secure-pass-123',
            'password_confirm': 'secure-pass-123',
        })
        self.assertRedirects(response, reverse('accounts:dashboard'))
        user = User.objects.get(phone='09129999991')
        membership = user.organization_memberships.get()
        self.assertEqual(membership.organization.name, 'مجموعه تازه')
        self.assertEqual(membership.role, 'manager')
        self.assertTrue(membership.is_active)
        self.assertTrue(user.is_club_manager)
        self.assertEqual(int(response.wsgi_request.user.pk), user.pk)

    def test_registration_rejects_existing_phone_without_creating_organization(self):
        User.objects.create_user(phone='09129999992', password='old-pass', first_name='الف', last_name='ب')
        response = self.client.post(reverse('accounts:organization_register'), {
            'first_name': 'ندا', 'last_name': 'آزادی', 'phone': '09129999992',
            'organization_name': 'مجموعه تکراری', 'password': 'secure-pass-123',
            'password_confirm': 'secure-pass-123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Organization.objects.filter(name='مجموعه تکراری').exists())
        self.assertFalse(response.wsgi_request.user.is_authenticated)

    def test_new_organization_is_shown_in_dashboard_and_notice_does_not_leak_to_login(self):
        response = self.client.post(reverse('accounts:organization_register'), {
            'first_name': 'ندا', 'last_name': 'آزادی', 'phone': '09129999994',
            'organization_name': 'آکادمی آفتاب', 'password': 'secure-pass-123',
            'password_confirm': 'secure-pass-123',
        }, follow=True)
        self.assertContains(response, 'به مجموعهٔ <span>آکادمی آفتاب</span> خوش آمدید')
        self.assertEqual(response.context['primary_role_label'], 'مدیر مجموعه')
        self.client.get(reverse('accounts:logout'))
        response = self.client.get(reverse('accounts:login'))
        self.assertNotContains(response, 'مجموعهٔ «آکادمی آفتاب» ساخته شد')

    def test_platform_owner_cannot_assign_business_roles_from_profile(self):
        owner = User.objects.create_user(
            phone='09129999995', password='secure-pass-123', first_name='مالک',
            last_name='سامانه', is_super_manager=True,
        )
        self.client.force_login(owner)
        self.client.post(reverse('accounts:profile_edit'), {
            'first_name': 'مالک', 'last_name': 'سامانه',
            'is_club_manager': 'on', 'is_instructor': 'on',
        })
        owner.refresh_from_db()
        self.assertFalse(owner.is_club_manager)
        self.assertFalse(owner.is_instructor)

    def test_registration_requires_matching_strong_enough_passwords(self):
        response = self.client.post(reverse('accounts:organization_register'), {
            'first_name': 'ندا', 'last_name': 'آزادی', 'phone': '09129999993',
            'organization_name': 'مجموعه نامعتبر', 'password': 'short',
            'password_confirm': 'different',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(phone='09129999993').exists())
        self.assertFalse(Organization.objects.filter(name='مجموعه نامعتبر').exists())
