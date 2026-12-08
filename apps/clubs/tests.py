from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.clubs.models import City, Club, ClubMembership, Province
from apps.accounts.views import managed_clubs_for as accounts_managed_clubs_for
from apps.students.views import managed_clubs_for as students_managed_clubs_for
from apps.finance.views import managed_clubs_for as finance_managed_clubs_for
from apps.students.models import Student
from .models import Organization, OrganizationMembership


class OrganizationMembershipTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            phone="09120000001",
            password="test-pass",
            first_name="مدیر",
            last_name="آزمایش",
        )
        self.organization_a = Organization.objects.create(
            name="مجموعه الف",
            slug="organization-a",
        )
        self.organization_b = Organization.objects.create(
            name="مجموعه ب",
            slug="organization-b",
        )

    def test_organization_manager_sees_own_organization_and_is_listed_as_manager(self):
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("clubs:organization_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["organizations"]), [self.organization_a])
        self.assertContains(response, "مدیر آزمایش")

    def test_empty_organization_can_be_deleted_from_organization_list(self):
        self.user.is_super_manager = True
        self.user.save(update_fields=["is_super_manager"])
        self.client.force_login(self.user)

        page = self.client.get(reverse("clubs:organization_list"))
        self.assertContains(page, reverse("clubs:organization_delete", args=[self.organization_a.pk]))
        response = self.client.post(reverse("clubs:organization_delete", args=[self.organization_a.pk]))
        self.assertRedirects(response, reverse("clubs:organization_list"))
        self.assertFalse(Organization.objects.filter(pk=self.organization_a.pk).exists())

    def test_user_can_be_member_of_multiple_organizations(self):
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization_a,
        )
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization_b,
        )

        self.assertEqual(self.user.organization_memberships.count(), 2)
        self.assertSetEqual(
            set(self.user.organization_memberships.values_list("organization_id", flat=True)),
            {self.organization_a.pk, self.organization_b.pk},
        )

    def test_user_can_have_only_one_membership_per_organization(self):
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization_a,
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                OrganizationMembership.objects.create(
                    user=self.user,
                    organization=self.organization_a,
                )

    def test_organization_manager_sees_all_and_only_own_organization_branches(self):
        self.user.is_club_manager = True
        self.user.save(update_fields=["is_club_manager"])
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization_a,
            role="manager",
        )

        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        own_branch_1 = Club.objects.create(
            organization=self.organization_a,
            name="شعبه اول",
            province=province,
            city=city,
        )
        own_branch_2 = Club.objects.create(
            organization=self.organization_a,
            name="شعبه دوم",
            province=province,
            city=city,
        )
        foreign_branch = Club.objects.create(
            organization=self.organization_b,
            name="شعبه مجموعه دیگر",
            province=province,
            city=city,
        )

        expected = {own_branch_1.pk, own_branch_2.pk}
        for managed_clubs in (
            accounts_managed_clubs_for,
            students_managed_clubs_for,
            finance_managed_clubs_for,
        ):
            self.assertSetEqual(
                set(managed_clubs(self.user).values_list("pk", flat=True)),
                expected,
            )
        self.assertNotIn(foreign_branch.pk, expected)

    def test_access_management_page_keeps_organization_manager_in_own_scope(self):
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager"
        )
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        branch_a = Club.objects.create(
            organization=self.organization_a, name="شعبه الف", province=province, city=city
        )
        branch_b = Club.objects.create(
            organization=self.organization_b, name="شعبه ب", province=province, city=city
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("clubs:access_management"), {"scope_org": self.organization_b.pk}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_access_organization"], self.organization_a)
        self.assertSetEqual(
            {branch.pk for branch in response.context["access_branches"]},
            {branch_a.pk},
        )
        self.assertNotIn(branch_b.pk, {branch.pk for branch in response.context["access_branches"]})

    def test_organization_manager_can_edit_only_their_organization_name(self):
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role='manager'
        )
        self.client.force_login(self.user)

        own_response = self.client.post(
            reverse('clubs:organization_edit', args=[self.organization_a.pk]),
            {'name': 'نام به‌روزشده'},
        )
        self.assertEqual(own_response.status_code, 302)
        self.organization_a.refresh_from_db()
        self.assertEqual(self.organization_a.name, 'نام به‌روزشده')

        foreign_response = self.client.post(
            reverse('clubs:organization_edit', args=[self.organization_b.pk]),
            {'name': 'تغییر غیرمجاز'},
        )
        self.assertEqual(foreign_response.status_code, 403)
        self.organization_b.refresh_from_db()
        self.assertEqual(self.organization_b.name, 'مجموعه ب')

    def test_organization_manager_can_create_branch_only_in_their_organization(self):
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role='manager'
        )
        province = Province.objects.create(name='استان شعبه')
        city = City.objects.create(name='شهر شعبه', province=province)
        self.client.force_login(self.user)
        listing = self.client.get(reverse('clubs:club_list'))
        self.assertEqual(listing.status_code, 200)
        self.assertTrue(listing.context['can_create_branch'])
        self.assertEqual(
            set(listing.context['organizations'].values_list('pk', flat=True)),
            {self.organization_a.pk},
        )

        allowed = self.client.post(reverse('clubs:club_add'), {
            'name': 'شعبه تازه', 'organization': self.organization_a.pk,
            'province': province.pk, 'city': city.pk,
        })
        self.assertEqual(allowed.status_code, 302)
        self.assertTrue(Club.objects.filter(organization=self.organization_a, name='شعبه تازه').exists())

        forbidden = self.client.post(reverse('clubs:club_add'), {
            'name': 'شعبه خارج از محدوده', 'organization': self.organization_b.pk,
            'province': province.pk, 'city': city.pk,
        })
        self.assertEqual(forbidden.status_code, 404)
        self.assertFalse(Club.objects.filter(name='شعبه خارج از محدوده').exists())

    def test_branch_manager_cannot_create_another_branch(self):
        province = Province.objects.create(name='استان شعبه')
        city = City.objects.create(name='شهر شعبه', province=province)
        club = Club.objects.create(
            organization=self.organization_a, name='شعبه مبنا', province=province, city=city
        )
        ClubMembership.objects.create(user=self.user, club=club, role='manager')
        self.client.force_login(self.user)

        response = self.client.post(reverse('clubs:club_add'), {
            'name': 'شعبه دوم', 'organization': self.organization_a.pk,
            'province': province.pk, 'city': city.pk,
        })

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Club.objects.filter(name='شعبه دوم').exists())

    def test_platform_owner_can_select_organization_and_dashboard_uses_it(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        Club.objects.create(
            organization=self.organization_a,
            name="شعبه مجموعه الف",
            province=province,
            city=city,
        )
        Club.objects.create(
            organization=self.organization_b,
            name="شعبه مجموعه ب",
            province=province,
            city=city,
        )
        self.user.is_super_manager = True
        self.user.save(update_fields=["is_super_manager"])
        self.client.force_login(self.user)

        selection = self.client.get(
            reverse("accounts:dashboard"),
            {"organization_id": self.organization_a.pk},
        )
        self.assertEqual(selection.status_code, 302)
        response = self.client.get(reverse("accounts:dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["overview_stats"]["branches"], 1)
        self.assertEqual(response.context["active_organization"].pk, self.organization_a.pk)

    def test_platform_owner_can_manage_branches(self):
        owner = User.objects.create_user(
            phone='09120000047', password='test-pass', is_super_manager=True
        )
        province = Province.objects.create(name='استان پشتیبانی')
        city = City.objects.create(name='شهر پشتیبانی', province=province)
        self.client.force_login(owner)

        listing = self.client.get(reverse('clubs:club_list'))
        create = self.client.post(reverse('clubs:club_add'), {
            'name': 'شعبه پشتیبانی', 'organization': self.organization_a.pk,
            'province': province.pk, 'city': city.pk,
        })

        self.assertEqual(listing.status_code, 200)
        self.assertEqual(create.status_code, 302)
        self.assertTrue(Club.objects.filter(name='شعبه پشتیبانی', organization=self.organization_a).exists())

    def test_platform_owner_can_delete_branch_outside_selected_organization(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        foreign_branch = Club.objects.create(
            organization=self.organization_b,
            name="شعبه مجموعه ب",
            province=province,
            city=city,
        )
        self.user.is_super_manager = True
        self.user.save(update_fields=["is_super_manager"])
        self.client.force_login(self.user)
        self.client.get(
            reverse("accounts:dashboard"),
            {"organization_id": self.organization_a.pk},
        )

        response = self.client.post(reverse("clubs:club_delete", args=[foreign_branch.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Club.objects.filter(pk=foreign_branch.pk).exists())

    def test_platform_owner_organization_filter_limits_branches(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        own_branch = Club.objects.create(
            organization=self.organization_a,
            name="شعبه مجموعه الف",
            province=province,
            city=city,
        )
        foreign_branch = Club.objects.create(
            organization=self.organization_b,
            name="شعبه مجموعه ب",
            province=province,
            city=city,
        )
        self.user.is_super_manager = True
        self.user.active_organization_id = self.organization_a.pk

        self.assertSetEqual(
            set(accounts_managed_clubs_for(self.user).values_list("pk", flat=True)),
            {own_branch.pk, foreign_branch.pk},
        )

    def test_branch_manager_is_scoped_to_assigned_branch(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        branch_a = Club.objects.create(
            organization=self.organization_a,
            name="شعبه مجاز",
            province=province,
            city=city,
        )
        branch_b = Club.objects.create(
            organization=self.organization_a,
            name="شعبه غیرمجاز",
            province=province,
            city=city,
        )
        ClubMembership.objects.create(user=self.user, club=branch_a, role="manager")

        for managed_clubs in (
            accounts_managed_clubs_for,
            students_managed_clubs_for,
            finance_managed_clubs_for,
        ):
            self.assertSetEqual(
                set(managed_clubs(self.user).values_list("pk", flat=True)),
                {branch_a.pk},
            )
        self.assertNotIn(branch_b.pk, set(finance_managed_clubs_for(self.user).values_list("pk", flat=True)))

    def test_organization_manager_can_register_branch_manager_when_candidate_list_is_empty(self):
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager",
        )
        province = Province.objects.create(name="استان ثبت مدیر")
        city = City.objects.create(name="شهر ثبت مدیر", province=province)
        branch = Club.objects.create(
            organization=self.organization_a, name="شعبه بدون مدیر", province=province, city=city,
        )
        self.client.force_login(self.user)

        page = self.client.get(reverse("clubs:access_management"), {"scope_org": self.organization_a.pk})
        self.assertContains(page, "شعبه بدون مدیر")
        self.assertContains(page, "ثبت‌نام یا اتصال مدیر با شماره همراه")

        response = self.client.post(
            reverse("clubs:branch_manager_add", args=[self.organization_a.pk, branch.pk]),
            {
                "phone": "09120000098", "first_name": "مدیر", "last_name": "شعبه",
                "password": "Safe-Manager-Password-2026!",
            },
        )
        self.assertRedirects(response, f"{reverse('clubs:access_management')}?scope_org={self.organization_a.pk}")
        manager = User.objects.get(phone="09120000098")
        self.assertTrue(ClubMembership.objects.filter(user=manager, club=branch, role="manager", is_active=True).exists())

    def test_branch_manager_sees_organization_card_and_can_assign_manager_to_own_branch(self):
        province = Province.objects.create(name="استان شعبه مدیر")
        city = City.objects.create(name="شهر شعبه مدیر", province=province)
        branch = Club.objects.create(
            organization=self.organization_a, name="شعبه تحت مدیریت", province=province, city=city,
        )
        ClubMembership.objects.create(user=self.user, club=branch, role="manager")
        candidate = User.objects.create_user(
            phone="09120000099", password="test-pass", first_name="مدیر", last_name="جدید",
        )
        Student.objects.create(user=candidate, club=branch, student_code="branch-manager-candidate")
        self.client.force_login(self.user)

        org_list = self.client.get(reverse("clubs:organization_list"))
        self.assertEqual(org_list.status_code, 200)
        self.assertContains(org_list, self.organization_a.name)

        access = self.client.get(reverse("clubs:access_management"), {"scope_org": self.organization_a.pk})
        self.assertEqual(access.status_code, 200)
        self.assertEqual([item.pk for item in access.context["access_branches"]], [branch.pk])
        self.assertTrue(access.context["access_branches"][0].can_manage_staff)

        response = self.client.post(
            reverse("clubs:branch_manager_add", args=[self.organization_a.pk, branch.pk]),
            {"user_id": candidate.pk},
        )
        self.assertRedirects(response, f"{reverse('clubs:access_management')}?scope_org={self.organization_a.pk}")
        self.assertTrue(ClubMembership.objects.filter(user=candidate, club=branch, role="manager", is_active=True).exists())

    def test_branch_manager_can_access_assigned_branches_across_organizations(self):
        province = Province.objects.create(name="استان مشترک")
        city = City.objects.create(name="شهر مشترک", province=province)
        branch_a = Club.objects.create(
            organization=self.organization_a, name="شعبه الف", province=province, city=city,
        )
        branch_b = Club.objects.create(
            organization=self.organization_b, name="شعبه ب", province=province, city=city,
        )
        ClubMembership.objects.create(user=self.user, club=branch_a, role="manager")
        ClubMembership.objects.create(user=self.user, club=branch_b, role="manager")

        self.client.force_login(self.user)
        response = self.client.get(reverse("clubs:club_list"))
        self.assertEqual(response.status_code, 200)
        self.assertSetEqual(
            {club.pk for club in response.context["clubs"]},
            {branch_a.pk, branch_b.pk},
        )
        self.assertSetEqual(
            set(response.context["organizations"].values_list("pk", flat=True)),
            {self.organization_a.pk, self.organization_b.pk},
        )

    def test_platform_owner_can_assign_organization_manager(self):
        owner = User.objects.create_user(
            phone="09120000041", password="test-pass", is_super_manager=True
        )
        candidate = User.objects.create_user(phone="09120000042", password="test-pass")
        province = Province.objects.create(name='استان مدیر')
        city = City.objects.create(name='شهر مدیر', province=province)
        branch = Club.objects.create(organization=self.organization_a, name='شعبه مدیر', province=province, city=city)
        Student.objects.create(user=candidate, club=branch, student_code='manager-candidate')
        self.client.force_login(owner)

        page = self.client.get(reverse("clubs:access_management"), {"scope_org": self.organization_a.pk})
        response = self.client.post(
            reverse("clubs:organization_manager_add", args=[self.organization_a.pk]),
            {"user_id": candidate.pk},
        )

        self.assertEqual(page.status_code, 200)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            OrganizationMembership.objects.filter(user=candidate, organization=self.organization_a, is_active=True).exists()
        )
    def test_platform_owner_can_revoke_organization_manager(self):
        owner = User.objects.create_user(
            phone="09120000044", password="test-pass", is_super_manager=True
        )
        membership = OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager"
        )
        self.client.force_login(owner)

        response = self.client.post(
            reverse("clubs:organization_manager_deactivate", args=[self.organization_a.pk, membership.pk])
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
    def test_platform_owner_can_select_manager_from_another_organization(self):
        owner = User.objects.create_user(
            phone='09120000049', password='test-pass', is_super_manager=True
        )
        other_manager = User.objects.create_user(
            phone='09127770002', password='test-pass', first_name='مدیر', last_name='دوم'
        )
        OrganizationMembership.objects.create(
            user=other_manager, organization=self.organization_b, role='manager'
        )
        self.client.force_login(owner)

        page = self.client.get(
            reverse('clubs:access_management'), {'scope_org': self.organization_a.pk}
        )
        self.assertIn(
            other_manager.pk,
            set(page.context['organization_manager_candidates'].values_list('pk', flat=True)),
        )
        response = self.client.post(
            reverse('clubs:organization_manager_add', args=[self.organization_a.pk]),
            {'user_id': other_manager.pk},
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(OrganizationMembership.objects.filter(
            user=other_manager, organization=self.organization_a,
            role='manager', is_active=True,
        ).exists())

    def test_platform_owner_can_create_manager_for_existing_organization(self):
        owner = User.objects.create_user(
            phone='09120000048', password='test-pass', is_super_manager=True
        )
        self.client.force_login(owner)

        response = self.client.post(
            reverse('clubs:organization_manager_add', args=[self.organization_a.pk]),
            {
                'phone': '09127770001', 'first_name': 'مدیر', 'last_name': 'جدید',
                'password': 'Strong-Manager-2026!x',
            },
        )

        self.assertEqual(response.status_code, 302)
        manager = User.objects.get(phone='09127770001')
        self.assertTrue(manager.is_club_manager)
        membership = OrganizationMembership.objects.get(user=manager, organization=self.organization_a)
        self.assertEqual(membership.role, 'manager')
        self.assertTrue(membership.is_active)

    def test_organization_manager_can_assign_single_branch_manager(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        branch_a = Club.objects.create(organization=self.organization_a, name="الف", province=province, city=city)
        branch_b = Club.objects.create(organization=self.organization_a, name="ب", province=province, city=city)
        branch_foreign = Club.objects.create(organization=self.organization_b, name="ج", province=province, city=city)
        target = User.objects.create_user(phone="09120000061", password="test-pass")
        Student.objects.create(user=target, club=branch_a, student_code="br-a-candidate")
        foreign_target = User.objects.create_user(phone="09120000062", password="test-pass")
        Student.objects.create(user=foreign_target, club=branch_foreign, student_code="branch-b-manager-candidate")
        OrganizationMembership.objects.create(user=self.user, organization=self.organization_a, role="manager")
        self.client.force_login(self.user)
        detail = self.client.get(reverse("clubs:access_management"), {"scope_org": self.organization_a.pk})
        self.assertSetEqual(
            set(detail.context["branch_manager_candidates"].values_list("pk", flat=True)),
            {target.pk},
        )

        response = self.client.post(
            reverse("clubs:branch_manager_add", args=[self.organization_a.pk, branch_a.pk]),
            {"user_id": target.pk},
        )

        self.assertEqual(response.status_code, 302)
        self.assertSetEqual(
            set(accounts_managed_clubs_for(target).values_list("pk", flat=True)),
            {branch_a.pk},
        )
        response = self.client.post(
            reverse("clubs:branch_manager_add", args=[self.organization_a.pk, branch_foreign.pk]),
            {"user_id": target.pk},
        )
        self.assertEqual(response.status_code, 404)
        cross_tenant_response = self.client.post(
            reverse("clubs:branch_manager_add", args=[self.organization_a.pk, branch_a.pk]),
            {"user_id": foreign_target.pk},
        )
        self.assertEqual(cross_tenant_response.status_code, 404)
        self.assertFalse(accounts_managed_clubs_for(target).filter(pk__in=[branch_b.pk, branch_foreign.pk]).exists())

    def test_can_revoke_last_branch_manager_and_leave_branch_unassigned(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        branch = Club.objects.create(
            organization=self.organization_a, name="شعبه بدون مدیر", province=province, city=city
        )
        manager_user = User.objects.create_user(phone="09120000063", password="test-pass")
        membership = ClubMembership.objects.create(user=manager_user, club=branch, role="manager")
        OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager"
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("clubs:branch_manager_deactivate", args=[self.organization_a.pk, branch.pk, membership.pk])
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
        self.assertFalse(accounts_managed_clubs_for(manager_user).filter(pk=branch.pk).exists())
        access_page = self.client.get(
            reverse("clubs:access_management"), {"scope_org": self.organization_a.pk}
        )
        self.assertIn(
            manager_user.pk,
            set(access_page.context["branch_manager_candidates"].values_list("pk", flat=True)),
        )

    def test_platform_owner_can_revoke_last_active_organization_manager(self):
        owner = User.objects.create_user(
            phone="09120000043", password="test-pass", is_super_manager=True
        )
        membership = OrganizationMembership.objects.create(
            user=self.user, organization=self.organization_a, role="manager"
        )
        self.client.force_login(owner)

        response = self.client.post(
            reverse("clubs:organization_manager_deactivate", args=[self.organization_a.pk, membership.pk])
        )

        self.assertEqual(response.status_code, 302)
        membership.refresh_from_db()
        self.assertFalse(membership.is_active)
    def test_branch_manager_is_not_listed_or_editable_as_a_coach(self):
        province = Province.objects.create(name="آزمایش")
        city = City.objects.create(name="شهر آزمایش", province=province)
        branch = Club.objects.create(
            organization=self.organization_a, name="شعبه الف", province=province, city=city
        )
        membership = ClubMembership.objects.create(user=self.user, club=branch, role="manager")
        self.client.force_login(self.user)

        response = self.client.get(reverse("clubs:coach_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["coaches"].count(), 0)
        edit_response = self.client.post(
            reverse("clubs:coach_edit", args=[membership.pk]),
            {"user_id": self.user.pk, "club_id": branch.pk, "role": "instructor"},
        )
        self.assertEqual(edit_response.status_code, 404)
        membership.refresh_from_db()
        self.assertEqual(membership.role, "manager")

    def test_multiple_managers_can_belong_to_the_same_organization(self):
        second_manager = User.objects.create_user(
            phone="09120000002",
            password="test-pass",
            first_name="مدیر دوم",
            last_name="آزمایش",
        )
        OrganizationMembership.objects.create(
            user=self.user,
            organization=self.organization_a,
            role="manager",
        )
        OrganizationMembership.objects.create(
            user=second_manager,
            organization=self.organization_a,
            role="manager",
        )
        self.assertEqual(
            self.organization_a.memberships.filter(is_active=True, role="manager").count(),
            2,
        )
