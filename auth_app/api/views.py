from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from auth_app.utils import send_activation_email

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
