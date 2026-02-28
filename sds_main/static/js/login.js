const left = document.getElementById("leftCard");
const right = document.getElementById("rightCard");

// Apply initial enter animation on page load
window.addEventListener("DOMContentLoaded", () => {
  left.classList.add("enter-left");
  right.classList.add("enter-right");
});

// Role selection
let selectedRole = "Student";
const roleInput = document.getElementById("roleInput");
const loginBtn = document.getElementById("loginBtn");

document.querySelectorAll(".role").forEach((r) => {
  r.onclick = () => {
    document.querySelectorAll(".role").forEach((x) => x.classList.remove("active"));
    r.classList.add("active");

    selectedRole = r.dataset.role;
    roleInput.value = selectedRole;

    loginBtn.innerText = "Sign In as " + selectedRole;
  };
});

// Download button - now opens modal for Grade/Board selection
// The modal is triggered via data-bs-toggle="modal" in HTML

// ---------------- OTP SECTION ----------------

function getCookie(name) {
  const value = `; ${document.cookie}`;
  const parts = value.split(`; ${name}=`);
  if (parts.length === 2) return parts.pop().split(";").shift();
}

const csrfToken = getCookie("csrftoken");

const otpToggleBtn = document.getElementById("otpToggleBtn");
const otpLoginSection = document.getElementById("otpLoginSection");
const otpResetSection = document.getElementById("otpResetSection");

const usernameInput = document.getElementById("usernameField");
const passwordInput = document.getElementById("passwordField");
const loginBtnSubmit = document.getElementById("loginBtn");

const sendOtpBtn = document.getElementById("sendOtpBtn");
const verifyOtpBtn = document.getElementById("verifyOtpBtn");
const otpPhone = document.getElementById("otpPhone");
const otpInput = document.getElementById("otpInput");
const backToPasswordBtn = document.getElementById("backToPasswordBtn");

const forgotPasswordLink = document.getElementById("forgotPasswordLink");
const resetPhone = document.getElementById("resetPhone");
const sendResetOtpBtn = document.getElementById("sendResetOtpBtn");
const resetOtpInput = document.getElementById("resetOtpInput");
const verifyResetOtpBtn = document.getElementById("verifyResetOtpBtn");
const newPass = document.getElementById("newPass");
const confirmPass = document.getElementById("confirmPass");
const setNewPassBtn = document.getElementById("setNewPassBtn");
const resetBackBtn = document.getElementById("resetBackBtn");

function showPasswordLogin() {
  otpLoginSection.style.display = "none";
  otpResetSection.style.display = "none";

  usernameInput.style.display = "";
  passwordInput.style.display = "";
  loginBtnSubmit.style.display = "";

  // reset otp login UI
  otpInput.style.display = "none";
  verifyOtpBtn.style.display = "none";
  otpInput.value = "";

  // reset otp reset UI
  resetOtpInput.style.display = "none";
  verifyResetOtpBtn.style.display = "none";
  newPass.style.display = "none";
  confirmPass.style.display = "none";
  setNewPassBtn.style.display = "none";

  // restore required fields for normal login
  usernameInput.required = true;
  passwordInput.required = true;
}

function showOtpLogin() {
  otpResetSection.style.display = "none";
  otpLoginSection.style.display = "";

  usernameInput.style.display = "none";
  passwordInput.style.display = "none";
  loginBtnSubmit.style.display = "none";

  // remove required so hidden fields don't interfere later
  usernameInput.required = false;
  passwordInput.required = false;
}

function showReset() {
  otpLoginSection.style.display = "none";
  otpResetSection.style.display = "";

  usernameInput.style.display = "none";
  passwordInput.style.display = "none";
  loginBtnSubmit.style.display = "none";

  usernameInput.required = false;
  passwordInput.required = false;
}

otpToggleBtn.addEventListener("click", () => showOtpLogin());
backToPasswordBtn.addEventListener("click", () => showPasswordLogin());

forgotPasswordLink.addEventListener("click", (e) => {
  e.preventDefault();
  showReset();
});

resetBackBtn.addEventListener("click", () => showPasswordLogin());

// ----------------- OTP LOGIN FLOW -----------------
sendOtpBtn.addEventListener("click", async () => {
  const phone = (otpPhone.value || "").trim();
  const role = roleInput.value;

  const form = new URLSearchParams();
  form.append("phone", phone);
  form.append("role", role);

  const res = await fetch("/auth/send-login-otp/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": csrfToken,
    },
    body: form.toString(),
  });

  const data = await res.json();
  if (!data.ok) {
    Swal.fire({ icon: "error", title: data.msg || "Failed to send OTP" });
    return;
  }

  Swal.fire({ icon: "success", title: data.msg || "OTP sent" });
  otpInput.style.display = "";
  verifyOtpBtn.style.display = "";
});

verifyOtpBtn.addEventListener("click", async () => {
  const phone = (otpPhone.value || "").trim();
  const otp = (otpInput.value || "").trim();
  const role = roleInput.value;

  const form = new URLSearchParams();
  form.append("phone", phone);
  form.append("otp", otp);
  form.append("role", role);

  const res = await fetch("/auth/verify-login-otp/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": csrfToken,
    },
    body: form.toString(),
  });

  const data = await res.json();
  if (!data.ok) {
    Swal.fire({ icon: "error", title: data.msg || "OTP verification failed" });
    return;
  }

  window.location.href = data.redirect;
});

// ----------------- OTP PASSWORD RESET FLOW -----------------
sendResetOtpBtn.addEventListener("click", async () => {
  const phone = (resetPhone.value || "").trim();

  const form = new URLSearchParams();
  form.append("phone", phone);

  const res = await fetch("/auth/send-reset-otp/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": csrfToken,
    },
    body: form.toString(),
  });

  const data = await res.json();
  if (!data.ok) {
    Swal.fire({ icon: "error", title: data.msg || "Failed to send reset OTP" });
    return;
  }

  Swal.fire({ icon: "success", title: data.msg || "Reset OTP sent" });
  resetOtpInput.style.display = "";
  verifyResetOtpBtn.style.display = "";
});

verifyResetOtpBtn.addEventListener("click", async () => {
  const phone = (resetPhone.value || "").trim();
  const otp = (resetOtpInput.value || "").trim();

  const form = new URLSearchParams();
  form.append("phone", phone);
  form.append("otp", otp);

  const res = await fetch("/auth/verify-reset-otp/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": csrfToken,
    },
    body: form.toString(),
  });

  const data = await res.json();
  if (!data.ok) {
    Swal.fire({ icon: "error", title: data.msg || "OTP verification failed" });
    return;
  }

  Swal.fire({ icon: "success", title: data.msg || "OTP verified" });
  newPass.style.display = "";
  confirmPass.style.display = "";
  setNewPassBtn.style.display = "";
});

setNewPassBtn.addEventListener("click", async () => {
  const phone = (resetPhone.value || "").trim();
  const p1 = (newPass.value || "").trim();
  const p2 = (confirmPass.value || "").trim();

  const form = new URLSearchParams();
  form.append("phone", phone);
  form.append("new_password", p1);
  form.append("confirm_password", p2);

  const res = await fetch("/auth/set-new-password/", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
      "X-CSRFToken": csrfToken,
    },
    body: form.toString(),
  });

  const data = await res.json();
  if (!data.ok) {
    Swal.fire({ icon: "error", title: data.msg || "Password update failed" });
    return;
  }

  Swal.fire({ icon: "success", title: data.msg || "Password updated" });
  showPasswordLogin();
});

// DOWNLOAD MODAL UI INTERACTIONS - Handled by embedded script in login.html
