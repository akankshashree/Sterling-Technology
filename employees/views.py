import os
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from core.files import file_response
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Notification
from accounts.permissions import management_required
from accounts.services import log_audit, notify_management, notify_user
from employees.forms import (
    DirectorEmployeeEditForm,
    EmployeeDocumentForm,
    EmployeePermittedUpdateForm,
    ProfileChangeRequestForm,
)
from employees.models import EmployeeDocument, EmployeeProfile, ProfileChangeRequest


def _get_or_create_profile(user):
    profile, _ = EmployeeProfile.objects.get_or_create(user=user)
    return profile


@login_required
def my_profile_view(request):
    profile = _get_or_create_profile(request.user)
    is_director = request.user.is_management
    permitted_form = EmployeePermittedUpdateForm(instance=profile, director=is_director)
    doc_form = EmployeeDocumentForm()
    change_form = ProfileChangeRequestForm(direct=is_director)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'update_permitted':
            permitted_form = EmployeePermittedUpdateForm(request.POST, instance=profile, director=is_director)
            if permitted_form.is_valid():
                changed = ', '.join(permitted_form.changed_data) or 'nothing'
                permitted_form.save()
                log_audit(
                    request.user,
                    'PROFILE_UPDATED',
                    'EmployeeProfile',
                    profile.pk,
                    f'{request.user.full_name} updated own details ({changed}).',
                    request=request,
                )
                messages.success(request, 'Your details were saved.')
                return redirect('employees:my_profile')
        elif action == 'upload_doc':
            doc_form = EmployeeDocumentForm(request.POST, request.FILES)
            if doc_form.is_valid():
                doc = doc_form.save(commit=False)
                doc.employee = profile
                doc.uploaded_by = request.user
                doc.save()
                log_audit(
                    request.user,
                    'DOCUMENT_UPLOADED',
                    'EmployeeDocument',
                    doc.pk,
                    f'{request.user.full_name} uploaded document "{doc.title}".',
                    request=request,
                )
                messages.success(request, f'Document "{doc.title}" uploaded.')
                return redirect('employees:my_profile')
        elif action == 'request_change' and is_director:
            # The owner does not need anyone's approval for their own details.
            change_form = ProfileChangeRequestForm(request.POST, direct=True)
            if change_form.is_valid():
                field = change_form.cleaned_data['field_name']
                value = change_form.cleaned_data['new_value'].strip()
                target = request.user if field in ('full_name', 'phone') else profile
                old_value = str(getattr(target, field) or '')
                try:
                    with transaction.atomic():
                        setattr(target, field, (value or None) if field == 'phone' else value)
                        target.save(update_fields=[field])
                except IntegrityError:
                    change_form.add_error('new_value', 'This value is already used by another account.')
                else:
                    log_audit(
                        request.user,
                        'PROFILE_UPDATED',
                        'EmployeeProfile',
                        profile.pk,
                        f'{request.user.full_name} updated own {dict(ProfileChangeRequest.RESTRICTED_FIELDS)[field]}.',
                        changes={'field': field, 'old': old_value, 'new': value},
                        request=request,
                    )
                    messages.success(request, 'Your details were updated.')
                    return redirect('employees:my_profile')
        elif action == 'request_change':
            change_form = ProfileChangeRequestForm(request.POST)
            if change_form.is_valid():
                req = change_form.save(commit=False)
                req.employee = profile
                field = req.field_name
                if field in ('full_name', 'phone'):
                    req.old_value = str(getattr(request.user, field) or '')
                else:
                    req.old_value = str(getattr(profile, field) or '')
                req.save()
                notify_management(
                    title=f'Profile change request from {request.user.full_name}',
                    message=f'{request.user.full_name} requested changing {req.get_field_name_display()} to "{req.new_value}".',
                    link='/employees/change-requests/',
                    category=Notification.Category.PROFILE,
                    send_email=False,
                )
                messages.success(request, 'Change request submitted for Director approval.')
                return redirect('employees:my_profile')

    documents = profile.documents.all()
    change_requests = profile.change_requests.all()[:10]
    return render(request, 'employees/my_profile.html', {
        'profile': profile,
        'permitted_form': permitted_form,
        'doc_form': doc_form,
        'change_form': change_form,
        'documents': documents,
        'change_requests': change_requests,
        'page_title': 'My Profile',
    })


@management_required
def employee_list_view(request):
    q = request.GET.get('q', '').strip()
    filter_type = request.GET.get('type', '').strip()
    qs = EmployeeProfile.objects.select_related('user', 'reporting_manager').all()
    if q:
        qs = qs.filter(
            Q(user__full_name__icontains=q)
            | Q(user__email__icontains=q)
            | Q(user__phone__icontains=q)
            | Q(designation__icontains=q)
            | Q(employee_code__icontains=q)
        )
    if filter_type == 'trainer':
        qs = qs.filter(user__is_trainer=True)
    elif filter_type == 'active':
        qs = qs.filter(user__is_active=True)
    elif filter_type == 'inactive':
        qs = qs.filter(user__is_active=False)

    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'employees/employee_list.html', {
        'page_obj': page_obj,
        'q': q,
        'filter_type': filter_type,
        'page_title': 'Employees',
    })


