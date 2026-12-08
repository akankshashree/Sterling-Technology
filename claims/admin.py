from django.contrib import admin
from claims.models import ExpenseClaim


@admin.register(ExpenseClaim)
class ExpenseClaimAdmin(admin.ModelAdmin):
    list_display = ('employee', 'amount', 'claim_date', 'purpose', 'status', 'reimbursement_status')
    list_filter = ('status', 'reimbursement_status')
