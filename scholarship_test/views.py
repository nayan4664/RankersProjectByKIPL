import json
import logging
from datetime import timedelta
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy, reverse
from django.http import JsonResponse, HttpResponseForbidden, HttpResponseRedirect
from django.views.decorators.csrf import csrf_protect, csrf_exempt
from django.views.decorators.http import require_POST, require_GET
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db import transaction
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger

from scholarship_test.models import (
    ScholarshipStudent,
    ScholarshipSubject,            
    ScholarshipQuestion,
    ScholarshipTestAttempt,
    ScholarshipOTP
)
from scholarship_test.forms import (
    ScholarshipRegistrationStepOneForm,
    ScholarshipRegistrationStepTwoForm,
    OTPVerificationForm,
    ScholarshipSubjectForm,
    ScholarshipQuestionForm,
    ScholarshipTestFilterForm
)
from scholarship_test.services import (
    otp_service,
    test_service,
    sms_service
)

logger = logging.getLogger(__name__)

# Test configuration
TEST_DURATION_MINUTES = 20
TOTAL_QUESTIONS = 20




def scholarship_landing(request):
    return render(request, "scholarship-landing.html")

def scholarship_home(request):
    
    return redirect('scholarship_test:scholarship_register')


def scholarship_register(request):
   
    # Check if user already has session
    if 'scholarship_student_id' in request.session:
        return redirect('scholarship_test:scholarship_dashboard')
    
    # Get session data if coming back after OTP sent
    grade = request.session.get('scholarship_grade')
    board = request.session.get('scholarship_board')
    phone_number = request.session.get('scholarship_temp_phone')
    
    # Determine current step
    if phone_number:
        step = 2
        phone = phone_number[-4:].rjust(10, '*')
    else:
        step = 1
        phone = ''
        phone_number = ''
    
    return render(request, 'scholarship-register.html', {
        'step': step,
        'phone': phone,
        'phone_number': phone_number,
        'grade': grade,
        'board': board
    })


def scholarship_register_step2(request):
    
    # Check if already registered
    if 'scholarship_student_id' in request.session:
        return redirect('scholarship_test:scholarship_dashboard')
    
    if request.method == 'POST':
        grade = request.POST.get('grade', '')
        board = request.POST.get('board', '')
        name = request.POST.get('name', '')
        phone = request.POST.get('phone_number', '')
        
        # Normalize phone
        phone = phone.replace('+91', '').replace(' ', '').replace('-', '')
        if len(phone) > 10:
            phone = phone[-10:]
        
        # Validate
        if not grade or not board or not name or len(phone) != 10:
            return JsonResponse({'success': False, 'error': 'Invalid form data'}, status=400)
        
        # Store in session
        request.session['scholarship_grade'] = grade
        request.session['scholarship_board'] = board
        request.session['scholarship_temp_name'] = name
        request.session['scholarship_temp_phone'] = phone  
        
        # Send OTP
        success, message = otp_service.send_otp(phone)
        
        if success:
            return JsonResponse({'success': True})
        else:
            return JsonResponse({'success': False, 'error': message}, status=400)
    
    # If not POST, redirect to registration page
    return redirect('scholarship_test:scholarship_register')


@require_POST
@csrf_protect
def scholarship_send_otp(request):
    
    phone = request.POST.get('phone_number', '')
    
    # Normalize phone
    phone = phone.replace('+91', '').replace(' ', '').replace('-', '')
    if len(phone) > 10:
        phone = phone[-10:]
    
    success, message = otp_service.send_otp(phone)   
    
    if success:
        return JsonResponse({'success': True, 'message': message})
    else:
        return JsonResponse({'success': False, 'error': message}, status=400)


