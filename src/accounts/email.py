import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from djoser import utils
from djoser.email import BaseEmailMessage

from eucs_platform import send_email
from eucs_platform.logger import log_message

from .tokens import account_activation_token, is_unconfirmed

logger = logging.getLogger('project')


def activation_link_context(user):
    """Context of the e-mails with the activation link: the link and how long it lasts.

    ``valid_days`` comes from the same generator that checks the link (``UNCONFIRMED_ACCOUNT_TTL_DAYS`` for a
    never-confirmed account), so the text cannot disagree with the real deadline. ``unconfirmed`` tells the templates
    that the account is deleted when the link expires.
    """
    return {
        'uid': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': account_activation_token.make_token(user),
        'valid_days': account_activation_token.valid_days(user),
        'unconfirmed': is_unconfirmed(user),
    }


def send_activation_email(user, template):
    html_message = render_to_string(template, {
        'user': user,
        'domain': settings.DOMAIN,
        **activation_link_context(user),
    })
    send_email(subject=_('Activate your account!'), to=[user.email], message=html_message)


def _record_email_failure(user, step, error):
    """Record a failed e-mail of the sign-up: ``logger.exception`` (with the traceback) and a ``LogEntry``.

    Call it from inside an ``except`` block. It never raises, so that a failure here (for example in ``log_message``)
    cannot hide the original failure or break the sign-up. Only the user id goes in the log message, not the name or
    the e-mail address.
    """
    logger.exception('Sign-up e-mail failed (%s) for user id=%s', step, user.pk)
    try:
        log_message(user, f'{step} error: {error}')
    except Exception:
        logger.exception('Could not write the LogEntry of the failed sign-up e-mail (%s) for user id=%s', step, user.pk)


def send_new_user_email(user):
    """Send the activation e-mail to the new user and the sign-up notice to the staff.

    The two messages are independent (separate ``try`` blocks): a failure in one is recorded and does not stop or hide
    the other, and nothing is raised, because this runs after the commit and cannot undo the account.

    :return: ``True`` if the activation e-mail was sent, ``False`` if it failed (the user must then be told on screen).
    """
    activation_sent = True
    try:
        profile = user.profile

        with translation.override(profile.language):
            send_activation_email(user, f'accounts/emails/{profile.language}/acc_active_email.html')
    except Exception as e:
        activation_sent = False
        _record_email_failure(user, 'send_activation_email', e)

    try:
        with translation.override(settings.LANGUAGE_CODE):
            notify_message = render_to_string(
                f'accounts/emails/{settings.LANGUAGE_CODE}/notify_new_user.html',
                {
                    'user': user,
                    'site': settings.SITE_NAME,
                    'activation_failed': not activation_sent,
                    'ttl_days': settings.UNCONFIRMED_ACCOUNT_TTL_DAYS,
                }
            )

            send_email(subject=_('New user registration'), to=settings.EMAIL_RECIPIENT_LIST, message=notify_message)
    except Exception as e:
        _record_email_failure(user, 'send_staff_notice', e)

    return activation_sent


def send_welcome_email(user):
    try:
        language = user.profile.language

        with translation.override(language):
            send_email(
                subject=_('Welcome!'),
                message=render_to_string(
                    f'accounts/emails/{language}/welcome_email.html',
                    {'user': user, "domain": settings.DOMAIN, 'reply_to': settings.EMAIL_CONTACT[0]}
                ),
                to=[user.email])
    except Exception as e:
        log_message(user, f'send_welcome_email error: {e}')


def send_password_reset_email(user):
    try:
        send_activation_email(user, f'accounts/emails/{get_language()}/acc-reactive.html')
    except Exception as e:
        log_message(user, f'send_password_reset_email error: {e}')


class LocalizedEmail(BaseEmailMessage):
    """Djoser e-mail rendered in the language preferred by the user."""

    template_file = None
    subject_text = None

    def get_language(self):
        """
        Return the user's preferred language.

        :return: Profile language, or settings.LANGUAGE_CODE when the user has no profile or an unknown language.
        """
        user = self.context.get('user')
        language = getattr(getattr(user, 'profile', None), 'language', None)
        if language not in dict(settings.TRANSLATED_LANGUAGES):
            language = settings.LANGUAGE_CODE
        return language

    def render(self):
        """Render the template of the user's language and set the subject translated to it."""
        language = self.get_language()
        self.template_name = f'accounts/emails/{language}/{self.template_file}'
        with translation.override(language):
            super().render()
            tag = getattr(settings, 'EMAIL_TAG', 'XXX')
            self.subject = f'[{tag}] {self.subject_text}'


class ActivationEmail(LocalizedEmail):
    template_file = 'acc_active_email.html'
    subject_text = _('Activate your account!')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = context.get('user')
        context.update(activation_link_context(user))
        context['uid'] = utils.encode_uid(user.pk)
        context['domain'] = settings.DOMAIN
        return context


class ConfirmationEmail(LocalizedEmail):
    template_file = 'welcome_email.html'
    subject_text = _('Welcome!')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['domain'] = settings.DOMAIN
        context['reply_to'] = settings.EMAIL_CONTACT[0]
        return context


class PasswordResetEmail(LocalizedEmail):
    template_file = 'password-reset-email.html'
    subject_text = _('Password reset')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = context.get('user')
        context['uid'] = utils.encode_uid(user.pk)
        context['token'] = default_token_generator.make_token(user)
        context['domain'] = settings.DOMAIN
        context['PASSWORD_RESET_TIMEOUT_HOURS'] = settings.PASSWORD_RESET_TIMEOUT // 3600
        return context
