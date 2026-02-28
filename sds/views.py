from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Avg, FloatField, OuterRef, Subquery, Value, DecimalField, Count, Prefetch
from django.db.models.functions import Coalesce, Cast
from django.contrib import messages
from django.core.mail import send_mail
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_GET
from django.http import HttpResponse, HttpResponseForbidden
from django.http import JsonResponse, FileResponse, Http404
from django.db import transaction
from django.core.cache import cache
import json
import os
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.db.models import Q
from django.utils import timezone
from io import BytesIO
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak)
from reportlab.pdfgen import canvas
from django.conf import settings
from django.contrib.auth.hashers import make_password, check_password

import random
import re
import requests
from zoneinfo import ZoneInfo

from .models import *


# =====================================================
# LOGIN / LOGOUT (unchanged)
# =====================================================

@csrf_protect
def login_view(request):
    if request.method == "POST":
        identifier = request.POST.get("username")
        password = request.POST.get("password")
        role = request.POST.get("role")

        if not identifier or not password or not role:
            messages.error(request, "All fields are required")
            return redirect("login")

        try:
            user_obj = User.objects.get(Q(username=identifier) | Q(email=identifier))
        except User.DoesNotExist:
            messages.error(request, "Invalid credentials")
            return redirect("login")

        user = authenticate(request, username=user_obj.username, password=password)

        if not user or not user.is_active:
            messages.error(request, "Invalid credentials")
            return redirect("login")

        login(request, user)

        if role == "Student":
            if hasattr(user, "student"):
                return redirect("student-dashboard")
            logout(request)
            messages.error(request, "You are not registered as a student")
            return redirect("login")

        if role == "Teacher/Admin":
            if user.is_superuser or hasattr(user, "teacheradmin"):
                return redirect("admin-dashboard")
            logout(request)
            messages.error(request, "You are not authorized")
            return redirect("login")

        logout(request)
        messages.error(request, "Invalid role selection")
        return redirect("login")

    return render(request, "login.html")


def logout_view(request):
    logout(request)
    return redirect("login")


# =====================================================
# COMMON HELPERS
# =====================================================

def _normalize_phone(phone: str) -> str:
    """Keep last 10 digits."""
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    return digits[-10:] if len(digits) >= 10 else digits


def _cache_set(key: str, payload: dict, ttl: int):
    cache.set(key, payload, ttl)


def _cache_get(key: str):
    return cache.get(key)


def _msg91_mobile(phone_10: str) -> str:
    return f"{getattr(settings, 'MSG91_COUNTRY_CODE', '91')}{phone_10}"


def _msg91_send_otp(phone_10: str, template_id: str, params: dict | None = None) -> dict:
   
    import logging
    logger = logging.getLogger(__name__)
    
    # Try the primary API endpoint (v5)
    url = "https://control.msg91.com/api/v5/otp"
    
    # Build the mobile number with country code
    mobile_with_cc = _msg91_mobile(phone_10)
    
    # Prepare the payload - MSG91 v5 expects variables in a specific format
    # The template should have {{1}} or {{param}} placeholders
    payload = {}
    if params:
        # Convert params dict to numbered variables for MSG91
        for i, (key, value) in enumerate(params.items(), start=1):
            payload[f'var{i}'] = value

    query = {
        "mobile": mobile_with_cc,
        "authkey": settings.MSG91_AUTH_KEY,
        "template_id": template_id,
    }
    
    # Add optional parameters
    if hasattr(settings, 'MSG91_OTP_EXPIRY_MINUTES'):
        query["otp_expiry"] = settings.MSG91_OTP_EXPIRY_MINUTES
    
    headers = {
        "Content-Type": "application/json"
    }

    logger.info(f"Sending OTP to {mobile_with_cc} with template_id: {template_id}")
    logger.info(f"Query params: {query}")
    logger.info(f"Payload: {payload}")

    try:
        r = requests.post(
            url,
            params=query,
            json=payload,
            headers=headers,
            timeout=getattr(settings, "MSG91_TIMEOUT_SECONDS", 30),
        )
        
        logger.info(f"MSG91 response status: {r.status_code}, body: {r.text}")
    except requests.exceptions.RequestException as e:
        logger.error(f"Request failed: {str(e)}")
        raise RuntimeError(f"MSG91 request failed: {str(e)}")

    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text}

    if r.status_code >= 400:
        raise RuntimeError(f"MSG91 send OTP failed ({r.status_code}): {data}")

    
    if isinstance(data, dict):
        if data.get("type") == "error" or data.get("status") == "error":
            raise RuntimeError(f"MSG91 API error: {data}")

    return data


def _msg91_verify_otp(phone_10: str, otp: str) -> dict:
    """MSG91 v5 verify OTP."""
    url = "https://control.msg91.com/api/v5/otp/verify"
    query = {"otp": otp, "mobile": _msg91_mobile(phone_10)}
    headers = {"authkey": settings.MSG91_AUTH_KEY}

    r = requests.get(
        url,
        params=query,
        headers=headers,
        timeout=getattr(settings, "MSG91_TIMEOUT_SECONDS", 10),
    )

    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text}

    if r.status_code >= 400:
        raise RuntimeError(f"MSG91 verify OTP failed ({r.status_code}): {data}")

    return data


def _is_msg91_verified(resp: dict) -> bool:
   
    t = str(resp.get("type", "")).lower()
    s = str(resp.get("status", "")).lower()
    msg = str(resp.get("message", "")).lower()

    # Common patterns: type=success, message=OTP verified, status=success, etc.
    if t in ("success", "verified", "ok"):
        return True
    if s in ("success", "verified", "ok"):
        return True
    if "verified" in msg and "not" not in msg:
        return True

    # If response includes an explicit error signal, treat as failure
    if t in ("error", "failure", "failed") or s in ("error", "failure", "failed"):
        return False

    # Conservative fallback: if it doesn't look like success, fail
    return False


# =====================================================
# OTP: LOGIN (MSG91 LOGIN TEMPLATE)
# =====================================================

@require_POST
@csrf_protect
def send_login_otp(request):
    role = request.POST.get("role")
    phone = _normalize_phone(request.POST.get("phone"))

    if role not in ("Student", "Teacher/Admin"):
        return JsonResponse({"ok": False, "msg": "Invalid role selection"}, status=400)

    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Enter a valid 10-digit mobile number"}, status=400)

    user = None

    if role == "Student":
        student = Student.objects.select_related("user").filter(contact__regex=phone + r"$").first()
        if student and student.user:
            user = student.user

    elif role == "Teacher/Admin":
        ta = TeacherAdmin.objects.select_related("user").filter(contact__regex=phone + r"$").first()
        if ta and ta.user:
            user = ta.user

    if not user:
        return JsonResponse({"ok": False, "msg": "Mobile number not registered for the selected role"}, status=404)

    key = f"otp:login:{phone}"
    ttl = getattr(settings, "OTP_EXPIRY_SECONDS", 600)

    _cache_set(key, {"user_id": user.id, "role": role, "attempts": 0}, ttl)

    try:
        _msg91_send_otp(
            phone,
            template_id=settings.MSG91_TEMPLATE_LOGIN,
            params={"Param1": "login"}  # keep if your template expects variables; else {}.
        )
    except Exception as e:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": f"Failed to send OTP: {str(e)}"}, status=500)

    return JsonResponse({"ok": True, "msg": "OTP sent successfully"})


@require_POST
@csrf_protect
def verify_login_otp(request):
    phone = _normalize_phone(request.POST.get("phone"))
    otp_in = (request.POST.get("otp") or "").strip()
    role = request.POST.get("role")

    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Invalid phone"}, status=400)
    if not otp_in:
        return JsonResponse({"ok": False, "msg": "OTP is required"}, status=400)

    key = f"otp:login:{phone}"
    data = _cache_get(key)
    if not data:
        return JsonResponse({"ok": False, "msg": "OTP session expired. Please request OTP again."}, status=400)

    if role != data.get("role"):
        return JsonResponse({"ok": False, "msg": "Role mismatch. Please request OTP again."}, status=400)

    max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
    attempts = int(data.get("attempts", 0))
    if attempts >= max_attempts:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": "Too many attempts. Please request OTP again."}, status=429)

    try:
        resp = _msg91_verify_otp(phone, otp_in)
    except Exception:
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "OTP verification failed"}, status=400)

    if not _is_msg91_verified(resp):
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "Incorrect OTP"}, status=400)

    user = User.objects.filter(id=data["user_id"], is_active=True).first()
    if not user:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": "User not found/inactive"}, status=400)

    login(request, user)
    cache.delete(key)

    if role == "Student":
        return JsonResponse({"ok": True, "redirect": "/dashboard/student-dashboard/"})
    return JsonResponse({"ok": True, "redirect": "/dashboard/admin-dashboard/"})


# =====================================================
# OTP: REGISTRATION PHONE VERIFY (MSG91 GENERAL TEMPLATE)
# =====================================================

@require_POST
@csrf_protect
def send_register_phone_otp(request):
    phone = _normalize_phone(request.POST.get("phone"))
    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Enter a valid 10-digit mobile number"}, status=400)

    key = f"otp:register:phone:{phone}"
    ttl = getattr(settings, "OTP_EXPIRY_SECONDS", 600)

    _cache_set(key, {"attempts": 0}, ttl)

    try:
        _msg91_send_otp(
            phone,
            template_id=settings.MSG91_TEMPLATE_GENERAL,
            params={"Param1": "register"}  # keep if your template expects variables; else {}
        )
    except Exception as e:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": f"Failed to send OTP: {str(e)}"}, status=500)

    return JsonResponse({"ok": True, "msg": "OTP sent successfully"})


@require_POST
@csrf_protect
def verify_register_phone_otp(request):
    phone = _normalize_phone(request.POST.get("phone"))
    otp_in = (request.POST.get("otp") or "").strip()

    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Invalid phone"}, status=400)
    if not otp_in:
        return JsonResponse({"ok": False, "msg": "OTP is required"}, status=400)

    key = f"otp:register:phone:{phone}"
    data = _cache_get(key)
    if not data:
        return JsonResponse({"ok": False, "msg": "OTP expired or not found"}, status=400)

    max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
    attempts = int(data.get("attempts", 0))
    if attempts >= max_attempts:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": "Too many attempts. Request OTP again."}, status=429)

    try:
        resp = _msg91_verify_otp(phone, otp_in)
    except Exception:
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "OTP verification failed"}, status=400)

    if not _is_msg91_verified(resp):
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "Incorrect OTP"}, status=400)

    # Mark verified in session
    request.session["reg_phone_verified"] = True
    request.session["reg_phone"] = phone

    cache.delete(key)
    return JsonResponse({"ok": True, "msg": "Phone verified"})


# =====================================================
# OTP: PASSWORD RESET (MSG91 GENERAL TEMPLATE)
# =====================================================

@require_POST
@csrf_protect
def send_reset_otp(request):
    phone = _normalize_phone(request.POST.get("phone"))
    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Enter a valid 10-digit mobile number"}, status=400)

    student = Student.objects.select_related("user").filter(contact__regex=phone + r"$").first()
    ta = TeacherAdmin.objects.select_related("user").filter(contact__regex=phone + r"$").first()

    user = None
    if student and student.user:
        user = student.user
    elif ta and ta.user:
        user = ta.user

    if not user:
        return JsonResponse({"ok": False, "msg": "Mobile number not registered"}, status=404)

    key = f"otp:reset:{phone}"
    ttl = getattr(settings, "OTP_EXPIRY_SECONDS", 600)

    _cache_set(key, {"user_id": user.id, "attempts": 0, "verified": False}, ttl)

    try:
        _msg91_send_otp(
            phone,
            template_id=settings.MSG91_TEMPLATE_GENERAL,
            params={"Param1": "reset"}  # keep if your template expects variables; else {}
        )
    except Exception as e:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": f"Failed to send OTP: {str(e)}"}, status=500)

    return JsonResponse({"ok": True, "msg": "OTP sent for password reset"})


@require_POST
@csrf_protect
def verify_reset_otp(request):
    phone = _normalize_phone(request.POST.get("phone"))
    otp_in = (request.POST.get("otp") or "").strip()

    if len(phone) != 10:
        return JsonResponse({"ok": False, "msg": "Invalid phone"}, status=400)
    if not otp_in:
        return JsonResponse({"ok": False, "msg": "OTP is required"}, status=400)

    key = f"otp:reset:{phone}"
    data = _cache_get(key)
    if not data:
        return JsonResponse({"ok": False, "msg": "OTP expired or not found"}, status=400)

    max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
    attempts = int(data.get("attempts", 0))
    if attempts >= max_attempts:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": "Too many attempts. Please request OTP again."}, status=429)

    try:
        resp = _msg91_verify_otp(phone, otp_in)
    except Exception:
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "OTP verification failed"}, status=400)

    if not _is_msg91_verified(resp):
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"ok": False, "msg": "Incorrect OTP"}, status=400)

    data["verified"] = True
    cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
    return JsonResponse({"ok": True, "msg": "OTP verified. You can set a new password."})


@require_POST
@csrf_protect
def set_new_password(request):
    phone = _normalize_phone(request.POST.get("phone"))
    new_password = request.POST.get("new_password")
    confirm_password = request.POST.get("confirm_password")

    if not new_password or len(new_password) < 6:
        return JsonResponse({"ok": False, "msg": "Password must be at least 6 characters"}, status=400)

    if new_password != confirm_password:
        return JsonResponse({"ok": False, "msg": "Passwords do not match"}, status=400)

    key = f"otp:reset:{phone}"
    data = _cache_get(key)

    if not data or not data.get("verified"):
        return JsonResponse({"ok": False, "msg": "Please verify OTP first"}, status=400)

    user = User.objects.filter(id=data["user_id"], is_active=True).first()
    if not user:
        cache.delete(key)
        return JsonResponse({"ok": False, "msg": "User not found/inactive"}, status=400)

    user.set_password(new_password)
    user.save()
    cache.delete(key)

    return JsonResponse({"ok": True, "msg": "Password updated successfully. Please login."})


# =====================================================
# OTP: STUDY MATERIAL DOWNLOAD (MSG91)
# =====================================================

@require_POST
@csrf_protect
def send_study_download_otp(request):
    """
    Send OTP for study material download access.
    This is for public users (not logged in) who want to access study materials.
    """
    import logging
    logger = logging.getLogger(__name__)
    
    # Log incoming request
    logger.info(f"Study download OTP request received")
    logger.info(f"POST data: {dict(request.POST)}")
    
    # Log MSG91 configuration
    logger.info(f"MSG91_AUTH_KEY present: {hasattr(settings, 'MSG91_AUTH_KEY')}")
    logger.info(f"MSG91_TEMPLATE_LOGIN: {getattr(settings, 'MSG91_TEMPLATE_LOGIN', 'NOT SET')}")
    logger.info(f"MSG91_TEMPLATE_GENERAL: {getattr(settings, 'MSG91_TEMPLATE_GENERAL', 'NOT SET')}")
    logger.info(f"MSG91_STUDY_OTP_TEMPLATE_ID: {getattr(settings, 'MSG91_STUDY_OTP_TEMPLATE_ID', 'NOT SET')}")
    
    phone = _normalize_phone(request.POST.get("mobile"))
    logger.info(f"Normalized phone: {phone}")
    
    if len(phone) != 10:
        logger.warning(f"Invalid phone length: {phone}")
        return JsonResponse({"success": False, "error": "Enter a valid 10-digit mobile number"}, status=400)

    # Store session data for later verification
    key = f"otp:study_download:{phone}"
    ttl = getattr(settings, "OTP_EXPIRY_SECONDS", 600)
    
    _cache_set(key, {"attempts": 0}, ttl)

    # Use the dedicated study OTP template ID
    template_id = getattr(settings, "MSG91_STUDY_OTP_TEMPLATE_ID", None)
    if not template_id:
        # Fallback to general template if study template not defined
        template_id = settings.MSG91_TEMPLATE_GENERAL
    
    logger.info(f"Sending study download OTP to {phone} with template {template_id}")

    try:
        result = _msg91_send_otp(
            phone,
            template_id=template_id,
            params={"Param1": "study_download"}
        )
        logger.info(f"MSG91 send result: {result}")
    except Exception as e:
        logger.error(f"Failed to send study download OTP: {str(e)}", exc_info=True)
        cache.delete(key)
        return JsonResponse({"success": False, "error": f"Failed to send OTP: {str(e)}"}, status=500)

    return JsonResponse({"success": True})


