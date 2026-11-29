from copy import copy

from apps.accounts.models import Message
from apps.students.models import Student
from .models import SiteSetting
import jdatetime

def site_settings(request):
    settings = SiteSetting.get_settings()
    organization_name = None
    if request.user.is_authenticated and not request.user.is_super_manager:
        from apps.clubs.models import OrganizationMembership
        membership = OrganizationMembership.objects.filter(
            user=request.user, is_active=True, role='manager', organization__is_active=True
        ).select_related('organization').order_by('joined_at', 'pk').first()
        if membership:
            organization_name = membership.organization.name
            # SiteSetting is platform-wide; use a per-request copy for tenant branding.
            settings = copy(settings)
            settings.gym_name = organization_name
    
    unread_count = 0
    critical_count = 0
    birthday_count = 0
    expired_insurance = 0
    
    if request.user.is_authenticated:
        # پیام‌های خوانده نشده
        unread_count = Message.objects.filter(receiver=request.user, is_read=False).count()
        
        # هنرجویان
        students = Student.objects.filter(is_active=True)
        active_organization_id = getattr(request, 'active_organization_id', None)
        if active_organization_id and request.user.is_super_manager:
            from django.db.models import Q
            students = students.filter(
                Q(club__organization_id=active_organization_id)
                | Q(club_memberships__club__organization_id=active_organization_id, club_memberships__is_active=True)
            ).distinct()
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
    if request.user.is_authenticated:
        from apps.clubs.access import can_manage_clubs as user_can_manage_clubs
        has_club_management = user_can_manage_clubs(request.user)
        if not request.user.is_super_manager:
            from apps.clubs.models import OrganizationMembership
            has_organization_management = OrganizationMembership.objects.filter(
                user=request.user, is_active=True, role='manager', organization__is_active=True
            ).exists()
    if request.user.is_authenticated and request.user.is_super_manager:
        from apps.clubs.models import Organization
        organizations = Organization.objects.filter(is_active=True).order_by('name')
        if active_organization_id:
            selected_organization = organizations.filter(pk=active_organization_id).first()

    return {
        'site_settings': settings,
        'organization_name': organization_name,
        'platform_organizations': organizations,
        'active_organization': selected_organization,
        'has_club_management': has_club_management,
        'has_organization_management': has_organization_management,
        'unread_count': unread_count,
        'critical_count': critical_count,
        'birthday_count': birthday_count,
        'expired_insurance': expired_insurance,
    }