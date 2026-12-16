from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.crypto import constant_time_compare
from django.utils.http import base36_to_int

SECONDS_PER_DAY = 24 * 60 * 60


def is_unconfirmed(user):
    """True for an account whose e-mail was never confirmed: the ones ``accounts.services.get_unconfirmed_users``
    selects for deletion (inactive, never logged in, not staff, not superuser), apart from their age."""
    return (
        not user.is_active and user.last_login is None and not user.is_staff and not user.is_superuser
    )


class TokenGenerator(PasswordResetTokenGenerator):
    """Account activation token (also used by the djoser activation e-mail and the re-activation link).

    The hash covers the user pk, the issue time, ``is_active`` and ``last_login``. ``last_login`` is empty until the
    owner confirms the e-mail (activating logs the user in, which fills it), so for a never-confirmed account the value
    is the same as before ``last_login`` was added and links already sent keep working. Once the account has logged in
    the link stops matching, even if an admin later deactivates the account (which would bring ``is_active`` back to
    the value in the original link). Any later login changes ``last_login`` and also invalidates the link.

    Validity (``timeout_seconds``): the link of a never-confirmed account lasts ``UNCONFIRMED_ACCOUNT_TTL_DAYS`` days,
    the time after which the cron job deletes the account, so the link never outlives it. The link of any other account
    (the re-activation of a blocked account that had already logged in, which the cron never deletes) keeps the
    ``PASSWORD_RESET_TIMEOUT`` of Django. The state used to choose is the one in the hash (``is_active`` and
    ``last_login``), so a link that still matches belongs to the state it was issued in: one generator serves every flow
    and no call site has to choose.
    """

    def timeout_seconds(self, user):
        """Seconds a link made for ``user`` stays valid."""
        if is_unconfirmed(user):
            return settings.UNCONFIRMED_ACCOUNT_TTL_DAYS * SECONDS_PER_DAY
        return settings.PASSWORD_RESET_TIMEOUT

    def valid_days(self, user):
        """Validity in whole days, at least 1 (for the text of the e-mails)."""
        return max(1, self.timeout_seconds(user) // SECONDS_PER_DAY)

    def check_token(self, user, token):
        """Same checks as Django's, with ``timeout_seconds(user)`` in place of ``PASSWORD_RESET_TIMEOUT``.

        Django applies the setting inside ``check_token``, with no hook to change it, so the method is repeated here
        (Django 5.2: ``_make_token_with_timestamp``, ``secret_fallbacks``, ``_num_seconds`` and ``_now``). A wrapper
        that only added a stricter test would cap a longer ``UNCONFIRMED_ACCOUNT_TTL_DAYS`` at the 3 days of
        ``PASSWORD_RESET_TIMEOUT``.
        """
        if not (user and token):
            return False
        try:
            ts_b36, _ = token.split('-')
            ts = base36_to_int(ts_b36)
        except ValueError:
            return False
        for secret in [self.secret, *self.secret_fallbacks]:
            if constant_time_compare(self._make_token_with_timestamp(user, ts, secret), token):
                break
        else:
            return False
        return (self._num_seconds(self._now()) - ts) <= self.timeout_seconds(user)

    def _make_hash_value(self, user, timestamp):
        # Truncate microseconds (as Django does) so that the value is the same whether last_login comes from memory
        # or from a database that does not keep them.
        login_timestamp = '' if user.last_login is None else user.last_login.replace(microsecond=0, tzinfo=None)
        return f'{user.pk}{timestamp}{user.is_active}{login_timestamp}'


account_activation_token = TokenGenerator()
