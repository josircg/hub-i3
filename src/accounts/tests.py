import re
import smtplib
from datetime import datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest import mock

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib import messages as django_messages
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.core.cache import cache
from django.db import connection
from django.db.models.signals import post_save
from django.http import HttpResponseRedirect
from django.template.loader import get_template, render_to_string
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from contact.models import Subscriber
from eucs_platform import send_email as real_send_email
from eucs_platform.logger import log_message
from profiles.models import Profile
from projects import views as projects_views
from projects.models import Project, ProjectPermission, Status
from resources import views as resources_views

from .cron import DeleteNotConfirmedUsersCronJob, SendNotConfirmedUsersCronJob
from .email import send_new_user_email
from .forms import SignupForm
from .models import ActivationTask
from .services import UserDeletionError, delete_user_account, get_unconfirmed_users
from .system_user import SYSTEM_USER_EMAIL, get_system_user
from .tokens import TokenGenerator, account_activation_token

User = get_user_model()


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    EMAIL_TAG='TST',
    EMAIL_RECIPIENT_LIST=['staff@example.org'],
)
class SignUpTransactionTestCase(TestCase):
    """The user is saved once, already inactive, and the e-mails go out only after the commit."""

    def setUp(self):
        self.saves = []

        def record(sender, instance, created, **kwargs):
            self.saves.append((created, instance.is_active))

        post_save.connect(record, sender=User, weak=False, dispatch_uid='signup-test-record')
        self.addCleanup(post_save.disconnect, sender=User, dispatch_uid='signup-test-record')

    def post_signup(self, **extra):
        data = {
            'email': 'Maria@Example.org',
            'name': 'Maria',
            'language': 'es',
            'password1': 'Tr0ub4dor&3xylophone',
            'password2': 'Tr0ub4dor&3xylophone',
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        data.update(extra)
        return self.client.post(reverse('accounts:signup'), data, secure=True)

    def test_user_is_saved_once_and_inactive(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post_signup(newsletter='on')

        # Post-redirect-get: the POST redirects, the next GET shows the confirmation page
        self.assertRedirects(response, reverse('accounts:signup-done'), fetch_redirect_response=False)
        self.assertEqual(self.saves, [(True, False)])

        user = User.objects.get(email='maria@example.org')
        self.assertFalse(user.is_active)
        self.assertTrue(user.check_password('Tr0ub4dor&3xylophone'))
        self.assertEqual(Profile.objects.get(user=user).language, 'es')
        self.assertFalse(Subscriber.objects.get(email='maria@example.org').valid)
        self.assertEqual(list(get_messages(response.wsgi_request)), [])
        done = self.client.get(response.url, secure=True)
        self.assertEqual(done.status_code, 200)
        self.assertTemplateUsed(done, 'accounts/confirm-email.html')

    def test_emails_are_sent_only_on_commit(self):
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.post_signup()
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(len(callbacks), 1)

        for callback in callbacks:
            callback()
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ['maria@example.org'])
        self.assertEqual(mail.outbox[1].to, ['staff@example.org'])
        self.assertTrue(all(m.subject.startswith('[TST] ') for m in mail.outbox))

    def test_no_subscriber_without_newsletter(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post_signup()
        self.assertFalse(Subscriber.objects.filter(email='maria@example.org').exists())

    def test_failure_midway_leaves_no_user(self):
        client = self.client_class(raise_request_exception=False)
        with (
            mock.patch.object(type(Subscriber.objects), 'subscribe', side_effect=RuntimeError('boom')),
            self.captureOnCommitCallbacks(execute=True) as callbacks,
        ):
            response = client.post(reverse('accounts:signup'), {
                'email': 'maria@example.org',
                'name': 'Maria',
                'language': 'pt-br',
                'password1': 'Tr0ub4dor&3xylophone',
                'password2': 'Tr0ub4dor&3xylophone',
                'newsletter': 'on',
                SignupForm.HONEYPOT_FIELD_NAME: '',
            }, secure=True)

        self.assertEqual(response.status_code, 500)
        self.assertFalse(User.objects.filter(email='maria@example.org').exists())
        self.assertFalse(Profile.objects.filter(user__email='maria@example.org').exists())
        self.assertEqual(callbacks, [])
        # Only the server-error report to the admins may be in the outbox, never the signup e-mails
        recipients = {address for message in mail.outbox for address in message.to}
        self.assertFalse(recipients & {'maria@example.org', 'staff@example.org'})


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    EMAIL_TAG='TST',
    EMAIL_RECIPIENT_LIST=['staff@example.org'],
    SIGNUP_RATE_LIMIT_MAX=2,
    SIGNUP_RATE_LIMIT_WINDOW=3600,
)
class SignUpAbuseLimitTestCase(TestCase):
    """Honeypot on the web form and per-IP limit on completed sign-ups (form and API)."""

    password = 'Tr0ub4dor&3xylophone'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        # The API is closed to the public: user creation is for staff only. A separate client keeps the web form
        # (anonymous only) usable in the same test.
        self.staff = User.objects.create_user(email='staff-api@example.org', password=self.password, is_staff=True)
        self.api_client = self.client_class()
        self.api_client.force_login(self.staff)

    def post_signup(self, n=1, ip='203.0.113.7', headers=None, **extra):
        data = {
            'email': f'user{n}@example.org',
            'name': f'User {n}',
            'language': 'pt-br',
            'password1': self.password,
            'password2': self.password,
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        data.update(extra)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse('accounts:signup'), data, secure=True, REMOTE_ADDR=ip, **(headers or {}))

    def post_api(self, n=1, ip='203.0.113.7', client=None, **headers):
        data = {'email': f'api{n}@example.org', 'name': f'Api {n}', 'password': self.password}
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.api_client).post(
                '/api/auth/users/', data, content_type='application/json', secure=True, REMOTE_ADDR=ip, **headers)

    def test_form_renders_honeypot_field(self):
        response = self.client.get(reverse('accounts:signup'), secure=True)
        self.assertContains(response, f'name="{SignupForm.HONEYPOT_FIELD_NAME}"')

    def test_filled_honeypot_is_rejected(self):
        response = self.post_signup(**{SignupForm.HONEYPOT_FIELD_NAME: 'http://spam.example'})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email='user1@example.org').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_missing_honeypot_is_rejected(self):
        response = self.client.post(reverse('accounts:signup'), {
            'email': 'user1@example.org', 'name': 'User 1', 'language': 'pt-br',
            'password1': self.password, 'password2': self.password,
        }, secure=True)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.filter(email='user1@example.org').exists())

    def test_form_signups_below_the_limit_work(self):
        for n in (1, 2):
            response = self.post_signup(n)
            self.assertRedirects(response, reverse('accounts:signup-done'), fetch_redirect_response=False)
            done = self.client.get(response.url, secure=True)
            self.assertEqual(done.status_code, 200)
            self.assertTemplateUsed(done, 'accounts/confirm-email.html')
        self.assertEqual(User.objects.filter(email__startswith='user').count(), 2)

    def test_form_limit_per_ip(self):
        self.post_signup(1)
        self.post_signup(2)
        response = self.post_signup(3)

        self.assertEqual(response.status_code, 429)
        self.assertTemplateUsed(response, 'accounts/signup.html')
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertTrue(0 < int(response['Retry-After']) <= 3600)
        self.assertFalse(User.objects.filter(email='user3@example.org').exists())
        self.assertEqual(len(mail.outbox), 4)  # 2 sign-ups x (user + staff)

        # Another IP is not affected
        self.assertEqual(self.post_signup(4, ip='203.0.113.8').status_code, 302)

    def test_invalid_attempts_do_not_use_the_quota(self):
        for _attempt in range(3):
            response = self.post_signup(1, password2='different')
            self.assertEqual(response.status_code, 200)
        self.assertEqual(self.post_signup(1).status_code, 302)
        self.assertEqual(self.post_signup(2).status_code, 302)

    def test_limit_uses_x_forwarded_for(self):
        # The proxy address (REMOTE_ADDR) is the same for everybody; the client is the X-Forwarded-For
        first = {'HTTP_X_FORWARDED_FOR': '198.51.100.1'}
        self.post_signup(1, headers=first)
        self.post_signup(2, headers=first)
        self.assertEqual(self.post_signup(3, headers=first).status_code, 429)
        other = {'HTTP_X_FORWARDED_FOR': '198.51.100.2'}
        self.assertEqual(self.post_signup(4, headers=other).status_code, 302)

    def test_limit_expires_with_the_window(self):
        # Replace the module reference only: patching time.time itself would also move the cache expiry
        with mock.patch('accounts.ratelimit.time', mock.Mock(time=lambda: 1_000_000.0)):
            self.post_signup(1)
            self.post_signup(2)
            self.assertEqual(self.post_signup(3).status_code, 429)
        with mock.patch('accounts.ratelimit.time', mock.Mock(time=lambda: 1_000_000.0 + 3601)):
            self.assertEqual(self.post_signup(3).status_code, 302)

    @override_settings(SIGNUP_RATE_LIMIT_MAX=0)
    def test_limit_can_be_disabled(self):
        for n in range(1, 5):
            self.assertEqual(self.post_signup(n).status_code, 302)

    def test_api_signups_below_the_limit_work(self):
        for n in (1, 2):
            response = self.post_api(n)
            self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(User.objects.get(email='api1@example.org').is_active)

    def test_api_limit_per_ip(self):
        self.post_api(1)
        self.post_api(2)
        response = self.post_api(3)

        self.assertEqual(response.status_code, 429)
        self.assertTrue(0 < int(response['Retry-After']) <= 3600)
        self.assertFalse(User.objects.filter(email='api3@example.org').exists())
        self.assertEqual(self.post_api(4, ip='203.0.113.8').status_code, 201)

    def test_api_is_closed_to_anonymous_visitors(self):
        response = self.post_api(1, client=self.client_class())
        self.assertIn(response.status_code, (401, 403))
        self.assertFalse(User.objects.filter(email='api1@example.org').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_api_is_closed_to_non_staff_users(self):
        user = User.objects.create_user(email='plain@example.org', password=self.password)
        client = self.client_class()
        client.force_login(user)
        self.assertEqual(self.post_api(1, client=client).status_code, 403)
        self.assertFalse(User.objects.filter(email='api1@example.org').exists())

    def test_resend_activation_is_closed_to_the_public(self):
        inactive = User.objects.create_user(email='pending@example.org', password=self.password, is_active=False)
        url = '/api/auth/users/resend_activation/'
        body = {'email': inactive.email}

        for client in (self.client_class(), self._login_plain_user()):
            with self.captureOnCommitCallbacks(execute=True):
                response = client.post(url, body, content_type='application/json', secure=True)
            self.assertIn(response.status_code, (401, 403))
        self.assertEqual(len(mail.outbox), 0)

        response = self.api_client.post(url, body, content_type='application/json', secure=True)
        self.assertEqual(response.status_code, 204)
        self.assertEqual([m.to for m in mail.outbox], [['pending@example.org']])

    def test_password_reset_api_stays_public(self):
        response = self.client.post(
            '/api/auth/users/reset_password/', {'email': 'nobody@example.org'},
            content_type='application/json', secure=True)
        self.assertEqual(response.status_code, 204)

    def _login_plain_user(self):
        user = User.objects.create_user(email='plain2@example.org', password=self.password)
        client = self.client_class()
        client.force_login(user)
        return client

    def test_api_does_not_need_the_honeypot(self):
        self.assertEqual(self.post_api(1).status_code, 201)

    def test_api_and_form_share_the_quota(self):
        self.post_api(1)
        self.post_signup(2)
        self.assertEqual(self.post_api(3).status_code, 429)
        self.assertEqual(self.post_signup(3).status_code, 429)


def send_email_failing_for(*blocked_addresses):
    """A ``send_email`` that raises (SMTP down) for the given recipients and delivers everything else."""

    def fake(subject, message, to, **kwargs):
        if set(to) & set(blocked_addresses):
            raise smtplib.SMTPException('smtp down')
        return real_send_email(subject, message, to, **kwargs)

    return fake


EMAIL_SETTINGS = dict(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    EMAIL_TAG='TST',
    EMAIL_RECIPIENT_LIST=['staff@example.org'],
)


@override_settings(**EMAIL_SETTINGS)
class SendNewUserEmailFailureTestCase(TestCase):
    """Each message of the sign-up is sent in its own ``try``: a failure is logged and never raised (O12)."""

    def setUp(self):
        self.user = User.objects.create_user(
            email='maria@example.org', password='Tr0ub4dor&3xylophone', name='Maria', is_active=False)
        self.user.profile.language = 'en'
        self.user.profile.save()
        patcher = mock.patch('accounts.email.logger')
        self.logger = patcher.start()
        self.addCleanup(patcher.stop)

    def log_entries(self, text):
        return LogEntry.objects.filter(object_id=str(self.user.pk), change_message__contains=text)

    def test_success_sends_both_messages(self):
        self.assertTrue(send_new_user_email(self.user))
        self.assertEqual([m.to for m in mail.outbox], [['maria@example.org'], ['staff@example.org']])
        self.assertNotIn('não pôde ser enviado', mail.outbox[1].body)
        self.logger.exception.assert_not_called()

    def test_activation_failure_is_reported_and_staff_is_still_notified(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org')):
            self.assertFalse(send_new_user_email(self.user))

        self.assertEqual([m.to for m in mail.outbox], [['staff@example.org']])
        self.assertIn('não pôde ser enviado', mail.outbox[0].body)
        self.assertEqual(self.logger.exception.call_count, 1)
        self.assertTrue(self.log_entries('send_activation_email').exists())

    def test_staff_failure_does_not_hide_the_activation_result(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('staff@example.org')):
            self.assertTrue(send_new_user_email(self.user))

        self.assertEqual([m.to for m in mail.outbox], [['maria@example.org']])
        self.assertEqual(self.logger.exception.call_count, 1)
        self.assertTrue(self.log_entries('send_staff_notice').exists())
        self.assertFalse(self.log_entries('send_activation_email').exists())

    def test_both_failures_are_reported_separately(self):
        with mock.patch(
            'accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org', 'staff@example.org')
        ):
            self.assertFalse(send_new_user_email(self.user))

        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.logger.exception.call_count, 2)
        self.assertTrue(self.log_entries('send_activation_email').exists())
        self.assertTrue(self.log_entries('send_staff_notice').exists())

    def test_log_messages_carry_the_user_id_and_no_personal_data(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org')):
            send_new_user_email(self.user)

        message = ' '.join(str(arg) for arg in self.logger.exception.call_args.args)
        self.assertIn(str(self.user.pk), message)
        self.assertNotIn('maria', message.lower())

    def test_failure_to_write_the_log_entry_is_not_raised(self):
        with (
            mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org')),
            mock.patch('accounts.email.log_message', side_effect=RuntimeError('log down')),
        ):
            self.assertFalse(send_new_user_email(self.user))

        # The e-mail failure and the LogEntry failure, each with its own traceback
        self.assertEqual(self.logger.exception.call_count, 2)
        # The staff notice still went out
        self.assertEqual([m.to for m in mail.outbox], [['staff@example.org']])


@override_settings(SIGNUP_RATE_LIMIT_MAX=0, UNCONFIRMED_ACCOUNT_TTL_DAYS=2, **EMAIL_SETTINGS)
class SignUpEmailFailureViewTestCase(TransactionTestCase):
    """A failed e-mail is shown on screen and never turns the sign-up into a 500 or undoes the account (O12).

    ``TransactionTestCase`` commits for real, so ``on_commit`` runs before the response is rendered, as in production.
    """

    password = 'Tr0ub4dor&3xylophone'

    def setUp(self):
        patcher = mock.patch('accounts.email.logger')
        self.logger = patcher.start()
        self.addCleanup(patcher.stop)

    def post_signup(self, language='en', **headers):
        data = {
            'email': 'maria@example.org',
            'name': 'Maria',
            'language': language,
            'password1': self.password,
            'password2': self.password,
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        return self.client.post(reverse('accounts:signup'), data, secure=True, follow=True, **headers)

    def assert_account_kept(self):
        user = User.objects.get(email='maria@example.org')
        self.assertFalse(user.is_active)
        self.assertTrue(Profile.objects.filter(user=user).exists())

    def test_success_shows_no_warning(self):
        response = self.post_signup(headers={'Accept-Language': 'en'})
        self.assertEqual(response.redirect_chain, [(reverse('accounts:signup-done'), 302)])
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirm-email.html')
        self.assertNotIn('activation_email_failed', response.context)
        self.assertContains(response, 'We sent you an email')
        self.assertNotContains(response, 'could not send the activation email')

    def test_activation_failure_warns_the_user_and_keeps_the_account(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org')):
            response = self.post_signup(headers={'Accept-Language': 'en'})

        # The failure travels to the confirmation page through the session
        self.assertEqual(response.redirect_chain, [(reverse('accounts:signup-done'), 302)])
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirm-email.html')
        self.assertTrue(response.context['activation_email_failed'])
        self.assertContains(response, 'Your account was created, but we could not send the activation email.')
        self.assertContains(response, 'Or wait 2 days and sign up again')
        self.assertContains(response, f'href="{reverse("contact")}"')
        self.assertNotContains(response, 'We sent you an email')
        self.assertContains(response, '<strong>maria@example.org</strong>')
        self.assertIs(self.client.session['signup_done']['activation_failed'], True)
        self.assert_account_kept()
        self.assertEqual(self.logger.exception.call_count, 1)
        # The staff is told the activation e-mail failed
        self.assertEqual([m.to for m in mail.outbox], [['staff@example.org']])
        self.assertIn('não pôde ser enviado', mail.outbox[0].body)

    def test_warning_is_translated(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('maria@example.org')):
            response = self.post_signup(language='pt-br', headers={'Accept-Language': 'pt-br'})
        self.assertContains(response, 'Sua conta foi criada, mas não conseguimos enviar o e-mail de ativação.')
        self.assertContains(response, 'Ou aguarde 2 dias')

        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('es@example.org')):
            self.client.logout()
            data = {
                'email': 'es@example.org', 'name': 'Es', 'language': 'es',
                'password1': self.password, 'password2': self.password, SignupForm.HONEYPOT_FIELD_NAME: '',
            }
            response = self.client.post(
                reverse('accounts:signup'), data, secure=True, follow=True, headers={'Accept-Language': 'es'})
        self.assertContains(response, 'no pudimos enviar el correo electrónico de activación')

    def test_staff_failure_does_not_change_the_screen(self):
        with mock.patch('accounts.email.send_email', side_effect=send_email_failing_for('staff@example.org')):
            response = self.post_signup(headers={'Accept-Language': 'en'})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'We sent you an email')
        self.assertNotContains(response, 'could not send the activation email')
        self.assertEqual([m.to for m in mail.outbox], [['maria@example.org']])
        self.assertEqual(self.logger.exception.call_count, 1)
        self.assert_account_kept()

    def test_failure_of_every_step_is_not_a_server_error(self):
        client = self.client_class(raise_request_exception=False)
        data = {
            'email': 'maria@example.org', 'name': 'Maria', 'language': 'en',
            'password1': self.password, 'password2': self.password, SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        with (
            mock.patch('accounts.email.send_email', side_effect=smtplib.SMTPException('smtp down')),
            mock.patch('accounts.email.log_message', side_effect=RuntimeError('log down')),
        ):
            response = client.post(
                reverse('accounts:signup'), data, secure=True, follow=True, headers={'Accept-Language': 'en'})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['activation_email_failed'])
        self.assertEqual(len(mail.outbox), 0)
        self.assert_account_kept()
        self.assertEqual(self.logger.exception.call_count, 4)


@override_settings(SIGNUP_RATE_LIMIT_MAX=0, **EMAIL_SETTINGS)
class SignUpEmailFailureDeferredTestCase(TestCase):
    """When ``on_commit`` is deferred (an outer transaction), the failure is not known before the response."""

    def test_deferred_failure_keeps_the_account_and_is_logged(self):
        data = {
            'email': 'maria@example.org', 'name': 'Maria', 'language': 'en',
            'password1': 'Tr0ub4dor&3xylophone', 'password2': 'Tr0ub4dor&3xylophone',
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        with (
            mock.patch('accounts.email.logger') as logger,
            mock.patch('accounts.email.send_email', side_effect=smtplib.SMTPException('smtp down')),
            self.captureOnCommitCallbacks(execute=True),
        ):
            response = self.client.post(reverse('accounts:signup'), data, secure=True, follow=True)

        self.assertEqual(response.redirect_chain, [(reverse('accounts:signup-done'), 302)])
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('activation_email_failed', response.context)
        self.assertTrue(User.objects.filter(email='maria@example.org', is_active=False).exists())
        self.assertTrue(logger.exception.called)


MIGRATION_0002 = import_module('accounts.migrations.0002_system_user')
STRONG_PASSWORD = 'Tr0ub4dor&3xylophone'


@override_settings(**EMAIL_SETTINGS)
class SystemUserTestCase(TestCase):
    """``log_message`` signs with a system user found by its reserved e-mail, never by name (O9)."""

    def setUp(self):
        self.person = User.objects.create_user(email='maria@example.org', password=STRONG_PASSWORD, name='Maria')

    def system_users(self):
        return User.objects.filter(email=SYSTEM_USER_EMAIL)

    def last_entry(self):
        return LogEntry.objects.get(object_id=str(self.person.pk), change_message='something happened')

    def test_system_user_is_inactive_unusable_and_hidden(self):
        user = get_system_user()

        self.assertEqual(user.email, SYSTEM_USER_EMAIL)
        self.assertTrue(SYSTEM_USER_EMAIL.endswith('.invalid'))  # RFC 2606: never receives mail
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.profile.profileVisible)  # not in the public profile list or the search index
        self.assertFalse(Subscriber.objects.filter(email__iexact=SYSTEM_USER_EMAIL).exists())

    def test_get_system_user_is_idempotent(self):
        first = get_system_user()
        self.assertEqual(get_system_user().pk, first.pk)
        self.assertEqual(self.system_users().count(), 1)

    def test_system_user_is_created_on_demand_when_missing(self):
        self.system_users().delete()

        user = get_system_user()

        self.assertEqual(self.system_users().get().pk, user.pk)
        self.assertTrue(Profile.objects.filter(user=user).exists())

    def test_log_message_signs_with_the_system_user(self):
        log_message(self.person, 'something happened')

        self.assertEqual(self.last_entry().user, get_system_user())
        self.assertEqual(self.system_users().count(), 1)

    def test_log_message_signs_with_the_given_user(self):
        log_message(self.person, 'something happened', self.person)

        self.assertEqual(self.last_entry().user, self.person)
        self.assertFalse(self.system_users().exists() and LogEntry.objects.filter(user=get_system_user()).exists())

    def test_log_message_creates_the_system_user_on_demand(self):
        self.system_users().delete()

        log_message(self.person, 'something happened')

        self.assertEqual(self.last_entry().user.email, SYSTEM_USER_EMAIL)

    def test_log_message_keeps_working_with_ordinary_users_named_sys(self):
        # Two people signed up with the name `sys` (the name is free at sign-up): the old lookup by name raised
        # MultipleObjectsReturned and the LogEntry was lost.
        first = User.objects.create_user(email='sys1@example.org', password=STRONG_PASSWORD, name='sys')
        second = User.objects.create_user(email='sys2@example.org', password=STRONG_PASSWORD, name='sys')
        self.system_users().delete()

        log_message(self.person, 'something happened')

        entry = self.last_entry()
        self.assertEqual(entry.user.email, SYSTEM_USER_EMAIL)
        self.assertNotIn(entry.user, [first, second])
        self.assertTrue(User.objects.get(pk=first.pk).is_active)
        self.assertTrue(User.objects.get(pk=second.pk).is_active)

    def test_log_message_does_not_adopt_the_legacy_sys_user(self):
        # Old versions created `sys` with an empty e-mail and active; it stays as it was
        legacy = User.objects.create(email='', name='sys', is_active=True)

        log_message(self.person, 'something happened')

        self.assertNotEqual(self.last_entry().user, legacy)
        legacy.refresh_from_db()
        self.assertEqual((legacy.email, legacy.name, legacy.is_active), ('', 'sys', True))

    def test_signup_cannot_take_the_reserved_email(self):
        data = {
            'email': SYSTEM_USER_EMAIL.upper(), 'name': 'Mallory', 'language': 'en',
            'password1': STRONG_PASSWORD, 'password2': STRONG_PASSWORD,
        }
        for row_exists in (True, False):
            with self.subTest(row_exists=row_exists):
                if not row_exists:
                    self.system_users().delete()
                form = SignupForm(data)
                self.assertFalse(form.is_valid())
                self.assertIn('email', form.errors)

    def test_cron_does_not_delete_the_system_user(self):
        system = get_system_user()
        stale = User.objects.create_user(email='stale@example.org', name='Stale', is_active=False)
        User.objects.filter(pk__in=[system.pk, stale.pk]).update(date_joined=timezone.now() - timedelta(days=30))
        log_message(self.person, 'something happened')

        self.assertEqual(get_unconfirmed_users().get().pk, stale.pk)
        DeleteNotConfirmedUsersCronJob().do()

        self.assertFalse(User.objects.filter(pk=stale.pk).exists())
        self.assertTrue(self.system_users().exists())
        self.assertEqual(self.last_entry().user, system)

    def test_delete_user_account_refuses_the_system_user(self):
        system = get_system_user()

        with self.assertRaises(UserDeletionError):
            delete_user_account(system)

        self.assertTrue(self.system_users().exists())

    def test_unconfirmed_users_report_does_not_count_the_system_user(self):
        get_system_user()

        def report():
            with mock.patch('accounts.cron.send_email') as send, translation.override('en'):
                SendNotConfirmedUsersCronJob().do()
            return send.call_args.args[1]

        self.assertIn('There are 0 users', report())
        User.objects.create_user(email='new@example.org', name='New', is_active=False)
        self.assertIn('There is 1 user', report())

    def test_permission_pickers_do_not_offer_the_system_user(self):
        get_system_user()

        for get_other_users in (projects_views.getOtherUsers, resources_views.getOtherUsers):
            with self.subTest(get_other_users=get_other_users.__module__):
                emails = [email for _name, email in get_other_users(self.person)]
                self.assertNotIn(SYSTEM_USER_EMAIL, emails)

    def test_admin_user_list_shows_the_system_user(self):
        # The list reads ``user.profile``: the system user must have one
        get_system_user()
        admin_user = User.objects.create_superuser(email='admin@example.org', password=STRONG_PASSWORD, name='Admin')
        self.client.force_login(admin_user)

        response = self.client.get(reverse('admin:authtools_user_changelist'), secure=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, SYSTEM_USER_EMAIL)

    def test_migration_creates_the_system_user_once_and_leaves_namesakes_alone(self):
        legacy = User.objects.create(email='', name='sys', is_active=True)
        self.system_users().delete()
        schema_editor = SimpleNamespace(connection=connection)

        MIGRATION_0002.create_system_user(django_apps, schema_editor)
        MIGRATION_0002.create_system_user(django_apps, schema_editor)  # idempotent

        system = self.system_users().get()
        self.assertEqual((system.name, system.is_active, system.has_usable_password()), ('sys', False, False))
        self.assertTrue(Profile.objects.filter(user=system).exists())
        legacy.refresh_from_db()
        self.assertTrue(legacy.is_active)

    def test_migration_reverse_keeps_the_user_that_signed_log_entries(self):
        schema_editor = SimpleNamespace(connection=connection)

        log_message(self.person, 'something happened')
        MIGRATION_0002.remove_system_user(django_apps, schema_editor)
        self.assertTrue(self.system_users().exists())  # its audit trail would be deleted with it

        LogEntry.objects.filter(user__email=SYSTEM_USER_EMAIL).delete()
        MIGRATION_0002.remove_system_user(django_apps, schema_editor)
        self.assertFalse(self.system_users().exists())
        self.assertFalse(Profile.objects.filter(user__email=SYSTEM_USER_EMAIL).exists())


# Tasks run by ActivationTaskActivationTestCase through ``ActivationTask.execute_task`` (module ``accounts.tests``).
TASK_CALLS = []


def recording_task(request, label, redirect_to=None):
    TASK_CALLS.append(label)
    return HttpResponseRedirect(redirect_to) if redirect_to else None


def failing_task(request, label):
    TASK_CALLS.append(label)
    raise RuntimeError('task failed for secret@example.org')


def half_done_task(request, label):
    """Writes something and then fails: the write must not survive."""
    Subscriber.objects.create(name='Half', email='half@example.org')
    raise RuntimeError('half done')


@override_settings(**EMAIL_SETTINGS)
class ActivationTaskActivationTestCase(TestCase):
    """``activate`` runs every pending task of the e-mail and never answers 500 after consuming the token (O15, O21)."""

    def setUp(self):
        TASK_CALLS.clear()
        self.user = User.objects.create_user(
            email='maria@example.org', password='Tr0ub4dor&3xylophone', name='Maria', is_active=False)
        self.user.profile.language = 'en'
        self.user.profile.save()
        patcher = mock.patch('accounts.services.logger')
        self.logger = patcher.start()
        self.addCleanup(patcher.stop)

    def activation_url(self, token=None):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        return reverse('accounts:activate', args=[uid, token or account_activation_token.make_token(self.user)])

    def activate(self, token=None):
        return self.client.get(self.activation_url(token), secure=True)

    def add_task(self, func='recording_task', email='maria@example.org', **kwargs):
        kwargs.setdefault('label', f'{func}-{ActivationTask.objects.count()}')
        return ActivationTask.objects.create(
            email=email, task_module='accounts.tests', task_name=func, task_kwargs=kwargs, task_description='test')

    def assert_activated(self, response):
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)
        self.assertNotEqual(response.status_code, 500)

    def test_without_task_shows_the_confirmation_page(self):
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirmation-account.html')

    def test_one_task_runs_and_is_deleted(self):
        self.add_task(label='only')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(TASK_CALLS, ['only'])
        self.assertFalse(ActivationTask.objects.exists())
        self.assertTemplateUsed(response, 'accounts/confirmation-account.html')

    def test_several_tasks_with_different_case_all_run(self):
        self.add_task(label='a', email='Maria@Example.org')
        self.add_task(label='b', email='maria@example.org')
        self.add_task(label='c', email='MARIA@EXAMPLE.ORG')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(TASK_CALLS, ['a', 'b', 'c'])
        self.assertFalse(ActivationTask.objects.exists())

    def test_tasks_of_other_e_mails_are_left_alone(self):
        other = self.add_task(label='other', email='other@example.org')
        self.add_task(label='mine')
        self.activate()
        self.assertEqual(TASK_CALLS, ['mine'])
        self.assertEqual(list(ActivationTask.objects.all()), [other])

    def test_first_response_is_returned_and_the_cookie_is_set(self):
        self.add_task(label='first', redirect_to='/first/')
        self.add_task(label='second', redirect_to='/second/')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(TASK_CALLS, ['first', 'second'])
        self.assertRedirects(response, '/first/', fetch_redirect_response=False)
        self.assertIn('django_language', response.cookies)
        self.assertFalse(ActivationTask.objects.exists())

    def test_failing_task_does_not_answer_500_and_is_kept_and_logged(self):
        task = self.add_task('failing_task', label='boom')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirmation-account.html')
        self.assertEqual(TASK_CALLS, ['boom'])
        self.assertTrue(ActivationTask.objects.filter(pk=task.pk).exists())
        # logger.exception: only ids, no name or e-mail in the message
        self.assertEqual(self.logger.exception.call_count, 1)
        logged = repr(self.logger.exception.call_args)
        self.assertIn(str(self.user.pk), logged)
        for personal in ('Maria', 'maria@example.org', 'secret@example.org'):
            self.assertNotIn(personal, logged)
        # LogEntry on the user for the staff, without the exception text
        entry = LogEntry.objects.get(object_id=str(self.user.pk), change_message__contains='failed')
        self.assertIn(f'Activation task {task.pk}', entry.change_message)
        self.assertIn('RuntimeError', entry.change_message)
        self.assertNotIn('secret@example.org', entry.change_message)

    def test_failing_task_does_not_stop_the_others(self):
        failing = self.add_task('failing_task', label='boom')
        self.add_task(label='ok-1')
        self.add_task(label='ok-2')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(TASK_CALLS, ['boom', 'ok-1', 'ok-2'])
        self.assertEqual(list(ActivationTask.objects.all()), [failing])

    def test_failing_task_before_a_redirect_still_returns_the_redirect(self):
        self.add_task('failing_task', label='boom')
        self.add_task(label='ok', redirect_to='/ok/')
        response = self.activate()
        self.assertRedirects(response, '/ok/', fetch_redirect_response=False)

    def test_failed_task_is_rolled_back(self):
        self.add_task('half_done_task', label='half')
        response = self.activate()
        self.assert_activated(response)
        self.assertFalse(Subscriber.objects.filter(email='half@example.org').exists())
        self.assertEqual(ActivationTask.objects.count(), 1)

    def test_unknown_task_function_is_a_failure_too(self):
        self.add_task('does_not_exist')
        response = self.activate()
        self.assert_activated(response)
        self.assertEqual(self.logger.exception.call_count, 1)
        self.assertEqual(ActivationTask.objects.count(), 1)

    def test_failure_to_write_the_log_entry_is_not_raised(self):
        self.add_task('failing_task', label='boom')
        with mock.patch('accounts.services.log_message', side_effect=RuntimeError('log down')):
            response = self.activate()
        self.assert_activated(response)
        self.assertEqual(self.logger.exception.call_count, 2)

    def test_used_token_is_refused_and_tasks_do_not_run_again(self):
        token = account_activation_token.make_token(self.user)
        self.add_task('failing_task', label='boom')
        self.activate(token)
        TASK_CALLS.clear()
        self.client.logout()
        response = self.activate(token)
        self.assertTemplateUsed(response, 'accounts/confirm-error.html')
        self.assertEqual(TASK_CALLS, [])

    def test_invalid_token_refuses_and_runs_nothing(self):
        self.add_task(label='never')
        response = self.activate('abc-123')
        self.assertTemplateUsed(response, 'accounts/confirm-error.html')
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(TASK_CALLS, [])
        self.assertEqual(ActivationTask.objects.count(), 1)


