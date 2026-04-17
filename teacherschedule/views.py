from django.shortcuts import render

# Create your views here.
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.utils import timezone
from datetime import datetime, timedelta
import json
import csv

from sds.models import TeacherAdmin, Subject
from .models import SubjectSchedule, ScheduleEntry, UploadedSchedule


def get_teacher_admin(user):
    """Get TeacherAdmin object for a user"""
    try:
        return TeacherAdmin.objects.get(user=user)
    except TeacherAdmin.DoesNotExist:
        return None


def is_admin(user):
    """Check if user is admin or superuser"""
    if user.is_superuser:
        return True
    teacher = get_teacher_admin(user)
    return teacher and teacher.role == "Admin"


def is_teacher(user):
    """Check if user is teacher"""
    if user.is_superuser:
        return False
    teacher = get_teacher_admin(user)
    return teacher and teacher.role == "Teacher"


@login_required
def index(request):
    """Main view - redirects based on role"""
    # Superuser gets admin view
    if request.user.is_superuser:
        return admin_schedule_management(request)
    
    teacher = get_teacher_admin(request.user)
    
    if not teacher:
        return render(request, 'teacherschedule/notAuthorized.html', {
            'message': 'You are not authorized to view this page.'
        })
    
    if teacher.role == "Admin":
        return admin_schedule_management(request)
    elif teacher.role == "Teacher":
        return teacher_schedule_viewer(request)
    else:
        return render(request, 'teacherschedule/notAuthorized.html', {
            'message': 'Invalid role.'
        })


@login_required
def admin_schedule_management(request):
    """Admin Schedule Management Page"""
    if not is_admin(request.user):
        return render(request, 'teacherschedule/notAuthorized.html', {
            'message': 'Admin access required.'
        })
    
    teachers = TeacherAdmin.objects.filter(role="Teacher")
    subjects = SubjectSchedule.objects.all()
    all_subjects = Subject.objects.all().values('name', 'grade', 'board', 'batch').distinct()
    
    # Get filter parameters
    filter_subject = request.GET.get('subject', '')
    filter_date_from = request.GET.get('date_from', '')
    filter_date_to = request.GET.get('date_to', '')
    
    entries = ScheduleEntry.objects.select_related('subject', 'teacher').order_by('date', 'lecture_number')
    
    if filter_subject:
        entries = entries.filter(subject__subject=filter_subject)
    if filter_date_from:
        entries = entries.filter(date__gte=filter_date_from)
    if filter_date_to:
        entries = entries.filter(date__lte=filter_date_to)
    
    context = {
        'teachers': teachers,
        'subjects': subjects,
        'all_subjects': list(all_subjects),
        'entries': entries[:50],
        'filter_subject': filter_subject,
        'filter_date_from': filter_date_from,
        'filter_date_to': filter_date_to,
        'is_superuser': request.user.is_superuser,
    }
    
    return render(request, 'teacherschedule/admin-management.html', context)


@login_required
def teacher_schedule_viewer(request):
    """Teacher Schedule Viewer Page"""
    if not is_teacher(request.user):
        return render(request, 'teacherschedule/notAuthorized.html', {
            'message': 'Teacher access required.'
        })
    
    teacher = get_teacher_admin(request.user)
    
    # Get filter parameters
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    subject_filter = request.GET.get('subject', '')
    
    entries = ScheduleEntry.objects.filter(teacher=teacher).select_related('subject').order_by('date', 'lecture_number')
    
    if date_from:
        entries = entries.filter(date__gte=date_from)
    if date_to:
        entries = entries.filter(date__lte=date_to)
    if subject_filter:
        entries = entries.filter(subject__subject=subject_filter)
    
    # Calculate today's schedule
    today = timezone.now().date()
    today_entries = entries.filter(date=today)
    
    # Subject-wise topics count
    completed_count = entries.filter(is_completed=True).count()
    total_count = entries.count()
    completion_percent = (completed_count / total_count * 100) if total_count > 0 else 0
    
    context = {
        'teacher': teacher,
        'entries': entries[:50],
        'today_entries': today_entries,
        'completed_count': completed_count,
        'total_count': total_count,
        'completion_percent': round(completion_percent, 1),
        'date_from': date_from,
        'date_to': date_to,
        'subject_filter': subject_filter,
    }
    
    return render(request, 'teacherschedule/teacher-viewer.html', context)


@login_required
def add_schedule_entry(request):
    """Add new schedule entry"""
    if not is_admin(request.user):
        return JsonResponse({'error': 'Admin access required'}, status=403)
    
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            
            # Get or create subject
            subject, _ = SubjectSchedule.objects.get_or_create(
                subject=data.get('subject'),
                grade=data.get('grade', '10'),
                board=data.get('board', 'CBSE'),
                batch=data.get('batch', 'B1')
            )
            
            entry = ScheduleEntry.objects.create(
                date=datetime.strptime(data.get('date'), '%Y-%m-%d').date(),
                subject=subject,
                topic=data.get('topic', ''),
                chapter=data.get('chapter', ''),
                notes=data.get('notes', ''),
                duration=data.get('duration', '1'),
                lecture_number=int(data.get('lecture_number', 1)),
                teacher_id=data.get('teacher_id')
            )
            
            return JsonResponse({'success': True, 'entry_id': entry.id})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)
    
    return JsonResponse({'error': 'Invalid request'}, status=400)


