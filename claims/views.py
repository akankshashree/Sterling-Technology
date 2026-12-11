import os
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Notification
from accounts.permissions import director_required
from accounts.services import log_audit, notify_directors, notify_user
from claims.forms import ExpenseClaimForm
from claims.models import ExpenseClaim
from core.formatting import format_inr


@login_required
def my_claims_view(request):
    form = ExpenseClaimForm(request.user, request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        claim = form.save(commit=False)
        claim.employee = request.user
        claim.save()
        log_audit(
            request.user,
            'CLAIM_SUBMITTED',
            'ExpenseClaim',
            claim.pk,
            f'{request.user.full_name} submitted expense claim of {format_inr(claim.amount)} ({claim.purpose}).',
            request=request,
        )
        notify_directors(
            title=f'Expense claim: {request.user.full_name}',
            message=f'{request.user.full_name} submitted a claim for {format_inr(claim.amount)} — {claim.purpose}.',
            link='/claims/approvals/',
            category=Notification.Category.CLAIM,
            send_email=False,
        )
        messages.success(request, 'Expense claim submitted.')
        return redirect('claims:my_claims')

    qs = ExpenseClaim.objects.filter(employee=request.user).select_related('session__school', 'session__course')
    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'claims/my_claims.html', {
        'form': form,
        'page_obj': page_obj,
        'page_title': 'My Expense Claims',
    })


@director_required
def claim_approval_queue_view(request):
    status_filter = request.GET.get('status', ExpenseClaim.Status.PENDING)
    qs = ExpenseClaim.objects.select_related('employee', 'session__school', 'session__course', 'reviewed_by')
    if status_filter and status_filter != 'ALL':
        qs = qs.filter(status=status_filter)
    paginator = Paginator(qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'claims/approval_queue.html', {
        'page_obj': page_obj,
        'status_filter': status_filter,
        'page_title': 'Expense Claim Approvals',
    })


@director_required
@require_POST
def claim_decision_view(request, pk):
    decision = request.POST.get('decision')
    comment = request.POST.get('comment', '').strip()
    if decision not in ('approve', 'reject'):
        messages.error(request, 'Invalid action.')
        return redirect('claims:approval_queue')

    with transaction.atomic():
        claim = get_object_or_404(
            ExpenseClaim.objects.select_for_update(of=('self',)).select_related('employee'),
            pk=pk,
        )
        if claim.status != ExpenseClaim.Status.PENDING:
            messages.info(request, 'This claim was already decided.')
            return redirect('claims:approval_queue')
        claim.status = ExpenseClaim.Status.APPROVED if decision == 'approve' else ExpenseClaim.Status.REJECTED
        claim.reviewed_by = request.user
        claim.review_comment = comment
        claim.reviewed_at = timezone.now()
        claim.save()

    log_audit(
        request.user,
        f'CLAIM_{claim.status}',
        'ExpenseClaim',
        claim.pk,
        f'Director {claim.status.lower()} {claim.employee.full_name}\'s claim of {format_inr(claim.amount)}.',
        request=request,
    )
    notify_user(
        claim.employee,
        title=f'Expense claim {claim.status.lower()}',
        message=f'Your expense claim of {format_inr(claim.amount)} ({claim.purpose}) was {claim.status.lower()}.'
                + (f'\nDirector comment: {comment}' if comment else ''),
        link='/claims/me/',
        category=Notification.Category.CLAIM,
        send_email=True,
    )
    messages.success(request, f'Claim {claim.status.lower()}.')
    return redirect('claims:approval_queue')


@director_required
@require_POST
def claim_reimburse_view(request, pk):
    with transaction.atomic():
        claim = get_object_or_404(
            ExpenseClaim.objects.select_for_update(of=('self',)).select_related('employee'),
            pk=pk,
            status=ExpenseClaim.Status.APPROVED,
        )
        if claim.reimbursement_status == ExpenseClaim.ReimbursementStatus.REIMBURSED:
            messages.info(request, 'This claim was already marked as reimbursed.')
            return redirect('claims:approval_queue')
        claim.reimbursement_status = ExpenseClaim.ReimbursementStatus.REIMBURSED
        claim.reimbursed_at = timezone.now()
        claim.save(update_fields=['reimbursement_status', 'reimbursed_at'])
    log_audit(
        request.user,
        'CLAIM_REIMBURSED',
        'ExpenseClaim',
        claim.pk,
        f'Marked claim #{claim.pk} ({format_inr(claim.amount)}) as reimbursed.',
        request=request,
    )
    notify_user(
        claim.employee,
        title='Expense claim reimbursed',
        message=f'Your approved claim of {format_inr(claim.amount)} ({claim.purpose}) has been reimbursed.',
        link='/claims/me/',
        category=Notification.Category.CLAIM,
        send_email=True,
    )
    messages.success(request, 'Claim marked as reimbursed.')
    return redirect('claims:approval_queue')


@login_required
def claim_bill_download_view(request, pk):
    claim = get_object_or_404(ExpenseClaim, pk=pk)
    if not (request.user.is_director or claim.employee_id == request.user.id):
        raise PermissionDenied('You do not have permission to view this bill.')
    if not claim.bill or not os.path.exists(claim.bill.path):
        raise Http404('Bill file not found.')
    return FileResponse(open(claim.bill.path, 'rb'), as_attachment=True, filename=os.path.basename(claim.bill.name))