@require_POST
@csrf_protect
def verify_study_download_otp(request):
    """
    Verify OTP for study material download and redirect to appropriate page.
    
    Redirect mapping:
    - 10th + State -> /ssc-state/
    - 10th + CBSE -> /ssc-cbse/
    - 12th + State -> /hsc-state/
    - 12th + CBSE -> /hsc-cbse/
    """
    phone = _normalize_phone(request.POST.get("mobile"))
    otp_in = (request.POST.get("otp") or "").strip()
    grade = (request.POST.get("grade") or "").strip()
    board = (request.POST.get("board") or "").strip()

    if len(phone) != 10:
        return JsonResponse({"success": False, "error": "Invalid phone"}, status=400)
    if not otp_in:
        return JsonResponse({"success": False, "error": "OTP is required"}, status=400)

    # Normalize grade and board
    grade_normalized = grade.upper().replace("TH", "").replace("TH", "") if grade else ""
    board_normalized = board.upper()
    
    # Further normalize grade
    try:
        grade_num = int(grade_normalized)
        if grade_num in [10, 12]:
            grade_normalized = str(grade_num)
        else:
            grade_normalized = ""
    except (ValueError, TypeError):
        grade_normalized = ""
    
    # Normalize board
    if "CBSE" in board_normalized:
        board_normalized = "CBSE"
    elif "STATE" in board_normalized:
        board_normalized = "STATE"
    else:
        board_normalized = ""

    key = f"otp:study_download:{phone}"
    data = _cache_get(key)
    if not data:
        return JsonResponse({"success": False, "error": "OTP expired or not found"}, status=400)

    max_attempts = getattr(settings, "OTP_MAX_ATTEMPTS", 5)
    attempts = int(data.get("attempts", 0))
    if attempts >= max_attempts:
        cache.delete(key)
        return JsonResponse({"success": False, "error": "Too many attempts. Request OTP again."}, status=429)

    try:
        resp = _msg91_verify_otp(phone, otp_in)
    except Exception:
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"success": False, "error": "OTP verification failed"}, status=400)

    if not _is_msg91_verified(resp):
        data["attempts"] = attempts + 1
        cache.set(key, data, getattr(settings, "OTP_EXPIRY_SECONDS", 600))
        return JsonResponse({"success": False, "error": "Incorrect OTP"}, status=400)

    # Determine redirect URL based on grade and board
    redirect_url = ""
    
    if grade_normalized == "10" and board_normalized == "STATE":
        redirect_url = "/ssc-state/"
    elif grade_normalized == "10" and board_normalized == "CBSE":
        redirect_url = "/ssc-cbse/"
    elif grade_normalized == "12" and board_normalized == "STATE":
        redirect_url = "/hsc-state/"
    elif grade_normalized == "12" and board_normalized == "CBSE":
        redirect_url = "/hsc-cbse/"
    else:
        cache.delete(key)
        return JsonResponse({"success": False, "error": "Invalid grade/board combination. Only 10th and 12th (State/CBSE) are supported."}, status=400)

    # Clear the OTP cache
    cache.delete(key)
    
    return JsonResponse({"success": True, "redirect_url": redirect_url})


# =====================================================
# REGISTRATION (PUBLIC STUDENT)
# =====================================================

def _normalize_gender(val: str) -> str:
    val = (val or "").strip().lower()
    if val in ("male", "m"):
        return "Male"
    if val in ("female", "f"):
        return "Female"
    return "Other"


def _normalize_grade(val: str) -> str:
    """
    UI sends: "8", "9", "10", "11", "12"
    Model expects: "8th", "9th", ...
    """
    v = (val or "").strip()
    mapping = {
        "8": "8th",
        "9": "9th",
        "10": "10th",
        "11": "11th",
        "12": "12th",
        "8th": "8th",
        "9th": "9th",
        "10th": "10th",
        "11th": "11th",
        "12th": "12th",
    }
    return mapping.get(v, v)


def _normalize_board(val: str) -> str:
    """
    UI sends: cbse/icse/state/ib/igcse
    Model accepts any string.
    """
    v = (val or "").strip().lower()
    mapping = {
        "cbse": "CBSE",
        "icse": "ICSE",
        "state": "State",
        "ib": "IB",
        "igcse": "IGCSE",
    }
    return mapping.get(v, val or "")

def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()

def _is_email_taken(email: str) -> bool:
    """
    Email uniqueness across entire system:
    - User.username/email
    - Student.email
    - TeacherAdmin.email
    """
    e = _normalize_email(email)
    if not e:
        return False

    return (
        User.objects.filter(Q(username__iexact=e) | Q(email__iexact=e)).exists()
        or Student.objects.filter(email__iexact=e).exists()
        or TeacherAdmin.objects.filter(email__iexact=e).exists()
    )

def _is_phone_taken(phone10: str) -> bool:
    """
    Phone uniqueness across entire system:
    - Student.contact
    - TeacherAdmin.contact
    Uses regex match for last 10 digits because some records may include +91 etc.
    """
    p = _normalize_phone(phone10)
    if len(p) != 10:
        return False

    return (
        Student.objects.filter(contact__regex=p + r"$").exists()
        or TeacherAdmin.objects.filter(contact__regex=p + r"$").exists()
    )


@csrf_protect
@transaction.atomic
def register_student(request):
    if request.method == "POST":
        full_name = (request.POST.get("fullName") or "").strip()
        dob = request.POST.get("dateOfBirth")
        gender = _normalize_gender(request.POST.get("gender"))

        phone = _normalize_phone(request.POST.get("phone"))
        email = _normalize_email(request.POST.get("email"))

        address = (request.POST.get("address") or "").strip()
        city = (request.POST.get("city") or "").strip()
        state = (request.POST.get("state") or "").strip()
        pincode = (request.POST.get("pincode") or "").strip()

        grade = _normalize_grade(request.POST.get("class"))
        board = _normalize_board(request.POST.get("board"))
        school = (request.POST.get("schoolName") or "").strip()

        exams = request.POST.getlist("interestedExams")

        password = request.POST.get("password")
        confirm = request.POST.get("confirmPassword")

        # ---- validations ----
        if not full_name or not email or not phone or not school or not grade or not board:
            messages.error(request, "Please fill all required fields")
            return redirect("register")

        if len(phone) != 10 or not phone.isdigit():
            messages.error(request, "Please enter a valid 10-digit phone number")
            return redirect("register")

        if "@" not in email:
            messages.error(request, "Please enter a valid email address")
            return redirect("register")

        if not exams:
            messages.error(request, "Please select at least one interested exam")
            return redirect("register")

        if not password or len(password) < 6:
            messages.error(request, "Password must be at least 6 characters")
            return redirect("register")

        if password != confirm:
            messages.error(request, "Passwords do not match")
            return redirect("register")

        # =====================================================
        # ✅ OTP VERIFICATION CHECKS
        # =====================================================
        if not request.session.get("reg_phone_verified") or request.session.get("reg_phone") != phone:
            messages.error(request, "Please verify your phone number using OTP")
            return redirect("register")

       

        # =====================================================
        # ✅ NEW: GLOBAL UNIQUE CHECK (EMAIL + PHONE)
        # =====================================================
        if _is_email_taken(email):
            messages.error(request, "This email is already registered")
            return redirect("register")

        if _is_phone_taken(phone):
            messages.error(request, "This phone number is already registered")
            return redirect("register")

        # ---- create user ----
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password
        )

        # ---- create student ----
        Student.objects.create(
            user=user,
            student_name=full_name,
            contact=phone,
            email=email,
            school=school,
            board=board,
            grade=grade,
            gender=gender,
            is_external=True,
            dob=dob or None,
            address=address,
            city=city,
            state=state,
            pincode=pincode,
            interested_exams=exams,
        )

        # clear OTP flags
        request.session.pop("reg_phone_verified", None)
        request.session.pop("reg_phone", None)
        request.session.pop("reg_email_verified", None)
        request.session.pop("reg_email", None)

        messages.success(request, "Account created successfully")
        return redirect("login")

    return render(request, "register.html")

# =====================================================
# USER MANAGEMENT
# =====================================================

@login_required
def user_management(request):
    """
    Shows user management page.
    Admin-only (superuser or TeacherAdmin with role=Admin)
    Teacher users should NOT have access to user management.
    Provides BOTH:
      - students (queryset) => for your current template
      - students_grouped (dict) => if you want batch grouping later
    """
    # Only superadmin and Admin role can access user management
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Only admins can access user management.")
    
    # Get base queryset
    students = Student.objects.select_related("user").order_by("batch", "student_name")
    
    # Group students by batch
    grouped = {}
    for s in students:
        grouped.setdefault(s.batch or "Unassigned", []).append(s)
    
    # Admins see all teachers
    teachers = TeacherAdmin.objects.select_related("user").order_by("role", "name")

    return render(
        request,
        "user-management.html",
        {
            "students": students,               # ✅ required by your current HTML
            "students_grouped": grouped,        # ✅ optional usage later
            "teachers": teachers,
        },
    )