@require_POST
@csrf_protect
def scholarship_verify_otp(request):
    
    phone = request.POST.get('phone_number', '')
    otp = request.POST.get('otp_code', '')
    is_login = request.POST.get('login', 'false').lower() == 'true'
    
    # Normalize phone
    phone = phone.replace('+91', '').replace(' ', '').replace('-', '')
    if len(phone) > 10:
        phone = phone[-10:]
    
    success, message, student = otp_service.verify_otp(phone, otp)
    
    if success and student:
        # Debug logging
        logger.info(f"=== scholarship_verify_otp called ===")
        logger.info(f"is_login: {is_login}, student.id: {student.id}, current name: '{student.name}'")
        logger.info(f"Session data - temp_name: '{request.session.get('scholarship_temp_name')}', grade: '{request.session.get('scholarship_grade')}', board: '{request.session.get('scholarship_board')}'")
        
        # For login (existing student), ensure we don't use stale session data
        # Clear any old session data first
        if is_login:
            request.session.pop('scholarship_temp_name', None)
            request.session.pop('scholarship_temp_phone', None)
            
            # For existing students, refresh name from database to ensure it's displayed
            # If name is empty, try to get it from the existing student record
            if not student.name:
                logger.warning(f"Student {student.id} has empty name, attempting to preserve")
        else:
            # For registration (new student), update student details from session
            # IMPORTANT: Get name from session - this is REQUIRED for new registrations
            # Force refresh the student object from database to get latest data
            student.refresh_from_db()
            
            name = request.session.get('scholarship_temp_name') or ''
            name = name.strip()
            grade = request.session.get('scholarship_grade') or ''
            grade = grade.strip()
            board = request.session.get('scholarship_board') or ''
            board = board.strip()
            
            logger.info(f"Registration - name from session: '{name}', grade: '{grade}', board: '{board}'")
            
            # For new registration, ALWAYS save the name from session if provided
            # This ensures the user's entered name is saved
            if name:
                student.name = name
                logger.info(f"Setting student.name to: '{name}'")
            if grade:
                student.grade = grade
            if board:
                student.board = board
            
            # Save immediately to ensure name is stored
            student.save()
            logger.info(f"Student {student.id} saved with name: '{student.name}'")
            
            # Reload to verify name was saved
            student.refresh_from_db()
            logger.info(f"After refresh - Student {student.id} name: '{student.name}'")
        
        # Note: For existing students, we DON'T apply the fallback name
        # We preserve whatever name is in the database (even if empty)
        # This allows existing students to keep their original name
        
        student.otp_verified = True
        student.save()
        logger.info(f"Student {student.id} FINAL saved with name: '{student.name}'" )
        
        # Store student in session - use fresh data from database
        request.session['scholarship_student_id'] = student.id
        request.session['scholarship_student_name'] = student.name
        request.session['scholarship_grade'] = student.grade
        request.session['scholarship_board'] = student.board
        
        # Clear temporary session data
        request.session.pop('scholarship_temp_name', None)
        request.session.pop('scholarship_temp_phone', None)
        
        return JsonResponse({'success': True, 'message': 'Registration successful!'})
    else:
        return JsonResponse({'success': False, 'error': message}, status=400)


@require_POST
@csrf_protect
def scholarship_resend_otp(request):
   
    phone = request.POST.get('phone_number', '')
    
    # Normalize phone
    phone = phone.replace('+91', '').replace(' ', '').replace('-', '')
    if len(phone) > 10:
        phone = phone[-10:]
    
    success, message = otp_service.resend_otp(phone)
    
    if success:
        return JsonResponse({'success': True, 'message': message})
    else:
        return JsonResponse({'success': False, 'error': message}, status=400)


def scholarship_dashboard(request):
   
    # Check session
    student_id = request.session.get('scholarship_student_id')
    if not student_id:
        return redirect('scholarship_test:scholarship_register')
    
    try:
        student = ScholarshipStudent.objects.get(id=student_id)
    except ScholarshipStudent.DoesNotExist:
        # Student was deleted - clear session and redirect
        request.session.clear()
        return redirect('scholarship_test:scholarship_register')
    
    # Update session with fresh data from database to avoid stale cache
    request.session['scholarship_student_name'] = student.name
    request.session['scholarship_grade'] = student.grade
    request.session['scholarship_board'] = student.board
    
    # Check if test already completed
    completed_attempt = ScholarshipTestAttempt.objects.filter(
        student=student,
        status__in=['completed', 'expired']
    ).first()
    
    if completed_attempt:
        # Redirect to success page with the attempt
        return redirect('scholarship_test:scholarship_success', attempt_id=completed_attempt.id)
    
    # Check eligibility
    can_attempt, message = test_service.can_attempt_test(student)
    
    return render(request, 'scholarship-dashboard.html', {
        'student': student,
        'can_attempt': can_attempt,
        'message': message,
        'completed': completed_attempt is not None
    })


