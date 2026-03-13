"""
Test Service for Scholarship Test Module

Handles test-related business logic including:
- Fetching questions for the test
- Score calculation
- Scholarship percentage calculation
- Saving student answers
- Auto-submit logic
"""

import logging
from django.db import transaction
from django.utils import timezone
from datetime import timedelta

logger = logging.getLogger(__name__)

# Test configuration
TOTAL_QUESTIONS = 20
TEST_DURATION_MINUTES = 20


def get_test_questions(grade: str, board: str, subject_id: int = None, count: int = TOTAL_QUESTIONS):
    """
    Fetch random questions for the scholarship test.
    
    Args:
        grade: Student grade (e.g., '10th', '11th', '12th')
        board: Student board (e.g., 'CBSE', 'State')
        subject_id: Optional subject ID to filter questions
        count: Number of questions to fetch (default: 20)
    
    Returns:
        QuerySet: List of ScholarshipQuestion objects
    """
    from scholarship_test.models import ScholarshipQuestion
    
    # Normalize grade and board
    grade_normalized = normalize_grade(grade)
    board_normalized = normalize_board(board)
    
    # Build query
    queryset = ScholarshipQuestion.objects.filter(
        grade__icontains=grade_normalized,
        board__icontains=board_normalized,
        is_active=True
    )
    
    # Filter by subject if provided
    if subject_id:
        queryset = queryset.filter(subject_id=subject_id)
    
    # Get available questions count
    available_count = queryset.count()
    
    if available_count < count:
        logger.warning(
            f"Insufficient questions available: {available_count} found, {count} requested. "
            f"Grade: {grade_normalized}, Board: {board_normalized}, Subject: {subject_id}"
        )
        # Return all available questions if less than requested
        questions = list(queryset.order_by('?'))
    else:
        # Randomly select questions
        questions = list(queryset.order_by('?')[:count])
    
    return questions


def calculate_scholarship_percentage(score: int, total: int = TOTAL_QUESTIONS) -> int:
    """
    Calculate scholarship percentage based on score.
    
    Scholarship mapping:
    - score == 20 => 50%
    - score in [18, 19] => 45%
    - score in [16, 17] => 40%
    - score in [14, 15] => 35%
    - score in [12, 13] => 30%
    - score in [10, 11] => 25%
    - score in [0, 9] => 20% (minimum - guaranteed for attempting the test)
    
    Args:
        score: Number of correct answers
        total: Total number of questions (default: 20)
    
    Returns:
        int: Scholarship percentage
    """
    # Ensure score is 0 or higher (handle negative values gracefully)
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
        return 20  # Minimum 20% scholarship for all students who attempt the test


@transaction.atomic
def submit_test(attempt_id: int, answers: dict):
    """
    Submit the test and calculate results.
    
    This function:
    1. Validates the attempt
    2. Checks if time has expired
    3. Calculates the score
    4. Determines scholarship percentage
    5. Saves all answers
    6. Sends result SMS
    
    Args:
        attempt_id: Test attempt ID
        answers: Dictionary of {question_id: selected_option}
    
    Returns:
        tuple: (success: bool, message: str, attempt: ScholarshipTestAttempt or None)
    """
    from scholarship_test.models import ScholarshipTestAttempt, ScholarshipStudentAnswer, ScholarshipQuestion
    from scholarship_test.services.sms_service import send_scholarship_result_sms
    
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
    
    # Send result SMS
    try:
        student = attempt.student
        sms_result = send_scholarship_result_sms(
            phone_number=student.phone_number,
            student_name=student.name,
            score=score,
            total_questions=total_questions,
            scholarship_percentage=scholarship_percentage
        )
        logger.info(f"Result SMS sent: {sms_result}")
    except Exception as e:
        logger.error(f"Failed to send result SMS: {str(e)}")
        # Continue even if SMS fails
    
    return True, "Test submitted successfully", attempt


