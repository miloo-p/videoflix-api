"""Tests for the auth app: custom user, registration, activation, login, tokens and password reset."""

import re

from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken


User = get_user_model()

EMAIL = "max@example.com"
PASSWORD = "Sicher-12345!"


class CustomUserModelTests(TestCase):
    """Custom user: e-mail is the login, the username stays as a plain field."""

    def create_user(self, username="max", email=EMAIL):
        """Create a user with the default test password."""
        return User.objects.create_user(username=username, email=email, password=PASSWORD)

    def test_user_model_lives_in_auth_app(self):
        """The custom user model is registered in auth_app."""
        self.assertEqual(User._meta.app_label, "auth_app")

    def test_username_field_is_email(self):
        """The e-mail address is the login field."""
        self.assertEqual(User.USERNAME_FIELD, "email")

    def test_create_user_stores_email_and_hashed_password(self):
        """create_user stores the e-mail and only a hashed password."""
        user = self.create_user()
        self.assertEqual(user.email, EMAIL)
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))

    def test_email_must_be_unique(self):
        """A second user with the same e-mail is rejected by the database."""
        self.create_user()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_user(username="max2")

    def test_authenticate_with_email(self):
        """authenticate() accepts the e-mail as username."""
        user = self.create_user()
        self.assertEqual(authenticate(username=EMAIL, password=PASSWORD), user)

    def test_authenticate_with_username_fails(self):
        """authenticate() does not accept the username."""
        self.create_user()
        self.assertIsNone(authenticate(username="max", password=PASSWORD))

    def test_str_returns_email(self):
        """str(user) returns the e-mail."""
        self.assertEqual(str(self.create_user()), EMAIL)


class EntrypointSuperuserTests(TestCase):
    """Superuser created exactly like the DA entrypoint does (backend.entrypoint.sh:32-35)."""

    def setUp(self):
        """Create the superuser with the same arguments as the entrypoint."""
        User.objects.create_superuser(
            username="admin", email="admin@example.com", password=PASSWORD
        )

    def test_superuser_is_found_by_username(self):
        """The entrypoint finds the superuser by its username."""
        self.assertTrue(User.objects.filter(username="admin").exists())

    def test_superuser_is_active_staff_and_superuser(self):
        """The superuser is active, staff and superuser."""
        admin = User.objects.get(username="admin")
        self.assertTrue(admin.is_active)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)

    def test_admin_login_with_email(self):
        """The admin login works with the superuser's e-mail."""
        response = self.client.post(
            "/admin/login/?next=/admin/",
            {"username": "admin@example.com", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/admin/")


FRONTEND_URL = "http://frontend.test"
LINK_PATTERN = re.compile(r"/pages/auth/activate\.html\?uid=([\w-]+)&token=([\w-]+)")


@override_settings(FRONTEND_URL=FRONTEND_URL)
class RegisterTests(APITestCase):
    """POST /api/register/ (API doc line 6)."""

    url = "/api/register/"
    payload = {
        "email": EMAIL,
        "password": PASSWORD,
        "confirmed_password": PASSWORD,
        "privacy_policy": "on",
    }

    def register(self, **changes):
        """POST the registration payload, optionally with changed fields."""
        return self.client.post(self.url, {**self.payload, **changes}, format="json")

    def test_returns_201_with_exact_body(self):
        """Success returns 201 with user and token as in the doc."""
        response = self.register()
        user = User.objects.get(email=EMAIL)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(set(response.data), {"user", "token"})
        self.assertEqual(response.data["user"], {"id": user.id, "email": EMAIL})

    def test_user_is_inactive_with_email_as_username(self):
        """A new user is inactive and uses the e-mail as username."""
        self.register()
        user = User.objects.get(email=EMAIL)
        self.assertFalse(user.is_active)
        self.assertEqual(user.username, EMAIL)

    def test_password_is_hashed(self):
        """The password is stored hashed."""
        self.register()
        user = User.objects.get(email=EMAIL)
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))

    def test_response_token_is_a_valid_activation_token(self):
        """The returned token activates this user."""
        response = self.register()
        user = User.objects.get(email=EMAIL)
        self.assertTrue(default_token_generator.check_token(user, response.data["token"]))

    def test_sends_exactly_one_mail_to_the_user(self):
        """Registration sends one mail to the new user."""
        self.register()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [EMAIL])

    def test_mail_text_contains_frontend_activation_link(self):
        """The mail text links to the frontend activation page with uid and token."""
        self.register()
        user = User.objects.get(email=EMAIL)
        match = LINK_PATTERN.search(mail.outbox[0].body)
        self.assertIsNotNone(match, "no activation link in the mail text")
        self.assertIn(FRONTEND_URL + match.group(0), mail.outbox[0].body)
        self.assertEqual(urlsafe_base64_decode(match.group(1)).decode(), str(user.pk))
        self.assertTrue(default_token_generator.check_token(user, match.group(2)))

    def test_mail_has_html_version_with_link(self):
        """The mail has an HTML version with the activation link."""
        self.register()
        html = [content for content, mimetype in mail.outbox[0].alternatives if mimetype == "text/html"]
        self.assertEqual(len(html), 1, "no HTML alternative in the mail")
        self.assertIn("/pages/auth/activate.html?uid=", html[0])

    def test_duplicate_email_returns_400_with_generic_message(self):
        """A taken e-mail returns 400 without revealing that it exists."""
        User.objects.create_user(username="other", email=EMAIL, password=PASSWORD)
        response = self.register()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn("exist", str(response.data).lower())
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    def test_password_mismatch_returns_400(self):
        """Different passwords return 400 and create no user."""
        response = self.register(confirmed_password="Anders-12345!")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_email_returns_400(self):
        """An invalid e-mail returns 400."""
        response = self.register(email="no-mail")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.exists())

    def test_missing_fields_return_400(self):
        """An empty body returns 400."""
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class ActivateTests(APITestCase):
    """GET /api/activate/<uidb64>/<token>/ (API doc line 42)."""

    def setUp(self):
        """Create an inactive user with a valid uid and token."""
        self.user = User.objects.create_user(
            username=EMAIL, email=EMAIL, password=PASSWORD, is_active=False
        )
        self.uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        self.token = default_token_generator.make_token(self.user)

    def activate(self, uid, token):
        """GET the activation URL."""
        return self.client.get(f"/api/activate/{uid}/{token}/")

    def assert_failed(self, response):
        """Assert 400 with a message and that the user stays inactive."""
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("message", response.data)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_valid_link_activates_user(self):
        """A valid link activates the user and returns the doc message."""
        response = self.activate(self.uid, self.token)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"message": "Account successfully activated."})
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_wrong_token_returns_400(self):
        """A wrong token is rejected."""
        self.assert_failed(self.activate(self.uid, "wrong-token"))

    def test_token_of_other_user_returns_400(self):
        """A token of another user is rejected."""
        other = User.objects.create_user(username="o@example.com", email="o@example.com")
        self.assert_failed(self.activate(self.uid, default_token_generator.make_token(other)))

    def test_unknown_user_returns_400(self):
        """A uid of a non-existing user is rejected."""
        self.assert_failed(self.activate(urlsafe_base64_encode(b"9999"), self.token))

    def test_uid_that_is_not_base64_returns_400(self):
        """A uid that is not base64 is rejected."""
        self.assert_failed(self.activate("abc", self.token))

    def test_uid_that_is_not_a_number_returns_400(self):
        """A uid that decodes to no number is rejected."""
        self.assert_failed(self.activate(urlsafe_base64_encode(b"abc"), self.token))