@override_settings(**EMAIL_SETTINGS)
class ProjectInvitationActivationTestCase(TestCase):
    """Two invitations to different projects for the same e-mail are both granted on activation (O15)."""

    def setUp(self):
        owner = User.objects.create_user(email='owner@example.org', password='Tr0ub4dor&3xylophone', name='Owner')
        status = Status.objects.create(status='Active')
        self.projects = [
            Project.objects.create(creator=owner, name=f'Project {i}', description='d', status=status)
            for i in range(2)
        ]
        self.user = User.objects.create_user(
            email='maria@example.org', password='Tr0ub4dor&3xylophone', name='Maria', is_active=False)
        self.user.profile.language = 'en'
        self.user.profile.save()
        for project in self.projects:
            ActivationTask.objects.create(
                email='maria@example.org', task_module='projects.views', task_name='project_invitation',
                task_kwargs={'project_id': project.pk}, task_description='invitation')

    def activate(self):
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        url = reverse('accounts:activate', args=[uid, account_activation_token.make_token(self.user)])
        return self.client.get(url, secure=True)

    def test_every_invitation_is_granted(self):
        response = self.activate()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('project', kwargs={'pk': self.projects[0].pk}))
        granted = ProjectPermission.objects.filter(user=self.user, accepted=True)
        self.assertEqual(sorted(granted.values_list('project_id', flat=True)), sorted(p.pk for p in self.projects))
        self.assertFalse(ActivationTask.objects.exists())

    def test_an_invitation_does_not_open_another_project(self):
        self.user.is_active = True
        self.user.save()
        self.client.force_login(self.user)
        ActivationTask.objects.exclude(task_kwargs__project_id=self.projects[0].pk).delete()
        response = self.client.get(reverse('project_invitation', args=[self.projects[1].pk]), secure=True)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ProjectPermission.objects.filter(user=self.user).exists())


