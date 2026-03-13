"""
Django Forms for Scholarship Test Module

Forms for student registration, OTP verification, and admin management.
"""

import re
from django import forms
from django.core.validators import RegexValidator
from scholarship_test.models import (
    ScholarshipStudent,
    ScholarshipSubject,
    ScholarshipQuestion,
    ScholarshipTestAttempt
)


class ScholarshipRegistrationStepOneForm(forms.Form):
    """
    Form for registration step 1: Select Class/Grade and Board.
    """
    GRADE_CHOICES = [
        ('', 'Select Grade/Class'),
        ('8th', '8th'),
        ('9th', '9th'),
        ('10th', '10th'),
        ('11th', '11th'),
        ('12th', '12th'),
    ]
    
    BOARD_CHOICES = [
        ('', 'Select Board'),
        ('CBSE', 'CBSE'),
        ('State', 'State Board'),
        ('ICSE', 'ICSE'),
    ]
    
    grade = forms.ChoiceField(
        choices=GRADE_CHOICES,
        required=True,
        widget=forms.Select(attrs={
            'class': 'form-control',
            'id': 'id_grade'
        }),
        error_messages={
            'required': 'Please select your grade/class',
            'invalid_choice': 'Please select a valid grade'
        }
    )
    
    board = forms.ChoiceField(
        choices=BOARD_CHOICES,
        required=True,
        widget=forms.Select(attrs={
            'class': 'form-control',
            'id': 'id_board'
        }),
        error_messages={
            'required': 'Please select your board',
            'invalid_choice': 'Please select a valid board'
        }
    )
    
    def clean_grade(self):
        grade = self.cleaned_data.get('grade')
        if not grade or grade == '':
            raise forms.ValidationError("Please select your grade/class")
        return grade
    
    def clean_board(self):
        board = self.cleaned_data.get('board')
        if not board or board == '':
            raise forms.ValidationError("Please select your board")
        return board


class ScholarshipRegistrationStepTwoForm(forms.Form):
    """
    Form for registration step 2: Enter Name and Phone Number.
    """
    name = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your full name',
            'id': 'id_name'
        }),
        error_messages={
            'required': 'Please enter your name',
            'max_length': 'Name is too long'
        }
    )
    
    phone_number = forms.CharField(
        max_length=15,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter 10-digit mobile number',
            'id': 'id_phone',
            'maxlength': '10'
        }),
        validators=[
            RegexValidator(
                regex=r'^\d{10}$',
                message='Please enter a valid 10-digit mobile number'
            )
        ],
        error_messages={
            'required': 'Please enter your phone number'
        }
    )
    
    def clean_name(self):
        name = self.cleaned_data.get('name')
        if name:
            name = name.strip()
            if len(name) < 2:
                raise forms.ValidationError("Name is too short")
        return name
    
    def clean_phone_number(self):
        phone = self.cleaned_data.get('phone_number')
        if phone:
            # Keep only digits
            phone = re.sub(r'\D', '', phone)
            if len(phone) != 10:
                raise forms.ValidationError("Please enter a valid 10-digit mobile number")
        return phone


class OTPVerificationForm(forms.Form):
    """
    Form for OTP verification during registration.
    """
    phone_number = forms.CharField(
        max_length=15,
        required=True,
        widget=forms.HiddenInput(),
        validators=[
            RegexValidator(
                regex=r'^\d{10}$',
                message='Invalid phone number'
            )
        ]
    )
    
    otp_code = forms.CharField(
        max_length=4,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter 4-digit OTP',
            'id': 'id_otp',
            'maxlength': '4',
            'autocomplete': 'off'
        }),
        validators=[
            RegexValidator(
                regex=r'^\d{4}$',
                message='Please enter a valid 4-digit OTP'
            )
        ],
        error_messages={
            'required': 'Please enter the OTP'
        }
    )
    
    def clean_otp_code(self):
        otp = self.cleaned_data.get('otp_code')
        if otp:
            if len(otp) != 4 or not otp.isdigit():
                raise forms.ValidationError("Please enter a valid 4-digit OTP")
        return otp


