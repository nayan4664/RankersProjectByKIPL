/* =====================================================
   USER MANAGEMENT — BACKEND FIRST (CLEAN VERSION)
   ===================================================== */

/* -------------------------------
   ADD USER MODAL CONTROLS
-------------------------------- */
const addUserModalEl = document.getElementById("addUserModal");
let addUserModal = null;

document.addEventListener("DOMContentLoaded", () => {
  if (addUserModalEl) {
    addUserModal = new bootstrap.Modal(addUserModalEl);
  }

  toggleFields(); // ensure correct fields on load
});

/* -------------------------------
   OPEN ADD USER MODAL
-------------------------------- */
function openAddUserModal() {
  if (addUserModal) addUserModal.show();
}

/* -------------------------------
   TOGGLE STUDENT / TEACHER FIELDS
-------------------------------- */
function toggleFields() {
  const type = document.getElementById("userTypeSelect").value;

  document.getElementById("userTypeHidden").value = type;

  const studentFields = document.getElementById("studentFields");
  const teacherFields = document.getElementById("teacherFields");

  if (type === "student") {
    studentFields.style.display = "flex";
    teacherFields.style.display = "none";
  } else {
    studentFields.style.display = "none";
    teacherFields.style.display = "flex";
  }
}

/* -------------------------------
   SIMPLE INPUT RESTRICTIONS (UI)
   (Backend still validates)
-------------------------------- */
document.addEventListener("input", (e) => {
  if (e.target.classList.contains("alpha-only")) {
    e.target.value = e.target.value.replace(/[^a-zA-Z\s]/g, "");
  }

  if (e.target.classList.contains("number-only")) {
    e.target.value = e.target.value.replace(/\D/g, "");
  }
});

/* -------------------------------
   CONFIRM DELETE (REAL DB DELETE)
-------------------------------- */
function confirmDelete(message = "Are you sure you want to delete this user?") {
  return confirm(message);
}

/* =====================================================
   EDIT STUDENT MODAL
   ===================================================== */
const editStudentModal = document.getElementById("editStudentModal");

if (editStudentModal) {
  editStudentModal.addEventListener("show.bs.modal", function (event) {
    const button = event.relatedTarget;

    const id = button.dataset.id;

    const form = document.getElementById("editStudentForm");
    form.action = `/edit-student/${id}/`;

    document.getElementById("editStudentName").value =
      button.dataset.name || "";
    document.getElementById("editStudentEmail").value =
      button.dataset.email || "";

    document.getElementById("editStudentContact").value =
      button.dataset.contact || "";

    document.getElementById("editStudentSchool").value =
      button.dataset.school || "";

    document.getElementById("editStudentBoard").value =
      button.dataset.board || "";

    document.getElementById("editStudentGrade").value =
      button.dataset.grade || "";

    document.getElementById("editStudentGender").value =
      button.dataset.gender || "";
  });
}

/* =====================================================
   EDIT TEACHER / ADMIN MODAL
   ===================================================== */
const editTeacherModal = document.getElementById("editTeacherModal");

if (editTeacherModal) {
  editTeacherModal.addEventListener("show.bs.modal", function (event) {
    const button = event.relatedTarget;

    const id = button.dataset.id;

    const form = document.getElementById("editTeacherForm");
    form.action = `/edit-teacher/${id}/`;

    document.getElementById("editTeacherName").value =
      button.dataset.name || "";
    
    document.getElementById("editTeacherUsername").value =
      button.dataset.username || "";
    
    document.getElementById("editTeacherEmail").value =
      button.dataset.email || "";

    document.getElementById("editTeacherContact").value =
      button.dataset.contact || "";

    document.getElementById("editTeacherGender").value =
      button.dataset.gender || "";

    document.getElementById("editTeacherRole").value =
      button.dataset.role || "";

    document.getElementById("editTeacherSubjects").value =
      button.dataset.subjects || "";
  });
}