VALID_ORCID = '0000-0002-1825-0097'
VALID_ORCID_WITH_X = '0000-0002-1694-233X'


class OrcidFormatTestCase(TestCase):
    """The format (and check digit) of the ORCID iD is checked; whether it exists at orcid.org is not."""

    def test_validate_orcid_accepts_real_ids(self):
        from utilities.clean import validate_orcid
        self.assertTrue(validate_orcid(VALID_ORCID))
        self.assertTrue(validate_orcid(VALID_ORCID_WITH_X))

    def test_validate_orcid_rejects_bad_format_and_check_digit(self):
        from utilities.clean import validate_orcid
        for value in (
            None, '', '0000-0002-1825-0098', '0000-0002-1694-2330', '0000000218250097', '0000-0002-1825-009',
            '0000-0002-1825-00971', 'abcd-0002-1825-0097', '0000-0002-1825-009x', 'X000-0002-1825-0097',
            'https://orcid.org/' + VALID_ORCID, ' ' + VALID_ORCID,
        ):
            with self.subTest(value=value):
                self.assertFalse(validate_orcid(value))

    def test_normalize_orcid(self):
        from utilities.clean import normalize_orcid
        self.assertEqual(normalize_orcid(' https://orcid.org/' + VALID_ORCID + '/ '), VALID_ORCID)
        self.assertEqual(normalize_orcid('http://www.orcid.org/' + VALID_ORCID), VALID_ORCID)
        self.assertEqual(normalize_orcid('0000-0002-1694-233x'), VALID_ORCID_WITH_X)
        self.assertEqual(normalize_orcid(None), '')

    def test_validate_orcid_does_not_use_the_network(self):
        from utilities.clean import validate_orcid
        with mock.patch('utilities.clean.requests.get', side_effect=AssertionError('network used')) as get:
            validate_orcid(VALID_ORCID)
        get.assert_not_called()


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    EMAIL_TAG='TST',
    EMAIL_RECIPIENT_LIST=['staff@example.org'],
    SIGNUP_RATE_LIMIT_MAX=0,
)
class SignUpOrcidTestCase(TestCase):
    def post_signup(self, **extra):
        data = {
            'email': 'maria@example.org',
            'name': 'Maria',
            'language': 'pt-br',
            'password1': 'Tr0ub4dor&3xylophone',
            'password2': 'Tr0ub4dor&3xylophone',
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        data.update(extra)
        return self.client.post(reverse('accounts:signup'), data, secure=True)

    def setUp(self):
        # The sign-up must never contact orcid.org (Profile.save used to do it)
        patcher = mock.patch('utilities.clean.requests.get', side_effect=AssertionError('network used'))
        self.requests_get = patcher.start()
        self.addCleanup(patcher.stop)

    def test_form_has_the_optional_orcid_field(self):
        response = self.client.get(reverse('accounts:signup'), secure=True)
        self.assertContains(response, 'name="orcid"')
        self.assertFalse(response.context['form'].fields['orcid'].required)

    def test_valid_orcid_is_saved_in_the_profile(self):
        response = self.post_signup(orcid=VALID_ORCID_WITH_X.lower())
        self.assertRedirects(response, reverse('accounts:signup-done'), fetch_redirect_response=False)
        self.assertEqual(Profile.objects.get(user__email='maria@example.org').orcid, VALID_ORCID_WITH_X)
        self.requests_get.assert_not_called()

    def test_orcid_url_is_reduced_to_the_id(self):
        self.post_signup(orcid=' https://orcid.org/' + VALID_ORCID)
        self.assertEqual(Profile.objects.get(user__email='maria@example.org').orcid, VALID_ORCID)

    def test_orcid_is_optional(self):
        for orcid in ('', '   '):
            with self.subTest(orcid=orcid):
                User.objects.filter(email='maria@example.org').delete()
                response = self.post_signup(orcid=orcid)
                self.assertEqual(response.status_code, 302)
                self.assertIsNone(Profile.objects.get(user__email='maria@example.org').orcid)

    def test_missing_field_is_accepted(self):
        response = self.post_signup()
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(Profile.objects.get(user__email='maria@example.org').orcid)

    def test_invalid_orcid_is_rejected_without_creating_the_account(self):
        for orcid in ('0000-0002-1825-0098', '1234', 'not-an-orcid', '0000-0002-1825-009X'):
            with self.subTest(orcid=orcid):
                response = self.post_signup(orcid=orcid)
                self.assertEqual(response.status_code, 200)
                self.assertIn('orcid', response.context['form'].errors)
                self.assertTemplateUsed(response, 'accounts/signup.html')
                self.assertFalse(User.objects.filter(email='maria@example.org').exists())
        self.assertEqual(len(mail.outbox), 0)
        self.requests_get.assert_not_called()


class LegacyTokenGenerator(TokenGenerator):
    """The generator as it was before ``last_login`` entered the hash: pk, issue time and ``is_active`` only."""

    def _make_hash_value(self, user, timestamp):
        return str(user.pk) + str(timestamp) + str(user.is_active)


@override_settings(**EMAIL_SETTINGS)
class ActivationLinkTestCase(TestCase):
    """The activation link works once and does not come back when an admin deactivates the account (O7)."""

    PASSWORD = 'Tr0ub4dor&3xylophone'

    def setUp(self):
        self.user = User.objects.create_user(
            email='maria@example.org', password=self.PASSWORD, name='Maria', is_active=False)
        self.user.profile.language = 'en'
        self.user.profile.save()

    def uid(self):
        return urlsafe_base64_encode(force_bytes(self.user.pk))

    def get(self, token, client=None, uid=None, query=''):
        url = reverse('accounts:activate', args=[uid or self.uid(), token])
        return (client or self.client).get(url + query, secure=True)

    def assert_accepted(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirmation-account.html')
        self.assertTemplateNotUsed(response, 'accounts/confirm-error.html')

    def assert_refused(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirm-error.html')
        self.assertTemplateNotUsed(response, 'accounts/confirmation-account.html')

    def assert_state(self, is_active):
        self.user.refresh_from_db()
        self.assertEqual(self.user.is_active, is_active)

    def test_valid_link_activates_and_logs_in(self):
        token = account_activation_token.make_token(self.user)
        response = self.get(token)
        self.assert_accepted(response)
        self.assert_state(True)
        self.assertIsNotNone(self.user.last_login)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.user.pk)

    def test_used_link_does_not_work_again(self):
        token = account_activation_token.make_token(self.user)
        self.assert_accepted(self.get(token))
        mail.outbox.clear()
        other = self.client_class()
        self.assert_refused(self.get(token, client=other))
        self.assertNotIn('_auth_user_id', other.session)
        self.assertEqual(len(mail.outbox), 0)  # no second welcome e-mail

    def test_deactivated_account_is_not_reactivated_by_the_old_link(self):
        token = account_activation_token.make_token(self.user)
        self.assert_accepted(self.get(token))
        # The admin blocks the account that has just been activated (the link is still within its deadline)
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        other = self.client_class()
        self.assert_refused(self.get(token, client=other))
        self.assert_refused(self.get(token, client=other, query='?reactivate'))
        self.assert_state(False)
        self.assertNotIn('_auth_user_id', other.session)

    def test_deactivated_account_with_a_later_login_is_not_reactivated(self):
        token = account_activation_token.make_token(self.user)
        self.assert_accepted(self.get(token))
        later = self.client_class()
        self.assertTrue(later.login(email='maria@example.org', password=self.PASSWORD))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assert_refused(self.get(token, client=self.client_class()))
        self.assert_state(False)

    def test_login_after_activation_invalidates_a_link_made_before_it(self):
        """A re-activation link (blocked account that had logged in) stops at the next login."""
        self.user.is_active = True
        self.user.save()
        self.client.login(email='maria@example.org', password=self.PASSWORD)
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)
        token = account_activation_token.make_token(self.user)
        self.assertTrue(account_activation_token.check_token(self.user, token))
        self.user.last_login = self.user.last_login + timedelta(seconds=5)  # a normal login later on
        self.assertFalse(account_activation_token.check_token(self.user, token))

    def test_reactivation_link_of_a_blocked_account_works_once(self):
        """The blocked account has logged in before: a link made after the block is valid until it is used."""
        User.objects.filter(pk=self.user.pk).update(is_active=True, last_login=timezone.now() - timedelta(days=1))
        User.objects.filter(pk=self.user.pk).update(is_active=False)  # blocked by the brute-force middleware
        self.user.refresh_from_db()
        token = account_activation_token.make_token(self.user)
        self.assert_accepted(self.get(token, query='?reactivate'))
        self.assert_state(True)
        self.assertEqual(len(mail.outbox), 0)  # reactivate: no welcome e-mail
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assert_refused(self.get(token, client=self.client_class(), query='?reactivate'))
        self.assert_state(False)

    def test_tampered_token_or_uid_is_refused(self):
        token = account_activation_token.make_token(self.user)
        timestamp, digest = token.split('-')
        changed = ('0' if digest[0] != '0' else '1') + digest[1:]
        bad_tokens = (
            f'{timestamp}-{changed}', f'{timestamp}-{digest[:-1]}', token + 'x', 'not-a-token', f'zzzzzz-{digest}')
        for bad in bad_tokens:
            with self.subTest(token=bad):
                self.assert_refused(self.get(bad))
        other = User.objects.create_user(email='other@example.org', password=self.PASSWORD, name='O', is_active=False)
        self.assert_refused(self.get(token, uid=urlsafe_base64_encode(force_bytes(other.pk))))
        self.assert_refused(self.get(token, uid='!!!'))
        self.assert_refused(self.get(token, uid=urlsafe_base64_encode(force_bytes(10 ** 9))))
        self.assert_state(False)
        other.refresh_from_db()
        self.assertFalse(other.is_active)

    def test_expired_link_is_refused(self):
        token = account_activation_token.make_token(self.user)
        later = datetime.now() + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT + 60)
        with mock.patch.object(account_activation_token, '_now', return_value=later):
            self.assert_refused(self.get(token))
        self.assert_state(False)

    def test_link_of_a_never_confirmed_account_stays_valid_until_the_deadline(self):
        token = account_activation_token.make_token(self.user)
        almost = datetime.now() + timedelta(days=settings.UNCONFIRMED_ACCOUNT_TTL_DAYS, seconds=-60)
        with mock.patch.object(account_activation_token, '_now', return_value=almost):
            self.assertTrue(account_activation_token.check_token(self.user, token))
            self.assert_accepted(self.get(token))
        self.assert_state(True)

    def test_link_sent_before_the_change_still_works_for_a_never_confirmed_account(self):
        """A never-confirmed account has ``last_login`` empty, so the hash is the same as in the old format."""
        self.assertIsNone(self.user.last_login)
        old_token = LegacyTokenGenerator().make_token(self.user)
        self.assertTrue(account_activation_token.check_token(self.user, old_token))
        self.assert_accepted(self.get(old_token))
        self.assert_state(True)

    def test_new_and_old_formats_produce_the_same_token_without_last_login(self):
        fixed = datetime(2030, 1, 1)
        with (
            mock.patch.object(account_activation_token, '_now', return_value=fixed),
            mock.patch.object(LegacyTokenGenerator, '_now', return_value=fixed),
        ):
            self.assertEqual(
                account_activation_token.make_token(self.user), LegacyTokenGenerator().make_token(self.user))
            self.user.last_login = timezone.now()
            self.assertNotEqual(
                account_activation_token.make_token(self.user), LegacyTokenGenerator().make_token(self.user))

    def test_old_link_of_an_account_that_had_logged_in_is_refused(self):
        """Old format + a user that already logged in: the old link no longer matches (the very point of the change)."""
        old_token = LegacyTokenGenerator().make_token(self.user)  # issued while inactive and never confirmed
        self.assert_accepted(self.get(old_token))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assert_refused(self.get(old_token, client=self.client_class()))
        self.assert_state(False)

    def test_known_limit_account_activated_by_the_admin_without_login(self):
        """Without ``last_login`` nothing marks the activation: the link is refused while the admin keeps the account
        active, and valid again if the admin deactivates it before anyone logs in (the cron deletes such an account
        after UNCONFIRMED_ACCOUNT_TTL_DAYS days anyway)."""
        token = account_activation_token.make_token(self.user)
        User.objects.filter(pk=self.user.pk).update(is_active=True)
        self.assert_refused(self.get(token, client=self.client_class()))
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertTrue(account_activation_token.check_token(User.objects.get(pk=self.user.pk), token))


