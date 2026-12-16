import time
from functools import partial

from braces import views as bracesviews
from django.conf import settings
from django.contrib import auth, messages
from django.contrib.auth import get_user_model
from django.contrib.auth import views as authviews
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import INTERNAL_RESET_SESSION_TOKEN
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse_lazy
from django.utils import translation
from django.utils.decorators import method_decorator
from django.utils.encoding import force_str
from django.utils.functional import lazy
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from django.views import generic
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from honeypot.decorators import check_honeypot

from contact.models import Subscriber
from eucs_platform import set_language_preference
from profiles.models import Profile

from . import forms
from .email import send_new_user_email, send_password_reset_email, send_welcome_email
from .ratelimit import register_signup, signup_retry_after
from .services import UserDeletionError, delete_user_account, run_activation_tasks
from .tokens import account_activation_token

User = get_user_model()


def _safe_resolve_url(url):
    """
    Previously, resolve_url_lazy would fail if the url was a unicode object.
    See <https://github.com/fusionbox/django-authtools/issues/13> for more
    information.

    Thanks to GitHub user alanwj for pointing out the problem and providing
    this solution.
    """
    return str(resolve_url(url))


resolve_url_lazy = lazy(_safe_resolve_url, str)

# Session key and lifetime of what the confirmation page may show after a completed sign-up (post-redirect-get).
SIGNUP_DONE_SESSION_KEY = 'signup_done'
SIGNUP_DONE_TTL = 10 * 60  # seconds


class LoginView(bracesviews.AnonymousRequiredMixin, authviews.LoginView):
    template_name = "accounts/login.html"
    form_class = forms.LoginForm

    def form_valid(self, form):
        user = form.get_user()
        translation.activate(user.profile.language)
        redirect = super().form_valid(form)
        remember_me = form.cleaned_data.get("remember_me")
        if remember_me is True:
            ONE_MONTH = 30 * 24 * 60 * 60
            expiry = getattr(settings, "KEEP_LOGGED_DURATION", ONE_MONTH)
            self.request.session.set_expiry(expiry)

        return set_language_preference(redirect, user.profile.language)


class LogoutView(authviews.LogoutView):
    next_page = reverse_lazy("home")


@method_decorator(check_honeypot(field_name=forms.SignupForm.HONEYPOT_FIELD_NAME), name='dispatch')
class SignUpView(
    bracesviews.AnonymousRequiredMixin,
    generic.CreateView,
):
    form_class = forms.SignupForm
    model = User
    template_name = "accounts/signup.html"
    success_url = reverse_lazy("home")

    def form_valid(self, form):
        # Per-IP limit on completed sign-ups. Only valid forms get here, so invalid attempts are not counted.
        retry_after = signup_retry_after(self.request)
        if retry_after:
            form.add_error(None, _('Too many sign-ups from your network. Please try again later.'))
            response = self.render_to_response(self.get_context_data(form=form), status=429)
            response['Retry-After'] = str(retry_after)
            return response

        # super().form_valid() is not called: it would save the user as active (the model default) before this view
        # could deactivate it. The user is saved once, already inactive, together with the profile and the
        # subscription; the e-mails go out only after the commit.
        orcid = form.cleaned_data.get('orcid') or None  # optional; already normalized and format-checked by the form
        newsletter = form.cleaned_data.get('newsletter')
        email_result = {}

        with transaction.atomic():
            user = form.save(commit=False)  # password already hashed by the form
            user.is_active = False
            user.save()  # post_save creates the Profile inside this transaction
            form.save_m2m()
            self.object = user

            profile = get_object_or_404(Profile, user_id=user.id)
            profile.orcid = orcid
            profile.language = form.cleaned_data.get('language')
            profile.save()

            if newsletter:
                # Not valid until the owner confirms the e-mail (see activate)
                Subscriber.objects.subscribe(form.cleaned_data['name'], form.cleaned_data['email'])
            # Refresh user.profile
            user.refresh_from_db()
            transaction.on_commit(partial(self._send_emails, user, email_result))

        register_signup(self.request)
        # No success message through the ``messages`` framework: the account is still inactive here, and the
        # confirmation page already says what to do next.

        # The e-mail is sent after the commit and cannot undo the account. Without an outer transaction (the default
        # here, ATOMIC_REQUESTS is off) the callback has already run when the block above exits, so the outcome is
        # known before the redirect. If it was deferred, nothing is known yet and the usual page is shown; the failure
        # is still logged and the staff is notified.
        #
        # Post-redirect-get: the confirmation page is another URL, so reloading it does not post the form again. It
        # may show only what this browser's session kept: the address and whether the activation e-mail failed,
        # never the password.
        self.request.session[SIGNUP_DONE_SESSION_KEY] = {
            'email': user.email,
            'activation_failed': email_result.get('activation_sent') is False,
            'at': int(time.time()),
        }
        return redirect('accounts:signup-done')

    @staticmethod
    def _send_emails(user, result):
        """``on_commit`` callback: keeps the outcome of the activation e-mail for the response."""
        result['activation_sent'] = send_new_user_email(user)