def scholarship_start_test(request):
   
    # Check session
    student_id = request.session.get('scholarship_student_id')
    if not student_id:
        return redirect('scholarship_test:scholarship_register')
    
    try:
        student = ScholarshipStudent.objects.get(id=student_id)
    except ScholarshipStudent.DoesNotExist:
        request.session.clear()
        return redirect('scholarship_test:scholarship_register')
    
    # Update session with fresh data
    request.session['scholarship_student_name'] = student.name
    request.session['scholarship_grade'] = student.grade
    request.session['scholarship_board'] = student.board
    
    # Check if test already completed
    completed_attempt = ScholarshipTestAttempt.objects.filter(
        student=student,
        status__in=['completed', 'expired']
    ).first()
    
    if completed_attempt:
        return redirect('scholarship_test:scholarship_success', attempt_id=completed_attempt.id)
    
    # Create new test attempt
    with transaction.atomic():
        attempt = ScholarshipTestAttempt.objects.create(
            student=student,
            status='started',
            total_questions=TOTAL_QUESTIONS,
            total_marks=TOTAL_QUESTIONS
        )
    
    # Redirect to test page
    return redirect('scholarship_test:scholarship_test', attempt_id=attempt.id)


def scholarship_test(request, attempt_id):
    
    # Check session
    student_id = request.session.get('scholarship_student_id')
    if not student_id:
        return redirect('scholarship_test:scholarship_register')
    
    try:
        student = ScholarshipStudent.objects.get(id=student_id)
    except ScholarshipStudent.DoesNotExist:
        request.session.clear()
        return redirect('scholarship_test:scholarship_register')
    
    # Update session with fresh data
    request.session['scholarship_student_name'] = student.name
    request.session['scholarship_grade'] = student.grade
    request.session['scholarship_board'] = student.board
    
    try:
        attempt = ScholarshipTestAttempt.objects.get(id=attempt_id, student=student)
    except ScholarshipTestAttempt.DoesNotExist:
        messages.error(request, "Test not found")
        return redirect('scholarship_test:scholarship_dashboard')
    
    # Check if already completed
    if attempt.status in ['completed', 'expired']:
        return redirect('scholarship_test:scholarship_success', attempt_id=attempt.id)
    
    # Check time expired
    time_limit = timedelta(minutes=TEST_DURATION_MINUTES)
    time_remaining = (attempt.test_started_at + time_limit) - timezone.now()
    
    if time_remaining.total_seconds() <= 0:
        # Auto-submit expired test
        test_service.auto_submit_expired_test(attempt.id)
        return redirect('scholarship_test:scholarship_success', attempt_id=attempt.id)
    
    # Get questions
    questions = test_service.get_test_questions(
        grade=student.grade,
        board=student.board,
        count=TOTAL_QUESTIONS
    )
    
    if not questions:
        messages.error(request, "No questions available for your grade/board. Please contact admin.")
        return redirect('scholarship_test:scholarship_dashboard')
    
    # Prepare questions data for frontend
    questions_data = []
    for q in questions:
        questions_data.append({
            'id': q.id,
            'question': q.question_text,
            'options': {
                'A': q.option_a,
                'B': q.option_b,
                'C': q.option_c,
                'D': q.option_d
            }
        })
    
    context = {
        'attempt': attempt,
        'student': student,
        'questions': questions_data,
        'total_questions': len(questions),
        'time_limit': TEST_DURATION_MINUTES,
        'time_remaining_seconds': int(time_remaining.total_seconds())
    }
    
    return render(request, 'scholarship-test.html', context)


