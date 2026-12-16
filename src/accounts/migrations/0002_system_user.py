from django.contrib.auth.hashers import make_password
from django.db import migrations

# Same values as accounts.system_user (copied on purpose: a migration must not change when the module does).
SYSTEM_USER_EMAIL = 'system@hub-i3.invalid'
SYSTEM_USER_NAME = 'sys'


def create_system_user(apps, schema_editor):
    """
    Create the system user that signs the LogEntry rows without a person (eucs_platform.logger.log_message).

    Idempotent. It only looks at the reserved e-mail: a user that merely has the name ``sys`` is left untouched.
    Historical models do not fire the ``post_save`` that creates the Profile, so the Profile is created here (the admin
    user list reads ``user.profile``).
    """
    User = apps.get_model('authtools', 'User')
    Profile = apps.get_model('profiles', 'Profile')
    db = schema_editor.connection.alias

    user, _created = User.objects.using(db).get_or_create(
        email=SYSTEM_USER_EMAIL,
        defaults={
            'name': SYSTEM_USER_NAME,
            'is_active': False,
            'password': make_password(None),  # unusable password
        },
    )
    Profile.objects.using(db).get_or_create(user=user)


def remove_system_user(apps, schema_editor):
    """
    Remove the system user, unless it already signed LogEntry rows: deleting it would delete that audit trail
    (``LogEntry.user`` cascades). In that case it stays, and the forward migration finds it again.
    """
    User = apps.get_model('authtools', 'User')
    LogEntry = apps.get_model('admin', 'LogEntry')
    db = schema_editor.connection.alias

    user = User.objects.using(db).filter(email=SYSTEM_USER_EMAIL).first()
    if user is not None and not LogEntry.objects.using(db).filter(user_id=user.pk).exists():
        user.delete()  # the Profile goes with it (cascade)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
        ('authtools', '0003_auto_20160128_0912'),
        ('profiles', '0001_initial'),
        ('admin', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(create_system_user, remove_system_user),
    ]