def link_in_mail(message):
    """The activation path (``/activate/<uid>/<token>/``) found in the body of an e-mail."""
    return re.search(r'/activate/[\w-]+/[\w-]+/', message.body).group(0)


@override_settings(**EMAIL_SETTINGS, UNCONFIRMED_ACCOUNT_TTL_DAYS=2, PASSWORD_RESET_TIMEOUT=3 * 24 * 3600)
class ActivationLinkDeadlineTestCase(TestCase):
    """The link of a never-confirmed account lasts as long as the account; other links keep their deadline (O25)."""

    PASSWORD = 'Tr0ub4dor&3xylophone'

    def setUp(self):
        self.user = User.objects.create_user(
            email='maria@example.org', password=self.PASSWORD, name='Maria', is_active=False)
        self.user.profile.language = 'en'
        self.user.profile.save()

    def uid(self, user=None):
        return urlsafe_base64_encode(force_bytes((user or self.user).pk))

    def after(self, **delta):
        """Patch the clock of the generator so that it is ``delta`` after now."""
        return mock.patch.object(account_activation_token, '_now', return_value=datetime.now() + timedelta(**delta))

    def visit(self, token, user=None, query=''):
        url = reverse('accounts:activate', args=[self.uid(user), token])
        return self.client_class().get(url + query, secure=True)

    def assert_accepted(self, response):
        self.assertTemplateUsed(response, 'accounts/confirmation-account.html')
        self.assertTemplateNotUsed(response, 'accounts/confirm-error.html')

    def assert_refused(self, response):
        self.assertTemplateUsed(response, 'accounts/confirm-error.html')
        self.assertTemplateNotUsed(response, 'accounts/confirmation-account.html')

    def blocked_account(self):
        """An account that had logged in and was then blocked (brute force), like the ones with a re-activation link."""
        user = User.objects.create_user(email='blocked@example.org', password=self.PASSWORD, name='B', is_active=True)
        User.objects.filter(pk=user.pk).update(last_login=timezone.now() - timedelta(days=30), is_active=False)
        user.refresh_from_db()
        return user

    # Never-confirmed account: the deadline is UNCONFIRMED_ACCOUNT_TTL_DAYS
    def test_link_within_the_deadline_activates(self):
        token = account_activation_token.make_token(self.user)
        with self.after(days=2, seconds=-60):
            self.assert_accepted(self.visit(token))
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)

    def test_link_older_than_the_deadline_is_refused_although_django_would_accept_it(self):
        token = account_activation_token.make_token(self.user)
        self.assertLess(2 * 24 * 3600 + 60, settings.PASSWORD_RESET_TIMEOUT)  # the Django default would still accept it
        with self.after(days=2, seconds=60):
            self.assertFalse(account_activation_token.check_token(self.user, token))
            self.assert_refused(self.visit(token))
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_deadline_follows_the_setting(self):
        token = account_activation_token.make_token(self.user)
        with override_settings(UNCONFIRMED_ACCOUNT_TTL_DAYS=1):
            with self.after(hours=23):
                self.assertTrue(account_activation_token.check_token(self.user, token))
            with self.after(hours=25):
                self.assertFalse(account_activation_token.check_token(self.user, token))
        # A longer period is not cut short by PASSWORD_RESET_TIMEOUT (3 days)
        with override_settings(UNCONFIRMED_ACCOUNT_TTL_DAYS=5):
            with self.after(days=4):
                self.assertTrue(account_activation_token.check_token(self.user, token))
            with self.after(days=5, seconds=60):
                self.assertFalse(account_activation_token.check_token(self.user, token))

    def test_deadline_is_the_one_of_the_cron_job(self):
        """The link stops working exactly when the cron job starts to select the account for deletion."""
        token = account_activation_token.make_token(self.user)
        for days in (1, 2, 5):
            with self.subTest(days=days), override_settings(UNCONFIRMED_ACCOUNT_TTL_DAYS=days):
                joined = timezone.now() - timedelta(days=days)
                User.objects.filter(pk=self.user.pk).update(date_joined=joined - timedelta(minutes=1))
                self.assertIn(self.user, get_unconfirmed_users())
                with self.after(days=days, minutes=1):
                    self.assertFalse(account_activation_token.check_token(self.user, token))
                User.objects.filter(pk=self.user.pk).update(date_joined=joined + timedelta(minutes=1))
                self.assertNotIn(self.user, get_unconfirmed_users())
                with self.after(days=days, minutes=-1):
                    self.assertTrue(account_activation_token.check_token(self.user, token))

    def test_invalid_link_page_tells_the_user_to_sign_up_again(self):
        url = reverse('accounts:activate', args=[self.uid(), 'not-a-token'])
        phrases = {'en': 'within 2 days', 'es': 'plazo de 2 días', 'pt-br': 'em até 2 dias'}
        for language, phrase in phrases.items():
            with self.subTest(language=language):
                response = self.client.get(url, secure=True, headers={'accept-language': language})
                self.assert_refused(response)
                self.assertEqual(response.context['unconfirmed_ttl_days'], 2)
                self.assertContains(response, 'href="%s"' % reverse('accounts:signup'))
                self.assertContains(response, 'href="%s"' % reverse('accounts:login'))
                self.assertContains(response, phrase)

    # Other links keep PASSWORD_RESET_TIMEOUT
    def test_reactivation_link_of_a_blocked_account_keeps_the_password_reset_timeout(self):
        user = self.blocked_account()
        token = account_activation_token.make_token(user)
        self.assertEqual(account_activation_token.timeout_seconds(user), settings.PASSWORD_RESET_TIMEOUT)
        with self.after(days=2, seconds=60):  # past the sign-up deadline
            self.assert_accepted(self.visit(token, user, '?reactivate'))
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_reactivation_link_of_a_blocked_account_expires_after_the_timeout(self):
        user = self.blocked_account()
        token = account_activation_token.make_token(user)
        with self.after(seconds=settings.PASSWORD_RESET_TIMEOUT + 60):
            self.assert_refused(self.visit(token, user, '?reactivate'))
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_reactivation_e_mail_after_a_password_reset_keeps_the_timeout(self):
        from .email import send_password_reset_email
        user = self.blocked_account()
        with translation.override('en'):
            send_password_reset_email(user)
        self.assertEqual(len(mail.outbox), 1)
        url = link_in_mail(mail.outbox[0]) + '?reactivate'
        with self.after(days=2, seconds=60):
            self.assert_accepted(self.client_class().get(url, secure=True))

    def test_staff_account_is_not_deleted_by_the_cron_so_it_keeps_the_timeout(self):
        staff = User.objects.create_user(
            email='staff@example.org', password=self.PASSWORD, name='S', is_active=False, is_staff=True)
        token = account_activation_token.make_token(staff)
        self.assertEqual(account_activation_token.timeout_seconds(staff), settings.PASSWORD_RESET_TIMEOUT)
        with self.after(days=2, seconds=60):
            self.assertTrue(account_activation_token.check_token(staff, token))

    def test_password_reset_token_is_not_touched(self):
        from django.contrib.auth.tokens import default_token_generator
        token = default_token_generator.make_token(self.user)
        def at(**delta):
            return mock.patch.object(default_token_generator, '_now', return_value=datetime.now() + timedelta(**delta))

        with at(days=2, seconds=60):
            self.assertTrue(default_token_generator.check_token(self.user, token))
        with at(days=3, seconds=60):
            self.assertFalse(default_token_generator.check_token(self.user, token))

    # The text of the e-mails
    def activation_mail(self, language):
        self.user.profile.language = language
        self.user.profile.save()
        mail.outbox.clear()
        self.assertTrue(send_new_user_email(self.user))
        return next(m for m in mail.outbox if m.to == [self.user.email])

    def test_signup_e_mail_states_the_real_deadline(self):
        expected = {'en': '2 days', 'es': '2 días', 'pt-br': '2 dias'}
        for language, phrase in expected.items():
            with self.subTest(language=language):
                message = self.activation_mail(language)
                self.assertIn(phrase, message.body)
                self.assertIn(link_in_mail(message), message.body)

    def test_signup_e_mail_follows_the_setting(self):
        for days, language, phrase in ((1, 'en', 'valid for 1 day.'), (5, 'es', 'durante 5 días'),
                                       (7, 'pt-br', 'válido por 7 dias')):
            with self.subTest(days=days, language=language), override_settings(UNCONFIRMED_ACCOUNT_TTL_DAYS=days):
                message = self.activation_mail(language)
                self.assertIn(phrase, message.body)
                url = link_in_mail(message)
                with self.after(days=days, seconds=-60):
                    self.assert_accepted(self.client_class().get(url, secure=True))
                User.objects.filter(pk=self.user.pk).update(is_active=False, last_login=None)
                with self.after(days=days, seconds=60):
                    self.assert_refused(self.client_class().get(url, secure=True))

    def test_djoser_activation_e_mail_states_the_deadline(self):
        from .email import ActivationEmail
        email = ActivationEmail(context={'user': self.user})
        email.render()
        self.assertIn('2 days', email.body)
        self.assertIn('is deleted', email.body)

    def test_e_mail_for_an_account_that_is_not_deleted_does_not_mention_the_deletion(self):
        from .email import ActivationEmail
        user = self.blocked_account()
        user.profile.language = 'en'
        user.profile.save()
        email = ActivationEmail(context={'user': user})
        email.render()
        self.assertIn('valid for 3 days', email.body)
        self.assertNotIn('is deleted', email.body)


