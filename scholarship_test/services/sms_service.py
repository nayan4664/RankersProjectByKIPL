"""
SMS Service for Scholarship Test Module

Handles SMS sending for scholarship results.
Currently implements dummy SMS (logs to console) for development.
Can be easily extended to use MSG91 or any other SMS provider.
"""

import logging
from django.conf import settings

logger = logging.getLogger(__name__)


def send_scholarship_result_sms(phone_number: str, student_name: str, score: int, 
                                 total_questions: int, scholarship_percentage: int):
    """
    Send scholarship result SMS to the student.
    
    This is a wrapper function that calls the appropriate SMS provider.
    Currently implements dummy SMS for development.
    
    To integrate with MSG91:
    1. Create a template in MSG91 DLT console for scholarship results
    2. Update this function to use MSG91 API
    3. Configure the template ID in settings.py
    
    Args:
        phone_number: Student's phone number (10 digits)
        student_name: Student's name
        score: Number of correct answers
        total_questions: Total number of questions in the test
        scholarship_percentage: Scholarship percentage awarded
    
    Returns:
        tuple: (success: bool, message: str)
    """
    # Normalize phone number
    phone = phone_number.replace('+91', '').replace(' ', '').replace('-', '')
    if len(phone) > 10:
        phone = phone[-10:]
    
    # Prepare SMS message
    message = (
        f"Dear {student_name}, "
        f"Congratulations! You have completed RTSE-2026. "
        f"Your Score: {score}/{total_questions}. "
        f"Scholarship Awarded: {scholarship_percentage}%. "
        f"Contact Ranker's Academy to claim your scholarship. "
        f"Thank you!"
    )
    
    # Call the actual SMS sending function
    return _send_sms(phone, message)


def _send_sms(phone_number: str, message: str):
    """
    Internal function to send SMS.
    
    Currently implements dummy SMS for development.
    Replace this function with actual SMS provider integration.
    
    To integrate with MSG91:
    ```python
    import requests
    
    url = "https://api.msg91.com/api/v2/sendsms"
    
    payload = {
        "sender": "RANKER",
        "route": "4",
        "country": "91",
        "sms": [
            {
                "message": message,
                "to": [phone_number]
            }
        ]
    }
    
    headers = {
        "authkey": settings.MSG91_AUTH_KEY,
        "Content-Type": "application/json"
    }
    
    response = requests.post(url, json=payload, headers=headers)
    return response.json()
    ```
    
    Args:
        phone_number: 10-digit phone number
        message: SMS message content
    
    Returns:
        tuple: (success: bool, message: str)
    """
    # DUMMY SMS IMPLEMENTATION
    # In production, replace this with actual SMS API call
    
    logger.info("=" * 60)
    logger.info("DUMMY SMS - Scholarship Result")
    logger.info("=" * 60)
    logger.info(f"To: +91{phone_number}")
    logger.info(f"Message: {message}")
    logger.info("=" * 60)
    
    # For development: simulate successful SMS sending
    # In production: return actual API response
    return True, "SMS sent successfully (dummy)"


def _send_sms_msg91(phone_number: str, message: str, template_id: str = None):
    """
    Send SMS using MSG91 API.
    
    This is a template for future MSG91 integration.
    Uncomment and modify as needed when ready to use MSG91 for results.
    
    Args:
        phone_number: 10-digit phone number
        message: SMS message content
        template_id: Optional MSG91 template ID
    
    Returns:
        tuple: (success: bool, message: str)
    """
    import requests
    
    # Check if MSG91 is configured
    auth_key = getattr(settings, 'MSG91_AUTH_KEY', None)
    if not auth_key:
        logger.error("MSG91_AUTH_KEY not configured")
        return False, "SMS service not configured"
    
    # Use default template if not provided
    if not template_id:
        template_id = getattr(settings, 'MSG91_TEMPLATE_GENERAL', None)
    
    # Construct request
    country_code = getattr(settings, 'MSG91_COUNTRY_CODE', '91')
    mobile_with_cc = f"{country_code}{phone_number}"
    
    url = "https://api.msg91.com/api/v2/sendsms"
    
    payload = {
        "sender": "RANKER",
        "route": "4",
        "country": country_code,
        "sms": [
            {
                "message": message,
                "to": [mobile_with_cc]
            }
        ]
    }
    
    if template_id:
        payload["template_id"] = template_id
    
    headers = {
        "authkey": auth_key,
        "Content-Type": "application/json"
    }
    
    try:
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        
        if response.status_code == 200:
            data = response.json()
            if data.get('type') == 'success':
                return True, "SMS sent successfully"
            else:
                logger.error(f"MSG91 API error: {data}")
                return False, data.get('message', 'SMS sending failed')
        else:
            logger.error(f"MSG91 HTTP error: {response.status_code}")
            return False, "SMS sending failed"
            
    except requests.exceptions.RequestException as e:
        logger.error(f"MSG91 request failed: {str(e)}")
        return False, "SMS service error"


def send_result_notification(phone_number: str, student_name: str, attempt_id: int):
    """
    Send a notification SMS when results are ready.
    
    This can be used for additional notifications beyond the main result SMS.
    
    Args:
        phone_number: Student's phone number
        student_name: Student's name
        attempt_id: Test attempt ID for reference
    
    Returns:
        tuple: (success: bool, message: str)
    """
    message = (
        f"Dear {student_name}, "
        f"Your RTSE-2026 results are ready! "
        f"Login to view your score and scholarship percentage. "
        f"Reference: RTSE-{attempt_id}"
    )
    
    return _send_sms(phone_number, message)
