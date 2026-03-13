"""
Scholarship Test Models
Defines database models for the RTSE-2026 Scholarship Assessment Module
"""

from django.db import models
from django.utils import timezone


class ScholarshipGradeBoard(models.Model):
    """
    Normalized Grade and Board combinations for scholarship tests.
    Optional model for normalizing grade/board pairs.
    """
    grade = models.CharField(max_length=20, help_text="e.g., 10th, 11th, 12th")
    board = models.CharField(max_length=20, help_text="e.g., CBSE, State, ICSE")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ['grade', 'board']
        ordering = ['grade', 'board']

    def __str__(self):
        return f"{self.grade} - {self.board}"


class ScholarshipSubject(models.Model):
    """
    Subject linked to specific Grade and Board for scholarship test.
    """
    grade = models.CharField(max_length=20, help_text="e.g., 10th, 11th, 12th")
    board = models.CharField(max_length=20, help_text="e.g., CBSE, State, ICSE")
    name = models.CharField(max_length=100, help_text="e.g., Mathematics, Science")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['grade', 'board', 'name']
        unique_together = ['grade', 'board', 'name']

    def __str__(self):
        return f"{self.name} ({self.grade} - {self.board})"


class ScholarshipQuestion(models.Model):
    """
    Question model for scholarship test.
    Each question is linked to a specific Grade, Board, and Subject.
    """
    ANSWER_CHOICES = [
        ('A', 'Option A'),
        ('B', 'Option B'),
        ('C', 'Option C'),
        ('D', 'Option D'),
    ]

    grade = models.CharField(max_length=20, help_text="e.g., 10th, 11th, 12th")
    board = models.CharField(max_length=20, help_text="e.g., CBSE, State, ICSE")
    subject = models.ForeignKey(
        ScholarshipSubject,
        on_delete=models.CASCADE,
        related_name='questions'
    )
    question_text = models.TextField(help_text="The question content")
    option_a = models.CharField(max_length=500)
    option_b = models.CharField(max_length=500)
    option_c = models.CharField(max_length=500)
    option_d = models.CharField(max_length=500)
    correct_answer = models.CharField(max_length=1, choices=ANSWER_CHOICES)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['subject', 'created_at']
        indexes = [
            models.Index(fields=['grade', 'board']),
            models.Index(fields=['subject']),
        ]

    def __str__(self):
        return f"Q{self.id}: {self.question_text[:50]}..."


class ScholarshipStudent(models.Model):
    """
    Student profile for scholarship test.
    Stores registration details and OTP verification status.
    """
    name = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=15, unique=True)
    grade = models.CharField(max_length=20)
    board = models.CharField(max_length=20)
    otp_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.name} ({self.phone_number})"


class ScholarshipOTP(models.Model):
    """
    OTP records for scholarship student verification.
    Tracks OTP generation, verification status, and expiry.
    """
    student = models.ForeignKey(
        ScholarshipStudent,
        on_delete=models.CASCADE,
        related_name='otps',
        null=True,
        blank=True
    )
    phone_number = models.CharField(max_length=15)
    otp_code = models.CharField(max_length=4)
    is_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    resend_count = models.IntegerField(default=0)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"OTP for {self.phone_number} - {'Verified' if self.is_verified else 'Pending'}"

    def is_expired(self):
        return timezone.now() > self.expires_at


class ScholarshipTestAttempt(models.Model):
    """
    Stores test attempt details including score and scholarship percentage.
    """
    STATUS_CHOICES = [
        ('started', 'Started'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('expired', 'Expired'),
    ]

    student = models.ForeignKey(
        ScholarshipStudent,
        on_delete=models.CASCADE,
        related_name='test_attempts'
    )
    score = models.IntegerField(default=0, help_text="Number of correct answers")
    scholarship_percentage = models.IntegerField(default=0, help_text="Scholarship percentage awarded")
    test_started_at = models.DateTimeField(auto_now_add=True)
    test_completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='started')
    total_questions = models.IntegerField(default=20)
    total_marks = models.IntegerField(default=20)

    class Meta:
        ordering = ['-test_started_at']

    def __str__(self):
        return f"Attempt {self.id} - {self.student.name} - Score: {self.score}/{self.total_questions}"


class ScholarshipStudentAnswer(models.Model):
    """
    Stores individual student answers for each question in a test attempt.
    """
    attempt = models.ForeignKey(
        ScholarshipTestAttempt,
        on_delete=models.CASCADE,
        related_name='answers'
    )
    question = models.ForeignKey(
        ScholarshipQuestion,
        on_delete=models.CASCADE,
        related_name='student_answers'
    )
    selected_option = models.CharField(max_length=1)
    is_correct = models.BooleanField(default=False)

    class Meta:
        unique_together = ['attempt', 'question']
        ordering = ['question']

    def __str__(self):
        return f"Answer for Q{self.question.id} - {self.selected_option} - {'Correct' if self.is_correct else 'Incorrect'}"
