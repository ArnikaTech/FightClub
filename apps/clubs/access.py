"""Shared tenant and branch access rules for club-scoped data."""
from django.db.models import Q

from .models import Club, ClubMembership, OrganizationMembership


def managed_clubs_for(user):
    """Branches a user may administer; platform owners retain support access."""
    if not user.is_authenticated:
        return Club.objects.none()
    if user.is_super_manager:
        # Platform owner retains global support access; organization filters are UI conveniences only.
        return Club.objects.all()

    clubs = Club.objects.filter(
        Q(
            organization__memberships__user=user,
            organization__memberships__is_active=True,
            organization__memberships__role='manager',
            organization__is_active=True,
        )
        | Q(
            memberships__user=user,
            memberships__is_active=True,
            memberships__role='manager',
            organization__is_active=True,
        )
    ).distinct()
    organization_id = getattr(user, 'active_organization_id', None)
    if organization_id:
        clubs = clubs.filter(organization_id=organization_id)
    return clubs


def teaching_clubs_for(user):
    """Branches where the user has an active instructor/assistant membership."""
    if not user.is_authenticated:
        return Club.objects.none()
    if user.is_super_manager:
        # Platform owner retains global support access; organization filters are UI conveniences only.
        return Club.objects.all()
    clubs = Club.objects.filter(
        memberships__user=user,
        memberships__is_active=True,
        memberships__role__in=('instructor', 'assistant'),
        organization__is_active=True,
    ).distinct()
    organization_id = getattr(user, 'active_organization_id', None)
    if organization_id:
        clubs = clubs.filter(organization_id=organization_id)
    return clubs


def can_manage_branch(user, club):
    """Allow organization admins and a branch's own active manager to manage its staff."""
    if not user.is_authenticated:
        return False
    if user.is_super_manager or can_manage_organization(user, club.organization):
        return True
    return ClubMembership.objects.filter(
        user=user, club=club, is_active=True, role='manager',
        club__organization__is_active=True,
    ).exists()


def can_manage_organization(user, organization):
    if not user.is_authenticated:
        return False
    if user.is_super_manager:
        return True
    return OrganizationMembership.objects.filter(
        user=user, organization=organization, is_active=True,
        role='manager', organization__is_active=True,
    ).exists()


def can_manage_clubs(user):
    if not user.is_authenticated:
        return False
    if user.is_super_manager:
        return True
    return OrganizationMembership.objects.filter(
        user=user,
        is_active=True,
        role='manager',
        organization__is_active=True,
    ).exists() or ClubMembership.objects.filter(
        user=user,
        is_active=True,
        role='manager',
        club__organization__is_active=True,
    ).exists()