def check_test_expired(attempt_id: int) -> bool:
    """
    Check if a test has expired based on time limit.
    
    Args:
        attempt_id: Test attempt ID
    
    Returns:
        bool: True if expired, False otherwise
    """
    from scholarship_test.models import ScholarshipTestAttempt
    
    try:
        attempt = ScholarshipTestAttempt.objects.get(id=attempt_id)
    except ScholarshipTestAttempt.DoesNotExist:
        return True  # Consider expired if not found
    
    time_limit = timedelta(minutes=TEST_DURATION_MINUTES)
    return timezone.now() > attempt.test_started_at + time_limit


def auto_submit_expired_test(attempt_id: int):
    """
    Automatically submit a test when time expires.
    
    This function is called when the timer expires on the frontend.
    It ensures that any unanswered questions are marked as unanswered
    and the test is properly submitted.
    
    Args:
        attempt_id: Test attempt ID
    
    Returns:
        tuple: (success: bool, message: str, attempt: ScholarshipTestAttempt or None)
    """
    from scholarship_test.models import ScholarshipTestAttempt, ScholarshipStudentAnswer, ScholarshipQuestion
    
    try:
        attempt = ScholarshipTestAttempt.objects.select_related('student').get(id=attempt_id)
    except ScholarshipTestAttempt.DoesNotExist:
        return False, "Test attempt not found", None
    
    # Check if already completed
    if attempt.status in ['completed', 'expired']:
        return False, "Test already submitted", attempt
    
    # Get questions for this attempt
    # We need to track which questions were answered
    existing_answer_ids = set(
        attempt.answers.values_list('question_id', flat=True)
    )
    
    # Get all questions that should have been in the test
    # Based on the student's grade and board
    student = attempt.student
    questions = get_test_questions(
        grade=student.grade,
        board=student.board,
        count=TOTAL_QUESTIONS
    )
    
    # Create empty answers for unanswered questions
    answers = {}
    for question in questions:
        if question.id not in existing_answer_ids:
            # Create empty answer (will be marked as incorrect)
            ScholarshipStudentAnswer.objects.create(
                attempt=attempt,
                question=question,
                selected_option='',
                is_correct=False
            )
        else:
            # Get existing answer
            answer = attempt.answers.get(question_id=question.id)
            answers[str(question.id)] = answer.selected_option
    
    # Calculate final score
    score = 0
    for answer in attempt.answers.all():
        if answer.is_correct:
            score += 1
    
    scholarship_percentage = calculate_scholarship_percentage(score, len(questions))
    
    # Update attempt
    attempt.score = score
    attempt.scholarship_percentage = scholarship_percentage
    attempt.test_completed_at = timezone.now()
    attempt.status = 'expired'
    attempt.total_questions = len(questions)
    attempt.save()
    
    # Send result SMS
    try:
        student = attempt.student
        from scholarship_test.services.sms_service import send_scholarship_result_sms
        send_scholarship_result_sms(
            phone_number=student.phone_number,
            student_name=student.name,
            score=score,
            total_questions=len(questions),
            scholarship_percentage=scholarship_percentage
        )
    except Exception as e:
        logger.error(f"Failed to send result SMS: {str(e)}")
    
    return True, "Test auto-submitted due to time expiry", attempt


def normalize_grade(grade: str) -> str:
    """
    Normalize grade string for database queries.
    
    Args:
        grade: Raw grade string
    
    Returns:
        str: Normalized grade string
    """
    if not grade:
        return ""
    
    grade = str(grade).strip()
    
    # Return the original grade value - don't modify it for icontains queries
    # The icontains query will match "10th" with "10th" directly
    return grade


def normalize_board(board: str) -> str:
    """
    Normalize board string for database queries.
    
    Args:
        board: Raw board string
    
    Returns:
        str: Normalized board string
    """
    if not board:
        return ""
    
    board = str(board).strip().upper()
    
    if 'CBSE' in board:
        return 'CBSE'
    elif 'STATE' in board or 'SSC' in board or 'ICSE' in board:
        return board
    
    return board


def can_attempt_test(student) -> tuple:
    """
    Check if a student can attempt the scholarship test.
    
    Args:
        student: ScholarshipStudent instance
    
    Returns:
        tuple: (can_attempt: bool, message: str)
    """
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
