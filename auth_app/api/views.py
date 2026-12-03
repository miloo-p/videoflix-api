from django.contrib.auth.tokens import default_token_generator
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from auth_app.utils import get_user_from_uid, send_activation_email

from .serializers import RegistrationSerializer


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
