from urllib.parse import urlencode

from django.shortcuts import redirect
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin

from .models import Organization


class ActiveOrganizationMiddleware(MiddlewareMixin):
    """Persist the platform owner's organization filter across control-panel pages."""

    SESSION_KEY = 'active_organization_id'
    QUERY_KEY = 'organization_id'

    def process_request(self, request):
        user = request.user
        if not user.is_authenticated:
            request.active_organization_id = None
            return None

        from django.db.models import Q
        if user.is_super_manager:
            allowed_organizations = Organization.objects.all()
        else:
            allowed_organizations = Organization.objects.filter(
                Q(memberships__user=user, memberships__is_active=True, memberships__role='manager')
                | Q(branches__memberships__user=user, branches__memberships__is_active=True,
                    branches__memberships__role='manager')
            ).distinct()

        if self.QUERY_KEY in request.GET:
            raw_id = request.GET.get(self.QUERY_KEY, '').strip()
            if not raw_id:
                request.session.pop(self.SESSION_KEY, None)
            else:
                try:
                    org_id = int(raw_id)
                except (TypeError, ValueError):
                    org_id = None
                if org_id and allowed_organizations.filter(pk=org_id).exists():
                    request.session[self.SESSION_KEY] = org_id
                else:
                    request.session.pop(self.SESSION_KEY, None)

            query = request.GET.copy()
            query.pop(self.QUERY_KEY, None)
            target = request.path
            if query:
                target = f'{target}?{urlencode(query, doseq=True)}'
            return redirect(target)

        org_id = request.session.get(self.SESSION_KEY)
        if org_id and not allowed_organizations.filter(pk=org_id).exists():
            request.session.pop(self.SESSION_KEY, None)
            org_id = None
        request.active_organization_id = org_id
        user.active_organization_id = org_id
        return None