@csrf_protect
@transaction.atomic
@login_required
def add_user(request):
    if request.method != "POST":
        return redirect("user-management")

    # Only superadmin and Admin role can add users
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Only admins can add users.")

    user_type = request.POST.get("user_type", "student")
    username = (request.POST.get("username") or "").strip()
    email = _normalize_email(request.POST.get("email"))
    password = request.POST.get("password")
    name = (request.POST.get("name") or "").strip()

    contact = _normalize_phone(request.POST.get("contact"))

    if not username or not email or not password or not name:
        messages.error(request, "All required fields must be filled.")
        return redirect("user-management")

    if contact and len(contact) != 10:
        messages.error(request, "Please enter a valid 10-digit phone number.")
        return redirect("user-management")

    # ✅ GLOBAL UNIQUE CHECKS
    if _is_email_taken(email):
        messages.error(request, "This email is already registered.")
        return redirect("user-management")

    if contact and _is_phone_taken(contact):
        messages.error(request, "This phone number is already registered.")
        return redirect("user-management")

    # existing duplicate prevention for user
    if User.objects.filter(Q(username=username) | Q(email=email)).exists():
        messages.error(request, "Username or Email already exists")
        return redirect("user-management")

    user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
        is_staff=(user_type != "student"),
    )

    if user_type == "student":
        student_grade = request.POST.get("grade")
        student_board = request.POST.get("board")
        student_batch = request.POST.get("batch") or "B1"
        
        # For teachers, verify the student data matches their scope
        if hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Teacher":
            ta = request.user.teacheradmin
            # Check if teacher's scope is configured
            if not _teacher_has_scope_config(ta):
                messages.error(request, "Your profile does not have grade/board/batch configured. Please contact admin.")
                return redirect("user-management")
            
            # Normalize and compare
            t_grade = _norm(ta.grade)
            t_board = _norm(ta.board)
            t_batch = _norm(ta.batch)
            s_grade = _norm(student_grade)
            s_board = _norm(student_board)
            s_batch = _norm(student_batch)
            
            # Check if student grade matches teacher's grade (using variants)
            grade_matches = False
            for gv in grade_variants(ta.grade):
                if _norm(gv) == s_grade:
                    grade_matches = True
                    break
            
            if not (grade_matches and s_board == t_board and s_batch == t_batch):
                messages.error(request, f"You can only add students in your assigned grade ({ta.grade}), board ({ta.board}), and batch ({ta.batch}).")
                return redirect("user-management")
        
        Student.objects.create(
            user=user,
            student_name=name,
            contact=contact,
            email=email,
            school=request.POST.get("school"),
            board=student_board,
            grade=student_grade,
            batch=student_batch,
            gender=request.POST.get("gender"),
            is_external=False,
        )
        messages.success(request, "Student added successfully")
    else:
        # For adding teachers, only admin/superuser can do this
        if not (request.user.is_superuser or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")):
            messages.error(request, "Only admins can add teachers.")
            return redirect("user-management")
            
        TeacherAdmin.objects.create(
            user=user,
            name=name,
            username=username,
            contact=contact,
            email=email,
            gender=request.POST.get("gender"),
            role=request.POST.get("role"),
            grade=request.POST.get("grade"),
            board=request.POST.get("board"),
            batch=request.POST.get("batch"),
            subjects=request.POST.get("subjects"),
        )
        messages.success(request, "Teacher/Admin added successfully")

    return redirect("user-management")



# =====================================================
# UPDATE (MODAL BASED)
# =====================================================

@login_required
@require_POST
def edit_student(request, id):
    # Only superadmin and Admin role can edit students
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Only admins can edit students.")
    
    student = get_object_or_404(Student, id=id)

    # Update Student model
    student.student_name = request.POST.get("name")
    student.contact = request.POST.get("contact")
    student.email = request.POST.get("email")
    student.school = request.POST.get("school")
    student.board = request.POST.get("board")
    student.grade = request.POST.get("grade")
    student.batch = request.POST.get("batch") or student.batch  # ✅ keep existing if missing
    student.gender = request.POST.get("gender")
    student.save()

    # ✅ keep auth user in sync
    if student.user:
        student.user.email = student.email
        student.user.save(update_fields=["email"])

    messages.success(request, "Student updated successfully")
    return redirect("user-management")


@login_required
@require_POST
def edit_teacher(request, id):
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Not allowed")

    teacher = get_object_or_404(TeacherAdmin, id=id)

    new_username = (request.POST.get("username") or "").strip()
    new_email = (request.POST.get("email") or "").strip().lower()

    # ✅ validate uniqueness if username/email changed
    if new_username and new_username != teacher.user.username:
        if User.objects.filter(username=new_username).exclude(id=teacher.user.id).exists():
            messages.error(request, "Username already exists")
            return redirect("user-management")

    if new_email and new_email != teacher.user.email:
        if User.objects.filter(email=new_email).exclude(id=teacher.user.id).exists():
            messages.error(request, "Email already exists")
            return redirect("user-management")

    # Update TeacherAdmin model
    teacher.name = request.POST.get("name")
    teacher.username = new_username or teacher.username
    teacher.email = new_email or teacher.email
    teacher.contact = request.POST.get("contact")
    teacher.gender = request.POST.get("gender")
    teacher.role = request.POST.get("role")
    teacher.grade = request.POST.get("grade")
    teacher.board = request.POST.get("board")
    teacher.batch = request.POST.get("batch")
    teacher.subjects = request.POST.get("subjects")
    teacher.save()

    # ✅ keep auth user in sync
    if teacher.user:
        if new_username:
            teacher.user.username = new_username
        if new_email:
            teacher.user.email = new_email
        teacher.user.is_staff = True
        teacher.user.save()

    messages.success(request, "User updated successfully")
    return redirect("user-management")


# =====================================================
# DELETE (REAL DB DELETE)
# =====================================================

@login_required
@require_POST
def delete_student(request, id):
    # Only superadmin and Admin role can delete students
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Only admins can delete students.")
    
    student = get_object_or_404(Student, id=id)
    
    student.user.delete()
    messages.success(request, "Student deleted successfully")
    return redirect("user-management")


@login_required
@require_POST
def delete_teacher(request, id):
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Not allowed")

    teacher = get_object_or_404(TeacherAdmin, id=id)
    teacher.user.delete()
    messages.success(request, "User deleted successfully")
    return redirect("user-management")


# =====================================================
# DASHBOARDS
# =====================================================

def normalize_board(board: str) -> str:
    return (board or "").strip().upper()

def normalize_grade(grade: str) -> str:
    g = (grade or "").strip().upper()

    roman_map = {
        "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
        "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
        "XI": "11", "XII": "12",
    }
    if g in roman_map:
        return roman_map[g]

    m = re.search(r"\d+", g)
    if m:
        return m.group(0)

    return g

def _to_decimal(val, default="0.00"):
    try:
        return Decimal(str(val))
    except Exception:
        return Decimal(default)

def _pct(n, d):
    if not d:
        return Decimal("0.00")
    return (Decimal(n) * Decimal("100.00") / Decimal(d)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

@login_required
def student_dashboard(request):
    if not hasattr(request.user, "student"):
        return redirect("login")

    student = request.user.student

    student_grade_key = normalize_grade(student.grade)
    student_board_key = normalize_board(student.board)

    # ✅ IMPORTANT FIX: normalize grade/board when selecting subjects
    all_subjects = Subject.objects.all().order_by("name")
    subjects = [
        s for s in all_subjects
        if normalize_grade(s.grade) == student_grade_key and normalize_board(s.board) == student_board_key
    ]

    # ---------- Overall progress ----------
    overall_obj = OverallCoverage.objects.filter(user=request.user).first()
    overall_percent = _to_decimal(overall_obj.overall_percent if overall_obj else "0.00")
    overall_angle = (overall_percent * Decimal("360") / Decimal("100")).quantize(Decimal("0.01"))

    # ---------- total topics per subject ----------
    subject_ids = [s.id for s in subjects]
    topic_counts = (
        Topic.objects
        .filter(chapter__subject_id__in=subject_ids)
        .values("chapter__subject_id")
        .annotate(total=Count("id"))
    )
    total_topics_by_subject = {row["chapter__subject_id"]: row["total"] for row in topic_counts}

    # ---------- SubjectCoverage snapshots ----------
    coverages = SubjectCoverage.objects.filter(user=request.user, subject_id__in=subject_ids).select_related("subject")
    coverage_by_subject_id = {c.subject_id: c for c in coverages}

    subject_cards = []
    for s in subjects:
        total_topics = total_topics_by_subject.get(s.id, 0)
        cov = coverage_by_subject_id.get(s.id)

        covered_topics = len(cov.covered_topic_ids) if cov else 0
        pending_topics = max(total_topics - covered_topics, 0)

        subject_percent = _pct(covered_topics, total_topics)

        if subject_percent > Decimal("75.00"):
            badge_text = "Excellent"
            badge_class = "badge-excellent"
            bar_class = "progress-excellent"
        elif subject_percent > Decimal("60.00"):
            badge_text = "Good"
            badge_class = "badge-good"
            bar_class = "progress-good"
        else:
            badge_text = "Needs Improvement"
            badge_class = "badge-poor"
            bar_class = "progress-poor"

        subject_cards.append({
            "id": s.id,
            "name": s.name,
            "total_topics": total_topics,
            "covered_topics": covered_topics,
            "pending_topics": pending_topics,
            "percent": str(subject_percent),
            "badge_text": badge_text,
            "badge_class": badge_class,
            "bar_class": bar_class,
        })

    # ---------- Strength / Focus + Weekly Focus ----------
    strength_chapters_count = 0
    focus_chapters_count = 0
    weekly_focus_items = []

    chapter_map = {
        str(c.id): {"chapter": c.name, "subject": c.subject.name}
        for c in Chapter.objects.filter(subject_id__in=subject_ids).select_related("subject")
    }

    for cov in coverages:
        for chap_id, stats in (cov.chapter_coverage or {}).items():
            p = _to_decimal(stats.get("percent", "0.00"))
            if p > Decimal("70.00"):
                strength_chapters_count += 1
            if p < Decimal("50.00"):
                focus_chapters_count += 1
            if p < Decimal("40.00"):
                info = chapter_map.get(str(chap_id))
                if info:
                    weekly_focus_items.append({
                        "subject": info["subject"],
                        "chapter": info["chapter"],
                        "percent": str(p),
                    })

    weekly_focus_items = weekly_focus_items[:3]

    # ---------- Average Score across all assessments ----------
    tests = UserTest.objects.filter(user=request.user).select_related("subject").order_by("created_at")
    test_subject_ids = list({t.subject_id for t in tests})

    total_topics_for_test_subject = {}
    if test_subject_ids:
        tc = (
            Topic.objects
            .filter(chapter__subject_id__in=test_subject_ids)
            .values("chapter__subject_id")
            .annotate(total=Count("id"))
        )
        total_topics_for_test_subject = {row["chapter__subject_id"]: row["total"] for row in tc}

    scores = []
    for t in tests:
        total_t = total_topics_for_test_subject.get(t.subject_id, 0)
        covered_t = len(t.correct_topics or [])
        scores.append(_pct(covered_t, total_t))

    avg_score = (
        (sum(scores) / Decimal(len(scores))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if scores else Decimal("0.00")
    )

    # =====================================================
    # ✅ NEW: ANALYTICS DATA
    # =====================================================
    
    # ---------- Performance Trend (last 10 tests) ----------
    recent_tests = UserTest.objects.filter(
        user=request.user
    ).select_related("subject").order_by("created_at")[:10]
    
    trend_data = []
    trend_labels = []
    for test in recent_tests:
        total_t = total_topics_for_test_subject.get(test.subject_id, 0)
        if total_t > 0:
            score = (len(test.correct_topics or []) / total_t) * 100
            trend_data.append(round(score, 1))
            # Format date as short format
            trend_labels.append(test.created_at.strftime("%d/%m"))
    
    # Reverse to show chronological order
    trend_data = list(reversed(trend_data))
    trend_labels = list(reversed(trend_labels))
    
    # ---------- Subject Radar Data ----------
    radar_labels = []
    radar_data = []
    for s in subjects:
        radar_labels.append(s.name)
        cov = coverage_by_subject_id.get(s.id)
        radar_data.append(float(cov.subject_percent) if cov else 0)
    
    # ---------- Recent Test History (last 5) ----------
    test_history = []
    recent_tests_list = UserTest.objects.filter(
        user=request.user
    ).select_related("subject").order_by("-created_at")[:5]
    
    for test in recent_tests_list:
        total_t = total_topics_for_test_subject.get(test.subject_id, 0)
        score = round((len(test.correct_topics or []) / total_t) * 100, 1) if total_t > 0 else 0
        test_history.append({
            "subject": test.subject.name,
            "test_number": test.test_number,
            "score": score,
            "correct": len(test.correct_topics or []),
            "total": total_t,
            "date": test.created_at.strftime("%d %b %Y"),
        })
    
    # ---------- Learning Streak (consecutive days with tests) ----------
    from datetime import timedelta
    today = timezone.now().date()
    streak = 0
    check_date = today
    
    # Get all unique test dates
    test_dates = set()
    all_user_tests = UserTest.objects.filter(user=request.user).dates("created_at", "day")
    for test_date in all_user_tests:
        test_dates.add(test_date)
    
    # Count consecutive days backwards from today
    while True:
        if check_date in test_dates:
            streak += 1
            check_date -= timedelta(days=1)
        else:
            # If today has no test, check if yesterday starts the streak
            if check_date == today and (today - timedelta(days=1)) in test_dates:
                check_date = today - timedelta(days=1)
                continue
            break
    
    # ---------- Predicted Score (linear regression on trend) ----------
    predicted_score = None
    if len(trend_data) >= 3:
        # Simple linear regression
        n = len(trend_data)
        x_mean = (n - 1) / 2
        y_mean = sum(trend_data) / n
        
        numerator = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(trend_data))
        denominator = sum((i - x_mean) ** 2 for i in range(n))
        
        if denominator > 0:
            slope = numerator / denominator
            # Predict next test score
            predicted_score = round(y_mean + slope * n, 1)
            # Clamp between 0 and 100
            predicted_score = max(0, min(100, predicted_score))
    
    # ---------- Peer Comparison ----------
    peer_stats = {"above": 0, "below": 0, "total": 0, "percentile": 50}
    
    # Get peers from same grade, board, and school
    peers = Student.objects.filter(
        grade=student.grade,
        board=student.board,
        school=student.school
    ).exclude(user=request.user)
    
    peer_user_ids = list(peers.values_list("user_id", flat=True))
    peer_stats["total"] = len(peer_user_ids)
    
    if peer_user_ids:
        # Get overall coverage for peers
        peer_coverages = OverallCoverage.objects.filter(
            user_id__in=peer_user_ids
        ).values_list("overall_percent", flat=True)
        
        peer_scores = [float(s) or 0 for s in peer_coverages]
        student_score = float(overall_percent)
        
        if peer_scores:
            above_count = sum(1 for s in peer_scores if s < student_score)
            peer_stats["above"] = above_count
            peer_stats["below"] = len(peer_scores) - above_count
            
            # Calculate percentile
            if len(peer_scores) > 0:
                peer_stats["percentile"] = round((above_count / len(peer_scores)) * 100)
    
    # ---------- Topic Mastery Breakdown ----------
    mastery_stats = {
        "mastered": 0,      # 100%
        "learning": 0,      # 50-99%
        "not_started": 0   # 0%
    }
    
    for cov in coverages:
        for chap_id, stats in (cov.chapter_coverage or {}).items():
            p = _to_decimal(stats.get("percent", "0.00"))
            if p == Decimal("100.00"):
                mastery_stats["mastered"] += 1
            elif p >= Decimal("50.00"):
                mastery_stats["learning"] += 1
            else:
                mastery_stats["not_started"] += 1

    return render(
        request,
        "dashboard/student-dashboard.html",
        {
            "student": student,
            "overall_percent": str(overall_percent),
            "overall_angle": str(overall_angle),
            "strength_chapters_count": strength_chapters_count,
            "focus_chapters_count": focus_chapters_count,
            "avg_score": str(avg_score),
            "subject_cards": subject_cards,
            "weekly_focus_items": weekly_focus_items,
            # New analytics data
            "trend_data": trend_data,
            "trend_labels": trend_labels,
            "radar_labels": radar_labels,
            "radar_data": radar_data,
            "test_history": test_history,
            "learning_streak": streak,
            "predicted_score": predicted_score,
            "peer_stats": peer_stats,
            "mastery_stats": mastery_stats,
        },
    )

# ----------------------------
# Helpers (unchanged)
# ----------------------------
def _is_admin_or_teacher(user):
    return user.is_superuser or hasattr(user, "teacheradmin")

def _display_name(user):
    if hasattr(user, "teacheradmin") and user.teacheradmin.name:
        return user.teacheradmin.name
    full = user.get_full_name()
    return full if full else user.username

def _get_weak_areas(user, threshold=45.0):
    sc_qs = (
        SubjectCoverage.objects.filter(user=user)
        .select_related("subject")
        .only("subject", "chapter_coverage")
    )

    if not sc_qs.exists():
        return []

    chapter_ids = set()
    for sc in sc_qs:
        cc = sc.chapter_coverage or {}
        for k in cc.keys():
            try:
                chapter_ids.add(int(k))
            except Exception:
                pass

    chapters = Chapter.objects.filter(id__in=chapter_ids).only("id", "name")
    chap_name = {c.id: c.name for c in chapters}

    weak = []
    for sc in sc_qs:
        cc = sc.chapter_coverage or {}
        for ch_id_raw, data in cc.items():
            try:
                ch_id = int(ch_id_raw)
            except Exception:
                continue

            percent = 0.0
            if isinstance(data, dict):
                p = data.get("percent", 0)
                try:
                    percent = float(p)
                except Exception:
                    percent = 0.0

            if percent < threshold:
                chn = chap_name.get(ch_id, f"Chapter {ch_id}")
                weak.append(f"{sc.subject.name} - {chn}")

    seen = set()
    out = []
    for item in weak:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out

def _status_from_score(score):
    if score > 85:
        return "Excellent"
    if score > 60 and score < 85:
        return "Good"
    if score < 50:
        return "Poor"
    return "Good"


# ----------------------------
# Admin Dashboard (DB overall from SubjectCoverage)
# ----------------------------
@login_required
def admin_dashboard(request):
    if not _is_admin_or_teacher(request.user):
        return redirect("login")

    today = timezone.localdate()

    # Filter students based on teacher scope
    students_base = Student.objects.select_related("user").all().order_by("student_name")
    students = _filter_students_by_teacher_scope(request.user, students_base)
    
    total_students = students.count()

    # ✅ Use Decimal everywhere (no mixed types)
    DECIMAL_OUT = DecimalField(max_digits=10, decimal_places=2)

    students_with_overall = (
        students
        .select_related("user")
        .annotate(
            overall_effective=Coalesce(
                Avg("user__subjectcoverage__subject_percent", output_field=DECIMAL_OUT),
                Value(Decimal("0.00"), output_field=DECIMAL_OUT),
                output_field=DECIMAL_OUT,
            )
        )
    )

    avg_progress_dec = students_with_overall.aggregate(v=Avg("overall_effective", output_field=DECIMAL_OUT))["v"] or Decimal("0.00")
    avg_progress = float(avg_progress_dec)

    need_attention_count = students_with_overall.filter(overall_effective__lt=Decimal("50.00")).count()

    assessments_taken_today = UserTest.objects.filter(
        user__student__in=students,
        created_at__date=today
    ).count()

    # map student_id -> overall (float)
    overall_by_id = {s.id: float(s.overall_effective or Decimal("0.00")) for s in students_with_overall}

    table_rows = []
    for idx, st in enumerate(students, start=1):
        score = overall_by_id.get(st.id, 0.0)
        status = _status_from_score(score)
        weak_areas = _get_weak_areas(st.user, threshold=45.0)

        table_rows.append(
            {
                "sr": idx,
                "student": st,
                "score": score,
                "score_text": f"{score:.2f}%",
                "status": status,
                "weak_areas": weak_areas,
                "pdf_url": reverse("pdf-report", args=[st.id]) + "?download=1",
            }
        )

    recent_tests = (
        UserTest.objects.filter(user__student__in=students)
        .select_related("user", "subject", "user__student")
        .order_by("-created_at")[:5]
    )

    attention_students = []
    under_40 = (
        students_with_overall
        .filter(overall_effective__lt=Decimal("40.00"))
        .order_by("overall_effective")[:3]
    )

    for st in under_40:
        weak = _get_weak_areas(st.user, threshold=45.0)
        attention_students.append(
            {
                "student": st,
                "score": float(st.overall_effective or Decimal("0.00")),
                "weak_hint": weak[0] if weak else "Low progress",
            }
        )

    context = {
        "teacher_name": _display_name(request.user),
        "total_students": total_students,
        "avg_progress": round(avg_progress, 2),
        "need_attention_count": need_attention_count,
        "assessments_taken_today": assessments_taken_today,
        "table_rows": table_rows,
        "recent_tests": recent_tests,
        "attention_students": attention_students,
        "today": today,
    }
    return render(request, "dashboard/admin-dashboard.html", context)

# ----------------------------
# Students Needing Attention Page (overall < 40)
# ----------------------------
@login_required
def student_needing_attention(request):
    if not _is_admin_or_teacher(request.user):
        return redirect("login")

    # Get base queryset and filter by teacher scope
    students_base = Student.objects.select_related("user").all()
    students = _filter_students_by_teacher_scope(request.user, students_base)

    DECIMAL_OUT = DecimalField(max_digits=10, decimal_places=2)

    qs = (
        students
        .annotate(
            overall_effective=Coalesce(
                Avg("user__subjectcoverage__subject_percent", output_field=DECIMAL_OUT),
                Value(Decimal("0.00"), output_field=DECIMAL_OUT),
                output_field=DECIMAL_OUT,
            )
        )
        .filter(overall_effective__lt=Decimal("40.00"))
        .order_by("overall_effective", "student_name")
    )

    cards = []
    for st in qs:
        percent = float(st.overall_effective or Decimal("0.00"))
        weak = _get_weak_areas(st.user, threshold=45.0)

        cards.append({
            "name": st.student_name,
            "grade": st.grade,
            "roll": st.user.username,
            "score": percent,
            "username": st.user.username,
            "weak_topics": weak[:6],
            "reason": "Low overall progress (below 40%)",
        })

    return render(
        request,
        "student-needing-attentions.html",
        {
            "cards": cards,
            "teacher_name": _display_name(request.user),
        }
    )



# ----------------------------
# Delete Student (backend)
# ----------------------------
@login_required
def delete_student(request, student_id):
    # Only superadmin and Admin role can delete students
    if not (
        request.user.is_superuser
        or (hasattr(request.user, "teacheradmin") and request.user.teacheradmin.role == "Admin")
    ):
        return HttpResponseForbidden("Only admins can delete students.")

    if request.method != "POST":
        return HttpResponseForbidden("Invalid method")

    st = get_object_or_404(Student, id=student_id)
    
    username = st.user.username

    # delete user -> cascades to Student and related
    st.user.delete()
    messages.success(request, f"Student {username} deleted successfully.")
    return redirect("admin-dashboard")


# =====================================================
# OTHER PAGES
# =====================================================

@login_required
def system_management(request):
    return render(request, "system-management.html")



# =====================================================
# SYLLABUS STRUCTURE - HARD PERMISSIONS (ADMIN vs TEACHER)
# =====================================================

# ----------------------------
# ROLE HELPERS
# ----------------------------

def _teacheradmin(user):
    return getattr(user, "teacheradmin", None)

def _is_superadmin(user):
    return bool(user and user.is_superuser)

def _is_admin_user(user):
    ta = _teacheradmin(user)
    return bool(ta and ta.role == "Admin")

def _is_teacher_user(user):
    ta = _teacheradmin(user)
    return bool(ta and ta.role == "Teacher")

def _can_manage_all(user):
    # superadmin OR TeacherAdmin(role=Admin)
    return _is_superadmin(user) or _is_admin_user(user)

def _norm(v: str) -> str:
    return (v or "").strip().lower()

def grade_variants(v):
    """
    If teacher grade is "10th" -> ["10th", "10", "Grade 10", "Class 10"]
    If teacher grade is "10"   -> ["10", "10th", "Grade 10", "Class 10"]
    """
    def norm_text(val):
        return (val or "").strip()
    
    def grade_number(val):
        """
        "10th", "Class 10", "X" -> "10"
        "IX" -> "9"
        """
        g = (val or "").strip().upper()

        roman_map = {
            "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
            "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
            "XI": "11", "XII": "12",
        }
        if g in roman_map:
            return roman_map[g]

        m = re.search(r"\d+", g)
        return m.group(0) if m else (val or "").strip()
    
    raw = norm_text(v)
    num = grade_number(v)

    variants = set()
    if raw:
        variants.add(raw)
    if num:
        variants.add(num)
        variants.add(f"{num}th")
        variants.add(f"Grade {num}")
        variants.add(f"Class {num}")

    # remove empty
    return [x for x in variants if x]

def _teacher_allowed_subject_names(ta: TeacherAdmin):
    """
    teacheradmin.subjects example: "Math, Physics, Chemistry"
    -> returns normalized list: ["math","physics","chemistry"]
    """
    raw = ta.subjects or ""
    return [_norm(s) for s in raw.split(",") if _norm(s)]

def _teacher_has_scope_config(ta: TeacherAdmin) -> bool:
    """
    Teacher must have grade/board/batch configured; else they cannot manage syllabus.
    """
    return bool(_norm(ta.grade) and _norm(ta.board) and _norm(ta.batch))

def _teacher_can_access_subject(user, subject: Subject) -> bool:
    """
    Teacher can manage only if subject matches:
    - grade (using variants for flexible matching: 10, 10th, Grade 10, Class 10) + board + batch AND
    - subject name is allowed in teacher.subjects
    """
    ta = _teacheradmin(user)
    if not ta or ta.role != "Teacher":
        return False

    if not _teacher_has_scope_config(ta):
        return False

    # Use grade_variants for flexible matching (e.g., "10th" matches "10")
    subject_grade_norm = _norm(subject.grade)
    grade_matches = False
    for gv in grade_variants(ta.grade):
        if _norm(gv) == subject_grade_norm:
            grade_matches = True
            break
    
    if not grade_matches:
        return False
    
    # Board and batch matching (case-insensitive)
    if _norm(subject.board) != _norm(ta.board):
        return False
    if _norm(subject.batch) != _norm(ta.batch):
        return False

    allowed_names = _teacher_allowed_subject_names(ta)
    return _norm(subject.name) in allowed_names

def _require_syllabus_page_access(user):
    """
    Who can open syllabus page:
      - superadmin/admin/teacher
    """
    if _can_manage_all(user) or _is_teacher_user(user):
        return True
    return False

def _require_subject_manage_perm(user, subject: Subject):
    """
    Who can manage chapters/topics/mcqs under a subject:
      - superadmin/admin can manage all
      - teacher only if subject is allowed
    """
    if _can_manage_all(user):
        return True
    if _teacher_can_access_subject(user, subject):
        return True
    return False


# =====================================================
# TEACHER SCOPE HELPER FUNCTIONS
# =====================================================

def _get_teacher_scope_filter(teacher_user):
    """
    Returns a Q object filter for students that match the teacher's scope.
    Teacher scope is defined by: grade, board, batch
    If user is superuser or admin, returns None (no filter - access to all)
    """
    ta = _teacheradmin(teacher_user)
    
    # Superadmin and Admin have access to all students
    if _can_manage_all(teacher_user):
        return None
    
    # If not a teacher, deny access
    if not ta or ta.role != "Teacher":
        return Q(id=-1)  # Return impossible filter
    
    # Teacher must have scope configured
    if not _teacher_has_scope_config(ta):
        return Q(id=-1)  # No scope = no access
    
    # Normalize teacher scope values
    t_grade = _norm(ta.grade)
    t_board = _norm(ta.board)
    t_batch = _norm(ta.batch)
    
    # Build filter for students matching teacher's grade/board/batch
    # Using case-insensitive matching with normalized values
    grade_q = Q()
    for gv in grade_variants(ta.grade):
        grade_q |= Q(grade__iexact=gv)
    
    return grade_q & Q(board__iexact=t_board) & Q(batch__iexact=t_batch)


def _teacher_can_access_student(teacher_user, student: Student) -> bool:
    """
    Check if a teacher can access a specific student.
    Teacher can access students in their grade/board/batch scope.
    """
    # Superadmin and Admin have access to all students
    if _can_manage_all(teacher_user):
        return True
    
    ta = _teacheradmin(teacher_user)
    
    # If not a teacher, deny access
    if not ta or ta.role != "Teacher":
        return False
    
    # Teacher must have scope configured
    if not _teacher_has_scope_config(ta):
        return False
    
    # Normalize values for comparison
    t_grade = _norm(ta.grade)
    t_board = _norm(ta.board)
    t_batch = _norm(ta.batch)
    
    s_grade = _norm(student.grade)
    s_board = _norm(student.board)
    s_batch = _norm(student.batch)
    
    # Check if student matches teacher's scope
    # Use grade variants for flexible matching
    grade_matches = False
    for gv in grade_variants(ta.grade):
        if _norm(gv) == s_grade:
            grade_matches = True
            break
    
    return grade_matches and s_board == t_board and s_batch == t_batch


def _filter_students_by_teacher_scope(teacher_user, queryset):
    """
    Filter a Student queryset based on teacher's scope.
    Returns filtered queryset for teacher, or original queryset for admin/superadmin.
    """
    scope_filter = _get_teacher_scope_filter(teacher_user)
    
    if scope_filter is None:
        return queryset  # Admin/superadmin - return all
    
    return queryset.filter(scope_filter)


def _get_teacher_allowed_subjects_queryset(teacher_user):
    """
    Returns a Subject queryset that the teacher can manage.
    Based on teacher's grade/board/batch and assigned subjects.
    """
    ta = _teacheradmin(teacher_user)
    
    # Superadmin and Admin have access to all subjects
    if _can_manage_all(teacher_user):
        return Subject.objects.all()
    
    # If not a teacher, return empty
    if not ta or ta.role != "Teacher":
        return Subject.objects.none()
    
    # Teacher must have scope configured
    if not _teacher_has_scope_config(ta):
        return Subject.objects.none()
    
    # Build subject filter based on grade/board/batch
    grade_q = Q()
    for gv in grade_variants(ta.grade):
        grade_q |= Q(grade__iexact=gv)
    
    scope_q = grade_q & Q(board__iexact=_norm(ta.board)) & Q(batch__iexact=_norm(ta.batch))
    
    subjects_qs = Subject.objects.filter(scope_q)
    
    # Filter by allowed subject names if specified
    allowed_names = _teacher_allowed_subject_names(ta)
    if allowed_names:
        name_q = Q()
        for nm in allowed_names:
            name_q |= Q(name__iexact=nm)
        subjects_qs = subjects_qs.filter(name_q)
    
    return subjects_qs


# ----------------------------
# SYLLABUS PAGE
# ----------------------------
@login_required
def syllabus_management(request):
    user = request.user
    ta = _teacheradmin(user)

    if not _require_syllabus_page_access(user):
        return HttpResponseForbidden("Not allowed")

    qs = Subject.objects.prefetch_related("chapters__topics__mcqs").order_by("grade", "name")

    # ----------------------------
    # Normalizers
    # ----------------------------
    def norm_text(v):
        return (v or "").strip()

    def norm_lower(v):
        return (v or "").strip().lower()

    def norm_upper(v):
        return (v or "").strip().upper()

    def grade_number(v):
        """
        "10th", "Class 10", "X" -> "10"
        "IX" -> "9"
        """
        g = (v or "").strip().upper()

        roman_map = {
            "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
            "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
            "XI": "11", "XII": "12",
        }
        if g in roman_map:
            return roman_map[g]

        m = re.search(r"\d+", g)
        return m.group(0) if m else (v or "").strip()

    def grade_variants(v):
        """
        If teacher grade is "10th" -> ["10th", "10", "Grade 10", "Class 10"]
        If teacher grade is "10"   -> ["10", "10th", "Grade 10", "Class 10"]
        """
        raw = norm_text(v)
        num = grade_number(v)

        variants = set()
        if raw:
            variants.add(raw)
        if num:
            variants.add(num)
            variants.add(f"{num}th")
            variants.add(f"Grade {num}")
            variants.add(f"Class {num}")

        # remove empty
        return [x for x in variants if x]

    # ----------------------------
    # Determine role robustly
    # ----------------------------
    is_teacher = bool(ta and norm_lower(getattr(ta, "role", "")) == "teacher")

    if is_teacher:
        t_grade_raw = norm_text(getattr(ta, "grade", ""))
        t_board = norm_upper(getattr(ta, "board", ""))
        t_batch = norm_text(getattr(ta, "batch", ""))

        # If teacher scope is missing, show nothing
        if not t_grade_raw or not t_board or not t_batch:
            qs = qs.none()
        else:
            # Match grade using variants
            grade_q = Q()
            for gv in grade_variants(t_grade_raw):
                grade_q |= Q(grade__iexact=gv)

            # Match board/batch strictly but cleaned
            scope_q = grade_q & Q(board__iexact=t_board) & Q(batch__iexact=t_batch)

            qs = qs.filter(scope_q)

            # Filter by allowed subject names (if provided)
            allowed_names = _teacher_allowed_subject_names(ta)  # should return list of normalized names
            allowed_names = [norm_lower(x) for x in allowed_names if norm_text(x)]

            if allowed_names:
                name_q = Q()
                for nm in allowed_names:
                    name_q |= Q(name__iexact=nm)
                qs = qs.filter(name_q)
            # else: if teacher.subjects empty => allow all within grade/board/batch

    return render(
        request,
        "syllabus-management.html",
        {
            "subjects": qs,
            "can_manage_all": _can_manage_all(user),
            "is_teacher": is_teacher,
        },
    )

# ----------------------------
# SUBJECT CRUD (ONLY ADMIN/SUPERADMIN)
# ----------------------------
@login_required
@require_POST
def add_subject(request):
    if not _can_manage_all(request.user):
        return HttpResponseForbidden("Not allowed")

    Subject.objects.create(
        name=request.POST.get("name"),
        grade=request.POST.get("grade"),
        board=request.POST.get("board"),
        batch=request.POST.get("batch"),
    )
    return redirect("syllabus-management")


@login_required
@require_POST
def edit_subject(request, id):
    if not _can_manage_all(request.user):
        return HttpResponseForbidden("Not allowed")

    subject = get_object_or_404(Subject, id=id)
    subject.name = request.POST.get("name")
    subject.grade = request.POST.get("grade")
    subject.board = request.POST.get("board")
    subject.batch = request.POST.get("batch")
    subject.save()
    return redirect("syllabus-management")


@login_required
@require_POST
def delete_subject(request, id):
    if not _can_manage_all(request.user):
        return HttpResponseForbidden("Not allowed")

    get_object_or_404(Subject, id=id).delete()
    return redirect("syllabus-management")


# ----------------------------
# CHAPTER CRUD (ADMIN ALL | TEACHER ONLY IN SCOPE)
# ----------------------------
@login_required
@require_POST
def add_chapter(request):
    subject = get_object_or_404(Subject, id=request.POST.get("subject_id"))

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    Chapter.objects.create(subject=subject, name=request.POST.get("name"))
    return redirect("syllabus-management")


@login_required
@require_POST
def edit_chapter(request, id):
    chapter = get_object_or_404(Chapter, id=id)
    subject = chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    chapter.name = request.POST.get("name")
    chapter.save()
    return redirect("syllabus-management")


@login_required
@require_POST
def delete_chapter(request, id):
    chapter = get_object_or_404(Chapter, id=id)
    subject = chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    chapter.delete()
    return redirect("syllabus-management")


# ----------------------------
# TOPIC CRUD (ADMIN ALL | TEACHER ONLY IN SCOPE)
# ----------------------------
@login_required
@require_POST
def add_topic(request):
    chapter = get_object_or_404(Chapter, id=request.POST.get("chapter_id"))
    subject = chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    Topic.objects.create(chapter=chapter, name=request.POST.get("name"))
    return redirect("syllabus-management")


@login_required
@require_POST
def edit_topic(request, id):
    topic = get_object_or_404(Topic, id=id)
    subject = topic.chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    topic.name = request.POST.get("name")
    topic.save()
    return redirect("syllabus-management")


@login_required
@require_POST
def delete_topic(request, id):
    topic = get_object_or_404(Topic, id=id)
    subject = topic.chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    topic.delete()
    return redirect("syllabus-management")


# ----------------------------
# MCQ CRUD (ADMIN ALL | TEACHER ONLY IN SCOPE)
# ----------------------------
@login_required
@require_POST
def add_mcq(request):
    topic = get_object_or_404(Topic, id=request.POST.get("topic_id"))
    subject = topic.chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    Question.objects.create(
        topic=topic,
        question=request.POST.get("question"),
        option_a=request.POST.get("option_a"),
        option_b=request.POST.get("option_b"),
        option_c=request.POST.get("option_c"),
        option_d=request.POST.get("option_d") or "N/A",
        correct_answer=request.POST.get("correct_answer"),
    )
    return redirect("syllabus-management")


@login_required
@require_POST
def edit_mcq(request, id):
    mcq = get_object_or_404(Question, id=id)
    subject = mcq.topic.chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    mcq.question = request.POST.get("question")
    mcq.option_a = request.POST.get("option_a")
    mcq.option_b = request.POST.get("option_b")
    mcq.option_c = request.POST.get("option_c")
    mcq.option_d = request.POST.get("option_d") or "N/A"
    mcq.correct_answer = request.POST.get("correct_answer")
    mcq.save()
    return redirect("syllabus-management")


@login_required
@require_POST
def delete_mcq(request, id):
    mcq = get_object_or_404(Question, id=id)
    subject = mcq.topic.chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    mcq.delete()
    return redirect("syllabus-management")


# ----------------------------
# CHAPTER IMPORTANT QUESTIONS UPLOAD
# ----------------------------
@login_required
@require_POST
def upload_imp_questions(request, chapter_id):
    """
    Upload Important Questions and Solutions for a chapter.
    Files are associated with the chapter (which has subject -> grade, board, batch).
    """
    chapter = get_object_or_404(Chapter, id=chapter_id)
    subject = chapter.subject

    if not _require_subject_manage_perm(request.user, subject):
        return HttpResponseForbidden("Not allowed")

    imp_questions_file = request.FILES.get("imp_questions")
    imp_solutions_file = request.FILES.get("imp_solutions")

    # Get or create the ChapterImpQuestions record for this chapter
    imp_q, created = ChapterImpQuestions.objects.get_or_create(chapter=chapter)

    # Update files if provided (can be blank)
    if imp_questions_file:
        imp_q.imp_questions = imp_questions_file
    if imp_solutions_file:
        imp_q.imp_solutions = imp_solutions_file

    imp_q.save()

    messages.success(request, "Important Questions uploaded successfully!")
    return redirect("syllabus-management")



# -----------------------------
# Main Test Page
# -----------------------------
@login_required
def test(request):
    student = get_object_or_404(Student, user=request.user)

    # subjects only for student grade/board
    subjects = Subject.objects.filter(
        grade__iexact=student.grade.strip(),
        board__iexact=student.board.strip()
    ).order_by("name")

    # optional targeting from gap-analysis
    target_subject_id = request.GET.get("subject")
    target_chapter_id = request.GET.get("chapter")
    topics_raw = request.GET.get("topics")  # "1,2,3"
    allowed_topic_ids = []
    if topics_raw:
        allowed_topic_ids = [int(x) for x in topics_raw.split(",") if x.strip().isdigit()]

    return render(request, "test.html", {
        "subjects": subjects,
        "target_subject_id": target_subject_id,
        "target_chapter_id": target_chapter_id,
        "allowed_topic_ids": allowed_topic_ids,  # used by JS to restrict display
    })


# Lines 1941-1965 (REMOVED - duplicate of normalize_board and normalize_grade at line 1113-1131)
# def normalize_board(board: str) -> str:
#     return (board or "").strip().upper()

# def normalize_grade(grade: str) -> str:
#     """
#     Normalize grade into a comparable key.
#     Examples:
#       "9", "9th", "Class 9", " 9 " -> "9"
#       "IX" -> "9"
#     """
#     g = (grade or "").strip().upper()

#     roman_map = {
#         "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
#         "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
#         "XI": "11", "XII": "12"
#     }
#     if g in roman_map:
#         return roman_map[g]

#     m = re.search(r"\d+", g)
#     if m:
#         return m.group(0)

#     return g  # fallback


def _parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _parse_topics_csv(value: str):
    """
    Parse "1,2,3" into [1,2,3]
    """
    if not value:
        return []
    ids = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            ids.append(int(part))
        except ValueError:
            continue
    return ids


@login_required
def load_subjects(request):
    """
    Returns subjects allowed for the logged-in student's grade/board.

    ✅ Normal test flow:
      GET /test/load-subjects/
      -> returns all allowed subjects

    ✅ Gap-analysis flow (optional filters):
      GET /test/load-subjects/?subject=2&chapter=5&topics=12,13&include_filters=1
      -> returns allowed subjects (optionally narrowed to subject=2 if allowed)
      -> and returns filters {subject_id, chapter_id, allowed_topic_ids} if include_filters=1
    """
    try:
        student = Student.objects.get(user=request.user)

        student_grade_key = normalize_grade(student.grade)
        student_board_key = normalize_board(student.board)

        # Optional filters coming from gap-analysis redirection
        requested_subject_id = _parse_int(request.GET.get("subject"))
        requested_chapter_id = _parse_int(request.GET.get("chapter"))
        requested_topic_ids = _parse_topics_csv(request.GET.get("topics"))
        include_filters = request.GET.get("include_filters") in ("1", "true", "True", "yes", "YES")

        subjects = Subject.objects.all().order_by("name")

        # Match subjects by normalized grade/board (robust against messy strings)
        matched_subjects = []
        matched_subject_ids = []

        for s in subjects:
            if normalize_grade(s.grade) == student_grade_key and normalize_board(s.board) == student_board_key:
                matched_subjects.append({"id": s.id, "name": s.name})
                matched_subject_ids.append(s.id)

        # ---- Gap-analysis specific narrowing (SAFE + OPTIONAL)
        filters_payload = None

        if include_filters:
            # Only attach filters if the requested subject belongs to student's grade/board
            if requested_subject_id and requested_subject_id in matched_subject_ids:
                # If caller asked for a particular subject, we can return only that one
                matched_subjects = [x for x in matched_subjects if x["id"] == requested_subject_id]

                allowed_topic_ids = []

                # Validate topics belong to this subject (ignore invalid ones)
                if requested_topic_ids:
                    allowed_topic_ids = list(
                        Topic.objects.filter(
                            id__in=requested_topic_ids,
                            chapter__subject_id=requested_subject_id
                        ).values_list("id", flat=True)
                    )

                # Validate chapter belongs to subject, else null it
                if requested_chapter_id:
                    chapter_ok = Chapter.objects.filter(
                        id=requested_chapter_id,
                        subject_id=requested_subject_id
                    ).exists()
                    if not chapter_ok:
                        requested_chapter_id = None

                filters_payload = {
                    "subject_id": requested_subject_id,
                    "chapter_id": requested_chapter_id,
                    "allowed_topic_ids": allowed_topic_ids,  # can be [] if none/invalid
                }

            else:
                # Not allowed / invalid subject_id -> do NOT restrict anything
                filters_payload = {
                    "subject_id": None,
                    "chapter_id": None,
                    "allowed_topic_ids": [],
                }

        response = {
            "subjects": matched_subjects,
            "debug": {
                "student_raw": {"grade": student.grade, "board": student.board},
                "student_norm": {"grade": student_grade_key, "board": student_board_key},
                "total_subjects_in_db": subjects.count(),
                "matched_count": len(matched_subjects),
                "matched_subject_ids": matched_subject_ids[:20],  # just to avoid huge payload
                "first_10_subjects_norm": [
                    {"name": x.name, "grade": normalize_grade(x.grade), "board": normalize_board(x.board)}
                    for x in subjects[:10]
                ],
                "gap_filters_received": {
                    "subject": requested_subject_id,
                    "chapter": requested_chapter_id,
                    "topics": requested_topic_ids,
                    "include_filters": include_filters,
                }
            }
        }

        if include_filters:
            response["filters"] = filters_payload

        return JsonResponse(response)

    except Student.DoesNotExist:
        return JsonResponse({
            "subjects": [],
            "filters": {"subject_id": None, "chapter_id": None, "allowed_topic_ids": []},
            "debug": {"error": "Student row not found for this logged-in user"}
        })

@login_required
def load_chapters(request, subject_id):
    """
    Return chapters and topics for a subject.
    """
    subject = get_object_or_404(Subject, id=subject_id)
    chapters = subject.chapters.prefetch_related("topics").all()
    data = []
    for chap in chapters:
        data.append({
            "id": chap.id,
            "name": chap.name,
            "topics": [{"id": t.id, "name": t.name} for t in chap.topics.all()]
        })
    return JsonResponse({"chapters": data})


@login_required
def load_quiz(request, chapter_id):
    """
    Return one random question per topic in a chapter.
    """
    chapter = get_object_or_404(Chapter, id=chapter_id)
    topics = chapter.topics.all()
    quiz_data = []

    for topic in topics:
        questions = list(topic.mcqs.all())
        if questions:
            q = random.choice(questions)
            quiz_data.append({
                "topic_id": topic.id,
                "question_id": q.id,
                "question": q.question,
                "options": {
                    "A": q.option_a,
                    "B": q.option_b,
                    "C": q.option_c,
                    "D": q.option_d if q.option_d else "N/A",
                }
            })
    return JsonResponse({"quiz": quiz_data})


@login_required
def submit_quiz(request):
    """
    Validate quiz answers and return list of topics answered correctly.
    """
    if request.method == "POST":
        data = json.loads(request.body)
        answers = data.get("answers", {})
        chapter_id = data.get("chapter_id")
        correct_topics = []

        chapter = get_object_or_404(Chapter, id=chapter_id)
        for topic_id_str, answer_info in answers.items():
            topic_id = int(topic_id_str)
            question_id = answer_info.get("question_id")
            selected = answer_info.get("selected")

            question = Question.objects.filter(id=question_id, topic_id=topic_id).first()
            if question and question.correct_answer == selected:
                correct_topics.append(topic_id)

        return JsonResponse({"correct_topics": correct_topics})
    return JsonResponse({"error": "Invalid request"}, status=400)


# Lines 2175-2178 (REMOVED - duplicate of _pct at line 1139)
# def _pct(n, d):
#     if d == 0:
#         return Decimal("0.00")
#     return (Decimal(n) * Decimal("100.00") / Decimal(d)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


from .models import (
    Student,
    Subject,
    Topic,
    SubjectCoverage,
    OverallCoverage,
    UserTest,
)

# Lines 2190-2208 (REMOVED - duplicate of normalize_board and normalize_grade at line 1113)
# def normalize_board(board: str) -> str:
#     return (board or "").strip().upper()

# def normalize_grade(grade: str) -> str:
#     g = (grade or "").strip().upper()

#     roman_map = {
#         "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
#         "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
#         "XI": "11", "XII": "12",
#     }
#     if g in roman_map:
#         return roman_map[g]

#     m = re.search(r"\d+", g)
#     if m:
#         return m.group(0)

#     return g

def _pct(n, d):
    if d == 0:
        return Decimal("0.00")
    return (Decimal(n) * Decimal("100.00") / Decimal(d)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

def _to_e164_india(phone10: str) -> str:
    """
    Convert 10-digit Indian number to E.164: 9876543210 -> +919876543210
    """
    p = _normalize_phone(phone10)
    if len(p) != 10:
        return ""
    cc = getattr(settings, "WHATSAPP_DEFAULT_COUNTRY_CODE", "91")
    return f"+{cc}{p}"


def _wa_cloud_upload_media(pdf_bytes: bytes, filename: str) -> str:
    """
    Upload PDF bytes to WhatsApp Cloud API media endpoint.
    Returns media_id.
    Docs: POST /{phone-number-id}/media :contentReference[oaicite:1]{index=1}
    """
    api_version = getattr(settings, "WHATSAPP_CLOUD_API_VERSION", "v21.0")
    phone_number_id = getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    token = getattr(settings, "WHATSAPP_ACCESS_TOKEN", "")

    if not phone_number_id or not token:
        raise RuntimeError("WhatsApp Cloud config missing (PHONE_NUMBER_ID / ACCESS_TOKEN)")

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/media"

    files = {
        "file": (filename, pdf_bytes, "application/pdf"),
    }
    data = {
        "messaging_product": "whatsapp",
        "type": "application/pdf",
    }
    headers = {
        "Authorization": f"Bearer {token}",
    }

    r = requests.post(url, headers=headers, files=files, data=data, timeout=30)
    j = r.json()
    if not r.ok or "id" not in j:
        raise RuntimeError(f"Media upload failed: {j}")
    return j["id"]

def _wa_cloud_send_template_with_document(
    to_e164: str,
    media_id: str,
    filename: str,
    body_params: list[str] | None = None,
) -> None:
    """
    ✅ Production-safe:
    Sends an APPROVED template message with a DOCUMENT in the template header.

    Requirement:
    - You must create an approved WhatsApp template with HEADER = Document.
    - Template name + language come from settings.

    body_params maps to {{1}}, {{2}}, ... in template body.
    """
    api_version = getattr(settings, "WHATSAPP_CLOUD_API_VERSION", "v21.0")
    phone_number_id = getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    token = getattr(settings, "WHATSAPP_ACCESS_TOKEN", "")
    template_name = getattr(settings, "WHATSAPP_TEMPLATE_NAME", "")
    template_lang = getattr(settings, "WHATSAPP_TEMPLATE_LANGUAGE", "en_US")

    if not phone_number_id or not token:
        raise RuntimeError("WhatsApp Cloud config missing (PHONE_NUMBER_ID / ACCESS_TOKEN)")
    if not template_name:
        raise RuntimeError("WHATSAPP_TEMPLATE_NAME is not set in settings.py")

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    components = []

    # ✅ HEADER with DOCUMENT (this is what makes it template-first + PDF included)
    components.append({
        "type": "header",
        "parameters": [
            {
                "type": "document",
                "document": {
                    "id": media_id,
                    "filename": filename[:240] if filename else "report.pdf",
                }
            }
        ]
    })

    # ✅ Optional body placeholders {{1}}, {{2}}, ...
    if body_params:
        components.append({
            "type": "body",
            "parameters": [{"type": "text", "text": str(x)[:1024]} for x in body_params]
        })

    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164.replace("+", ""),  # Meta expects digits only
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": template_lang},
            "components": components
        }
    }

    r = requests.post(url, headers=headers, json=payload, timeout=30)
    j = r.json()
    if not r.ok or "messages" not in j:
        raise RuntimeError(f"Template send failed: {j}")

def _wa_cloud_send_document_freeform(to_e164: str, media_id: str, caption: str = "") -> None:
    """
    Free-form document send (works ONLY if within allowed customer service window).
    We keep this as a fallback.
    """
    api_version = getattr(settings, "WHATSAPP_CLOUD_API_VERSION", "v21.0")
    phone_number_id = getattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    token = getattr(settings, "WHATSAPP_ACCESS_TOKEN", "")

    if not phone_number_id or not token:
        raise RuntimeError("WhatsApp Cloud config missing (PHONE_NUMBER_ID / ACCESS_TOKEN)")

    url = f"https://graph.facebook.com/{api_version}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_e164.replace("+", ""),
        "type": "document",
        "document": {
            "id": media_id,
            "caption": caption[:1024] if caption else "",
        },
    }

    r = requests.post(url, headers=headers, json=payload, timeout=30)
    j = r.json()
    if not r.ok or "messages" not in j:
        raise RuntimeError(f"Freeform send failed: {j}")


