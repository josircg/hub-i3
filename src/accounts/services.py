"""
Account services shared by views, cron jobs and any other process that needs to remove users.
"""
import logging
from datetime import timedelta

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, RestrictedError
from django.utils import timezone

from eucs_platform.logger import log_message

from .models import ActivationTask
from .system_user import SYSTEM_USER_EMAIL, exclude_system_user

logger = logging.getLogger('project')
User = get_user_model()


class UserDeletionError(Exception):
    """The user cannot be deleted because other records depend on it."""

    def __init__(self, user_pk, blockers=()):
        self.user_pk = user_pk
        self.blockers = tuple(sorted(blockers))
        detail = ', '.join(self.blockers) or 'database constraint'
        super().__init__(f'User {user_pk} cannot be deleted: {detail}')


def delete_user_account(user, *, reason='', deleted_by=None):
    """
    Delete a user and everything that depends on it, in a single transaction.

    Only users that never registered a project can be deleted: a user that created a project is refused with
    ``UserDeletionError`` (blocker ``projects.Project``), so no project is ever removed as a
    side effect of deleting an account.

    Everything else the user created goes with the account (events, organisations, platforms, resources, likes,
    follows, tokens, ...), and so does the newsletter ``Subscriber`` of the user's e-mail (ignoring case).
    The system user (``accounts.system_user``) is never deleted: it would take the LogEntry rows it signed with it.
    The deletion is also refused, and nothing is deleted, when other records block it: dossier
    curators and dossier items created by the user (PROTECT), policies created by the user (RESTRICT) and digests
    created by the user (database constraint).

    The log line has no personal data (no name, no e-mail): only the user id, the reason and who asked for it.

    :param user: saved user instance. After the call its ``pk`` is ``None``, like any deleted instance.
    :param reason: short text recorded in the log, e.g. ``'unconfirmed account'``.
    :param deleted_by: user that asked for the deletion, or ``None`` when it is an automatic process.
    :return: ``{'app_label.Model': count}`` with every row removed, the user included.
    :raises UserDeletionError: the user is the system user, has projects, or other records block the deletion.
    """
    pk = user.pk
    if pk is None:
        raise ValueError('The user has not been saved.')

    if user.email == SYSTEM_USER_EMAIL:
        raise UserDeletionError(pk, {'accounts.SystemUser'})

    project_cls = django_apps.get_model('projects', 'Project')
    subscriber_cls = django_apps.get_model('contact', 'Subscriber')
    if project_cls.objects.filter(creator_id=pk).exists():
        raise UserDeletionError(pk, {project_cls._meta.label})

    try:
        with transaction.atomic():
            email = user.email
            _, removed = user.delete()

            # The newsletter subscription of the e-mail goes with the account
            _, removed_subscribers = subscriber_cls.objects.filter(email__iexact=email).delete()
            for label, count in removed_subscribers.items():
                removed[label] = removed.get(label, 0) + count

            # DO_NOTHING relations (e.g. Digest.creator) are only caught by the database, and the constraint is
            # deferred: check now so the error is raised inside this function and rolls this deletion back.
            transaction.get_connection().check_constraints()
    except (ProtectedError, RestrictedError) as exc:
        blocking = exc.protected_objects if isinstance(exc, ProtectedError) else exc.restricted_objects
        raise UserDeletionError(pk, {obj._meta.label for obj in blocking}) from exc
    except IntegrityError as exc:
        # Model.delete() already cleared the pk when the database refused, but the deletion was rolled back:
        # give the caller back an instance that still points to the existing row.
        user.pk = pk
        raise UserDeletionError(pk) from exc

    logger.info(
        'User %s deleted (reason: %s; by: %s; removed: %s)',
        pk, reason or '-', deleted_by.pk if deleted_by else 'system', removed
    )

    return removed


def get_unconfirmed_users(max_age_days=None):
    """
    Users that never confirmed their e-mail and were created more than ``max_age_days`` ago.

    Confirming the e-mail activates the account and logs the user in (``last_login`` is set), so an inactive account
    that never logged in was never confirmed. Staff, superusers and the system user are never returned.

    :param max_age_days: age limit in days. Defaults to ``settings.UNCONFIRMED_ACCOUNT_TTL_DAYS``.
    """
    if max_age_days is None:
        max_age_days = settings.UNCONFIRMED_ACCOUNT_TTL_DAYS

    users = User.objects.filter(
        is_active=False, last_login__isnull=True, is_staff=False, is_superuser=False,
        date_joined__lt=timezone.now() - timedelta(days=max_age_days),
    )
    # The system user is inactive and never logs in, but deleting it would delete the LogEntry rows it signed
    return exclude_system_user(users)


def delete_unconfirmed_users(max_age_days=None):
    """
    Delete the accounts returned by ``get_unconfirmed_users``, one transaction per user.

    A user that cannot be deleted is logged and skipped, so one blocked account does not stop the others. Each user is
    checked again under a row lock right before the deletion: an account confirmed in the meantime is kept.

    :return: ``(deleted, failed)`` counts.
    """
    deleted = failed = 0

    for pk in list(get_unconfirmed_users(max_age_days).values_list('pk', flat=True)):
        try:
            with transaction.atomic():
                user = get_unconfirmed_users(max_age_days).select_for_update().filter(pk=pk).first()
                if user is None:
                    continue

                delete_user_account(user, reason='unconfirmed account')
            deleted += 1
        except UserDeletionError as exc:
            failed += 1
            logger.warning('Unconfirmed user not deleted: %s', exc)

    return deleted, failed


def get_user_by_email(email):
    """
    Find a user by e-mail ignoring case. Returns None when there is no match.

    New accounts are stored in lowercase, but legacy accounts may keep capitals. When several accounts differ only by
    case, the one with exactly the typed e-mail wins, then the oldest.
    """
    email = (email or '').strip()
    if not email:
        return None
    users = User.objects.filter(email__iexact=email).order_by('pk')
    return users.filter(email=email).first() or users.first()


def run_activation_tasks(request, user):
    """
    Run every pending ``ActivationTask`` of the user's e-mail (ignoring case) after the account was activated.

    Several tasks per e-mail are legitimate (for example, invitations to different projects), so all of them run,
    oldest first. Each one runs in its own savepoint: a task that fails is rolled back as a whole, logged and **kept**
    (it is not deleted), and does not stop the others. A task that succeeds is deleted. Nothing is raised: the token
    was already consumed and the account is already active, so the activation cannot end in a 500.

    A failed task stays pending on purpose: the invitation is still listed to the project editors, who can remove it,
    and ``projects.views.project_invitation`` can still grant it when the user follows the invitation link. Deleting
    it would drop the invitation silently.

    :return: the first response returned by a task (for example a redirect), or ``None``.
    """
    response = None
    for task in ActivationTask.objects.filter(email__iexact=user.email).order_by('pk'):
        try:
            with transaction.atomic():
                task_response = task.execute_task(request=request)
                task.delete()
        except Exception as exc:
            # Only ids go to the log message (no name or e-mail); the traceback comes with logger.exception.
            logger.exception('Activation task id=%s (%s.%s) failed for user id=%s',
                             task.pk, task.task_module, task.task_name, user.pk)
            try:
                log_message(user, f'Activation task {task.pk} ({task.task_module}.{task.task_name}) failed: '
                                  f'{type(exc).__name__}. The task was kept.')
            except Exception:
                logger.exception('Could not write the LogEntry of the failed activation task id=%s for user id=%s',
                                 task.pk, user.pk)
            continue

        if response is None:
            response = task_response
    return response