@login_required
def update_schedule_entry(request, entry_id):
    """Update schedule entry"""
    if not is_admin(request.user):
        return JsonResponse({'error': 'Admin access required'}, status=403)
    
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            entry = get_object_or_404(ScheduleEntry, id=entry_id)
            
            if 'topic' in data:
                entry.topic = data['topic']
            if 'chapter' in data:
                entry.chapter = data['chapter']
            if 'notes' in data:
                entry.notes = data['notes']
            if 'duration' in data:
                entry.duration = data['duration']
            if 'is_completed' in data:
                entry.is_completed = data['is_completed']
            if 'teacher_id' in data:
                entry.teacher_id = data['teacher_id']
            
            entry.save()
            
            return JsonResponse({'success': True})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)
    
    return JsonResponse({'error': 'Invalid request'}, status=400)


@login_required
def delete_schedule_entry(request, entry_id):
    """Delete schedule entry"""
    if not is_admin(request.user):
        return JsonResponse({'error': 'Admin access required'}, status=403)
    
    if request.method == 'POST':
        try:
            entry = get_object_or_404(ScheduleEntry, id=entry_id)
            entry.delete()
            return JsonResponse({'success': True})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)
    
    return JsonResponse({'error': 'Invalid request'}, status=400)


@login_required
def get_calendar_data(request):
    """Get schedule data for calendar view"""
    month = request.GET.get('month')
    year = request.GET.get('year')
    
    if not month or not year:
        today = timezone.now()
        month = today.month
        year = today.year
    else:
        month = int(month)
        year = int(year)
    
    # Get all entries for the month
    start_date = datetime(year, month, 1).date()
    if month == 12:
        end_date = datetime(year + 1, 1, 1).date()
    else:
        end_date = datetime(year, month + 1, 1).date()
    
    entries = ScheduleEntry.objects.filter(
        date__gte=start_date,
        date__lt=end_date
    ).select_related('subject', 'teacher')
    
    # Filter by teacher if teacher user
    if is_teacher(request.user):
        teacher = get_teacher_admin(request.user)
        entries = entries.filter(teacher=teacher)
    
    data = []
    for entry in entries:
        data.append({
            'id': entry.id,
            'date': entry.date.strftime('%Y-%m-%d'),
            'subject': entry.subject.subject,
            'topic': entry.topic,
            'teacher': entry.teacher.name if entry.teacher else '',
            'duration': entry.duration,
            'is_completed': entry.is_completed,
        })
    
    return JsonResponse({'entries': data})


@login_required
def bulk_assign_teacher(request):
    """Bulk assign teacher to schedule entries"""
    if not is_admin(request.user):
        return JsonResponse({'error': 'Admin access required'}, status=403)
    
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            entry_ids = data.get('entry_ids', [])
            teacher_id = data.get('teacher_id')
            
            ScheduleEntry.objects.filter(id__in=entry_ids).update(teacher_id=teacher_id)
            
            return JsonResponse({'success': True})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)
    
    return JsonResponse({'error': 'Invalid request'}, status=400)


@login_required
def export_schedule(request):
    """Export schedule to PDF/Excel"""
    if not is_admin(request.user):
        return JsonResponse({'error': 'Admin access required'}, status=403)
    
    export_format = request.GET.get('format', 'excel')
    
    entries = ScheduleEntry.objects.select_related('subject', 'teacher').order_by('date', 'lecture_number')
    
    if export_format == 'excel':
        headers = [
            'Date',
            'Subject',
            'Grade',
            'Topic',
            'Chapter',
            'Teacher',
            'Duration',
            'Lecture #',
            'Completed',
            'Notes',
        ]
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename=schedule.csv'
        writer = csv.writer(response)
        writer.writerow(headers)

        for entry in entries:
            writer.writerow([
                entry.date.strftime('%Y-%m-%d'),
                entry.subject.subject,
                entry.subject.grade,
                entry.topic,
                entry.chapter,
                entry.teacher.name if entry.teacher else '',
                entry.duration,
                entry.lecture_number,
                'Yes' if entry.is_completed else 'No',
                entry.notes,
            ])

        return response
    
    return JsonResponse({'error': 'Invalid format'}, status=400)


@login_required
def mark_completed(request, entry_id):
    """Mark entry as completed"""
    if request.method == 'POST':
        try:
            entry = get_object_or_404(ScheduleEntry, id=entry_id)
            entry.is_completed = not entry.is_completed
            entry.save()
            return JsonResponse({'success': True, 'is_completed': entry.is_completed})
        except Exception as e:
            return JsonResponse({'error': str(e)}, status=400)
    
    return JsonResponse({'error': 'Invalid request'}, status=400)