def send_report_pdf_on_whatsapp(student_phone10: str, pdf_bytes: bytes, filename: str, message: str) -> None:
    """
    ✅ Template-first (production-safe)
    - Upload media
    - Try sending TEMPLATE message with document header (works even if user never messaged)
    - If template fails for any reason, fallback to free-form document send
      (only works if 24h window is open)

    Uses MOCK mode if enabled.
    """
    enabled = getattr(settings, "WHATSAPP_ENABLED", False)
    mock = getattr(settings, "WHATSAPP_MOCK_MODE", True)

    to_e164 = _to_e164_india(student_phone10)
    if not to_e164:
        raise RuntimeError("Invalid student WhatsApp number")

    if (not enabled) or mock:
        print("\n==============================")
        print("✅ WHATSAPP (MOCK MODE)")
        print("To:", to_e164)
        print("Filename:", filename)
        print("Message:", message)
        print("PDF bytes:", len(pdf_bytes))
        print("==============================\n")
        return

    # 1) Upload the PDF
    media_id = _wa_cloud_upload_media(pdf_bytes, filename)

    # 2) Template-first send (PDF included in template header)
    # Body params become {{1}}, {{2}}... in your template body
    body_params = [message]  # simplest: whole message becomes {{1}}
    try:
        _wa_cloud_send_template_with_document(
            to_e164=to_e164,
            media_id=media_id,
            filename=filename,
            body_params=body_params,
        )
        return
    except Exception as e:
        # Fallback (only works if conversation window is open)
        print("Template send failed, trying free-form fallback:", str(e))
        _wa_cloud_send_document_freeform(to_e164, media_id, caption=message)
