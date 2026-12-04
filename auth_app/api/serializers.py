from django.contrib.auth import get_user_model
from rest_framework import serializers

User = get_user_model()
GENERIC_ERROR = "Please check your input and try again."


class RegistrationSerializer(serializers.Serializer):
    """Validates the registration data and creates an inactive user."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    confirmed_password = serializers.CharField(write_only=True)

    def validate_email(self, value):
        """Rejects a used email without revealing that it exists."""
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError(GENERIC_ERROR)
        return value

    def validate(self, data):
        """Checks that both passwords match."""
        if data["password"] != data["confirmed_password"]:
            raise serializers.ValidationError(GENERIC_ERROR)
        return data

    def create(self, validated_data):
        """Creates the user with a hashed password, inactive until activation."""
        email = validated_data["email"]
        return User.objects.create_user(
            username=email,
            email=email,
            password=validated_data["password"],
            is_active=False,
        )


class PasswordResetSerializer(serializers.Serializer):
    """Validates the email for a password reset request."""

    email = serializers.EmailField()


class PasswordConfirmSerializer(serializers.Serializer):
    """Validates the new password and its confirmation."""

    new_password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, data):
        """Checks that both passwords match."""
        if data["new_password"] != data["confirm_password"]:
            raise serializers.ValidationError(GENERIC_ERROR)
        return data