class LoginTests(APITestCase):
    """POST /api/login/ (API doc line 75)."""

    url = "/api/login/"

    def setUp(self):
        """Create an active user."""
        self.user = User.objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)

    def login(self, email=EMAIL, password=PASSWORD):
        """POST e-mail and password to the login endpoint."""
        return self.client.post(self.url, {"email": email, "password": password}, format="json")

    def assert_rejected(self, response):
        """Assert 401 and that no token cookies are set."""
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("access_token", response.cookies)
        self.assertNotIn("refresh_token", response.cookies)

    def test_returns_200_with_exact_body(self):
        """Success returns 200 with the body from the doc."""
        response = self.login()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        expected = {"detail": "Login successful", "user": {"id": self.user.id, "username": EMAIL}}
        self.assertEqual(response.data, expected)

    def test_sets_httponly_token_cookies(self):
        """Login sets both token cookies as HttpOnly."""
        response = self.login()
        for name in ("access_token", "refresh_token"):
            self.assertTrue(response.cookies[name].value, f"{name} is empty")
            self.assertTrue(response.cookies[name]["httponly"], f"{name} is not HttpOnly")

    def test_access_cookie_belongs_to_user(self):
        """The access cookie holds a token of the logged-in user."""
        token = AccessToken(self.login().cookies["access_token"].value)
        self.assertEqual(str(token["user_id"]), str(self.user.id))

    def test_access_token_outlives_frontend_refresh_interval(self):
        """The access token lives longer than the frontend refresh interval."""
        token = AccessToken(self.login().cookies["access_token"].value)
        self.assertGreater(token["exp"] - token["iat"], 20 * 60)

    def test_wrong_password_returns_401_without_cookies(self):
        """A wrong password returns 401."""
        self.assert_rejected(self.login(password="Falsch-12345!"))

    def test_inactive_user_returns_401_without_cookies(self):
        """An inactive user cannot log in."""
        self.user.is_active = False
        self.user.save()
        self.assert_rejected(self.login())

    def test_unknown_email_gets_same_answer_as_wrong_password(self):
        """An unknown e-mail gets the same answer as a wrong password."""
        unknown = self.login(email="nobody@example.com")
        wrong = self.login(password="Falsch-12345!")
        self.assert_rejected(unknown)
        self.assertEqual(unknown.data, wrong.data)


