from django.utils.encoding import force_str
from django.utils.translation import gettext_lazy as _
from djoser.serializers import UserCreateSerializer as DjoserUserCreateSerializer
from rest_framework import serializers
from rest_framework.exceptions import Throttled

from .ratelimit import register_signup, signup_retry_after
from .services import get_user_by_email


class UserCreateSerializer(DjoserUserCreateSerializer):
    """Sign up through the API: the e-mail is stored in lowercase and is unique ignoring case.

    The sign-up is limited per client IP (``accounts.ratelimit``): over the limit the API answers 429 with
    ``Retry-After``. The honeypot of the web form does not apply to JSON clients.
    """

    def validate_email(self, value):
        value = value.strip().lower()
        if get_user_by_email(value) is not None:
            raise serializers.ValidationError(_('A user with that email already exists.'), code='unique')
        return value

    def validate(self, attrs):
        # Only requests that passed the field validation get here, so invalid attempts are not counted
        request = self.context.get('request')
        if request is not None:
            retry_after = signup_retry_after(request)
            if retry_after:
                raise Throttled(
                    wait=retry_after,
                    detail=force_str(_('Too many sign-ups from your network. Please try again later.')),
                )
        return super().validate(attrs)

    def create(self, validated_data):
        user = super().create(validated_data)
        request = self.context.get('request')
        if request is not None:
            register_signup(request)
        return user
