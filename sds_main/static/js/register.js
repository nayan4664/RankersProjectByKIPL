let currentStep = 1;
const totalSteps = 4;

document.addEventListener("DOMContentLoaded", function () {
  updateProgress();

  const today = new Date().toISOString().split("T")[0];
  const dobEl = document.getElementById("dateOfBirth");
  if (dobEl) dobEl.setAttribute("max", today);

  const phoneEl = document.getElementById("phone");
  if (phoneEl) {
    phoneEl.addEventListener("input", function () {
      this.value = this.value.replace(/\D/g, "").slice(0, 10);
    });
  }

  const pincodeEl = document.getElementById("pincode");
  if (pincodeEl) {
    pincodeEl.addEventListener("input", function () {
      this.value = this.value.replace(/\D/g, "").slice(0, 6);
    });
  }
});

function updateProgress() {
  const progressPercentage = ((currentStep - 1) / (totalSteps - 1)) * 100;
  document.getElementById("progressFill").style.width = progressPercentage + "%";

  for (let i = 1; i <= totalSteps; i++) {
    const stepIndicator = document.getElementById("stepIndicator" + i);
    const stepContent = document.getElementById("step" + i);

    stepIndicator.classList.remove("active", "completed");
    stepContent.classList.remove("active");

    if (i < currentStep) {
      stepIndicator.classList.add("completed");
      const circle = stepIndicator.querySelector(".step-circle");
      circle.innerHTML = '<i class="bi bi-check"></i>';
    } else if (i === currentStep) {
      stepIndicator.classList.add("active");
      stepContent.classList.add("active");
      const circle = stepIndicator.querySelector(".step-circle");
      circle.textContent = i;
    } else {
      const circle = stepIndicator.querySelector(".step-circle");
      circle.textContent = i;
    }
  }

  const backBtn = document.getElementById("backBtn");
  const nextBtn = document.getElementById("nextBtn");
  const submitBtn = document.getElementById("submitBtn");

  if (currentStep === 1) {
    backBtn.innerHTML = '<i class="bi bi-arrow-left me-2"></i>Back to Login';
  } else {
    backBtn.innerHTML = '<i class="bi bi-arrow-left me-2"></i>Previous';
  }

  if (currentStep === totalSteps) {
    nextBtn.classList.add("d-none");
    submitBtn.classList.remove("d-none");
  } else {
    nextBtn.classList.remove("d-none");
    submitBtn.classList.add("d-none");
  }
}

function validateStep1() {
  const fullName = (document.getElementById("fullName")?.value || "").trim();
  const dateOfBirth = document.getElementById("dateOfBirth")?.value || "";
  const gender = document.getElementById("gender")?.value || "";

  if (!fullName) {
    alert("Please enter your full name");
    return false;
  }
  if (!dateOfBirth) {
    alert("Please select your date of birth");
    return false;
  }
  if (!gender) {
    alert("Please select your gender");
    return false;
  }
  return true;
}

function validateStep2() {
  const phone = (document.getElementById("phone")?.value || "").trim();
  const email = (document.getElementById("email")?.value || "").trim();
  const city = (document.getElementById("city")?.value || "").trim();
  const state = (document.getElementById("state")?.value || "").trim();
  const pincode = (document.getElementById("pincode")?.value || "").trim();

  if (phone.length !== 10) {
    alert("Please enter a valid 10-digit phone number");
    return false;
  }
  if (!email || !email.includes("@")) {
    alert("Please enter a valid email address");
    return false;
  }
  if (!city) {
    alert("Please enter your city");
    return false;
  }
  if (!state) {
    alert("Please enter your state");
    return false;
  }
  if (pincode.length !== 6) {
    alert("Please enter a valid 6-digit pincode");
    return false;
  }
  return true;
}

function validateStep3() {
  const classGrade = document.getElementById("class")?.value || "";
  const board = document.getElementById("board")?.value || "";
  const schoolName = (document.getElementById("schoolName")?.value || "").trim();

  const selectedExams = [];
  if (document.getElementById("examJee")?.checked) selectedExams.push("JEE");
  if (document.getElementById("examMhcet")?.checked) selectedExams.push("MHTCET");
  if (document.getElementById("examNeet")?.checked) selectedExams.push("NEET");

  if (!classGrade) {
    alert("Please select your class");
    return false;
  }
  if (!board) {
    alert("Please select your board");
    return false;
  }
  if (!schoolName) {
    alert("Please enter your school name");
    return false;
  }
  if (selectedExams.length === 0) {
    alert("Please select at least one interested exam");
    return false;
  }
  return true;
}

function validateStep4() {
  const password = document.getElementById("password")?.value || "";
  const confirmPassword = document.getElementById("confirmPassword")?.value || "";

  if (password.length < 6) {
    alert("Password must be at least 6 characters");
    return false;
  }
  if (password !== confirmPassword) {
    alert("Passwords do not match");
    return false;
  }
  return true;
}

