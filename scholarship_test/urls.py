

from django.urls import path
from scholarship_test import views

app_name = 'scholarship_test'

urlpatterns = [
    # Student URLs
    path('', views.scholarship_home, name='scholarship_home'),

    path('scholarship-landing-page/', views.scholarship_landing, name="scholarship_landing"),
    
    # Registration
    path('register/', views.scholarship_register, name='scholarship_register'),
    path('register/step-1/', views.scholarship_register, name='scholarship_register_step1'),
    path('register/step-2/', views.scholarship_register_step2, name='scholarship_register_step2'),
    
    # OTP APIs
    path('api/send-otp/', views.scholarship_send_otp, name='scholarship_send_otp'),
    path('api/verify-otp/', views.scholarship_verify_otp, name='scholarship_verify_otp'),
    path('api/resend-otp/', views.scholarship_resend_otp, name='scholarship_resend_otp'),
    
    # Dashboard and Test
    path('dashboard/', views.scholarship_dashboard, name='scholarship_dashboard'),
    path('test/start/', views.scholarship_start_test, name='scholarship_start_test'),
    path('test/<int:attempt_id>/', views.scholarship_test, name='scholarship_test'),
    path('test/<int:attempt_id>/submit/', views.scholarship_submit_test, name='scholarship_submit_test'),
    
    # Result
    path('success/<int:attempt_id>/', views.scholarship_success, name='scholarship_success'),
    
    # Logout
    path('logout/', views.scholarship_logout, name='scholarship_logout'),
    
    # Admin URLs
    path('admin/management/', views.scholarship_management, name='scholarship_management'),
    
    # Subject Management
    path('admin/subjects/', views.scholarship_admin_subjects, name='scholarship_admin_subjects'),
    path('admin/subjects/create/', views.scholarship_add_subject, name='scholarship_add_subject'),
    path('admin/subjects/<int:subject_id>/edit/', views.scholarship_edit_subject, name='scholarship_edit_subject'),
    path('admin/subjects/<int:subject_id>/delete/', views.scholarship_delete_subject, name='scholarship_delete_subject'),
    
    # Question Management
    path('admin/questions/', views.scholarship_admin_questions, name='scholarship_admin_questions'),
    path('admin/questions/create/', views.scholarship_add_question, name='scholarship_add_question'),
    path('admin/questions/<int:question_id>/edit/', views.scholarship_edit_question, name='scholarship_edit_question'),
    path('admin/questions/<int:question_id>/delete/', views.scholarship_delete_question, name='scholarship_delete_question'),
    
    # API for dynamic data
    path('api/subjects/', views.scholarship_get_subjects, name='scholarship_get_subjects'),
    path('api/questions/', views.scholarship_get_questions, name='scholarship_get_questions'),
    
    # Debug/test endpoints
    path('debug/test-sms/', views.test_sms, name='test_sms'),
]
