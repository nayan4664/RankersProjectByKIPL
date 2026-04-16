from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse

from sds.models import Student


class AddUserStudentFieldSelectionTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = User.objects.create_superuser(
            username="admin",
            email="admin@example.com",
            password="adminpass123",
        )
        self.client.force_login(self.admin)

    def test_add_student_prefers_student_grade_board_batch_when_duplicate_fields_exist(self):
        response = self.client.post(
            reverse("add_user"),
            {
                "user_type": "student",
                "name": "Aarav",
                "username": "aarav01",
                "email": "aarav@example.com",
                "contact": "9876543210",
                "password": "strong-pass-123",
                "gender": "Male",
                "school": "Rankers School",
                "board": ["CBSE", ""],
                "grade": ["10th", ""],
                "batch": ["B2", ""],
            },
        )

        self.assertRedirects(response, reverse("user-management"))

        student = Student.objects.get(email="aarav@example.com")
        self.assertEqual(student.board, "CBSE")
        self.assertEqual(student.grade, "10th")
        self.assertEqual(student.batch, "B2")