function nextStep() {
  let isValid = false;

  if (currentStep === 1) isValid = validateStep1();
  else if (currentStep === 2) isValid = validateStep2();
  else if (currentStep === 3) isValid = validateStep3();

  if (isValid && currentStep < totalSteps) {
    currentStep++;
    updateProgress();
  }
}

function previousStep() {
  if (currentStep > 1) {
    currentStep--;
    updateProgress();
  } else {
    // If you're serving this JS as a Django template, this line works:
    window.location.href = "{% url 'login' %}";
    // If it's a static JS file, replace with a hard path, e.g.:
    // window.location.href = "/auth/login/";
  }
}

// =====================================================
// ✅ CSRF + POST helper (for Django OTP endpoints)
// =====================================================
function getCookie(name) {
  let cookieValue = null;
  if (document.cookie && document.cookie !== "") {
    const cookies = document.cookie.split(";");
    for (let i = 0; i < cookies.length; i++) {
      const cookie = cookies[i].trim();
      if (cookie.substring(0, name.length + 1) === name + "=") {
        cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
        break;
      }
    }
  }
  return cookieValue;
}

async function postForm(url, payloadObj) {
  const fd = new FormData();
  Object.keys(payloadObj).forEach((k) => fd.append(k, payloadObj[k]));

  const res = await fetch(url, {
    method: "POST",
    headers: { "X-CSRFToken": getCookie("csrftoken") },
    body: fd,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.msg || "Something went wrong");
  }
  return data;
}

// =====================================================
// ✅ OTP Registration (PHONE ONLY)
// - Phone OTP: send + verify with backend endpoints
// - OTP length enforced as 4 digits
// =====================================================
document.addEventListener("DOMContentLoaded", function () {
  const sendPhoneOtpBtn = document.getElementById("sendPhoneOtpBtn");
  const phoneOtpSection = document.getElementById("phoneOtpSection");

  const phoneInput = document.getElementById("phone");
  const phoneOtp = document.getElementById("phoneOtp");

  let phoneOtpSent = false;
  let phoneVerified = false;

  // Restrict OTP input to digits only (4 digits)
  if (phoneOtp) {
    phoneOtp.addEventListener("input", function () {
      this.value = this.value.replace(/\D/g, "").slice(0, 4);
    });
  }

  function resetPhoneVerificationUI() {
    phoneOtpSent = false;
    phoneVerified = false;
    if (phoneOtpSection) phoneOtpSection.style.display = "none";

    if (sendPhoneOtpBtn) {
      sendPhoneOtpBtn.disabled = false;
      sendPhoneOtpBtn.innerHTML = '<i class="bi bi-phone me-2"></i>Send Phone OTP';
      sendPhoneOtpBtn.classList.remove("btn-success-custom");
      sendPhoneOtpBtn.classList.add("btn-primary-custom");
    }

    if (phoneOtp) phoneOtp.value = "";
    if (phoneInput) phoneInput.readOnly = false;
    if (phoneOtp) phoneOtp.readOnly = false;
  }

  if (phoneInput) {
    phoneInput.addEventListener("input", function () {
      if (phoneOtpSent || phoneVerified) resetPhoneVerificationUI();
    });
  }

  if (sendPhoneOtpBtn) {
    sendPhoneOtpBtn.addEventListener("click", async function () {
      const phone = (phoneInput?.value || "").trim();

      try {
        if (!phoneOtpSent) {
          // SEND OTP
          if (phone.length !== 10) {
            alert("Please enter a valid 10-digit phone number");
            return;
          }

          await postForm("/auth/send-register-phone-otp/", { phone });

          if (phoneOtpSection) phoneOtpSection.style.display = "block";
          phoneOtpSent = true;

          sendPhoneOtpBtn.innerHTML = '<i class="bi bi-shield-check me-2"></i>Verify Phone OTP';
          sendPhoneOtpBtn.classList.remove("btn-primary-custom");
          sendPhoneOtpBtn.classList.add("btn-success-custom");
        } else {
          // VERIFY OTP
          const otp = (phoneOtp?.value || "").trim();

          if (otp.length !== 4) {
            alert("Please enter 4-digit phone OTP");
            return;
          }

          await postForm("/auth/verify-register-phone-otp/", { phone, otp });

          phoneVerified = true;
          sendPhoneOtpBtn.innerHTML = '<i class="bi bi-check-circle me-2"></i>Phone Verified';
          sendPhoneOtpBtn.disabled = true;

          if (phoneInput) phoneInput.readOnly = true;
          if (phoneOtp) phoneOtp.readOnly = true;
        }
      } catch (e) {
        alert(e.message || "Something went wrong");
      }
    });
  }

  // ✅ Enforce PHONE OTP verification before final submit
  const regForm = document.getElementById("registrationForm");
  if (regForm) {
    regForm.addEventListener("submit", function (e) {
      if (!validateStep4()) {
        e.preventDefault();
        return;
      }
      if (!validateStep1() || !validateStep2() || !validateStep3()) {
        e.preventDefault();
        return;
      }
      if (!phoneVerified) {
        e.preventDefault();
        alert("Please verify your phone number using OTP before registration.");
        return;
      }
    });
  }
});