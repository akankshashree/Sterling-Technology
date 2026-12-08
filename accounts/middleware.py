"""
Middleware to enforce password change when must_change_password is True.
"""
from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """Redirect authenticated users with must_change_password=True to change_password."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated and getattr(user, 'must_change_password', False):
            allowed_paths = {
                reverse('accounts:change_password'),
                reverse('accounts:logout'),
            }
            if (
                request.path not in allowed_paths
                and not request.path.startswith('/static/')
                and not request.path.startswith('/media/')
            ):
                return redirect('accounts:change_password')
        return self.get_response(request)
