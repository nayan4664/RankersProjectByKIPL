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
    
    # Normalize phone
    phone = phone.replace('+91', '').replace(' ', '').replace('-', '')
    if len(phone) > 10:
        phone = phone[-10:]
    
    success, message, student = otp_service.verify_otp(phone, otp)
    
    if success and student:
        # Update student details from session
        name = request.session.get('scholarship_temp_name')
        grade = request.session.get('scholarship_grade')
        board = request.session.get('scholarship_board')
        
        student.name = name
        student.grade = grade
        student.board = board
        student.otp_verified = True
        student.save()
        
        # Store student in session
        request.session['scholarship_student_id'] = student.id
        request.session['scholarship_student_name'] = student.name
        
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
        request.session.clear()
        return redirect('scholarship_test:scholarship_register')
    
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
    
    # Check eligibility
    can_attempt, message = test_service.can_attempt_test(student)
    if not can_attempt:
        messages.error(request, message)
        return redirect('scholarship_test:scholarship_dashboard')
    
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
    
    
    student_id = request.session.get('scholarship_student_id')
    
    try:
        attempt = ScholarshipTestAttempt.objects.select_related('student').get(id=attempt_id)
        
       
        if student_id and attempt.student.id != student_id:
            return HttpResponseForbidden("Access denied")
        
    except ScholarshipTestAttempt.DoesNotExist:
        messages.error(request, "Result not found")
        return redirect('scholarship_test:scholarship_register')
    
    student = attempt.student
    
    return render(request, 'scholarship-success.html', {
        'attempt': attempt,
        'student': student
    })


def scholarship_logout(request):
    
    request.session.pop('scholarship_student_id', None)
    request.session.pop('scholarship_student_name', None)
    request.session.pop('scholarship_temp_name', None)
    request.session.pop('scholarship_temp_phone', None)
    request.session.pop('scholarship_grade', None)
    request.session.pop('scholarship_board', None)
    
  
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'success': True})
    
    return redirect('scholarship_test:scholarship_register')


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
    
    # Get subjects for the table
    subjects = ScholarshipSubject.objects.all().order_by('grade', 'board', 'name')
    
    # Get questions for the table
    questions = ScholarshipQuestion.objects.select_related('subject').all().order_by('-created_at')
    
    # Pagination for subjects
    paginator = Paginator(subjects, 20)
    page = request.GET.get('page', 1)
    
    try:
        subjects_page = paginator.page(page)
    except PageNotAnInteger:
        subjects_page = paginator.page(1)
    except EmptyPage:
        subjects_page = paginator.page(paginator.num_pages)
    
    return render(request, 'scholarshiptest-management.html', {
        'subjects': subjects_page,
        'questions': questions,
        'tab': active_tab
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
    
    return redirect('scholarship_test:scholarship_admin_subjects')


@require_POST
@login_required
def scholarship_delete_subject(request, subject_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    subject = get_object_or_404(ScholarshipSubject, id=subject_id)
    
    # Check for dependent questions
    question_count = ScholarshipQuestion.objects.filter(subject=subject).count()
    
    if question_count > 0:
       
        subject.is_active = False
        subject.save()
        messages.warning(request, f"Subject has {question_count} questions. It has been deactivated.")
    else:
        subject.delete()
        messages.success(request, "Subject deleted successfully")
    
    return redirect('scholarship_test:scholarship_admin_subjects')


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
    
    return redirect('scholarship_test:scholarship_admin_questions')


@require_POST
@login_required
def scholarship_delete_question(request, question_id):
   
    if not _require_admin(request):
        return HttpResponseForbidden("Access denied")
    
    question = get_object_or_404(ScholarshipQuestion, id=question_id)
    question.delete()
    messages.success(request, "Question deleted successfully")
    
    return redirect('scholarship_test:scholarship_admin_questions')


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
