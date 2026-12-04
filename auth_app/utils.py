from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.templatetags.static import static
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

User = get_user_model()


def send_activation_email(user):
    """Builds the activation link, sends it to the user and returns the token."""
    token = default_token_generator.make_token(user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    link = f"{settings.FRONTEND_URL}/pages/auth/activate.html?uid={uid}&token={token}"
    logo_url = f"{settings.BACKEND_URL}{static('auth_app/images/logo.png')}"
    html = render_to_string(
        "auth_app/activation_email.html",
        {"user": user, "link": link, "logo_url": logo_url},
    )
    send_mail(
        "Confirm your email",
        f"Please activate your Videoflix account: {link}",
        None,
        [user.email],
        html_message=html,
    )
    return token


def send_password_reset_email(user):
    """Builds the password reset link and sends it to the user."""
    token = default_token_generator.make_token(user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    link = f"{settings.FRONTEND_URL}/pages/auth/confirm_password.html?uid={uid}&token={token}"
    logo_url = f"{settings.BACKEND_URL}{static('auth_app/images/logo.png')}"
    html = render_to_string(
        "auth_app/password_reset_email.html",
        {"link": link, "logo_url": logo_url},
    )
    send_mail(
        "Reset your Password",
        f"Reset your Videoflix password: {link}",
        None,
        [user.email],
        html_message=html,
    )


def get_user_from_uid(uidb64):
    """Returns the user encoded in uidb64, or None if the uid is invalid."""
    try:
        pk = urlsafe_base64_decode(uidb64).decode()
        return User.objects.get(pk=pk)
    except (ValueError, TypeError, OverflowError, User.DoesNotExist):
        return None
