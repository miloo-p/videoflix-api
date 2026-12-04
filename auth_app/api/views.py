from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from auth_app.utils import get_user_from_uid, send_activation_email, send_password_reset_email

from .serializers import PasswordConfirmSerializer, PasswordResetSerializer, RegistrationSerializer


class RegistrationView(APIView):
    """Registers a new user and sends the activation email."""

    permission_classes = [AllowAny]

    def post(self, request):
        """Creates an inactive user and returns user data and activation token."""
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        token = send_activation_email(user)
        body = {"user": {"id": user.id, "email": user.email}, "token": token}
        return Response(body, status=status.HTTP_201_CREATED)


class ActivationView(APIView):
    """Activates a user via the link from the activation email."""

    permission_classes = [AllowAny]

    def get(self, request, uidb64, token):
        """Checks uid and token and activates the user."""
        user = get_user_from_uid(uidb64)
        if user is None or not default_token_generator.check_token(user, token):
            return Response({"message": "Activation failed."}, status=status.HTTP_400_BAD_REQUEST)
        user.is_active = True
        user.save(update_fields=["is_active"])
        return Response({"message": "Account successfully activated."})


class LoginView(TokenObtainPairView):
    """Logs a user in and sets the JWT tokens as HttpOnly cookies."""

    def post(self, request, *args, **kwargs):
        """Checks email and password, returns the user and sets both token cookies."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.user
        response = Response(
            {"detail": "Login successful", "user": {"id": user.id, "username": user.username}}
        )
        response.set_cookie(
            "access_token",
            serializer.validated_data["access"],
            httponly=True,
            secure=True,
            samesite="Lax",
        )
        response.set_cookie(
            "refresh_token",
            serializer.validated_data["refresh"],
            httponly=True,
            secure=True,
            samesite="Lax",
        )
        return response


class CookieTokenRefreshView(TokenRefreshView):
    """Issues a new access token from the refresh_token cookie."""

    def post(self, request, *args, **kwargs):
        """Reads the refresh cookie and sets a new access_token cookie."""
        refresh_token = request.COOKIES.get("refresh_token")
        if refresh_token is None:
            return Response(
                {"detail": "Refresh token not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        serializer = self.get_serializer(data={"refresh": refresh_token})
        try:
            serializer.is_valid(raise_exception=True)
        except TokenError:
            return Response(
                {"detail": "Refresh token is invalid."}, status=status.HTTP_401_UNAUTHORIZED
            )
        access = serializer.validated_data["access"]
        response = Response({"detail": "Token refreshed", "access": access})
        response.set_cookie("access_token", access, httponly=True, secure=True, samesite="Lax")
        return response


class LogoutView(APIView):
    """Logs the user out and invalidates the refresh token."""

    permission_classes = [AllowAny]

    def post(self, request):
        """Blacklists the refresh token and deletes both token cookies."""
        refresh_token = request.COOKIES.get("refresh_token")
        if refresh_token is None:
            return Response(
                {"detail": "Refresh token not found."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            RefreshToken(refresh_token).blacklist()
        except TokenError:
            return Response(
                {"detail": "Refresh token is invalid."}, status=status.HTTP_400_BAD_REQUEST
            )
        message = "Logout successful! All tokens will be deleted. Refresh token is now invalid."
        response = Response({"detail": message})
        response.delete_cookie("access_token")
        response.delete_cookie("refresh_token")
        return response


class PasswordResetView(APIView):
    """Sends a password reset link if the email belongs to a user."""

    permission_classes = [AllowAny]

    def post(self, request):
        """Always answers the same, so nobody can probe which emails exist."""
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = get_user_model().objects.filter(email=serializer.validated_data["email"]).first()
        if user:
            send_password_reset_email(user)
        return Response({"detail": "An email has been sent to reset your password."})


class PasswordConfirmView(APIView):
    """Sets a new password via the link from the reset email."""

    permission_classes = [AllowAny]

    def post(self, request, uidb64, token):
        """Checks uid and token, then saves the new password."""
        user = get_user_from_uid(uidb64)
        if user is None or not default_token_generator.check_token(user, token):
            return Response(
                {"detail": "Password reset failed."}, status=status.HTTP_400_BAD_REQUEST
            )
        serializer = PasswordConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password"])
        return Response({"detail": "Your Password has been successfully reset."})