@management_required
def employee_detail_view(request, pk):
    profile = get_object_or_404(EmployeeProfile.objects.select_related('user', 'reporting_manager'), pk=pk)
    form = DirectorEmployeeEditForm(instance=profile)
    doc_form = EmployeeDocumentForm()

    if request.method == 'POST':
        action = request.POST.get('action', 'edit_profile')
        if action == 'edit_profile':
            form = DirectorEmployeeEditForm(request.POST, instance=profile)
            if form.is_valid():
                form.save()
                log_audit(
                    request.user,
                    'EMPLOYEE_UPDATED',
                    'EmployeeProfile',
                    profile.pk,
                    f'Director updated employee record for {profile.user.full_name}.',
                    request=request,
                )
                messages.success(request, f'Updated record for {profile.user.full_name}.')
                return redirect('employees:employee_detail', pk=profile.pk)
        elif action == 'upload_doc':
            doc_form = EmployeeDocumentForm(request.POST, request.FILES)
            if doc_form.is_valid():
                doc = doc_form.save(commit=False)
                doc.employee = profile
                doc.uploaded_by = request.user
                doc.save()
                log_audit(
                    request.user,
                    'DOCUMENT_UPLOADED',
                    'EmployeeDocument',
                    doc.pk,
                    f'Director uploaded "{doc.title}" for {profile.user.full_name}.',
                    request=request,
                )
                messages.success(request, f'Document "{doc.title}" uploaded.')
                return redirect('employees:employee_detail', pk=profile.pk)

    documents = profile.documents.all()
    return render(request, 'employees/employee_detail.html', {
        'profile': profile,
        'form': form,
        'doc_form': doc_form,
        'documents': documents,
        'page_title': profile.user.full_name,
    })


@login_required
def document_download_view(request, pk):
    """NFR-02: Only the owning employee or the Director can download employee documents."""
    doc = get_object_or_404(EmployeeDocument.objects.select_related('employee__user'), pk=pk)
    if not (request.user.is_management or doc.employee.user_id == request.user.id):
        raise PermissionDenied('You do not have permission to view this document.')
    return file_response(doc.file, 'Document file not found.')


@management_required
def profile_change_queue_view(request):
    status_filter = request.GET.get('status', ProfileChangeRequest.Status.PENDING)
    qs = ProfileChangeRequest.objects.select_related('employee__user', 'reviewed_by')
    if status_filter and status_filter != 'ALL':
        qs = qs.filter(status=status_filter)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'employees/change_request_queue.html', {
        'page_obj': page_obj,
        'status_filter': status_filter,
        'page_title': 'Profile Change Requests',
    })


@management_required
@require_POST
def profile_change_decision_view(request, pk):
    req = get_object_or_404(
        ProfileChangeRequest.objects.select_related('employee__user'),
        pk=pk,
        status=ProfileChangeRequest.Status.PENDING,
    )
    decision = request.POST.get('decision')
    comment = request.POST.get('comment', '').strip()
    if decision not in ('approve', 'reject'):
        messages.error(request, 'Invalid decision.')
        return redirect('employees:profile_change_queue')

    try:
        with transaction.atomic():
            if decision == 'approve':
                field = req.field_name
                if field in ('full_name', 'phone'):
                    user = req.employee.user
                    val = req.new_value.strip() or None if field == 'phone' else req.new_value.strip()
                    setattr(user, field, val)
                    user.save(update_fields=[field])
                else:
                    profile = req.employee
                    setattr(profile, field, req.new_value.strip())
                    profile.save(update_fields=[field])
                req.status = ProfileChangeRequest.Status.APPROVED
            else:
                req.status = ProfileChangeRequest.Status.REJECTED

            req.reviewed_by = request.user
            req.review_comment = comment
            req.reviewed_at = timezone.now()
            req.save()
    except IntegrityError:
        messages.error(request, f'Cannot approve: the value "{req.new_value}" conflicts with an existing record.')
        return redirect('employees:profile_change_queue')

    log_audit(
        request.user,
        f'PROFILE_CHANGE_{req.status}',
        'ProfileChangeRequest',
        req.pk,
        f'{req.status} {req.get_field_name_display()} change for {req.employee.user.full_name}.',
        changes={'field': req.field_name, 'old': req.old_value, 'new': req.new_value},
        request=request,
    )
    notify_user(
        req.employee.user,
        title=f'Profile change {req.status.lower()}',
        message=f'Your request to update {req.get_field_name_display()} to "{req.new_value}" was {req.status.lower()}.'
                + (f' Comment: {comment}' if comment else ''),
        link='/employees/me/',
        category=Notification.Category.PROFILE,
        send_email=True,
    )
    messages.success(request, f'Profile change request {req.status.lower()}.')
    return redirect('employees:profile_change_queue')