@override_settings(**EMAIL_SETTINGS, SIGNUP_RATE_LIMIT_MAX=0)
class SignUpMessagesTestCase(TestCase):
    """Messages of the sign-up: interface language pre-selected, no success message while inactive, clean templates."""

    PASSWORD = 'Tr0ub4dor&3xylophone'

    def get_signup(self, language):
        return self.client.get(reverse('accounts:signup'), secure=True, headers={'accept-language': language})

    def post_signup(self, language='pt-br', follow=True, **extra):
        data = {
            'email': 'maria@example.org',
            'name': 'Maria',
            'language': 'en',
            'password1': self.PASSWORD,
            'password2': self.PASSWORD,
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        data.update(extra)
        return self.client.post(
            reverse('accounts:signup'), data, secure=True, headers={'accept-language': language}, follow=follow)

    def selected_option(self, response):
        """Codes of the ``<option>`` elements marked ``selected`` in the language field."""
        html = response.content.decode()
        field = re.search(r'<select[^>]*name="language".*?</select>', html, re.S).group(0)
        return re.findall(r'<option value="([^"]*)"[^>]*\bselected\b', field)

    def test_get_preselects_the_interface_language(self):
        for header, expected in (('pt-br', 'pt-br'), ('es', 'es'), ('en', 'en')):
            with self.subTest(interface=header):
                response = self.get_signup(header)
                self.assertEqual(response.context['form']['language'].value(), expected)
                self.assertEqual(self.selected_option(response), [expected])

    def test_unknown_interface_language_falls_back_to_the_default(self):
        for header in ('fr', 'de-DE', 'zh'):
            with self.subTest(interface=header):
                response = self.get_signup(header)
                self.assertEqual(self.selected_option(response), [settings.LANGUAGE_CODE])

    def test_language_is_computed_when_the_form_is_instantiated(self):
        """Not at import time: the same process gives a different value as the active language changes."""
        cases = (('en', 'en'), ('es', 'es'), ('es-ar', 'es'), ('pt-br', 'pt-br'), ('pt', 'pt-br'), ('fr', 'pt-br'))
        for active, expected in cases:
            with self.subTest(active=active), translation.override(active):
                self.assertEqual(SignupForm().fields['language'].initial, expected)
                self.assertEqual(SignupForm()['language'].value(), expected)

    def test_initial_from_the_caller_wins(self):
        with translation.override('es'):
            self.assertEqual(SignupForm(initial={'language': 'en'})['language'].value(), 'en')

    def test_submitted_language_is_not_overridden(self):
        # Interface in Spanish, language chosen in the form: English. The form is invalid (passwords differ).
        response = self.post_signup('es', password2='different')
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/signup.html')
        self.assertTrue(response.context['form'].is_bound)
        self.assertEqual(self.selected_option(response), ['en'])
        # A bound form without the field is not filled with the interface language either
        data = {'email': 'x@example.org', 'name': 'X', 'password1': 'a', 'password2': 'a'}
        with translation.override('es'):
            form = SignupForm(data)
            self.assertIsNone(form['language'].value())
            self.assertFalse(form.is_valid())

    def test_post_leaves_no_success_message_with_the_inactive_account(self):
        for interface in ('pt-br', 'es', 'en'):
            with self.subTest(interface=interface):
                User.objects.filter(email='maria@example.org').delete()
                response = self.post_signup(interface)
                self.assertEqual(response.redirect_chain, [(reverse('accounts:signup-done'), 302)])
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, 'accounts/confirm-email.html')
                user = User.objects.get(email='maria@example.org')
                self.assertFalse(user.is_active)
                self.assertEqual(list(get_messages(response.wsgi_request)), [])
                self.assertNotIn('_messages', self.client.session)
                self.assertNotContains(response, 'alert-success')
                for text in ('Cadastro realizado', 'Cadastrado realizado', 'Registro realizado', 'Cuenta creada',
                             'Account created successfully'):
                    self.assertNotContains(response, text)

    def test_confirmation_screen_has_the_sentence_once(self):
        expected = {
            'pt-br': 'Enviamos uma mensagem de confirmação',
            'es': 'Te hemos enviado un correo electrónico para confirmar',
            'en': 'We sent you an email to confirm your registration.',
        }
        for interface, text in expected.items():
            with self.subTest(interface=interface):
                User.objects.filter(email='maria@example.org').delete()
                response = self.post_signup(interface)
                self.assertContains(response, text, count=1)
                self.assertContains(response, 'Hub i3</a>.', count=1)
                self.assertNotContains(response, 'Cívis')

    def test_confirmation_screen_keeps_the_failed_activation_notice(self):
        html = render_to_string(
            'accounts/confirm-email.html', {'activation_email_failed': True, 'unconfirmed_ttl_days': 2})
        self.assertIn('alert-warning', html)
        self.assertNotIn('We sent you an email to confirm', html)

    def test_pt_br_success_text_is_correct(self):
        with translation.override('pt-br'):
            self.assertEqual(translation.gettext('Account created successfully'), 'Cadastro realizado com sucesso')
        with translation.override('es'):
            self.assertEqual(translation.gettext('Account created successfully'), 'Registro realizado con éxito')
        with translation.override('en'):
            self.assertEqual(translation.gettext('Account created successfully'), 'Account created successfully')

    def test_templates_have_balanced_divs(self):
        for name in ('accounts/confirm-email.html', 'accounts/confirmation-account.html'):
            with self.subTest(template=name):
                source = get_template(name).template.source
                self.assertEqual(source.count('<div'), source.count('</div>'))


