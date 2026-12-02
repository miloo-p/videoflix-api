from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

User = get_user_model()

EMAIL = "max@example.com"
PASSWORD = "Sicher-12345!"


class CustomUserModelTests(TestCase):
    """Custom user: e-mail is the login, the username stays as a plain field."""

    def create_user(self, username="max", email=EMAIL):
        return User.objects.create_user(username=username, email=email, password=PASSWORD)

    def test_user_model_lives_in_auth_app(self):
        self.assertEqual(User._meta.app_label, "auth_app")

    def test_username_field_is_email(self):
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_create_user_stores_email_and_hashed_password(self):
        user = self.create_user()
        self.assertEqual(user.email, EMAIL)
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))

    def test_email_must_be_unique(self):
        self.create_user()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_user(username="max2")

    def test_authenticate_with_email(self):
        user = self.create_user()
        self.assertEqual(authenticate(username=EMAIL, password=PASSWORD), user)

    def test_authenticate_with_username_fails(self):
        self.create_user()
        self.assertIsNone(authenticate(username="max", password=PASSWORD))

    def test_str_returns_email(self):
        self.assertEqual(str(self.create_user()), EMAIL)


class EntrypointSuperuserTests(TestCase):
    """Superuser created exactly like the DA entrypoint does (backend.entrypoint.sh:32-35)."""

    def setUp(self):
        User.objects.create_superuser(
            username="admin", email="admin@example.com", password=PASSWORD
        )

    def test_superuser_is_found_by_username(self):
        self.assertTrue(User.objects.filter(username="admin").exists())

    def test_superuser_is_active_staff_and_superuser(self):
        admin = User.objects.get(username="admin")
        self.assertTrue(admin.is_active)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_admin_login_with_email(self):
        response = self.client.post(
            "/admin/login/?next=/admin/",
            {"username": "admin@example.com", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/admin/")
