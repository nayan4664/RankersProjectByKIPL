
import logging
from django.db import transaction
from django.utils import timezone
from datetime import timedelta

logger = logging.getLogger(__name__)

# Test configuration
TOTAL_QUESTIONS = 20
TEST_DURATION_MINUTES = 20


def get_test_questions(grade: str, board: str, subject_id: int = None, count: int = TOTAL_QUESTIONS):

    from scholarship_test.models import ScholarshipQuestion
    
    # Normalize grade and board
    grade_normalized = normalize_grade(grade)
    board_normalized = normalize_board(board)
    
    queryset = ScholarshipQuestion.objects.filter(
        grade__icontains=grade_normalized,
        board__icontains=board_normalized,
        is_active=True
    )
    
   
    if subject_id:
        queryset = queryset.filter(subject_id=subject_id)
    
   
    available_count = queryset.count()
    
    if available_count < count:
        logger.warning(
            f"Insufficient questions available: {available_count} found, {count} requested. "
            f"Grade: {grade_normalized}, Board: {board_normalized}, Subject: {subject_id}"
        )
       
        questions = list(queryset.order_by('?'))
    else:
       
        questions = list(queryset.order_by('?')[:count])
    
    return questions


def calculate_scholarship_percentage(score: int, total: int = TOTAL_QUESTIONS) -> int:
   
   
    if score < 0:
        score = 0
    
    if score == 20:
        return 50
    elif score >= 18:
        return 45
    elif score >= 16:
        return 40
    elif score >= 14:
        return 35
    elif score >= 12:
        return 30
    elif score >= 10:
        return 25
    else:
        return 20 


@transaction.atomic
def submit_test(attempt_id: int, answers: dict):
   
    from scholarship_test.models import ScholarshipTestAttempt, ScholarshipStudentAnswer, ScholarshipQuestion
    from scholarship_test.services.sms_service import send_scholarship_result_sms_dlt
    
    # Get the attempt
    try:
        attempt = ScholarshipTestAttempt.objects.select_related('student').get(id=attempt_id)
    except ScholarshipTestAttempt.DoesNotExist:
        return False, "Test attempt not found", None
    
    # Check if already completed
    if attempt.status == 'completed':
        return False, "Test already submitted", attempt
    
    # Check if time has expired
    time_limit = timedelta(minutes=TEST_DURATION_MINUTES)
    if timezone.now() > attempt.test_started_at + time_limit:
        attempt.status = 'expired'
        attempt.save()
        return False, "Test time has expired", attempt
    
    # Calculate score
    score = 0
    total_questions = 0
    
    # Process each answer
    for question_id_str, selected_option in answers.items():
        try:
            question_id = int(question_id_str)
            question = ScholarshipQuestion.objects.get(id=question_id)
            total_questions += 1
            
            # Check if answer is correct
            is_correct = question.correct_answer == selected_option
            
            if is_correct:
                score += 1
            
            # Save the answer
            ScholarshipStudentAnswer.objects.create(
                attempt=attempt,
                question=question,
                selected_option=selected_option,
                is_correct=is_correct
            )
            
        except (ValueError, ScholarshipQuestion.DoesNotExist) as e:
            logger.error(f"Error processing answer for question {question_id_str}: {str(e)}")
            continue
    
    # Calculate scholarship percentage
    scholarship_percentage = calculate_scholarship_percentage(score, total_questions)
    
    # Update attempt with results
    attempt.score = score
    attempt.scholarship_percentage = scholarship_percentage
    attempt.test_completed_at = timezone.now()
    attempt.status = 'completed'
    attempt.total_questions = total_questions
    attempt.total_marks = total_questions
    attempt.save()
    
    # Send result SMS using DLT template
    sms_sent = False
    sms_error = None
    try:
        student = attempt.student
        
        # Log student details for debugging
        logger.info(f"Student details - ID: {student.id}, Name: '{student.name}', Phone: '{student.phone_number}'")
        
        # Validate student data before sending SMS
        if not student.phone_number:
            logger.error(f"Cannot send SMS: Student {student.id} has no phone number")
            sms_error = "No phone number on student record"
        else:
            # Use student name or fallback to a generated name
            student_name = student.name
            if not student_name or student_name.strip() == '':
                student_name = f"Student-{student.phone_number[-4:]}"
                logger.warning(f"Student {student.id} has empty name, using fallback: {student_name}")
            
            logger.info(f"Attempting to send SMS to {student.phone_number} for student {student_name}")
            sms_result, sms_message = send_scholarship_result_sms_dlt(
                phone_number=student.phone_number,
                student_name=student_name,
                score=score,
                total_questions=total_questions,
                scholarship_percentage=scholarship_percentage
            )
            logger.info(f"Result SMS sent: {sms_result}, {sms_message}")
            sms_sent = sms_result
            if not sms_sent:
                sms_error = sms_message
    except Exception as e:
        logger.error(f"Failed to send result SMS: {str(e)}", exc_info=True)
        sms_error = str(e)
    
    # Store SMS status in attempt for debugging
    attempt.sms_sent = sms_sent
    attempt.sms_error = sms_error
    attempt.save(update_fields=['sms_sent', 'sms_error'])
    
    return True, "Test submitted successfully", attempt


