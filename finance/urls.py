from django.urls import path
from finance import views

app_name = 'finance'

urlpatterns = [
    path('income/', views.income_list_view, name='income_list'),
    path('income/<int:pk>/received/', views.income_mark_received_view, name='income_mark_received'),
    path('expenses/', views.expense_list_view, name='expense_list'),
    path('expenses/<int:pk>/bill/', views.expense_bill_download_view, name='expense_bill_download'),
    path('salary-structures/', views.salary_structures_view, name='salary_structures'),
    path('salary-runs/', views.salary_runs_view, name='salary_runs'),
    path('salary-runs/<int:pk>/', views.salary_run_detail_view, name='salary_run_detail'),
    path('salary-runs/<int:pk>/finalise/', views.salary_run_finalise_view, name='salary_run_finalise'),
    path('salary-runs/<int:pk>/mark-paid/', views.salary_run_mark_paid_view, name='salary_run_mark_paid'),
    path('payslips/<int:pk>/edit/', views.payslip_edit_view, name='payslip_edit'),
    path('payslips/<int:pk>/pdf/', views.payslip_pdf_view, name='payslip_pdf'),
    path('my-payslips/', views.my_payslips_view, name='my_payslips'),
    path('profit-loss/', views.profit_loss_view, name='profit_loss'),
]