@require_POST
@csrf_protect
def scholarship_submit_test(request, attempt_id):
    
    # Check session
    student_id = request.session.get('scholarship_student_id')
    if not student_id:
        return JsonResponse({'success': False, 'error': 'Not authenticated'}, status=401)
    
    try:
        student = ScholarshipStudent.objects.get(id=student_id)
    except ScholarshipStudent.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Student not found'}, status=404)
    
    # Update session with fresh data
    request.session['scholarship_student_name'] = student.name
    request.session['scholarship_grade'] = student.grade
    request.session['scholarship_board'] = student.board
    
    try:
        attempt = ScholarshipTestAttempt.objects.get(id=attempt_id, student=student)
    except ScholarshipTestAttempt.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Test not found'}, status=404)
    
    # Check if already completed
    if attempt.status in ['completed', 'expired']:
        return JsonResponse({'success': True, 'redirect': reverse('scholarship_test:scholarship_success', args=[attempt.id])})
    
  
    try:
        data = json.loads(request.body)
        answers = data.get('answers', {})
    except json.JSONDecodeError:
        answers = {}
    
    # Submit test
    success, message, updated_attempt = test_service.submit_test(attempt.id, answers)
    
    if success:
        return JsonResponse({
            'success': True,
            'redirect': reverse('scholarship_test:scholarship_success', args=[attempt.id])
        })
    else:
        return JsonResponse({'success': False, 'error': message}, status=400)


def scholarship_success(request, attempt_id):
    
    # Get student_id from session
    student_id = request.session.get('scholarship_student_id')
    
    # Always get student from attempt to ensure we have the right data
    try:
        attempt = ScholarshipTestAttempt.objects.select_related('student').get(id=attempt_id)
        
        # Get the student directly from the attempt's relationship
        student = attempt.student
        
        # Verify ownership - if session has student_id, check it matches
        # If not matching, update session with correct student info from database
        if student_id and attempt.student.id != student_id:
            # Student was deleted and recreated - update session
            request.session['scholarship_student_id'] = student.id
            request.session['scholarship_student_name'] = student.name
            request.session['scholarship_grade'] = student.grade
            request.session['scholarship_board'] = student.board
        
        # Refresh both from database to ensure we have latest data
        student.refresh_from_db()
        attempt.refresh_from_db()
        
        # Note: We no longer apply fallback name here to preserve existing student names
        # If the name is empty in the database, it will be displayed as empty
        # This fixes the issue where "Student-9785" was showing instead of actual name
        
        # Update session with fresh data from database
        request.session['scholarship_student_id'] = student.id
        request.session['scholarship_student_name'] = student.name
        request.session['scholarship_grade'] = student.grade
        request.session['scholarship_board'] = student.board
        
        # Log student details for debugging
        logger.info(f"Scholarship success - Student: {student.name}, Phone: {student.phone_number}, Score: {attempt.score}")
        
    except ScholarshipTestAttempt.DoesNotExist:
        messages.error(request, "Result not found")
        return redirect('scholarship_test:scholarship_register')
    except ScholarshipStudent.DoesNotExist:
        messages.error(request, "Student not found")
        return redirect('scholarship_test:scholarship_register')
    
    # If SMS was not sent, try to send it now
    if not attempt.sms_sent and attempt.status in ['completed', 'expired']:
        from scholarship_test.services.sms_service import send_scholarship_result_sms_dlt
        try:
            if student.phone_number:
                # Use student name as-is (must be entered during registration)
                student_name = student.name
                if not student_name or student_name.strip() == '':
                    # Don't use fallback - leave empty
                    logger.warning(f"Student {student.id} has empty name, using empty string")
                    student_name = ''
                logger.info(f"Using student name for SMS retry: {student_name}")
                
                logger.info(f"Retrying SMS send for attempt {attempt.id} to {student.phone_number}")
                sms_result, sms_message = send_scholarship_result_sms_dlt(
                    phone_number=student.phone_number,
                    student_name=student_name,
                    score=attempt.score,
                    total_questions=attempt.total_questions,
                    scholarship_percentage=attempt.scholarship_percentage
                )
                attempt.sms_sent = sms_result
                attempt.sms_error = sms_message if not sms_result else None
                attempt.save(update_fields=['sms_sent', 'sms_error'])
                logger.info(f"SMS retry result: {sms_result}, {sms_message}")
        except Exception as e:
            logger.error(f"SMS retry failed: {str(e)}", exc_info=True)
            attempt.sms_error = str(e)
            attempt.save(update_fields=['sms_error'])
    
    return render(request, 'scholarship-success.html', {
        'attempt': attempt,
        'student': student,
        'sms_sent': attempt.sms_sent,
        'sms_error': attempt.sms_error
    })


