from django.conf import settings
from django.contrib.auth import get_user_model
from django.template import engines
from django.urls import reverse_lazy
from django.utils.http import urlencode
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext
from django_cron import CronJobBase, Schedule

from eucs_platform import send_email

from .services import delete_unconfirmed_users
from .system_user import exclude_system_user

User = get_user_model()


class SendNotConfirmedUsersCronJob(CronJobBase):
    RUN_EVERY_MINS = 24 * 60
    schedule = Schedule(run_every_mins=RUN_EVERY_MINS)
    code = 'eucs_platform.send_not_confirmed_users'

    def do(self):
        counter = exclude_system_user(User.objects.filter(last_login__isnull=True, is_active=False)).count()

        engine = engines['django']

        template = engine.from_string(
            '<html>'
            '<body>'
            '<a href="{{ user_changelist|escape }}">{{ msg }}</a>'
            '</body>'
            '</html>'
        )

        query = urlencode({'last_login__isnull': True, 'is_active': False})
        user_changelist = f'{settings.DOMAIN}{reverse_lazy("admin:authtools_user_changelist")}?{query}'

        msg = ngettext(
            'There is %d user who has not yet confirmed their registration.',
            'There are %d users who have not yet confirmed their registration.',
            counter
        ) % counter

        send_email(
            _('Users without registration confirmation'),
            template.render({'user_changelist': user_changelist, 'msg': msg}),
            settings.EMAIL_CONTACT
        )


class DeleteNotConfirmedUsersCronJob(CronJobBase):
    """Delete accounts whose e-mail was not confirmed within settings.UNCONFIRMED_ACCOUNT_TTL_DAYS days."""
    RUN_EVERY_MINS = 60
    schedule = Schedule(run_every_mins=RUN_EVERY_MINS)
    code = 'eucs_platform.delete_not_confirmed_users'

    def do(self):
        deleted, failed = delete_unconfirmed_users()
        # django_cron stores the returned text in CronJobLog.message
        return f'{deleted} unconfirmed user(s) deleted, {failed} could not be deleted'
