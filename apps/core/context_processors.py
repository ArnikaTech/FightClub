from copy import copy

from apps.accounts.models import Message
from django.db.models import F, Q

from apps.students.models import Student
from .models import SiteSetting
import jdatetime

def site_settings(request):
    settings = SiteSetting.get_settings()
    organization_name = None
    primary_role_label = 'هنرجو'
    if request.user.is_authenticated and request.user.is_super_manager:
        primary_role_label = 'مدیر کل'
    if request.user.is_authenticated and not request.user.is_super_manager:
        from apps.clubs.models import OrganizationMembership
        membership = OrganizationMembership.objects.filter(
            user=request.user, is_active=True, role='manager', organization__is_active=True
        ).select_related('organization').order_by('joined_at', 'pk').first()
        if membership:
            organization_name = membership.organization.name
            primary_role_label = 'مدیر مجموعه'
            # SiteSetting is platform-wide; use a per-request copy for tenant branding.
            settings = copy(settings)
            settings.gym_name = organization_name
        else:
            from apps.clubs.models import ClubMembership
            if ClubMembership.objects.filter(
                user=request.user, is_active=True, role='manager', club__is_active=True,
                club__organization__is_active=True,
            ).exists():
                primary_role_label = 'مدیر شعبه'
            elif request.user.is_instructor:
                primary_role_label = 'مربی'
    
    unread_count = 0
    critical_count = 0
    birthday_count = 0
    expired_insurance = 0
    
    if request.user.is_authenticated:
        unread_count = Message.objects.filter(receiver=request.user, is_read=False).count()
        students = Student.objects.none()
        active_organization_id = getattr(request, 'active_organization_id', None)
        if request.user.is_super_manager:
            students = Student.objects.filter(is_active=True)
        else:
            from apps.clubs.access import managed_clubs_for, teaching_clubs_for
            from apps.clubs.access import can_manage_clubs as user_can_manage_clubs

            if user_can_manage_clubs(request.user) or request.user.is_instructor:
                clubs = (managed_clubs_for(request.user) | teaching_clubs_for(request.user)).distinct()
                students = Student.objects.filter(is_active=True).filter(
                    Q(club__in=clubs)
                    | Q(
                        club_memberships__club__in=clubs,
                        club_memberships__is_active=True,
                        club__organization_id=F('club_memberships__club__organization_id'),
                    )
                ).distinct()
            else:
                students = Student.objects.filter(is_active=True, user=request.user)
        today = jdatetime.date.today()
        
        for s in students:
            # غیبت متوالی (۳+)
            recent = s.attendances.order_by('-date')[:3]
            if len(recent) == 3 and all(a.status == 'absent' for a in recent):
                critical_count += 1
            
            # تولدی‌های امروز
            if s.birth_date and s.birth_date.month == today.month and s.birth_date.day == today.day:
                birthday_count += 1
            
            # بیمه نزدیک انقضا (۷ روز)
            if not s.has_active_insurance():
                expired_insurance += 1
    
    active_organization_id = getattr(request, 'active_organization_id', None)
    organizations = []
    selected_organization = None
    has_club_management = False
    has_organization_management = False
    has_finance_management = False
    if request.user.is_authenticated:
        from apps.clubs.access import can_manage_clubs as user_can_manage_clubs
        has_club_management = user_can_manage_clubs(request.user)
        if request.user.is_super_manager:
            has_organization_management = True
            has_finance_management = True
        else:
            from apps.clubs.models import OrganizationMembership
            has_organization_management = OrganizationMembership.objects.filter(
                user=request.user, is_active=True, role='manager', organization__is_active=True
            ).exists()
            has_finance_management = has_organization_management
    if request.user.is_authenticated:
        from django.db.models import Q
        from apps.clubs.models import Organization
        if request.user.is_super_manager:
            organizations = Organization.objects.all().order_by('name')
        elif has_club_management:
            organizations = Organization.objects.filter(
                Q(memberships__user=request.user, memberships__is_active=True, memberships__role='manager')
                | Q(branches__memberships__user=request.user, branches__memberships__is_active=True,
                    branches__memberships__role='manager')
            ).distinct().order_by('name')
        if active_organization_id:
            selected_organization = organizations.filter(pk=active_organization_id).first()

    return {
        'site_settings': settings,
        'organization_name': organization_name,
        'primary_role_label': primary_role_label,
        'platform_organizations': organizations,
        'active_organization': selected_organization,
        'has_club_management': has_club_management,
        'has_organization_management': has_organization_management,
        'has_finance_management': has_finance_management,
        'unread_count': unread_count,
        'critical_count': critical_count,
        'birthday_count': birthday_count,
        'expired_insurance': expired_insurance,
    }