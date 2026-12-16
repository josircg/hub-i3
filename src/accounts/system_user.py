"""
The system user: the author of the ``LogEntry`` rows written by ``eucs_platform.logger.log_message`` when there is no
person to blame (failed e-mails, cron jobs, signals).

It is identified by its **reserved e-mail**, never by its name: the name is free at sign-up, so a lookup by name breaks
(or picks a real person) as soon as someone registers with it. The ``.invalid`` domain (RFC 2606) can never receive
mail, the user is inactive with an unusable password, so nobody can log in as it, and the sign-up form refuses the
address. Migration ``accounts.0002_system_user`` creates it; ``get_system_user`` creates it on demand if it is missing.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password

SYSTEM_USER_EMAIL = 'system@hub-i3.invalid'
SYSTEM_USER_NAME = 'sys'


def exclude_system_user(queryset, field='email'):
    """Remove the system user from a queryset of users (``field='user__email'`` for a queryset of related rows)."""
    return queryset.exclude(**{field: SYSTEM_USER_EMAIL})


def get_system_user():
    """
    Return the system user, creating it if it does not exist. Safe against concurrent callers (unique e-mail).

    An existing user that merely has the name ``sys`` (a person who signed up with it, or the user an old version of
    ``log_message`` created) is left alone: only the reserved e-mail identifies the system user.
    """
    user, _created = get_user_model().objects.get_or_create(
        email=SYSTEM_USER_EMAIL,
        defaults={
            'name': SYSTEM_USER_NAME,
            'is_active': False,
            'password': make_password(None),  # unusable: no login, no password reset
        },
    )
    return user