def check_test_expired(attempt_id: int) -> bool:
   
    from scholarship_test.models import ScholarshipTestAttempt
    
    try:
        attempt = ScholarshipTestAttempt.objects.get(id=attempt_id)
    except ScholarshipTestAttempt.DoesNotExist:
        return True 
    
    time_limit = timedelta(minutes=TEST_DURATION_MINUTES)
    return timezone.now() > attempt.test_started_at + time_limit


def auto_submit_expired_test(attempt_id: int):
   
    from scholarship_test.models import ScholarshipTestAttempt, ScholarshipStudentAnswer, ScholarshipQuestion
    
    try:
        attempt = ScholarshipTestAttempt.objects.select_related('student').get(id=attempt_id)
    except ScholarshipTestAttempt.DoesNotExist:
        return False, "Test attempt not found", None
    
    # Check if already completed
    if attempt.status in ['completed', 'expired']:
        return False, "Test already submitted", attempt
    
   
    existing_answer_ids = set(
        attempt.answers.values_list('question_id', flat=True)
    )
    
   
    student = attempt.student
    questions = get_test_questions(
        grade=student.grade,
        board=student.board,
        count=TOTAL_QUESTIONS
    )
    
  
    answers = {}
    for question in questions:
        if question.id not in existing_answer_ids:
            ScholarshipStudentAnswer.objects.create(
                attempt=attempt,
                question=question,
                selected_option='',
                is_correct=False
            )
        else:
           
            answer = attempt.answers.get(question_id=question.id)
            answers[str(question.id)] = answer.selected_option
    
   
    score = 0
    for answer in attempt.answers.all():
        if answer.is_correct:
            score += 1
    
    scholarship_percentage = calculate_scholarship_percentage(score, len(questions))
    
   
    attempt.score = score
    attempt.scholarship_percentage = scholarship_percentage
    attempt.test_completed_at = timezone.now()
    attempt.status = 'expired'
    attempt.total_questions = len(questions)
    attempt.save()
    
   
    # Send result SMS
    sms_sent = False
    sms_error = None
    try:
        student = attempt.student
        if student.phone_number:
            # Use student name or fallback to a generated name
            student_name = student.name
            if not student_name or student_name.strip() == '':
                student_name = f"Student-{student.phone_number[-4:]}"
                logger.warning(f"Student {student.id} has empty name, using fallback: {student_name}")
            
            logger.info(f"Attempting to send SMS for expired test to {student.phone_number} for student {student_name}")
            sms_result, sms_message = send_scholarship_result_sms_dlt(
                phone_number=student.phone_number,
                student_name=student_name,
                score=score,
                total_questions=len(questions),
                scholarship_percentage=scholarship_percentage
            )
            logger.info(f"Result SMS sent for expired test: {sms_result}, {sms_message}")
            sms_sent = sms_result
            if not sms_sent:
                sms_error = sms_message
        else:
            sms_error = "Missing phone number"
            logger.error(f"Cannot send SMS for expired test: phone={student.phone_number}")
    except Exception as e:
        logger.error(f"Failed to send result SMS for expired test: {str(e)}", exc_info=True)
        sms_error = str(e)
    
    # Store SMS status
    attempt.sms_sent = sms_sent
    attempt.sms_error = sms_error
    attempt.save(update_fields=['sms_sent', 'sms_error', 'score', 'scholarship_percentage', 'test_completed_at', 'status', 'total_questions'])
    
    return True, "Test auto-submitted due to time expiry", attempt


def normalize_grade(grade: str) -> str:
   
    if not grade:
        return ""
    
    grade = str(grade).strip()
    
    return grade


def normalize_board(board: str) -> str:
   
    if not board:
        return ""
    
    board = str(board).strip().upper()
    
    if 'CBSE' in board:
        return 'CBSE'
    elif 'STATE' in board or 'SSC' in board or 'ICSE' in board:
        return board
    
    return board


def can_attempt_test(student) -> tuple:
   
    # Check if OTP is verified
    if not student.otp_verified:
        return False, "Please verify your phone number first"
    
    # Check if student has name, grade, board
    if not student.name:
        return False, "Please complete your registration"
    
    if not student.grade or not student.board:
        return False, "Please select your grade and board"
    
    # Check if already completed a test
    from scholarship_test.models import ScholarshipTestAttempt
    completed_attempts = ScholarshipTestAttempt.objects.filter(
        student=student,
        status__in=['completed', 'expired']
    ).exists()
    
    if completed_attempts:
        return False, "You have already completed the scholarship test"
    
    # Check if there are enough questions
    questions = get_test_questions(student.grade, student.board)
    if len(questions) < TOTAL_QUESTIONS:
        logger.warning(
            f"Insufficient questions for student {student.id}: "
            f"found {len(questions)}, need {TOTAL_QUESTIONS}"
        )
        # Allow test to proceed but warn
    
    return True, "You can attempt the test"