@login_required
def submit_self_diagnostic(request):
    """
    POST JSON:
    {
      "subject_id": 12,
      "correct_topics": [1,2,3,...]
    }

    Returns JSON:
    {
      "success": True,
      "subject_name": "Physics",
      "subject_percent": "60.00",
      "overall_percent": "20.00",
      "peers_above_count": 3
    }
    """
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "Invalid request"}, status=400)

    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"success": False, "error": "Invalid JSON body"}, status=400)

    subject_id = data.get("subject_id")
    if not subject_id:
        return JsonResponse({"success": False, "error": "subject_id is required"}, status=400)

    # Accept either list or empty
    covered_topic_ids = data.get("correct_topics", [])
    try:
        covered_topic_ids = list(map(int, covered_topic_ids))
    except Exception:
        return JsonResponse({"success": False, "error": "correct_topics must be a list of integers"}, status=400)

    student = get_object_or_404(Student, user=request.user)
    subject = get_object_or_404(Subject, id=subject_id)

    # --- Safety: ensure subject belongs to student's grade/board (normalized comparison)
    student_grade_key = normalize_grade(student.grade)
    student_board_key = normalize_board(student.board)
    subject_grade_key = normalize_grade(subject.grade)
    subject_board_key = normalize_board(subject.board)

    if subject_grade_key != student_grade_key or subject_board_key != student_board_key:
        return JsonResponse(
            {
                "success": False,
                "error": "Subject not allowed for your grade/board",
                "debug": {
                    "student_raw": {"grade": student.grade, "board": student.board},
                    "subject_raw": {"grade": subject.grade, "board": subject.board},
                    "student_norm": {"grade": student_grade_key, "board": student_board_key},
                    "subject_norm": {"grade": subject_grade_key, "board": subject_board_key},
                },
            },
            status=403,
        )

    # --- Compute total topics in subject
    all_topics_qs = Topic.objects.filter(chapter__subject=subject).select_related("chapter")
    total_subject_topics = all_topics_qs.count()

    # Only count covered topics that actually belong to this subject (from THIS submission)
    valid_covered_topics = set(
        all_topics_qs.filter(id__in=covered_topic_ids).values_list("id", flat=True)
    )

    # ==========================================================
    # ✅ FIX: MERGE with existing SubjectCoverage (DON'T RESET)
    # ==========================================================
    sc, _ = SubjectCoverage.objects.get_or_create(user=request.user, subject=subject)

    existing_covered = set(map(int, sc.covered_topic_ids or []))
    merged_covered = existing_covered.union(valid_covered_topics)

    covered_count = len(merged_covered)
    subject_percent = _pct(covered_count, total_subject_topics)

    # --- Chapter breakdown based on MERGED coverage
    chapter_map = {}
    for t in all_topics_qs:
        chap_id = t.chapter_id
        if chap_id not in chapter_map:
            chapter_map[chap_id] = {"total": 0, "covered": 0}
        chapter_map[chap_id]["total"] += 1
        if t.id in merged_covered:
            chapter_map[chap_id]["covered"] += 1

    chapter_coverage = {}
    for chap_id, stats in chapter_map.items():
        chapter_coverage[str(chap_id)] = {
            "total": stats["total"],
            "covered": stats["covered"],
            "percent": str(_pct(stats["covered"], stats["total"])),
        }

    # --- Save / update SubjectCoverage snapshot (MERGED)
    sc.covered_topic_ids = sorted(list(merged_covered))
    sc.chapter_coverage = chapter_coverage
    sc.subject_percent = subject_percent
    sc.save(update_fields=["covered_topic_ids", "chapter_coverage", "subject_percent", "updated_at"])

    # --- Save attempt record (history) (keep existing behavior)
    last_test = (
        UserTest.objects.filter(user=request.user, subject=subject)
        .order_by("-test_number")
        .first()
    )
    test_number = (last_test.test_number + 1) if last_test else 1

    # Store attempt-wise correct topics (NOT merged) — keeps report logic intact
    UserTest.objects.create(
        user=request.user,
        subject=subject,
        test_number=test_number,
        correct_topics=sorted(list(valid_covered_topics)),
    )

    # --- Overall coverage for student's grade/board (equal subject weight) (UNCHANGED)
    subjects_for_grade = Subject.objects.all()
    grade_board_subjects = []
    for s in subjects_for_grade:
        if normalize_grade(s.grade) == student_grade_key and normalize_board(s.board) == student_board_key:
            grade_board_subjects.append(s)

    total_subjects = len(grade_board_subjects)

    coverage_by_subject = {
        scx.subject_id: scx.subject_percent
        for scx in SubjectCoverage.objects.filter(
            user=request.user,
            subject_id__in=[s.id for s in grade_board_subjects]
        )
    }

    total = Decimal("0.00")
    for s in grade_board_subjects:
        total += coverage_by_subject.get(s.id, Decimal("0.00"))

    overall_percent = (
        (total / Decimal(total_subjects)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total_subjects
        else Decimal("0.00")
    )

    OverallCoverage.objects.update_or_create(
        user=request.user,
        defaults={
            "grade": student.grade,
            "board": student.board,
            "overall_percent": overall_percent,
        },
    )

    # --- Peer comparison (same school + grade + board) (UNCHANGED)
    peer_users = Student.objects.filter(
        school=student.school,
        grade=student.grade,
        board=student.board,
    ).exclude(user=request.user).values_list("user_id", flat=True)

    peers_above_count = SubjectCoverage.objects.filter(
        user_id__in=list(peer_users),
        subject=subject,
        subject_percent__gt=subject_percent,
    ).count()

        # ==========================================================
    # ✅ NEW: Send the generated PDF report to student's WhatsApp
    # ==========================================================
    try:
        # student is already defined earlier in your function:
        # student = get_object_or_404(Student, user=request.user)
        phone10 = _normalize_phone(student.contact)

        if len(phone10) == 10:
            pdf_bytes, filename = _generate_pdf_bytes_for_student(student, request.user)

            wa_message = (
                f"Hi {student.student_name}, your SDS report is ready.\n"
                f"Subject: {subject.name}\n"
                f"Subject Score: {subject_percent}%\n"
                f"Overall Progress: {overall_percent}%\n"
                f"Keep learning! ✅"
            )

            send_report_pdf_on_whatsapp(
                student_phone10=phone10,
                pdf_bytes=pdf_bytes,
                filename=filename,
                message=wa_message
            )
        else:
            print("WhatsApp send skipped: invalid phone for user:", student.id, student.contact)

    except Exception as e:
        # IMPORTANT: Don't break the test submission if WhatsApp fails
        print("WhatsApp send failed:", str(e))

    return JsonResponse(
        {
            "success": True,
            "subject_name": subject.name,
            "subject_percent": str(subject_percent),
            "overall_percent": str(overall_percent),
            "peers_above_count": peers_above_count,
        }
    )



###############
#Subject Analysis
#################

# Lines 2628-2657 (REMOVED - duplicate of normalize_board, normalize_grade, _to_decimal, _pct at lines 1113-1144)
# def normalize_board(board: str) -> str:
#     return (board or "").strip().upper()


# def normalize_grade(grade: str) -> str:
#     g = (grade or "").strip().upper()
#     roman_map = {
#         "I": "1", "II": "2", "III": "3", "IV": "4", "V": "5",
#         "VI": "6", "VII": "7", "VIII": "8", "IX": "9", "X": "10",
#         "XI": "11", "XII": "12",
#     }
#     if g in roman_map:
#         return roman_map[g]
#     m = re.search(r"\d+", g)
#     return m.group(0) if m else g


# def _to_decimal(val, default="0.00"):
#     try:
#         return Decimal(str(val))
#     except Exception:
#         return Decimal(default)


# def _pct(n, d):
#     if not d:
#         return Decimal("0.00")
#     return (Decimal(n) * Decimal("100.00") / Decimal(d)).quantize(
#         Decimal("0.01"), rounding=ROUND_HALF_UP
#     )


@login_required
def subject_analysis(request):
    if not hasattr(request.user, "student"):
        return redirect("login")

    student = request.user.student
    student_grade_key = normalize_grade(student.grade)
    student_board_key = normalize_board(student.board)

    # ✅ grade/board-safe subject list (normalized)
    all_subjects = Subject.objects.all().order_by("name")
    subjects = [
        s for s in all_subjects
        if normalize_grade(s.grade) == student_grade_key
        and normalize_board(s.board) == student_board_key
    ]

    # If no subjects exist for student's grade/board
    if not subjects:
        return render(request, "subject-analysis.html", {
            "student": student,
            "subjects": [],
            "selected_subject": None,
            "summary": {"known": 0, "partial": 0, "unknown": 0},
            "chapters_data": [],
        })

    # ✅ Selected subject via query param ?subject=ID
    selected_subject_id = request.GET.get("subject")
    selected_subject = None

    if selected_subject_id:
        selected_subject = next((s for s in subjects if str(s.id) == str(selected_subject_id)), None)

    if not selected_subject:
        selected_subject = subjects[0]

    # ✅ Pull coverage snapshots for this user across grade/board subjects
    coverages = SubjectCoverage.objects.filter(user=request.user, subject__in=subjects).select_related("subject")
    coverage_by_subject_id = {c.subject_id: c for c in coverages}

    # ---------- TOP SUMMARY (all chapters across all subjects) ----------
    known_count = 0       # 100%
    partial_count = 0     # 20 < p < 60
    unknown_count = 0     # 0%

    for cov in coverages:
        for chap_id, stats in (cov.chapter_coverage or {}).items():
            p = _to_decimal(stats.get("percent", "0.00"))

            if p == Decimal("100.00"):
                known_count += 1
            elif Decimal("20.00") < p < Decimal("60.00"):
                partial_count += 1
            elif p == Decimal("0.00"):
                unknown_count += 1

    summary = {"known": known_count, "partial": partial_count, "unknown": unknown_count}

    # ---------- SELECTED SUBJECT: chapters + topics ----------
    selected_cov = coverage_by_subject_id.get(selected_subject.id)
    covered_topic_ids = set(selected_cov.covered_topic_ids) if selected_cov else set()
    chapter_coverage_map = selected_cov.chapter_coverage if selected_cov else {}

    # Fetch chapters & topics
    chapters_qs = (
        Chapter.objects
        .filter(subject=selected_subject)
        .prefetch_related("topics")
        .order_by("id")
    )

    chapters_data = []
    for chap in chapters_qs:
        # Chapter percent from saved snapshot if exists, else compute from covered topics
        chap_stats = chapter_coverage_map.get(str(chap.id)) or chapter_coverage_map.get(chap.id)

        if chap_stats:
            chap_percent = _to_decimal(chap_stats.get("percent", "0.00"))
        else:
            # fallback compute
            topics = list(chap.topics.all())
            total = len(topics)
            covered = sum(1 for t in topics if t.id in covered_topic_ids)
            chap_percent = _pct(covered, total)

        topics_list = []
        for t in chap.topics.all():
            is_mastered = t.id in covered_topic_ids
            topics_list.append({
                "id": t.id,
                "name": t.name,
                "status": "Mastered" if is_mastered else "Unknown",
            })

        chapters_data.append({
            "id": chap.id,
            "name": chap.name,
            "percent": str(chap_percent),
            "topics": topics_list,
        })

    return render(request, "subject-analysis.html", {
        "student": student,
        "subjects": subjects,
        "selected_subject": selected_subject,
        "summary": summary,
        "chapters_data": chapters_data,
    })


######################
#Gap Analysis
######################

# Line 2775 (REMOVED - duplicate of _pct at line 1139)
# def _pct(a: int, b: int) -> Decimal:
#     if b <= 0:
#         return Decimal("0.00")
#     return (Decimal(a) * Decimal("100") / Decimal(b)).quantize(
#         Decimal("0.01"),
#         rounding=ROUND_HALF_UP
#     )

@login_required
def gap_analysis(request):
    student = get_object_or_404(Student, user=request.user)

    # ✅ Normalize student values
    student_grade_key = normalize_grade(student.grade)
    student_board_key = normalize_board(student.board)

    # ✅ SAFER subject matching (handles "9th" vs "9", "CBSE " vs "CBSE", "IX" vs "9", etc.)
    all_subjects = Subject.objects.all().order_by("name")
    matched_subject_ids = [
        s.id for s in all_subjects
        if normalize_grade(s.grade) == student_grade_key and normalize_board(s.board) == student_board_key
    ]

    subjects = Subject.objects.filter(id__in=matched_subject_ids).order_by("name")

    # Prefetch chapters + topics for all subjects (fast)
    subjects = subjects.prefetch_related(
        Prefetch("chapters", queryset=Chapter.objects.prefetch_related("topics"))
    )

    # SubjectCoverage snapshots for this user
    coverage_qs = SubjectCoverage.objects.filter(user=request.user, subject__in=subjects)
    coverage_map = {sc.subject_id: sc for sc in coverage_qs}

    # ---- totals across grade/board
    all_topics = Topic.objects.filter(
        chapter__subject__in=subjects
    ).select_related("chapter", "chapter__subject")

    total_topics_all = all_topics.count()

    covered_all = set()
    for sc in coverage_qs:
        covered_all.update(map(int, sc.covered_topic_ids or []))

    unknown_topics_count = max(total_topics_all - len(covered_all), 0)

    # ---- avg coverage across subjects (equal weight, missing = 0)
    subj_percents = []
    for s in subjects:
        sc = coverage_map.get(s.id)
        subj_percents.append(sc.subject_percent if sc else Decimal("0.00"))

    avg_coverage = (
        (sum(subj_percents) / Decimal(len(subj_percents))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if subj_percents
        else Decimal("0.00")
    )

    # ---- matrix rows + weak chapters count
    matrix_rows = []
    weak_chapters_count = 0

    for subject in subjects:
        sc = coverage_map.get(subject.id)

        # if no snapshot exists yet => treat as 0 covered
        covered_ids_for_subject = set(map(int, sc.covered_topic_ids or [])) if sc else set()
        chapter_cov = sc.chapter_coverage if sc else {}

        for chap in subject.chapters.all():
            topics = list(chap.topics.all())
            total_topics = len(topics)

            # If your UI should show chapters even if they have 0 topics,
            # keep this block. If not needed, you can skip 0-topic chapters.
            # We'll keep it safe:
            chap_topic_ids = {t.id for t in topics}

            known_ids = chap_topic_ids.intersection(covered_ids_for_subject)
            known = len(known_ids)
            unknown = total_topics - known

            # percent (prefer stored snapshot)
            stored = chapter_cov.get(str(chap.id)) if isinstance(chapter_cov, dict) else None
            if stored and "percent" in stored:
                percent = Decimal(str(stored["percent"]))
            else:
                percent = _pct(known, total_topics)

            # weak chapters (<50%)
            if percent < Decimal("50.00"):
                weak_chapters_count += 1

            # Status + row class (same as your requirements)
            if percent == Decimal("100.00"):
                status = "Excellent"
                row_class = "row-excellent"
                bar_class = "bg-success"
                status_class = "status-excellent"
            elif percent >= Decimal("60.00"):
                status = "Good"
                row_class = "row-good"
                bar_class = "bg-warning"
                status_class = "status-good"
            else:
                status = "Needs Work"
                row_class = "row-work"
                bar_class = "bg-warning"
                status_class = "status-work"

            unknown_topic_names = [t.name for t in topics if t.id not in known_ids]
            unknown_topic_ids = [t.id for t in topics if t.id not in known_ids]

            matrix_rows.append({
                "subject": subject,
                "chapter": chap,
                "total_topics": total_topics,
                "known": known,
                "unknown": unknown,
                "percent": percent.quantize(Decimal("0.01")),
                "row_class": row_class,
                "bar_class": bar_class,
                "status": status,
                "status_class": status_class,
                "unknown_topic_names": unknown_topic_names,
                "unknown_topic_ids_csv": ",".join(map(str, unknown_topic_ids)),
            })

    # ---- Priority learning: weakest chapter per subject (<=20%)
    priority_cards = []
    for subject in subjects:
        sc = coverage_map.get(subject.id)
        covered_ids = set(map(int, sc.covered_topic_ids or [])) if sc else set()
        chapter_cov = sc.chapter_coverage if sc else {}

        weakest = None  # (percent, chapter, unknown_topics[])
        for chap in subject.chapters.all():
            topics = list(chap.topics.all())
            total = len(topics)
            chap_topic_ids = {t.id for t in topics}
            known = len(chap_topic_ids.intersection(covered_ids))

            stored = chapter_cov.get(str(chap.id)) if isinstance(chapter_cov, dict) else None
            if stored and "percent" in stored:
                percent = Decimal(str(stored["percent"]))
            else:
                percent = _pct(known, total)

            if percent <= Decimal("20.00"):
                unknown_topics = [t.name for t in topics if t.id not in covered_ids]
                candidate = (percent, chap, unknown_topics)
                if weakest is None or candidate[0] < weakest[0]:
                    weakest = candidate

        if weakest:
            percent, chap, unknown_topics = weakest
            unknown_topics_preview = ", ".join(unknown_topics[:8])
            priority_cards.append({
                "subject": subject.name,
                "chapter": chap.name,
                "chapter_id": chap.id,
                "subject_id": subject.id,
                "unknown_topics_preview": unknown_topics_preview,
            })

    priority_cards = priority_cards[:4]

    return render(request, "gap-analysis.html", {
        "weak_chapters_count": weak_chapters_count,
        "unknown_topics_count": unknown_topics_count,
        "avg_coverage": avg_coverage,
        "matrix_rows": matrix_rows,
        "priority_cards": priority_cards,
    })




#####################
# Pdf Report view
#####################
def _perf_label(score: float) -> str:
    if score >= 75:
        return "Excellent"
    if score >= 50:
        return "Average"
    return "Needs Improvement"


def _safe_int(v, default=0):
    try:
        return int(round(float(v)))
    except Exception:
        return default


def _compute_overall_percent(user) -> float:
    overall_obj = OverallCoverage.objects.filter(user=user).first()
    if overall_obj:
        return float(overall_obj.overall_percent)

    coverages = SubjectCoverage.objects.filter(user=user)
    percents = [float(c.subject_percent) for c in coverages]
    return (sum(percents) / len(percents)) if percents else 0.0


def _compute_previous_overall_from_tests(user) -> int:
    """
    Previous score shown in the PDF screenshot.
    We compute it as average of "previous test" across subjects (2nd latest UserTest per subject),
    based on attempted_topics (chapter coverage is syllabus; tests are diagnostics).
    If missing, returns 0.
    """
    coverages = (
        SubjectCoverage.objects
        .filter(user=user)
        .select_related("subject")
        .order_by("subject__name")
    )

    prev_scores = []
    for c in coverages:
        tests = (
            UserTest.objects
            .filter(user=user, subject=c.subject)
            .order_by("-created_at", "-test_number")
        )
        # 2nd latest
        prev_test = tests[1] if tests.count() >= 2 else None
        if not prev_test:
            continue

        # Score as % of attempted topics correctness, best-effort:
        attempted = list(getattr(prev_test, "attempted_topics", []) or [])
        correct = set(prev_test.correct_topics or [])
        if not attempted:
            continue
        total = len(attempted)
        score = (len([x for x in attempted if x in correct]) / total) * 100
        prev_scores.append(score)

    if not prev_scores:
        return 0
    return int(round(sum(prev_scores) / len(prev_scores)))


def _build_pdf_subject_sections(user):
    """
    Builds subject-wise section data from SubjectCoverage.chapter_coverage
    matching the screenshot table.
    """
    coverages = (
        SubjectCoverage.objects
        .filter(user=user)
        .select_related("subject")
        .order_by("subject__name")
    )

    subject_sections = []
    for c in coverages:
        chapter_cov = c.chapter_coverage or {}  # {chapter_id: {"covered": x, "total": y, "percent": z}}

        # load chapter names for this subject
        chapters = Chapter.objects.filter(subject=c.subject).only("id", "name")
        chapter_name_by_id = {ch.id: ch.name for ch in chapters}

        rows = []
        weak_topics = []

        sorted_items = sorted(
            chapter_cov.items(),
            key=lambda kv: chapter_name_by_id.get(int(kv[0]), "zzz")
        )

        sr = 1
        for chap_id_str, stats in sorted_items:
            try:
                chap_id = int(chap_id_str)
            except Exception:
                continue

            chap_name = chapter_name_by_id.get(chap_id, f"Chapter #{chap_id}")
            total = _safe_int(stats.get("total", 0), 0)
            covered = _safe_int(stats.get("covered", 0), 0)
            percent = _safe_int(stats.get("percent", 0), 0)

            unknown = max(0, total - covered)

            rows.append([
                str(sr),
                chap_name,
                str(total),
                str(covered),
                str(unknown),
                f"{percent}%",
            ])

            if percent < 50:
                weak_topics.append(chap_name)

            sr += 1

        subject_sections.append({
            "subject": c.subject.name.upper(),
            "rows": rows,
            "weak_topics": weak_topics,
        })

    return subject_sections


def _draw_header_footer(canvas, doc):
    """
    Draws the blue top bar + footer text (matches screenshot style).
    """
    width, height = A4

    canvas.setFillColor(colors.HexColor("#0D3B66"))
    canvas.rect(0, height - 42 * mm, width, 42 * mm, stroke=0, fill=1)

    canvas.setFillColor(colors.white)
    canvas.setFont("Helvetica-Bold", 14)
    canvas.drawCentredString(width / 2, height - 20 * mm, "RANKER'S ACADEMY")

    canvas.setFont("Helvetica", 8)
    canvas.drawCentredString(width / 2, height - 28 * mm, "Student Diagnostic System (SDS)")

    canvas.setFillColor(colors.HexColor("#9CA3AF"))
    canvas.setFont("Helvetica", 7)
    canvas.drawCentredString(width / 2, 12 * mm, "© Ranker's Academy | Student Diagnostic Report")

def _generate_pdf_bytes_for_student(student_obj: Student, target_user: User) -> tuple[bytes, str]:
    """
    Generates the same PDF as pdf_report(), but returns (pdf_bytes, filename).
    Does NOT perform permission checks (caller must ensure access).
    """
    overall_percent = _compute_overall_percent(target_user)
    overall_int = int(round(overall_percent))
    prev_overall_int = _compute_previous_overall_from_tests(target_user)
    subjects = _build_pdf_subject_sections(target_user)

    latest_test = (
        UserTest.objects
        .filter(user=target_user)
        .order_by("-created_at", "-test_number")
        .first()
    )
    test_no = latest_test.test_number if latest_test else None
    test_dt = latest_test.created_at if latest_test else None
    test_dt_str = "-"
    if test_dt:
        # Convert to Asia/Kolkata timezone for correct display
        # First make it timezone-aware as UTC (assuming stored as UTC), then convert
        kolkata_tz = ZoneInfo("Asia/Kolkata")
        utc_tz = ZoneInfo("UTC")
        if test_dt.tzinfo is None:
            # Naive datetime - treat as UTC first, then convert to local
            test_dt_aware = test_dt.replace(tzinfo=utc_tz)
        else:
            test_dt_aware = test_dt
        test_dt_str = test_dt_aware.astimezone(kolkata_tz).strftime("%d-%m-%Y %I:%M %p")

    student_info = {
        "Student Name": student_obj.student_name or (target_user.get_full_name() or target_user.username),
        "Username": target_user.username,
        "School": student_obj.school or "-",
        "Class": student_obj.grade or "-",
        "Board": student_obj.board or "-",
        "Gender": student_obj.gender or "-",
        "Test No": str(test_no) if test_no else "-",
        "Test Date": test_dt_str,
    }

    verdict = (
        "The student has shown a good understanding of core concepts. Strong performance is observed in most subjects. "
        "However, a few chapters indicate learning gaps that require focused revision. With consistent effort and guided "
        "practice, the student has strong potential to improve further."
    )
    next_steps = (
        "Revise all weak topics identified in the subject-wise analysis. Practice daily to improve accuracy and confidence. "
        "Focus on concept clarity rather than memorization. Attempt regular mock tests and seek teacher guidance for difficult chapters."
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=50 * mm,
        bottomMargin=18 * mm
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=12,
        textColor=colors.HexColor("#0D3B66"),
        alignment=1,
        spaceAfter=10,
    )
    h_style = ParagraphStyle(
        "H",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        textColor=colors.HexColor("#0D3B66"),
        spaceBefore=8,
        spaceAfter=6,
    )
    small_style = ParagraphStyle(
        "Small",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#111827"),
    )
    box_text_style = ParagraphStyle(
        "BoxText",
        parent=small_style,
        fontSize=8,
        leading=12,
    )

    story = []
    story.append(Paragraph("Student Self-Diagnostic Test Report", title_style))
    story.append(Spacer(1, 6))

    info_data = [
        [f"Student Name: {student_info['Student Name']}", f"Username: {student_info['Username']}"],
        [f"School: {student_info['School']}", f"Class: {student_info['Class']}"],
        [f"Board: {student_info['Board']}", f"Gender: {student_info['Gender']}"],
        [f"Test No: {student_info['Test No']}", f"Test Date: {student_info['Test Date']}"],
    ]
    info_table = Table(info_data, colWidths=[85 * mm, 85 * mm])
    info_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6E6FF")),
        ("INNERGRID", (0, 0), (-1, -1), 0.0, colors.white),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 12))

    story.append(Paragraph("Performance Summary", h_style))
    story.append(Spacer(1, 4))

    perf_table = Table(
        [[f"Total Score: {overall_int}%", f"Previous Score: {prev_overall_int}%"]],
        colWidths=[85 * mm, 85 * mm]
    )
    perf_table.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#D1D5DB")),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(perf_table)
    story.append(Spacer(1, 10))

    story.append(Paragraph("SUBJECT WISE REPORT", h_style))
    story.append(Spacer(1, 6))

    for idx, sec in enumerate(subjects):
        story.append(Spacer(1, 6))
        story.append(Paragraph(sec["subject"], ParagraphStyle(
            "Subj",
            parent=h_style,
            fontSize=9,
            textColor=colors.HexColor("#0D3B66"),
            spaceBefore=6,
            spaceAfter=6,
        )))

        table_data = [["Sr No", "Chapter", "Total", "Complete", "Unknown", "Coverage"]] + sec["rows"]

        t = Table(table_data, colWidths=[12 * mm, 65 * mm, 18 * mm, 22 * mm, 22 * mm, 20 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0D3B66")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8),

            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 8),

            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))

        story.append(Paragraph("<b>Weak Topics</b>", small_style))
        if sec["weak_topics"]:
            for i, w in enumerate(sec["weak_topics"], start=1):
                story.append(Paragraph(f"{i}. {w}", box_text_style))
        else:
            story.append(Paragraph("No weak topics.", box_text_style))

        if idx < len(subjects) - 1 and (idx + 1) % 2 == 0:
            story.append(PageBreak())

    story.append(Spacer(1, 10))
    story.append(Paragraph("FINAL OVERALL REPORT SUMMARY", h_style))
    story.append(Spacer(1, 6))

    summary_box = Table(
        [[Paragraph(
            f"<b>Overall Performance Summary:</b><br/>{verdict}<br/><br/><b>What the Student Should Do Next:</b><br/>{next_steps}",
            box_text_style
        )]],
        colWidths=[170 * mm]
    )
    summary_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6E6FF")),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(summary_box)

    doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)

    pdf_bytes = buffer.getvalue()
    buffer.close()

    filename = f"student_diagnostic_report_{target_user.username}.pdf"
    return pdf_bytes, filename


