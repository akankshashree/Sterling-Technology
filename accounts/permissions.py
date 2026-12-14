"""
Role-based access control decorators and mixins (AUTH-03, NFR-01).
"""
from functools import wraps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


def director_required(view_func):
    """Allow access only to authenticated users with the Director role."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_director:
            raise PermissionDenied('Only the Director can access this page.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def management_required(view_func):
    """Allow access to the Director and to Admins (everything except expenses, finance and payroll)."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_management:
            raise PermissionDenied('Only the Director or an Admin can access this page.')
        return view_func(request, *args, **kwargs)
    return _wrapped


def not_for_director(view_func):
    """Staff self-service pages (own attendance, leave, expense claims, payslips). The owner/Director
    and Admins only approve and manage these for staff, so they are sent back to the dashboard."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if request.user.is_management:
            messages.info(request, 'Directors and Admins do not have personal attendance, leave, claims or payslips. You approve and manage them for staff.')
            return redirect('core:dashboard')
        return view_func(request, *args, **kwargs)
    return _wrapped


def trainer_or_director_required(view_func):
    """Allow access to Trainers (employees with is_trainer=True), Admins and the Director."""
    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not (request.user.is_management or request.user.is_trainer):
            raise PermissionDenied('Only trainers, Admins or the Director can access this page.')
        return view_func(request, *args, **kwargs)
    return _wrapped


class DirectorRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    def test_func(self):
        return self.request.user.is_director


def can_manage_account(actor, target):
    """Who may reset passwords, deactivate or clear 2FA for whom.
    The Director manages everyone. An Admin manages staff (employee/trainer) accounts only,
    so an Admin can never touch the Director or another Admin."""
    if not actor.is_authenticated:
        return False
    if actor.is_director:
        return True
    if actor.is_admin:
        return target.role == target.Role.EMPLOYEE
    return False