class CookieTokenTestCase(APITestCase):
    """Shared setup: an active user and a refresh token for the cookie."""

    def setUp(self):
        """Create an active user and a refresh token."""
        self.user = User.objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)
        self.refresh = RefreshToken.for_user(self.user)

    def set_refresh_cookie(self, value=None):
        """Put the refresh token (or a given value) into the cookie."""
        self.client.cookies["refresh_token"] = value or str(self.refresh)


class TokenRefreshTests(CookieTokenTestCase):
    """POST /api/token/refresh/ (API doc line 138)."""

    url = "/api/token/refresh/"

    def refresh_access(self):
        """POST to the refresh endpoint."""
        return self.client.post(self.url, {}, format="json")

    def test_returns_200_with_exact_body(self):
        """Success returns 200 with detail and access."""
        self.set_refresh_cookie()
        response = self.refresh_access()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(set(response.data), {"detail", "access"})
        self.assertEqual(response.data["detail"], "Token refreshed")

    def test_body_access_is_a_valid_token_of_the_user(self):
        """The returned access token belongs to the user."""
        self.set_refresh_cookie()
        token = AccessToken(self.refresh_access().data["access"])
        self.assertEqual(str(token["user_id"]), str(self.user.id))

    def test_sets_new_httponly_access_cookie(self):
        """The new access token is also set as HttpOnly cookie."""
        self.set_refresh_cookie()
        response = self.refresh_access()
        cookie = response.cookies["access_token"]
        self.assertEqual(cookie.value, response.data["access"])
        self.assertTrue(cookie["httponly"], "access_token is not HttpOnly")

    def test_missing_refresh_cookie_returns_400(self):
        """Without refresh cookie the endpoint returns 400."""
        response = self.refresh_access()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertNotIn("access_token", response.cookies)

    def test_invalid_refresh_cookie_returns_401(self):
        """An invalid refresh cookie returns 401."""
        self.set_refresh_cookie("not-a-token")
        response = self.refresh_access()
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertNotIn("access_token", response.cookies)

    def test_access_token_in_refresh_cookie_returns_401(self):
        """An access token is not accepted as refresh token."""
        self.set_refresh_cookie(str(self.refresh.access_token))
        self.assertEqual(self.refresh_access().status_code, status.HTTP_401_UNAUTHORIZED)


