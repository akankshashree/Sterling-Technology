from django.urls import path
from claims import views

app_name = 'claims'

urlpatterns = [
    path('me/', views.my_claims_view, name='my_claims'),
    path('<int:pk>/bill/', views.claim_bill_download_view, name='bill_download'),
    path('approvals/', views.claim_approval_queue_view, name='approval_queue'),
    path('approvals/<int:pk>/decision/', views.claim_decision_view, name='decision'),
    path('approvals/<int:pk>/reimburse/', views.claim_reimburse_view, name='reimburse'),
]
