import logging
from django.conf import settings

logger = logging.getLogger(__name__)


def send_scholarship_result_sms(phone_number: str, student_name: str, score: int, 
                                 total_questions: int, scholarship_percentage: int):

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
    
    logger.info("=" * 60)
    logger.info("DUMMY SMS - Scholarship Result")
    logger.info("=" * 60)
    logger.info(f"To: +91{phone_number}")
    logger.info(f"Message: {message}")
    logger.info("=" * 60)
    
   
    return True, "SMS sent successfully (dummy)"


def _send_sms_msg91(phone_number: str, message: str, template_id: str = None):

    import requests
    
   
    auth_key = getattr(settings, 'MSG91_AUTH_KEY', None)
    if not auth_key:
        logger.error("MSG91_AUTH_KEY not configured")
        return False, "SMS service not configured"
    
   
    if not template_id:
        template_id = getattr(settings, 'MSG91_TEMPLATE_GENERAL', None)
    
  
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
   
    message = (
        f"Dear {student_name}, "
        f"Your RTSE-2026 results are ready! "
        f"Login to view your score and scholarship percentage. "
        f"Reference: RTSE-{attempt_id}"
    )
    
    return _send_sms(phone_number, message)