class LogoutTests(CookieTokenTestCase):
    """POST /api/logout/ (API doc line 110)."""

    url = "/api/logout/"
    message = "Logout successful! All tokens will be deleted. Refresh token is now invalid."

    def logout(self):
        """POST to the logout endpoint."""
        return self.client.post(self.url, {}, format="json")

    def test_returns_200_with_exact_body(self):
        """Success returns 200 with the doc message."""
        self.set_refresh_cookie()
        response = self.logout()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"detail": self.message})

    def test_works_with_refresh_cookie_only(self):
        """Logout works without access cookie."""
        self.set_refresh_cookie()
        self.assertNotIn("access_token", self.client.cookies)
        self.assertEqual(self.logout().status_code, status.HTTP_200_OK)

    def test_deletes_both_token_cookies(self):
        """Logout deletes both token cookies."""
        self.client.cookies["access_token"] = str(self.refresh.access_token)
        self.set_refresh_cookie()
        response = self.logout()
        for name in ("access_token", "refresh_token"):
            self.assertIn(name, response.cookies, f"{name} is not deleted")
            self.assertEqual(response.cookies[name].value, "")
            self.assertEqual(response.cookies[name]["max-age"], 0)

    def test_refresh_token_is_blacklisted(self):
        """After logout the refresh token can no longer be used."""
        self.set_refresh_cookie()
        self.logout()
        self.set_refresh_cookie()
        response = self.client.post("/api/token/refresh/", {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_missing_refresh_cookie_returns_400(self):
        """Without refresh cookie logout returns 400."""
        self.assertEqual(self.logout().status_code, status.HTTP_400_BAD_REQUEST)


RESET_LINK_PATTERN = re.compile(r"/pages/auth/confirm_password\.html\?uid=([\w-]+)&token=([\w-]+)")


@override_settings(FRONTEND_URL=FRONTEND_URL)
class PasswordResetTests(APITestCase):
    """POST /api/password_reset/ (API doc line 169, checklist line 97)."""

    url = "/api/password_reset/"
    body = {"detail": "An email has been sent to reset your password."}

    def setUp(self):
        """Create an active user."""
        self.user = User.objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)

    def request_reset(self, email=EMAIL):
        """POST an e-mail to the password reset endpoint."""
        return self.client.post(self.url, {"email": email}, format="json")

    def test_known_email_returns_200_with_exact_body(self):
        """A known e-mail returns 200 with the doc message."""
        response = self.request_reset()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, self.body)

    def test_sends_exactly_one_mail_to_the_user(self):
        """A reset sends one mail to the user."""
        self.request_reset()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [EMAIL])

    def test_mail_text_contains_frontend_reset_link(self):
        """The mail text links to the frontend reset page with uid and token."""
        self.request_reset()
        match = RESET_LINK_PATTERN.search(mail.outbox[0].body)
        self.assertIsNotNone(match, "no reset link in the mail text")
        self.assertIn(FRONTEND_URL + match.group(0), mail.outbox[0].body)
        self.assertEqual(urlsafe_base64_decode(match.group(1)).decode(), str(self.user.pk))
        self.assertTrue(default_token_generator.check_token(self.user, match.group(2)))

    def test_mail_has_html_version_with_reset_link(self):
        """The mail has an HTML version with the reset link."""
        self.request_reset()
        html = [content for content, mimetype in mail.outbox[0].alternatives if mimetype == "text/html"]
        self.assertEqual(len(html), 1, "no HTML alternative in the mail")
        self.assertIn("/pages/auth/confirm_password.html?uid=", html[0])

    def test_unknown_email_gets_same_answer_without_mail(self):
        """An unknown e-mail gets the same answer but no mail."""
        response = self.request_reset(email="nobody@example.com")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, self.body)
        self.assertEqual(len(mail.outbox), 0)

    def test_invalid_email_returns_400_without_mail(self):
        """An invalid e-mail returns 400."""
        response = self.request_reset(email="no-mail")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(len(mail.outbox), 0)

    def test_missing_email_returns_400(self):
        """An empty body returns 400."""
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class PasswordConfirmTests(APITestCase):
    """POST /api/password_confirm/<uidb64>/<token>/ (API doc line 199)."""

    new_password = "Neu-Sicher-678!"

    def setUp(self):
        """Create a user with a valid uid and reset token."""
        self.user = User.objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)
        self.uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        self.token = default_token_generator.make_token(self.user)

    def confirm(self, uid=None, token=None, new_password=None, confirm_password=None):
        """POST the new password to the confirm URL, defaults are valid."""
        new_password = new_password or self.new_password
        body = {"new_password": new_password, "confirm_password": confirm_password or new_password}
        url = f"/api/password_confirm/{uid or self.uid}/{token or self.token}/"
        return self.client.post(url, body, format="json")

    def assert_password_unchanged(self, response):
        """Assert 400 and that the old password still works."""
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_returns_200_with_exact_body(self):
        """Success returns 200 with the doc message."""
        response = self.confirm()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {"detail": "Your Password has been successfully reset."})

    def test_new_password_works_and_old_does_not(self):
        """After the reset only the new password works."""
        self.confirm()
        self.user.refresh_from_db()
        self.assertNotEqual(self.user.password, self.new_password)
        self.assertTrue(self.user.check_password(self.new_password))
        self.assertFalse(self.user.check_password(PASSWORD))

    def test_token_cannot_be_used_twice(self):
        """A reset token works only once."""
        self.confirm()
        response = self.confirm(new_password="Dritt-Sicher-999!")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.new_password))

    def test_password_mismatch_returns_400_and_keeps_password(self):
        """Different passwords are rejected."""
        self.assert_password_unchanged(self.confirm(confirm_password="Anders-12345!"))

    def test_invalid_token_returns_400_and_keeps_password(self):
        """An invalid token is rejected."""
        self.assert_password_unchanged(self.confirm(token="abc-123"))

    def test_uid_that_is_not_base64_returns_400(self):
        """A uid that is not base64 is rejected."""
        self.assert_password_unchanged(self.confirm(uid="abc"))

    def test_uid_of_unknown_user_returns_400(self):
        """A uid of a non-existing user is rejected."""
        self.assert_password_unchanged(self.confirm(uid=urlsafe_base64_encode(force_bytes(9999))))

    def test_missing_fields_return_400(self):
        """An empty body is rejected."""
        url = f"/api/password_confirm/{self.uid}/{self.token}/"
        self.assert_password_unchanged(self.client.post(url, {}, format="json"))