@login_required
def pdf_report(request, student_id: int):
    """
    ✅ Backend PDF generator: prints/downloads exactly like screenshot.
    - Print: inline
    - Export: attachment

    ✅ NEW:
    - Adds Test No and Test Date in student info box
      Test No = latest attempted test_number
      Test Date = latest attempted created_at (localtime)

    ✅ NEW (WhatsApp):
    - If request has ?send_whatsapp=1 then it will send the generated PDF
      to the student's registered WhatsApp number (student.contact) along with a message.
      (Uses your existing send_report_pdf_on_whapp helper.)

    ✅ Teacher Access Control:
    - Teachers can only access reports for students in their grade/board/batch scope
    """
    user = request.user

    # Check if user is admin/teacher/superadmin
    is_admin_or_teacher = _is_admin_or_teacher(user)
    
    # If not admin/teacher, must be the student themselves
    if not is_admin_or_teacher:
        if not hasattr(user, "student") or user.student.id != student_id:
            return HttpResponseForbidden("Not allowed.")
        # Student can only view their own report
        student_obj = user.student
        target_user = student_obj.user
    else:
        # For admin/teacher, check if they can access this specific student
        student_obj = get_object_or_404(Student, id=student_id)
        
        # If teacher (not admin/superadmin), verify student is in their scope
        if not _can_manage_all(user):
            if not _teacher_can_access_student(user, student_obj):
                return HttpResponseForbidden("You can only access reports for students in your assigned grade/board/batch.")
        
        target_user = student_obj.user

    overall_percent = _compute_overall_percent(target_user)
    overall_int = int(round(overall_percent))
    prev_overall_int = _compute_previous_overall_from_tests(target_user)

    subjects = _build_pdf_subject_sections(target_user)

    # ✅ latest attempted test for this student (for Test No / Test Date)
    latest_test = (
        UserTest.objects
        .filter(user=target_user)
        .order_by("-created_at", "-test_number")
        .first()
    )

    test_no = latest_test.test_number if latest_test else None
    test_dt = latest_test.created_at if latest_test else None
    test_dt_str = "-"
    if test_dt:
        # Convert to Asia/Kolkata timezone for correct display
        # First make it timezone-aware as UTC (assuming stored as UTC), then convert
        kolkata_tz = ZoneInfo("Asia/Kolkata")
        utc_tz = ZoneInfo("UTC")
        if test_dt.tzinfo is None:
            # Naive datetime - treat as UTC first, then convert to local
            test_dt_aware = test_dt.replace(tzinfo=utc_tz)
        else:
            test_dt_aware = test_dt
        test_dt_str = test_dt_aware.astimezone(kolkata_tz).strftime("%d-%m-%Y %I:%M %p")

    student_info = {
        "Student Name": student_obj.student_name or (target_user.get_full_name() or target_user.username),
        "Username": target_user.username,
        "School": student_obj.school or "-",
        "Class": student_obj.grade or "-",
        "Board": student_obj.board or "-",
        "Gender": student_obj.gender or "-",
        "Test No": str(test_no) if test_no else "-",
        "Test Date": test_dt_str,
    }

    verdict = (
        "The student has shown a good understanding of core concepts. Strong performance is observed in most subjects. "
        "However, a few chapters indicate learning gaps that require focused revision. With consistent effort and guided "
        "practice, the student has strong potential to improve further."
    )
    next_steps = (
        "Revise all weak topics identified in the subject-wise analysis. Practice daily to improve accuracy and confidence. "
        "Focus on concept clarity rather than memorization. Attempt regular mock tests and seek teacher guidance for difficult chapters."
    )

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=50 * mm,
        bottomMargin=18 * mm
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=12,
        textColor=colors.HexColor("#0D3B66"),
        alignment=1,
        spaceAfter=10,
    )
    h_style = ParagraphStyle(
        "H",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        textColor=colors.HexColor("#0D3B66"),
        spaceBefore=8,
        spaceAfter=6,
    )
    small_style = ParagraphStyle(
        "Small",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#111827"),
    )
    box_text_style = ParagraphStyle(
        "BoxText",
        parent=small_style,
        fontSize=8,
        leading=12,
    )

    story = []
    story.append(Paragraph("Student Self-Diagnostic Test Report", title_style))
    story.append(Spacer(1, 6))

    # Student info box includes Test No and Test Date
    info_data = [
        [f"Student Name: {student_info['Student Name']}", f"Username: {student_info['Username']}"],
        [f"School: {student_info['School']}", f"Class: {student_info['Class']}"],
        [f"Board: {student_info['Board']}", f"Gender: {student_info['Gender']}"],
        [f"Test No: {student_info['Test No']}", f"Test Date: {student_info['Test Date']}"],
    ]
    info_table = Table(info_data, colWidths=[85 * mm, 85 * mm])
    info_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6E6FF")),
        ("INNERGRID", (0, 0), (-1, -1), 0.0, colors.white),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 12))

    story.append(Paragraph("Performance Summary", h_style))
    story.append(Spacer(1, 4))

    perf_table = Table(
        [[f"Total Score: {overall_int}%", f"Previous Score: {prev_overall_int}%"]],
        colWidths=[85 * mm, 85 * mm]
    )
    perf_table.setStyle(TableStyle([
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#D1D5DB")),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(perf_table)
    story.append(Spacer(1, 10))

    story.append(Paragraph("SUBJECT WISE REPORT", h_style))
    story.append(Spacer(1, 6))

    for idx, sec in enumerate(subjects):
        story.append(Spacer(1, 6))
        story.append(Paragraph(sec["subject"], ParagraphStyle(
            "Subj",
            parent=h_style,
            fontSize=9,
            textColor=colors.HexColor("#0D3B66"),
            spaceBefore=6,
            spaceAfter=6,
        )))

        table_data = [["Sr No", "Chapter", "Total", "Complete", "Unknown", "Coverage"]] + sec["rows"]

        t = Table(table_data, colWidths=[12 * mm, 65 * mm, 18 * mm, 22 * mm, 22 * mm, 20 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0D3B66")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, 0), 8),

            ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
            ("FONTSIZE", (0, 1), (-1, -1), 8),

            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(t)
        story.append(Spacer(1, 8))

        story.append(Paragraph("<b>Weak Topics</b>", small_style))
        if sec["weak_topics"]:
            for i, w in enumerate(sec["weak_topics"], start=1):
                story.append(Paragraph(f"{i}. {w}", box_text_style))
        else:
            story.append(Paragraph("No weak topics.", box_text_style))

        if idx < len(subjects) - 1 and (idx + 1) % 2 == 0:
            story.append(PageBreak())

    story.append(Spacer(1, 10))
    story.append(Paragraph("FINAL OVERALL REPORT SUMMARY", h_style))
    story.append(Spacer(1, 6))

    summary_box = Table(
        [[Paragraph(
            f"<b>Overall Performance Summary:</b><br/>{verdict}<br/><br/><b>What the Student Should Do Next:</b><br/>{next_steps}",
            box_text_style
        )]],
        colWidths=[170 * mm]
    )
    summary_box.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF6FF")),
        ("BOX", (0, 0), (-1, -1), 0.25, colors.HexColor("#D6E6FF")),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(summary_box)

    doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)

    pdf_bytes = buffer.getvalue()
    buffer.close()

    # ==========================================================
    # ✅ NEW: Optional WhatsApp send trigger (no UI change)
    # Call: /pdf-report/<id>/?send_whatsapp=1
    # ==========================================================
    send_whatsapp = request.GET.get("send_whatsapp", "0") == "1"
    if send_whatsapp:
        try:
            phone10 = _normalize_phone(student_obj.contact)
            if len(phone10) == 10:
                wa_message = (
                    f"Hi {student_info['Student Name']}, your SDS PDF report is ready ✅\n"
                    f"Total Score: {overall_int}%\n"
                    f"Test No: {student_info['Test No']} | Test Date: {student_info['Test Date']}\n"
                    f"Please check the attached report and focus on weak topics."
                )

                filename_for_wa = f"student_diagnostic_report_{target_user.username}.pdf"

                send_report_pdf_on_whatsapp(
                    student_phone10=phone10,
                    pdf_bytes=pdf_bytes,
                    filename=filename_for_wa,
                    message=wa_message
                )
            else:
                print("WhatsApp send skipped: invalid student phone:", student_obj.id, student_obj.contact)
        except Exception as e:
            # don't break PDF response if WhatsApp fails
            print("WhatsApp send failed:", str(e))

    download = request.GET.get("download", "0") == "1"
    filename = f"student_diagnostic_report_{target_user.username}.pdf"
    disposition = "attachment" if download else "inline"

    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    return resp



# Lines 3574-3579 (REMOVED - duplicate of _perf_label at line 2957)
# def _perf_label(score):
#     if score >= 75:
#         return "Excellent"
#     if score >= 50:
#         return "Average"
#     return "Needs Improvement"


@login_required
def report(request):
    user = request.user

    student_obj = Student.objects.filter(user=user).first()

    coverages = (
        SubjectCoverage.objects
        .filter(user=user)
        .select_related("subject")
        .order_by("subject__name")
    )

    overall_obj = OverallCoverage.objects.filter(user=user).first()
    if overall_obj:
        overall_percent = float(overall_obj.overall_percent)
    else:
        percents = [float(c.subject_percent) for c in coverages]
        overall_percent = (sum(percents) / len(percents)) if percents else 0.0

    overall_percent_int = int(round(overall_percent))

    subject_percents = [float(c.subject_percent) for c in coverages]
    top_count = sum(1 for p in subject_percents if p > 85)
    good_count = sum(1 for p in subject_percents if (p > 60 and p < 85))
    focus_count = sum(1 for p in subject_percents if p < 60)

    subject_ids = [c.subject_id for c in coverages]

    # Fetch topics + chapter + subject in one go
    topics = (
        Topic.objects
        .filter(chapter__subject_id__in=subject_ids)
        .select_related("chapter", "chapter__subject")
    )

    # Map: subject_id -> list of Topic objects
    topics_by_subject = {}
    for t in topics:
        sid = t.chapter.subject_id
        topics_by_subject.setdefault(sid, []).append(t)

    # Total topics per subject for latest coverage %
    total_topics_map = {}
    for t in topics:
        sid = t.chapter.subject_id
        total_topics_map[sid] = total_topics_map.get(sid, 0) + 1

    # Question count per topic (for PDF "Total")
    q_counts = (
        Question.objects
        .filter(topic_id__in=[t.id for t in topics])
        .values("topic_id")
        .annotate(total=Count("id"))
    )
    question_count_by_topic = {x["topic_id"]: x["total"] for x in q_counts}

    # Latest score per subject from latest UserTest.correct_topics
    latest_score_map = {}
    latest_correct_map = {}  # subject_id -> set(correct_topic_ids)
    latest_attempted_map = {}  # subject_id -> set(attempted_topic_ids) (if exists)

    for c in coverages:
        latest_test = (
            UserTest.objects
            .filter(user=user, subject=c.subject)
            .order_by("-created_at", "-test_number")
            .first()
        )

        total_topics = total_topics_map.get(c.subject_id, 0)
        if not latest_test or total_topics == 0:
            latest_score_map[c.subject_id] = 0
            latest_correct_map[c.subject_id] = set()
            latest_attempted_map[c.subject_id] = set()
        else:
            correct_ids = set(latest_test.correct_topics or [])
            latest_correct_map[c.subject_id] = correct_ids

            # OPTIONAL: if you add attempted_topics in the model (recommended)
            attempted_ids = set(getattr(latest_test, "attempted_topics", []) or [])
            latest_attempted_map[c.subject_id] = attempted_ids

            latest_score_map[c.subject_id] = int(round((len(correct_ids) / total_topics) * 100))

    labels = [c.subject.name for c in coverages]
    current_progress = [int(round(float(c.subject_percent))) for c in coverages]
    latest_scores = [latest_score_map.get(c.subject_id, 0) for c in coverages]
    remaining = [max(0, 100 - p) for p in current_progress]

    chart_payload = {
        "labels": labels,
        "current_progress": current_progress,
        "latest_scores": latest_scores,
        "remaining": remaining,
    }

    # Recommendations (same as earlier backend logic)
    focus_recs = []
    strength_recs = []

    for c in coverages:
        percent = float(c.subject_percent)
        covered_ids = set(c.covered_topic_ids or [])
        subject_topics = topics_by_subject.get(c.subject_id, [])

        if percent < 50:
            remaining_topics = [t for t in subject_topics if t.id not in covered_ids]
            focus_recs.append({
                "subject": c.subject.name,
                "percent": int(round(percent)),
                "topics": [f"{t.chapter.name} → {t.name}" for t in remaining_topics],
            })

        if percent > 85:
            covered_topics = [t for t in subject_topics if t.id in covered_ids]
            strength_recs.append({
                "subject": c.subject.name,
                "percent": int(round(percent)),
                "topics": [f"{t.chapter.name} → {t.name}" for t in covered_topics],
            })

    # ✅ PDF payload in screenshot-like format
    pdf_subjects = []
    for c in coverages:
        sid = c.subject_id
        covered_ids = set(c.covered_topic_ids or [])
        correct_ids = latest_correct_map.get(sid, set())
        attempted_ids = latest_attempted_map.get(sid, set())

        rows = []
        weak_list = []
        not_attempted_list = []

        for t in topics_by_subject.get(sid, []):
            total_q = question_count_by_topic.get(t.id, 0)

            # --- Weak vs Not Attempted logic ---
            # If you have attempted_topics: Not Attempted = not attempted
            # Otherwise fallback: Not Attempted = not covered (best effort)
            has_attempted_tracking = len(attempted_ids) > 0

            if has_attempted_tracking:
                if t.id not in attempted_ids:
                    status = "Not Attempted"
                    correct_q = 0
                    accuracy = "NA" if total_q == 0 else "0%"
                    not_attempted_list.append(f"{t.chapter.name} → {t.name}")
                else:
                    # attempted
                    if t.id in correct_ids:
                        status = "Strong"
                        correct_q = total_q
                        accuracy = "100%" if total_q > 0 else "NA"
                    else:
                        status = "Weak"
                        correct_q = 0
                        accuracy = "0%" if total_q > 0 else "NA"
                        weak_list.append(f"{t.chapter.name} → {t.name}")
            else:
                # fallback without attempted tracking
                if t.id in covered_ids:
                    status = "Strong"
                    correct_q = total_q
                    accuracy = "100%" if total_q > 0 else "NA"
                else:
                    status = "Not Attempted"
                    correct_q = 0
                    accuracy = "NA" if total_q == 0 else "0%"
                    not_attempted_list.append(f"{t.chapter.name} → {t.name}")

            # Include only Weak/Not Attempted rows in table (like your sample PDF)
            if status in ("Weak", "Not Attempted"):
                rows.append([
                    t.chapter.name,          # Topic column (chapter)
                    t.name,                  # Sub-topic column (topic)
                    total_q,
                    correct_q,
                    accuracy,
                    status
                ])

        pdf_subjects.append({
            "name": c.subject.name,
            "rows": rows,
            "weak": weak_list,
            "not_attempted": not_attempted_list,
        })

    pdf_payload = {
        "academy": "Rankers Academy",
        "title": "Student Diagnostic Report",
        "student": {
            "name": student_obj.student_name if student_obj else user.get_full_name() or user.username,
            "exam": "Foundation Test",
            "age": "",
            "testDate": "",
            "class": student_obj.grade if student_obj else "",
            "rollNumber": "",
            "gender": student_obj.gender if student_obj else "",
        },
        "overall": {
            "score": round(overall_percent, 2),
            "level": _perf_label(overall_percent),
        },
        "subjects": pdf_subjects,
        "verdict": "The student shows partial syllabus coverage. Focused improvement in weak and not attempted areas is recommended to enhance performance.",
        "footer": "Generated by Rankers Academy | Personalized Learning Diagnostics",
    }

    context = {
        "overall_percent": overall_percent_int,
        "top_count": top_count,
        "good_count": good_count,
        "focus_count": focus_count,
        "chart_payload": chart_payload,
        "focus_recs": focus_recs,
        "strength_recs": strength_recs,
        "pdf_payload": pdf_payload,
    }
    return render(request, "report.html", context)

def ssc_state(request):
    # Fetch subjects for 10th Grade State Board
    subjects = Subject.objects.filter(
        grade__icontains='10',
        board__icontains='State'
    ).prefetch_related('chapters').order_by('name')
    
    study_material = {}
    for subject in subjects:
        chapters_data = []
        for chapter in subject.chapters.all():
            imp_q = ChapterImpQuestions.objects.filter(chapter=chapter).first()
            chapters_data.append({
                'id': chapter.id,
                'name': chapter.name,
                'imp_questions_url': imp_q.imp_questions.url if imp_q and imp_q.imp_questions else None,
                'imp_solutions_url': imp_q.imp_solutions.url if imp_q and imp_q.imp_solutions else None,
            })
        study_material[subject.name] = chapters_data
    
    return render(request, '10th_state.html', {'study_material': study_material})

def ssc_cbse(request):
    # Fetch subjects for 10th Grade CBSE Board
    subjects = Subject.objects.filter(
        grade__icontains='10',
        board__icontains='CBSE'
    ).prefetch_related('chapters').order_by('name')
    
    study_material = {}
    for subject in subjects:
        chapters_data = []
        for chapter in subject.chapters.all():
            imp_q = ChapterImpQuestions.objects.filter(chapter=chapter).first()
            chapters_data.append({
                'id': chapter.id,
                'name': chapter.name,
                'imp_questions_url': imp_q.imp_questions.url if imp_q and imp_q.imp_questions else None,
                'imp_solutions_url': imp_q.imp_solutions.url if imp_q and imp_q.imp_solutions else None,
            })
        study_material[subject.name] = chapters_data
    
    return render(request, '10th_cbse.html', {'study_material': study_material})

def hsc_state(request):
    # Fetch subjects for 12th Grade State Board
    subjects = Subject.objects.filter(
        grade__icontains='12',
        board__icontains='State'
    ).prefetch_related('chapters').order_by('name')
    
    study_material = {}
    for subject in subjects:
        chapters_data = []
        for chapter in subject.chapters.all():
            imp_q = ChapterImpQuestions.objects.filter(chapter=chapter).first()
            chapters_data.append({
                'id': chapter.id,
                'name': chapter.name,
                'imp_questions_url': imp_q.imp_questions.url if imp_q and imp_q.imp_questions else None,
                'imp_solutions_url': imp_q.imp_solutions.url if imp_q and imp_q.imp_solutions else None,
            })
        study_material[subject.name] = chapters_data
    
    return render(request, '12th_state.html', {'study_material': study_material})

def hsc_cbse(request):
    # Fetch subjects for 12th Grade CBSE Board
    subjects = Subject.objects.filter(
        grade__icontains='12',
        board__icontains='CBSE'
    ).prefetch_related('chapters').order_by('name')
    
    study_material = {}
    for subject in subjects:
        chapters_data = []
        for chapter in subject.chapters.all():
            imp_q = ChapterImpQuestions.objects.filter(chapter=chapter).first()
            chapters_data.append({
                'id': chapter.id,
                'name': chapter.name,
                'imp_questions_url': imp_q.imp_questions.url if imp_q and imp_q.imp_questions else None,
                'imp_solutions_url': imp_q.imp_solutions.url if imp_q and imp_q.imp_solutions else None,
            })
        study_material[subject.name] = chapters_data
    
    return render(request, '12th_cbse.html', {'study_material': study_material})




#######################################
#######################################

# You can expand these lists anytime based on what you store in Student.board
STATE_ALIASES = {
    "STATE", "STATE BOARD", "STATEBOARD", "SSC", "MSBSHSE", "MAHARASHTRA", "MAHARASHTRA BOARD",
}
CBSE_ALIASES = {
    "CBSE", "CENTRAL BOARD OF SECONDARY EDUCATION",
}

def _normalize_grade(raw: str) -> str:
    """
    Accepts: "10", "10th", "10 TH", "X", "12", "12th", "XII" ...
    Returns: "10" or "12" or "" if unknown
    """
    if raw is None:
        return ""
    g = str(raw).strip().lower().replace(" ", "")

    if g in {"10", "10th", "tenth", "x"}:
        return "10"
    if g in {"12", "12th", "twelfth", "xii"}:
        return "12"

    # fallback: keep only digits if present
    digits = "".join(ch for ch in g if ch.isdigit())
    if digits in {"10", "12"}:
        return digits

    return ""

def _normalize_board(raw: str) -> str:
    """
    Accepts: "State Board", "SSC", "Maharashtra Board", "CBSE", etc.
    Returns: "STATE" or "CBSE" or "" if unknown
    """
    if raw is None:
        return ""
    b = str(raw).strip().upper()
    b_compact = b.replace(".", "").replace("-", " ").replace("_", " ")
    b_compact = " ".join(b_compact.split())  # collapse spaces

    # try direct contains checks first (more forgiving)
    if "CBSE" in b_compact:
        return "CBSE"
    if "STATE" in b_compact or "SSC" in b_compact or "MAHARASHTRA" in b_compact or "MSBSHSE" in b_compact:
        return "STATE"

    # exact match fallback
    if b_compact in CBSE_ALIASES:
        return "CBSE"
    if b_compact in STATE_ALIASES:
        return "STATE"

    return ""

@login_required
def study_material_redirect(request):
    """
    Renders correct study matrix page based on logged-in Student.grade and Student.board.
    Fetches study material data including subjects, chapters, and imp questions/solutions.
    """
    user = request.user

    # user.student exists? (your Student model uses OneToOneField(User))
    student = getattr(user, "student", None)
    if not student:
        raise Http404("Student profile not found for this user.")

    grade = _normalize_grade(student.grade)
    board = _normalize_board(student.board)

    if not grade or not board:
        raise Http404("Student grade/board not configured correctly.")

    template_map = {
        ("10", "STATE"): "10th_state.html",
        ("10", "CBSE"): "10th_cbse.html",
        ("12", "STATE"): "12th_state.html",
        ("12", "CBSE"): "12th_cbse.html",
    }

    template_name = template_map.get((grade, board))
    if not template_name:
        raise Http404("No study materials available for this grade/board combination.")

    # Fetch study material data based on grade and board
    subjects = Subject.objects.filter(
        grade__icontains=grade,
        board__icontains=board
    ).prefetch_related('chapters').order_by('name')
    
    study_material = {}
    for subject in subjects:
        chapters_data = []
        for chapter in subject.chapters.all():
            imp_q = ChapterImpQuestions.objects.filter(chapter=chapter).first()
            chapters_data.append({
                'id': chapter.id,
                'name': chapter.name,
                'imp_questions_url': imp_q.imp_questions.url if imp_q and imp_q.imp_questions else None,
                'imp_solutions_url': imp_q.imp_solutions.url if imp_q and imp_q.imp_solutions else None,
            })
        study_material[subject.name] = chapters_data

    return render(request, template_name, {
        "student": student, 
        "grade": grade, 
        "board": board,
        "study_material": study_material
    })


# =====================================================
# API: Student Progress/Coverage Stats
# =====================================================
@login_required
def api_student_progress(request):
    """
    API endpoint to get student progress/coverage stats.
    Returns JSON with overall percentage and per-subject coverage.
    """
    from django.http import JsonResponse
    from .models import SubjectCoverage, OverallCoverage, Subject, Chapter, Topic
    
    user = request.user
    
    # Get overall coverage
    overall = OverallCoverage.objects.filter(user=user).first()
    overall_percent = float(overall.overall_percent) if overall else 0.0
    
    # Get grade and board from overall or student
    grade = overall.grade if overall else ""
    board = overall.board if overall else ""
    
    # Get subject-level coverage
    subject_coverages = SubjectCoverage.objects.filter(user=user).select_related('subject')
    
    subjects_data = []
    for sc in subject_coverages:
        subject = sc.subject
        
        # Get chapter details
        chapters = Chapter.objects.filter(subject=subject).prefetch_related('topics')
        chapter_details = []
        
        for chapter in chapters:
            topics = chapter.topics.all()
            total_topics = topics.count()
            
            # Get coverage for this chapter from chapter_coverage JSON
            chapter_cov = sc.chapter_coverage.get(str(chapter.id), {})
            covered_topics = chapter_cov.get('covered', 0)
            chapter_percent = chapter_cov.get('percent', 0)
            
            chapter_details.append({
                'id': chapter.id,
                'name': chapter.name,
                'total_topics': total_topics,
                'covered_topics': covered_topics,
                'percent': float(chapter_percent)
            })
        
        subjects_data.append({
            'id': subject.id,
            'name': subject.name,
            'grade': subject.grade,
            'board': subject.board,
            'percent': float(sc.subject_percent),
            'chapters': chapter_details
        })
    
    # Get test history
    from .models import UserTest
    tests = UserTest.objects.filter(user=user).select_related('subject').order_by('-created_at')[:10]
    
    test_history = []
    for test in tests:
        test_history.append({
            'id': test.id,
            'subject': test.subject.name,
            'test_number': test.test_number,
            'correct_count': len(test.correct_topics),
            'attempted_count': len(test.attempted_topics),
            'created_at': test.created_at.isoformat()
        })
    
    return JsonResponse({
        'success': True,
        'data': {
            'overall_percent': overall_percent,
            'grade': grade,
            'board': board,
            'subjects': subjects_data,
            'test_history': test_history
        }
    })

##########################