def scholarship_logout(request):
    
    # Clear all scholarship-related session data
    scholarship_keys = [
        'scholarship_student_id',
        'scholarship_student_name',
        'scholarship_temp_name',
        'scholarship_temp_phone',
        'scholarship_grade',
        'scholarship_board'
    ]
    
    for key in scholarship_keys:
        request.session.pop(key, None)
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True})
    
    return redirect('login.html')


# Admin View

def _require_admin(request):
    
    if not request.user.is_authenticated:
        return False
    
    
    if request.user.is_superuser:
        return True
    
    if hasattr(request.user, 'teacheradmin'):
        if request.user.teacheradmin.role == 'Admin':
            return True
    
    return False


def scholarship_management(request):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    if request.method == 'POST':
       
        if 'grade' in request.POST and 'name' in request.POST and 'board' in request.POST and 'subject' not in request.POST:
            # Subject form
            form = ScholarshipSubjectForm(request.POST)
            if form.is_valid():
               
                existing = ScholarshipSubject.objects.filter(
                    grade=form.cleaned_data['grade'],
                    board=form.cleaned_data['board'],
                    name=form.cleaned_data['name']
                ).exists()
                
                if existing:
                    messages.error(request, "Subject already exists for this grade/board")
                else:
                    form.save()
                    messages.success(request, "Subject added successfully")
        elif 'question_text' in request.POST:
            # Question form
            form = ScholarshipQuestionForm(request.POST)
            if form.is_valid():
                form.save()
                messages.success(request, "Question added successfully")
            else:
                for field, errors in form.errors.items():
                    for error in errors:
                        messages.error(request, f"{field}: {error}")
    
   
    active_tab = request.GET.get('tab', request.session.get('scholarship_admin_tab', 'subjects'))
    request.session['scholarship_admin_tab'] = active_tab
    
    # Get filter parameters for subjects
    subject_grade = request.GET.get('subject_grade', '')
    subject_board = request.GET.get('subject_board', '')
    subject_status = request.GET.get('subject_status', '')
    
    # Get subjects for the table with filtering
    subjects = ScholarshipSubject.objects.all()
    
    if subject_grade:
        subjects = subjects.filter(grade=subject_grade)
    if subject_board:
        subjects = subjects.filter(board=subject_board)
    if subject_status:
        is_active = subject_status == 'active'
        subjects = subjects.filter(is_active=is_active)
    
    subjects = subjects.order_by('grade', 'board', 'name')
    
    # Pagination for subjects
    subjects_paginator = Paginator(subjects, 10)
    subjects_page = request.GET.get('subjects_page', 1)
    
    try:
        subjects_page_obj = subjects_paginator.page(subjects_page)
    except PageNotAnInteger:
        subjects_page_obj = subjects_paginator.page(1)
    except EmptyPage:
        subjects_page_obj = subjects_paginator.page(subjects_paginator.num_pages)
    
    # Get filter parameters for questions
    question_grade = request.GET.get('question_grade', '')
    question_board = request.GET.get('question_board', '')
    question_subject = request.GET.get('question_subject', '')
    
    # Get questions for the table with filtering
    questions = ScholarshipQuestion.objects.select_related('subject').all()
    
    if question_grade:
        questions = questions.filter(grade=question_grade)
    if question_board:
        questions = questions.filter(board=question_board)
    if question_subject:
        questions = questions.filter(subject_id=question_subject)
    
    questions = questions.order_by('-created_at')
    
    # Pagination for questions
    questions_paginator = Paginator(questions, 10)
    questions_page = request.GET.get('questions_page', 1)
    
    try:
        questions_page_obj = questions_paginator.page(questions_page)
    except PageNotAnInteger:
        questions_page_obj = questions_paginator.page(1)
    except EmptyPage:
        questions_page_obj = questions_paginator.page(questions_paginator.num_pages)
    
    # Get all subjects for the filter dropdown
    all_subjects = ScholarshipSubject.objects.filter(is_active=True).order_by('grade', 'board', 'name')
    
    return render(request, 'scholarshiptest-management.html', {
        'subjects': subjects_page_obj,
        'questions': questions_page_obj,
        'tab': active_tab,
        'subject_grade': subject_grade,
        'subject_board': subject_board,
        'subject_status': subject_status,
        'question_grade': question_grade,
        'question_board': question_board,
        'question_subject': question_subject,
        'all_subjects': all_subjects
    })


