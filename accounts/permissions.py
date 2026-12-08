"""
Role-based access control decorators and mixins (AUTH-03, NFR-01).
"""
from functools import wraps
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied


def director_required(view_func):
    """Allow access only to authenticated users with the Director role."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_director:
            raise PermissionDenied('Only the Director can access this page.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def trainer_or_director_required(view_func):
    """Allow access to Trainers (employees with is_trainer=True) and the Director."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not (request.user.is_director or request.user.is_trainer):
            raise PermissionDenied('Only trainers or the Director can access this page.')
        return view_func(request, *args, **kwargs)
    return _wrapped


class DirectorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_director
