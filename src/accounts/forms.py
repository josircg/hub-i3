from authtools import forms as authtoolsforms
from crispy_forms.bootstrap import StrictButton
from crispy_forms.helper import FormHelper
from crispy_forms.layout import HTML, Field, Layout, Submit
from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth import forms as authforms
from django.contrib.auth.forms import AuthenticationForm
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from utilities.clean import normalize_orcid, validate_orcid

from .services import get_user_by_email
from .system_user import SYSTEM_USER_EMAIL

User = get_user_model()


def get_interface_language():
    """The language of the current request as one of ``settings.TRANSLATED_LANGUAGES``.

    A variant such as ``es-ar`` becomes ``es``; anything else falls back to ``settings.LANGUAGE_CODE``.
    """
    available = [code for code, _name in settings.TRANSLATED_LANGUAGES]
    current = (translation.get_language() or '').lower()
    for candidate in (current, current.split('-')[0]):
        if candidate in available:
            return candidate
    return settings.LANGUAGE_CODE


class LoginForm(AuthenticationForm):
    remember_me = forms.BooleanField(required=False, initial=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.fields["username"].widget.input_type = "email"  # ugly hack
        self.fields["username"].label = ""
        self.fields["password"].label = ""
        reset_pwd_msg = _('Forgot password?')
        reset_pwd_url = reverse("accounts:password-reset")
        self.helper.layout = Layout(
            Field("username", label="", placeholder=_("Enter Email"), autofocus=""),
            HTML('<div class="m-4"></div>'),
            Field("password", placeholder=_("Enter Password")),
            HTML(f'<div class="mt-3 mb-4"><a href="{reset_pwd_url}" class="pt-1 mb-5">{reset_pwd_msg}</a></div>'),
            StrictButton(_("Log in"), css_class="btn btn-submit-account", type="Submit")

        )

    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        if username is not None and password:
            user_temp = get_user_by_email(username)
            self.user_cache = authenticate(
                self.request, username=user_temp.email if user_temp else username, password=password)
            if self.user_cache is None:
                if user_temp is not None:
                    if not user_temp.is_active:
                        raise forms.ValidationError(
                            _("We see that your email address is already in our database, but that you have not "
                              "yet confirmed your address. Please search for the confirmation email in your "
                              "inbox(or spam) to activate your account")
                        )
                    else:
                        raise forms.ValidationError(
                            self.error_messages['invalid_login'],
                            code='invalid_login',
                            params={'username': self.username_field.verbose_name},
                        )

                else:
                    raise forms.ValidationError(
                        self.error_messages['invalid_login'],
                        code='invalid_login',
                        params={'username': self.username_field.verbose_name},
                    )

        return self.cleaned_data


class SignupForm(authtoolsforms.UserCreationForm):
    # Name of the django-honeypot field. The view (SignUpView) rejects the POST when it is missing or filled in.
    HONEYPOT_FIELD_NAME = 'signup'

    language = forms.ChoiceField(
        label=_('Language'),
        help_text=_('Select your preferred language to browse and receive emails from Hub i3 upon logging in.'),
        choices=settings.TRANSLATED_LANGUAGES)
    orcid = forms.CharField(label='', max_length=50, required=False)
    newsletter = forms.BooleanField(label=_('I want to receive the newsletter from Hub i3'), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            # Computed per request, not at import time. ``initial`` passed by the caller still wins.
            self.fields["language"].initial = get_interface_language()
        self.helper = FormHelper()
        self.fields["email"].widget.input_type = "email"  # ugly hack
        self.fields["email"].label = ""
        self.fields["name"].label = ""
        self.fields["password1"].label = ""
        self.fields["password2"].label = ""
        #       self.fields["captcha"] = ReCaptchaField()
        #       self.fields["captcha"].label = ""
        self.helper.layout = Layout(
            Field("email", placeholder=_("Enter Email"), autofocus=""),
            HTML('<div class="m-4"></div>'),
            Field("name", placeholder=_("Enter your first name and surname")),
            HTML('<div class="m-4"></div>'),
            Field("language", placeholder=_("Enter your prefered language")),
            HTML('<div class="m-4"></div>'),
            Field("orcid", placeholder=_("ORCID iD (optional), e.g. 0000-0002-1825-0097")),
            HTML('<div class="m-4"></div>'),
            Field("password1", placeholder=_("Enter Password")),
            HTML('<div class="m-4"></div>'),
            Field("password2", placeholder=_("Re-enter Password")),
            HTML('<div class="m-4"></div>'),
            Field("newsletter"),
            HTML(render_to_string('honeypot/honeypot_field.html', {
                'fieldname': self.HONEYPOT_FIELD_NAME,
                'value': getattr(settings, 'HONEYPOT_VALUE', ''),
            })),
            StrictButton(_("Sign up"), css_class="btn btn-submit-account mt-3", type="Submit"),
        )

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        # The system user's e-mail is reserved even if its row is missing (it is recreated on demand)
        if email == SYSTEM_USER_EMAIL or User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                self.error_messages['duplicate_username'],
                code='duplicate_username',
                params={'username': User.USERNAME_FIELD},
            )
        return email

    def clean_orcid(self):
        """Optional. Accepts the iD or its orcid.org URL and returns the bare iD; only the format is checked."""
        orcid = normalize_orcid(self.cleaned_data.get('orcid'))
        if orcid and not validate_orcid(orcid):
            raise forms.ValidationError(
                _('Invalid ORCID. Use the format 0000-0000-0000-0000 (the last character may be an X).'),
                code='invalid_orcid',
            )
        return orcid


class PasswordChangeForm(authforms.PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()
        self.helper.layout = Layout(
            Field("old_password", placeholder=_("Enter old password"), autofocus=""),
            Field("new_password1", placeholder=_("Enter new password")),
            Field("new_password2", placeholder=_("Enter new password (again)")),
            StrictButton(_("Change Password"), css_class="btn-submit-account mt-4", type="Submit"),
        )


class PasswordResetForm(authtoolsforms.FriendlyPasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()

        self.helper.layout = Layout(
            Field("email", placeholder=_("Enter email"), autofocus=""),
            StrictButton(_("Reset Password"), css_class="btn-submit-account mt-4", type="Submit"),
        )


class SetPasswordForm(authforms.SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.helper = FormHelper()

        self.helper.layout = Layout(
            Field("new_password1", placeholder=_("Enter new password"), autofocus=""),
            Field("new_password2", placeholder=_("Enter new password (again)")),
            Submit("pass_change", _("Change Password"), css_class="btn-submit-account mt-4"),
        )