@override_settings(**EMAIL_SETTINGS, SIGNUP_RATE_LIMIT_MAX=0)
class SignUpConfirmationPageTestCase(TestCase):
    """Post-redirect-get: a completed sign-up redirects to ``signup/done/``, which shows what the session kept (O18)."""

    PASSWORD = 'Tr0ub4dor&3xylophone'
    KEY = 'signup_done'

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.done_url = reverse('accounts:signup-done')

    def post_signup(self, client=None, language='en', **extra):
        data = {
            'email': 'maria@example.org',
            'name': 'Maria',
            'language': language,
            'password1': self.PASSWORD,
            'password2': self.PASSWORD,
            SignupForm.HONEYPOT_FIELD_NAME: '',
        }
        data.update(extra)
        return (client or self.client).post(
            reverse('accounts:signup'), data, secure=True, headers={'Accept-Language': language})

    def get_done(self, client=None, language='en'):
        return (client or self.client).get(self.done_url, secure=True, headers={'Accept-Language': language})

    def test_route(self):
        from django.urls import resolve
        self.assertEqual(self.done_url, '/signup/done/')
        match = resolve('/signup/done/')
        self.assertEqual(match.view_name, 'accounts:signup-done')
        self.assertEqual(match.func.view_class.__name__, 'SignUpDoneView')

    def test_post_redirects_and_leaves_no_message(self):
        response = self.post_signup()

        self.assertRedirects(response, self.done_url, fetch_redirect_response=False)
        self.assertTrue(User.objects.filter(email='maria@example.org', is_active=False).exists())
        self.assertEqual(list(get_messages(response.wsgi_request)), [])
        self.assertNotIn('_messages', self.client.session)

    def test_following_the_redirect_shows_the_email_typed(self):
        self.post_signup(email='Maria@Example.org')
        response = self.get_done()

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/confirm-email.html')
        self.assertContains(response, '<strong>maria@example.org</strong>', html=False)
        self.assertContains(response, 'Email address used:')
        self.assertContains(response, 'We sent you an email to confirm your registration.')
        self.assertNotContains(response, 'could not send the activation email')
        self.assertEqual(list(get_messages(response.wsgi_request)), [])

    def test_email_with_html_special_characters_is_escaped(self):
        self.post_signup(email='a&b@example.org')
        response = self.get_done()
        self.assertContains(response, '<strong>a&amp;b@example.org</strong>')

    def test_session_keeps_only_the_email_and_the_failure_flag(self):
        self.post_signup()
        state = self.client.session[self.KEY]

        self.assertEqual(set(state), {'email', 'activation_failed', 'at'})
        self.assertEqual(state['email'], 'maria@example.org')
        self.assertIs(state['activation_failed'], False)
        self.assertIsInstance(state['at'], int)

    def test_the_password_is_never_in_the_session(self):
        self.post_signup()
        session = self.client.session
        self.assertNotIn(self.PASSWORD, repr(dict(session.items())))
        user = User.objects.get(email='maria@example.org')
        self.assertNotIn(user.password, repr(dict(session.items())))
        # nor after the confirmation page is read
        self.get_done()
        self.assertNotIn(self.PASSWORD, repr(dict(self.client.session.items())))

    def test_direct_visit_without_session_redirects_and_leaks_nothing(self):
        # Another browser signed up; this one has nothing
        self.post_signup()
        stranger = self.client_class()
        response = self.get_done(stranger)

        self.assertRedirects(response, reverse('accounts:signup'), fetch_redirect_response=False)
        self.assertNotContains(response, 'maria@example.org', status_code=302)
        self.assertNotIn(self.KEY, stranger.session)

    def test_direct_visit_with_no_signup_at_all_is_not_a_server_error(self):
        client = self.client_class(raise_request_exception=False)
        response = self.get_done(client)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:signup'))
        self.assertNotIn(self.KEY, client.session)

    def test_reload_keeps_the_same_screen_within_the_time_limit(self):
        self.post_signup()
        first = self.get_done()
        second = self.get_done()

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertContains(second, 'maria@example.org')
        self.assertIn(self.KEY, self.client.session)

    def test_the_screen_expires(self):
        from accounts.views import SIGNUP_DONE_TTL
        self.post_signup()
        at = self.client.session[self.KEY]['at']

        with mock.patch('accounts.views.time', mock.Mock(time=lambda: at + SIGNUP_DONE_TTL)):
            self.assertEqual(self.get_done().status_code, 200)
        with mock.patch('accounts.views.time', mock.Mock(time=lambda: at + SIGNUP_DONE_TTL + 1)):
            response = self.get_done()
        self.assertRedirects(response, reverse('accounts:signup'), fetch_redirect_response=False)
        self.assertNotContains(response, 'maria@example.org', status_code=302)
        # the expired state is dropped from the session
        self.assertNotIn(self.KEY, self.client.session)

    def test_a_timestamp_in_the_future_is_not_accepted(self):
        self.post_signup()
        session = self.client.session
        session[self.KEY] = {**session[self.KEY], 'at': session[self.KEY]['at'] + 3600}
        session.save()
        self.assertEqual(self.get_done().status_code, 302)

    def test_malformed_session_data_is_not_a_server_error(self):
        client = self.client_class(raise_request_exception=False)
        bad_values = (
            'x', 1, [], {}, {'email': 'a@b.org'},
            {'email': 1, 'activation_failed': False, 'at': 1},
            {'email': 'a@b.org', 'activation_failed': 'yes', 'at': 1},
            {'email': 'a@b.org', 'activation_failed': False, 'at': 'now'},
            {'email': 'a@b.org', 'activation_failed': False, 'at': None},
        )
        for value in bad_values:
            with self.subTest(value=value):
                session = client.session
                session[self.KEY] = value
                session.save()
                response = self.get_done(client)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse('accounts:signup'))
                self.assertNotIn(self.KEY, client.session)

    def test_a_new_signup_replaces_the_previous_state(self):
        self.post_signup()
        self.client.logout()
        self.post_signup(email='joao@example.org', name='Joao')
        response = self.get_done()
        self.assertContains(response, 'joao@example.org')
        self.assertNotContains(response, 'maria@example.org')

    def test_authenticated_users_are_redirected_away(self):
        user = User.objects.create_user(email='member@example.org', password=self.PASSWORD)
        self.post_signup()
        self.client.force_login(user)
        response = self.get_done()

        self.assertEqual(response.status_code, 302)
        self.assertNotIn(response.url, (self.done_url, reverse('accounts:signup')))
        self.assertNotContains(response, 'maria@example.org', status_code=302)

    def test_authenticated_users_cannot_sign_up(self):
        user = User.objects.create_user(email='member@example.org', password=self.PASSWORD)
        self.client.force_login(user)
        response = self.post_signup()
        self.assertEqual(response.status_code, 302)
        self.assertNotEqual(response.url, self.done_url)
        self.assertFalse(User.objects.filter(email='maria@example.org').exists())

    def test_only_get_is_accepted(self):
        self.post_signup()
        self.assertEqual(self.client.post(self.done_url, {}, secure=True).status_code, 405)

    def test_the_page_is_not_cached(self):
        self.post_signup()
        self.assertIn('no-store', self.get_done()['Cache-Control'])

    def test_invalid_form_does_not_redirect_and_stores_nothing(self):
        response = self.post_signup(password2='different')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/signup.html')
        self.assertNotIn(self.KEY, self.client.session)
        self.assertFalse(User.objects.filter(email='maria@example.org').exists())

    def test_existing_email_does_not_redirect(self):
        User.objects.create_user(email='maria@example.org', password=self.PASSWORD)
        response = self.post_signup()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/signup.html')
        self.assertNotIn(self.KEY, self.client.session)

    def test_honeypot_does_not_redirect_and_stores_nothing(self):
        response = self.post_signup(**{SignupForm.HONEYPOT_FIELD_NAME: 'http://spam.example'})
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(self.KEY, self.client.session)

    @override_settings(SIGNUP_RATE_LIMIT_MAX=1)
    def test_rate_limit_does_not_redirect_and_stores_nothing(self):
        self.assertEqual(self.post_signup().status_code, 302)
        other = self.client_class()
        response = self.post_signup(other, email='joao@example.org', name='Joao')

        self.assertEqual(response.status_code, 429)
        self.assertTemplateUsed(response, 'accounts/signup.html')
        self.assertNotIn(self.KEY, other.session)
        self.assertFalse(User.objects.filter(email='joao@example.org').exists())

    def test_deferred_failure_state_is_the_normal_screen(self):
        # TestCase wraps the request in a transaction: on_commit is deferred, so the outcome is unknown
        with self.captureOnCommitCallbacks(execute=True):
            self.post_signup()
        self.assertIs(self.client.session[self.KEY]['activation_failed'], False)

    def test_failure_flag_reaches_the_screen_through_the_session(self):
        self.post_signup()
        session = self.client.session
        session[self.KEY] = {**session[self.KEY], 'activation_failed': True}
        session.save()
        response = self.get_done()

        self.assertTrue(response.context['activation_email_failed'])
        self.assertEqual(response.context['unconfirmed_ttl_days'], settings.UNCONFIRMED_ACCOUNT_TTL_DAYS)
        self.assertContains(response, 'Your account was created, but we could not send the activation email.')
        self.assertContains(response, 'maria@example.org')
        self.assertNotContains(response, 'We sent you an email')
        # and it is the same on reload
        self.assertContains(self.get_done(), 'could not send the activation email')

    def test_screen_text_is_translated(self):
        expected = {
            'pt-br': 'Endereço de e-mail usado: <strong>maria@example.org</strong>',
            'es': 'Dirección de correo electrónico utilizada: <strong>maria@example.org</strong>',
            'en': 'Email address used: <strong>maria@example.org</strong>',
        }
        for language, text in expected.items():
            with self.subTest(language=language):
                client = self.client_class()
                User.objects.filter(email='maria@example.org').delete()
                self.post_signup(client, language=language)
                self.assertContains(self.get_done(client, language), text)

    def test_template_without_state_does_not_show_the_address_line(self):
        html = render_to_string('accounts/confirm-email.html', {})
        self.assertNotIn('Email address used', html)
        self.assertIn('We sent you an email to confirm', html)