class ScholarshipSubjectForm(forms.ModelForm):
    """
    Form for creating/editing scholarship subjects.
    """
    GRADE_CHOICES = [
        ('', 'Select Grade/Class'),
        ('8th', '8th'),
        ('9th', '9th'),
        ('10th', '10th'),
        ('11th', '11th'),
        ('12th', '12th'),
    ]
    
    BOARD_CHOICES = [
        ('', 'Select Board'),
        ('CBSE', 'CBSE'),
        ('State', 'State Board'),
        ('ICSE', 'ICSE'),
    ]
    
    grade = forms.ChoiceField(
        choices=GRADE_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    board = forms.ChoiceField(
        choices=BOARD_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    name = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Subject Name (e.g., Mathematics, Science)'
        })
    )
    
    is_active = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    
    class Meta:
        model = ScholarshipSubject
        fields = ['grade', 'board', 'name', 'is_active']
    
    def clean_name(self):
        name = self.cleaned_data.get('name')
        if name:
            name = name.strip()
            if len(name) < 2:
                raise forms.ValidationError("Subject name is too short")
        return name


class ScholarshipQuestionForm(forms.ModelForm):
    """
    Form for creating/editing scholarship test questions.
    """
    ANSWER_CHOICES = [
        ('', 'Select Correct Answer'),
        ('A', 'Option A'),
        ('B', 'Option B'),
        ('C', 'Option C'),
        ('D', 'Option D'),
    ]
    
    GRADE_CHOICES = [
        ('', 'Select Grade/Class'),
        ('8th', '8th'),
        ('9th', '9th'),
        ('10th', '10th'),
        ('11th', '11th'),
        ('12th', '12th'),
    ]
    
    BOARD_CHOICES = [
        ('', 'Select Board'),
        ('CBSE', 'CBSE'),
        ('State', 'State Board'),
        ('ICSE', 'ICSE'),
    ]
    
    grade = forms.ChoiceField(
        choices=GRADE_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    board = forms.ChoiceField(
        choices=BOARD_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    subject = forms.ModelChoiceField(
        queryset=ScholarshipSubject.objects.filter(is_active=True),
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'}),
        empty_label="Select Subject"
    )
    
    question_text = forms.CharField(
        required=True,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'placeholder': 'Enter the question',
            'rows': 3
        })
    )
    
    option_a = forms.CharField(
        max_length=500,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Option A'
        })
    )
    
    option_b = forms.CharField(
        max_length=500,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Option B'
        })
    )
    
    option_c = forms.CharField(
        max_length=500,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Option C'
        })
    )
    
    option_d = forms.CharField(
        max_length=500,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Option D'
        })
    )
    
    correct_answer = forms.ChoiceField(
        choices=ANSWER_CHOICES,
        required=True,
        widget=forms.Select(attrs={'class': 'form-control'})
    )
    
    is_active = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    
    class Meta:
        model = ScholarshipQuestion
        fields = [
            'grade', 'board', 'subject', 'question_text',
            'option_a', 'option_b', 'option_c', 'option_d',
            'correct_answer', 'is_active'
        ]
    
    def clean(self):
        cleaned_data = super().clean()
        
        # Validate options are not empty and are different
        options = [
            cleaned_data.get('option_a'),
            cleaned_data.get('option_b'),
            cleaned_data.get('option_c'),
            cleaned_data.get('option_d')
        ]
        
        # Check for empty options
        if not all(options):
            raise forms.ValidationError("All options are required")
        
        # Check for duplicate options
        non_empty_options = [opt for opt in options if opt]
        if len(non_empty_options) != len(set(non_empty_options)):
            raise forms.ValidationError("Options must be unique")
        
        return cleaned_data


class ScholarshipTestFilterForm(forms.Form):
    """
    Form for filtering questions in admin management.
    """
    GRADE_CHOICES = [('', 'All Grades')] + [
        ('8th', '8th'), ('9th', '9th'), ('10th', '10th'),
        ('11th', '11th'), ('12th', '12th'),
    ]
    
    BOARD_CHOICES = [('', 'All Boards')] + [
        ('CBSE', 'CBSE'), ('State', 'State Board'), ('ICSE', 'ICSE'),
    ]
    
    grade = forms.ChoiceField(
        choices=GRADE_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-control form-control-sm'})
    )
    
    board = forms.ChoiceField(
        choices=BOARD_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-control form-control-sm'})
    )
    
    subject = forms.ModelChoiceField(
        queryset=ScholarshipSubject.objects.filter(is_active=True),
        required=False,
        empty_label="All Subjects",
        widget=forms.Select(attrs={'class': 'form-control form-control-sm'})
    )