@require_GET
def scholarship_admin_subjects(request):
   
    # Redirect to main management page
    return redirect('scholarship_test:scholarship_management')


@require_POST
@login_required
def scholarship_add_subject(request):
    
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    form = ScholarshipSubjectForm(request.POST)
    
    if form.is_valid():
        # Check for duplicate
        existing = ScholarshipSubject.objects.filter(
            grade=form.cleaned_data['grade'],
            board=form.cleaned_data['board'],
            name=form.cleaned_data['name']
        ).exists()
        
        if existing:
            messages.error(request, "Subject already exists for this grade/board")
        else:
            form.save()
            messages.success(request, "Subject added successfully")
    else:
        messages.error(request, "Invalid form data")
    
    return redirect('scholarship_test:scholarship_admin_subjects')


@require_POST
@login_required
def scholarship_edit_subject(request, subject_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    subject = get_object_or_404(ScholarshipSubject, id=subject_id)
    form = ScholarshipSubjectForm(request.POST, instance=subject)
    
    if form.is_valid():
        form.save()
        messages.success(request, "Subject updated successfully")
    else:
        messages.error(request, "Invalid form data")
    
    # Get the tab from the form or default to subjects
    tab = request.POST.get('tab', 'subjects')
    return redirect(f"{reverse('scholarship_test:scholarship_management')}?tab={tab}")


@require_POST
@login_required
def scholarship_delete_subject(request, subject_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    subject = get_object_or_404(ScholarshipSubject, id=subject_id)
    
    subject.delete()
    messages.success(request, "Subject deleted successfully")
    
    # Get the tab from the form or default to subjects
    tab = request.POST.get('tab', 'subjects')
    return redirect(f"{reverse('scholarship_test:scholarship_management')}?tab={tab}")


@require_GET
def scholarship_admin_questions(request):
  
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    form = ScholarshipTestFilterForm(request.GET)
    
    questions = ScholarshipQuestion.objects.select_related('subject').all()
    
    
    if form.is_valid():
        grade = form.cleaned_data.get('grade')
        board = form.cleaned_data.get('board')
        subject = form.cleaned_data.get('subject')
        
        if grade:
            questions = questions.filter(grade=grade)
        if board:
            questions = questions.filter(board=board)
        if subject:
            questions = questions.filter(subject=subject)
    
    questions = questions.order_by('-created_at')
    
    # Pagination
    paginator = Paginator(questions, 20)
    page = request.GET.get('page', 1)
    
    try:
        questions_page = paginator.page(page)
    except PageNotAnInteger:
        questions_page = paginator.page(1)
    except EmptyPage:
        questions_page = paginator.page(paginator.num_pages)
    
    return render(request, 'scholarshiptest-questions.html', {
        'questions': questions_page,
        'filter_form': form
    })


@require_POST
@login_required
def scholarship_add_question(request):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    form = ScholarshipQuestionForm(request.POST)
    
    if form.is_valid():
        form.save()
        messages.success(request, "Question added successfully")
    else:
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, f"{field}: {error}")
    
    return redirect('scholarship_test:scholarship_admin_questions')


@require_POST
@login_required
def scholarship_edit_question(request, question_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    question = get_object_or_404(ScholarshipQuestion, id=question_id)
    form = ScholarshipQuestionForm(request.POST, instance=question)
    
    if form.is_valid():
        form.save()
        messages.success(request, "Question updated successfully")
    else:
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, f"{field}: {error}")
    
    # Get the tab from the form or default to questions
    tab = request.POST.get('tab', 'questions')
    return redirect(f"{reverse('scholarship_test:scholarship_management')}?tab={tab}")


@require_POST
@login_required
def scholarship_delete_question(request, question_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    question = get_object_or_404(ScholarshipQuestion, id=question_id)
    question.delete()
    messages.success(request, "Question deleted successfully")
    
    # Get the tab from the form or default to questions
    tab = request.POST.get('tab', 'questions')
    return redirect(f"{reverse('scholarship_test:scholarship_management')}?tab={tab}")


@require_GET
def scholarship_get_subjects(request):
   
    grade = request.GET.get('grade', '')
    board = request.GET.get('board', '')
    
    subjects = ScholarshipSubject.objects.filter(
        is_active=True
    )
    
    if grade:
        subjects = subjects.filter(grade=grade)
    if board:
        subjects = subjects.filter(board=board)
    
    subjects = subjects.order_by('name')
    
    data = [{'id': s.id, 'name': s.name} for s in subjects]
    
    return JsonResponse({'subjects': data})


@require_GET
def scholarship_get_questions(request):
    grade = request.GET.get('grade', '')
    board = request.GET.get('board', '')
    subject_id = request.GET.get('subject', '')
    page = request.GET.get('page', 1)
    per_page = int(request.GET.get('per_page', 10))
    
    questions = ScholarshipQuestion.objects.select_related('subject').all()
    
    if grade:
        questions = questions.filter(grade=grade)
    if board:
        questions = questions.filter(board=board)
    if subject_id:
        questions = questions.filter(subject_id=subject_id)
    
    questions = questions.order_by('-created_at')
    
    # Pagination
    paginator = Paginator(questions, per_page)
    
    try:
        questions_page = paginator.page(page)
    except PageNotAnInteger:
        questions_page = paginator.page(1)
    except EmptyPage:
        questions_page = paginator.page(paginator.num_pages)
    
    questions_data = []
    for q in questions_page:
        questions_data.append({
            'id': q.id,
            'grade': q.grade,
            'board': q.board,
            'subject_name': q.subject.name if q.subject else 'N/A',
            'subject_id': q.subject.id if q.subject else None,
            'question_text': q.question_text,
            'option_a': q.option_a,
            'option_b': q.option_b,
            'option_c': q.option_c,
            'option_d': q.option_d,
            'correct_answer': q.correct_answer,
            'is_active': q.is_active
        })
    
    return JsonResponse({
        'questions': questions_data,
        'total_pages': paginator.num_pages,
        'current_page': questions_page.number,
        'has_next': questions_page.has_next(),
        'has_previous': questions_page.has_previous()
    })


@require_GET
def test_sms(request):
    """
    Test endpoint to verify SMS functionality.
    Usage: /scholarship/test-sms/?phone=9999999999&name=Test
    """
    phone = request.GET.get('phone', '')
    name = request.GET.get('name', 'Test Student')
    
    from scholarship_test.services.sms_service import send_scholarship_result_sms_dlt
    import logging
    logger = logging.getLogger(__name__)
    
    logger.info(f"=" * 60)
    logger.info(f"TEST SMS ENDPOINT CALLED")
    logger.info(f"Phone: {phone}, Name: {name}")
    logger.info(f"=" * 60)
    
    try:
        result, message = send_scholarship_result_sms_dlt(
            phone_number=phone,
            student_name=name,
            score=15,
            total_questions=20,
            scholarship_percentage=35
        )
        logger.info(f"TEST SMS RESULT: {result}, {message}")
        return JsonResponse({
            'success': result,
            'message': message,
            'phone': phone,
            'name': name
        })
    except Exception as e:
        logger.error(f"TEST SMS EXCEPTION: {str(e)}", exc_info=True)
        return JsonResponse({
            'success': False,
            'error': str(e)
        }, status=500)