@override_settings(**EMAIL_SETTINGS)
class DeleteOwnAccountTestCase(TestCase):
    """``/delete/`` asks for login, shows a confirmation on GET and deletes only on a POST with CSRF (O26, O27)."""

    PASSWORD = 'Tr0ub4dor&3xylophone'

    def setUp(self):
        self.url = reverse('accounts:delete')
        self.user = User.objects.create_user(email='maria@example.org', password=self.PASSWORD, name='Maria')
        self.other = User.objects.create_user(email='other@example.org', password=self.PASSWORD, name='Other')
        self.client.force_login(self.user)

    def exists(self, user):
        return User.objects.filter(pk=user.pk).exists()

    def logged_in(self, client):
        return client.session.get('_auth_user_id') == str(self.user.pk)

    def texts(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)]

    def test_url_is_delete(self):
        self.assertEqual(self.url, '/delete/')

    def test_anonymous_is_sent_to_the_login_and_nothing_is_deleted(self):
        anonymous = self.client_class()
        for method in ('get', 'post'):
            with self.subTest(method=method):
                response = getattr(anonymous, method)(self.url, secure=True)
                self.assertRedirects(
                    response, f'{reverse("accounts:login")}?next={self.url}', fetch_redirect_response=False)
        self.assertTrue(self.exists(self.user))
        self.assertTrue(self.exists(self.other))

    def test_anonymous_access_does_not_break_messages_error(self):
        """The old view assigned ``messages.error = '...'``; every later ``messages.error(...)`` raised TypeError."""
        self.client_class().get(self.url, secure=True)
        with mock.patch('accounts.views.delete_user_account', side_effect=UserDeletionError(self.user.pk)):
            self.client.post(self.url, secure=True)
        self.assertTrue(callable(django_messages.error))
        self.assertTrue(callable(django_messages.success))
        response = self.client.get(reverse('accounts:login'), secure=True)  # any view that can call messages.error
        self.assertEqual(response.status_code, 302)

    def test_get_shows_the_confirmation_and_does_not_delete(self):
        for method in ('get', 'head'):
            with self.subTest(method=method):
                response = getattr(self.client, method)(self.url, secure=True)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, 'accounts/delete-account.html')
                self.assertTrue(self.exists(self.user))
                self.assertTrue(self.logged_in(self.client))
        response = self.client.get(self.url, secure=True)
        self.assertContains(response, 'method="post"')
        self.assertContains(response, 'csrfmiddlewaretoken')
        self.assertContains(response, 'href="%s"' % reverse('profiles:show_self'))  # cancel
        self.assertEqual(response['Cache-Control'].count('no-store'), 1)

    def test_confirmation_page_is_translated(self):
        expected = {
            'en': 'Yes, delete my account', 'es': 'Sí, eliminar mi cuenta', 'pt-br': 'Sim, excluir a minha conta',
        }
        for language, phrase in expected.items():
            with self.subTest(language=language):
                response = self.client.get(self.url, secure=True, headers={'accept-language': language})
                self.assertContains(response, phrase)

    def test_other_methods_are_refused_and_do_not_delete(self):
        for method in ('put', 'patch', 'delete'):
            with self.subTest(method=method):
                response = getattr(self.client, method)(self.url, secure=True)
                self.assertEqual(response.status_code, 405)
        self.assertTrue(self.exists(self.user))

    def test_post_without_csrf_is_refused(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.post(self.url, secure=True)
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.exists(self.user))
        # The page itself carries the token, so the real form works under the same checks
        page = client.get(self.url, secure=True)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.content.decode()).group(1)
        response = client.post(
            self.url, {'csrfmiddlewaretoken': token}, secure=True, headers={'referer': f'https://testserver{self.url}'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.exists(self.user))

    def test_post_deletes_the_account_logs_out_and_says_so(self):
        response = self.client.post(self.url, secure=True)
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        self.assertFalse(self.exists(self.user))
        self.assertTrue(self.exists(self.other))
        self.assertFalse(self.logged_in(self.client))
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.texts(response), ['Sua conta foi excluída.'])

    def test_success_message_is_translated(self):
        expected = {
            'en': 'Your account has been deleted.', 'es': 'Su cuenta ha sido eliminada.',
            'pt-br': 'Sua conta foi excluída.',
        }
        for language, phrase in expected.items():
            with self.subTest(language=language):
                user = User.objects.create_user(email=f'{language}@example.org', password=self.PASSWORD, name='L')
                client = self.client_class()
                client.force_login(user)
                response = client.post(self.url, secure=True, headers={'accept-language': language})
                self.assertEqual(self.texts(response), [phrase])
                self.assertFalse(self.exists(user))

    def test_the_account_is_deleted_by_delete_user_account(self):
        with mock.patch('accounts.views.delete_user_account', return_value={}) as service:
            response = self.client.post(self.url, secure=True)
        service.assert_called_once()
        called_user = service.call_args.args[0]
        self.assertEqual(called_user.pk, self.user.pk)
        self.assertEqual(service.call_args.kwargs['deleted_by'].pk, self.user.pk)
        self.assertEqual(service.call_args.kwargs['reason'], 'deleted by the user')
        self.assertEqual(response.status_code, 302)

    def test_post_deletes_what_the_service_deletes_with_the_account(self):
        Subscriber.objects.create(name='Maria', email='MARIA@example.org', valid=True)
        self.client.post(self.url, secure=True)
        self.assertFalse(Subscriber.objects.filter(email__iexact='maria@example.org').exists())
        self.assertFalse(Profile.objects.filter(user_id=self.user.pk).exists())

    def test_refusal_shows_the_error_keeps_the_account_and_the_session(self):
        failures = {
            'projects': (UserDeletionError(self.user.pk, {'projects.Project'}), 'because you registered projects'),
            'other': (UserDeletionError(self.user.pk, {'dossiers.DossierObject'}), 'because other content depends'),
        }
        for name, (error, phrase) in failures.items():
            with self.subTest(case=name), mock.patch('accounts.views.delete_user_account', side_effect=error):
                self.client = self.client_class()  # a new session: messages of the previous case are not consumed
                self.client.force_login(self.user)
                response = self.client.post(self.url, secure=True, headers={'accept-language': 'en'})
                self.assertRedirects(response, reverse('profiles:show_self'), fetch_redirect_response=False)
                messages_sent = list(get_messages(response.wsgi_request))
                self.assertEqual(len(messages_sent), 1)
                self.assertEqual(messages_sent[0].level, django_messages.ERROR)
                self.assertIn(phrase, str(messages_sent[0]))
                self.assertTrue(self.exists(self.user))
                self.assertTrue(self.logged_in(self.client))

    def test_a_user_that_registered_a_project_is_not_deleted(self):
        status = Status.objects.create(status='Active')
        project = Project.objects.create(creator=self.user, name='P', description='d', status=status)
        response = self.client.post(self.url, secure=True, headers={'accept-language': 'en'})
        self.assertRedirects(response, reverse('profiles:show_self'), fetch_redirect_response=False)
        self.assertIn('because you registered projects', self.texts(response)[0])
        self.assertTrue(self.exists(self.user))
        self.assertTrue(Project.objects.filter(pk=project.pk).exists())
        self.assertTrue(self.logged_in(self.client))

    def test_the_system_user_cannot_be_deleted(self):
        system = get_system_user()
        with self.assertRaises(UserDeletionError):
            delete_user_account(system)
        response = self.client_class().post(self.url, secure=True)  # not logged in: inactive, cannot log in
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.exists(system))

    def test_only_the_logged_in_user_can_be_deleted(self):
        """There is no id in the URL; ids sent in the query or the body are ignored."""
        response = self.client.post(
            f'{self.url}?id={self.other.pk}&user={self.other.pk}',
            {'id': self.other.pk, 'user': self.other.pk, 'pk': self.other.pk}, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.exists(self.user))
        self.assertTrue(self.exists(self.other))

    def test_next_is_ignored_so_there_is_no_open_redirect(self):
        response = self.client.post(
            f'{self.url}?next=https://evil.example/', {'next': 'https://evil.example/'}, secure=True)
        self.assertRedirects(response, reverse('home'), fetch_redirect_response=False)
        client = Client()
        client.force_login(self.other)
        with mock.patch('accounts.views.delete_user_account', side_effect=UserDeletionError(self.other.pk)):
            response = client.post(f'{self.url}?next=https://evil.example/', secure=True)
        self.assertRedirects(response, reverse('profiles:show_self'), fetch_redirect_response=False)


class ProfileCreationLogTestCase(TestCase):
    """O28: the log line of the new profile has only the user id, not the name or the e-mail address."""

    def test_log_has_only_the_user_id(self):
        with self.assertLogs('project', level='INFO') as logs:
            user = User.objects.create_user(email='Pessoa.Privada@example.org', name='Pessoa Privada', password='x')

        messages = [record.getMessage() for record in logs.records if 'profile' in record.getMessage()]
        self.assertEqual(messages, [f'New user profile for user id={user.pk} created'])
        output = '\n'.join(logs.output)
        self.assertNotIn('Pessoa', output)
        self.assertNotIn('example.org', output)
        self.assertTrue(Profile.objects.filter(user=user).exists())

    def test_no_log_when_the_user_is_only_updated(self):
        user = User.objects.create_user(email='maria@example.org', name='Maria', password='x')
        with self.assertNoLogs('project', level='INFO'):
            user.name = 'Maria Silva'
            user.save()