@method_decorator(never_cache, name='dispatch')
class SignUpDoneView(bracesviews.AnonymousRequiredMixin, generic.TemplateView):
    """Confirmation page shown after a completed sign-up (``SignUpView`` redirects here).

    It shows only what the session of the browser that signed up kept, for ``SIGNUP_DONE_TTL`` seconds. The key is not
    consumed on read, so reloading the page within that time keeps the same screen (and the same failure notice).
    Without valid data (direct visit, expired, malformed) nothing is shown and the visitor goes to the sign-up form.
    """
    template_name = "accounts/confirm-email.html"

    @staticmethod
    def _read_state(request):
        state = request.session.get(SIGNUP_DONE_SESSION_KEY)
        if (
            isinstance(state, dict)
            and isinstance(state.get('email'), str)
            and isinstance(state.get('activation_failed'), bool)
            and isinstance(state.get('at'), int)
            and 0 <= time.time() - state['at'] <= SIGNUP_DONE_TTL
        ):
            return state
        if state is not None:
            del request.session[SIGNUP_DONE_SESSION_KEY]  # expired or malformed: drop it
        return None

    def get(self, request, *args, **kwargs):
        state = self._read_state(request)
        if state is None:
            return redirect('accounts:signup')
        context = self.get_context_data(**kwargs)
        context['signup_email'] = state['email']
        if state['activation_failed']:
            context['activation_email_failed'] = True
            context['unconfirmed_ttl_days'] = settings.UNCONFIRMED_ACCOUNT_TTL_DAYS
        return self.render_to_response(context)


class PasswordChangeView(authviews.PasswordChangeView):
    form_class = forms.PasswordChangeForm
    template_name = "accounts/password-change.html"
    success_url = reverse_lazy("accounts:login")

    def form_valid(self, form):
        form.save()
        # Logout before adding the message: it flushes the session.
        auth.logout(self.request)
        messages.success(
            self.request,
            _('Your password has been changed, therefore you have been logged out. Please log in again.')
        )

        return redirect(self.get_success_url())


class PasswordResetView(authviews.PasswordResetView):
    form_class = forms.PasswordResetForm
    template_name = "accounts/password-reset.html"
    success_url = reverse_lazy("accounts:password-reset-done")
    subject_template_name = "accounts/emails/password-reset-subject.txt"
    tag = getattr(settings, 'EMAIL_TAG', 'XXX')
    extra_email_context = {'PASSWORD_RESET_TIMEOUT_HOURS': settings.PASSWORD_RESET_TIMEOUT // 3600,
                           'domain': settings.DOMAIN,
                           'tag': tag}

    def form_valid(self, form):
        self.email_template_name = f'accounts/emails/{get_language()}/password-reset-email.html'
        return super().form_valid(form)


class PasswordResetDoneView(authviews.PasswordResetDoneView):
    template_name = "accounts/password-reset-done.html"


class PasswordResetConfirmAndLoginView(authviews.PasswordResetConfirmView):
    """View removed from django-authtools"""
    success_url = resolve_url_lazy(settings.LOGIN_REDIRECT_URL)

    def form_valid(self, form):
        self.user = form.save()
        del self.request.session[INTERNAL_RESET_SESSION_TOKEN]
        if self.user.is_active:
            auth.login(self.request, self.user, self.post_reset_login_backend)
        else:
            send_password_reset_email(self.user)

            messages.success(
                self.request,
                _('Your password has been successfully reset! Please check your email to activate your account.')
            )

        return redirect(self.get_success_url())

    def get_success_url(self):
        if self.user.is_active:
            return resolve_url_lazy(settings.LOGIN_REDIRECT_URL)
        else:
            return resolve_url_lazy(settings.LOGIN_URL)


class PasswordResetConfirmView(PasswordResetConfirmAndLoginView):
    template_name = "accounts/password-reset-confirm.html"
    form_class = forms.SetPasswordForm


@login_required
@require_http_methods(['GET', 'HEAD', 'POST'])
@never_cache
def delete_user(request):
    """Delete the account of the logged-in user, after a confirmation page.

    ``GET`` only shows what will be deleted (it never deletes: a link, an image or a prefetch cannot trigger it);
    ``POST`` (protected by the CSRF middleware) deletes through ``delete_user_account``. There is no id in the URL and
    no redirect target is read from the request, so a user can only delete themself and cannot be sent elsewhere.
    A refusal of ``delete_user_account`` (for example the user registered projects) deletes nothing, keeps the user
    logged in and is shown as an error message.
    """
    if request.method != 'POST':
        return render(request, 'accounts/delete-account.html', {})

    # A separate instance: delete_user_account clears its pk, and request.user is still needed to log out
    user = User.objects.get(pk=request.user.pk)
    try:
        delete_user_account(user, reason='deleted by the user', deleted_by=request.user)
    except UserDeletionError as exc:
        if 'projects.Project' in exc.blockers:
            messages.error(request, _(
                'Your account cannot be deleted because you registered projects. Please contact the Hub i3 team.'))
        else:
            messages.error(request, _(
                'Your account cannot be deleted because other content depends on it. Please contact the Hub i3 team.'))
        return redirect('profiles:show_self')

    # Log out before adding the message: it flushes the session.
    auth.logout(request)
    messages.success(request, _('Your account has been deleted.'))
    return redirect('home')


def activate(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None
    if user is not None and account_activation_token.check_token(user, token):
        user.is_active = True
        user.save()
        # The owner of the e-mail confirmed it: a pending newsletter subscription becomes valid
        Subscriber.objects.filter(email__iexact=user.email, valid=False).update(valid=True)
        language = user.profile.language

        with translation.override(language):
            # Do not send welcome email when reacvitating a blocked account
            if 'reactivate' not in request.GET:
                send_welcome_email(user)

            auth.login(request, user)

            # Execute the tasks after user activation (each one is a function with a request param). The token is
            # already consumed here, so a failing task is logged and kept, never raised (see run_activation_tasks).
            response = run_activation_tasks(request, user)

            if response is None:
                response = render(request, 'accounts/confirmation-account.html', {})

            response = set_language_preference(response, language)

            return response
    else:
        return render(request, 'accounts/confirm-error.html', {
            'unconfirmed_ttl_days': settings.UNCONFIRMED_ACCOUNT_TTL_DAYS,
        })
