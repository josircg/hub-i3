import os
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from eucs_platform import views


class SystemUpdateViewTests(TestCase):
    """Tests for the staff-only deploy page and its log endpoint."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        patchers = [
            mock.patch.object(views, 'DEPLOY_LOG', tmp / 'deploy.log'),
            mock.patch.object(views, 'DEPLOY_LOCK', tmp / 'deploy.lock'),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        user_model = get_user_model()
        self.staff = user_model.objects.create_user(email='staff@example.com', password='x', is_staff=True)
        self.user = user_model.objects.create_user(email='user@example.com', password='x')
        self.url = reverse('system_update')

    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login', response.url)

    def test_non_staff_cannot_access(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertEqual(self.client.get(reverse('system_update_log')).status_code, 302)

    def test_get_does_not_start_deploy(self):
        self.client.force_login(self.staff)
        with mock.patch.object(views.subprocess, 'Popen') as popen:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        popen.assert_not_called()

    def test_post_without_confirmation_does_not_start_deploy(self):
        self.client.force_login(self.staff)
        with mock.patch.object(views.subprocess, 'Popen') as popen:
            self.client.post(self.url)
        popen.assert_not_called()
        self.assertFalse(views.DEPLOY_LOCK.exists())

    def test_post_with_confirmation_runs_script_in_background(self):
        self.client.force_login(self.staff)
        with mock.patch.object(views.subprocess, 'Popen') as popen:
            response = self.client.post(self.url, {'confirm_migrate': '1'})
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertIn(str(views.DEPLOY_SCRIPT), args[0])
        self.assertEqual(kwargs['env']['ASSUME_YES'], '1')
        self.assertTrue(kwargs['start_new_session'])
        self.assertTrue(views.DEPLOY_LOCK.exists())

    def test_post_is_refused_while_another_deploy_runs(self):
        views.DEPLOY_LOCK.touch()
        self.client.force_login(self.staff)
        with mock.patch.object(views.subprocess, 'Popen') as popen:
            self.client.post(self.url, {'confirm_migrate': '1'})
        popen.assert_not_called()

    def test_stale_lock_is_ignored(self):
        views.DEPLOY_LOCK.touch()
        old = views.DEPLOY_LOCK.stat().st_mtime - views.DEPLOY_LOCK_MAX_AGE - 60
        os.utime(views.DEPLOY_LOCK, (old, old))
        self.client.force_login(self.staff)
        with mock.patch.object(views.subprocess, 'Popen') as popen:
            self.client.post(self.url, {'confirm_migrate': '1'})
        popen.assert_called_once()

    def test_log_endpoint_returns_log_and_state(self):
        views.DEPLOY_LOG.write_text('== [1/5] git pull ==\n')
        views.DEPLOY_LOCK.touch()
        self.client.force_login(self.staff)
        data = self.client.get(reverse('system_update_log')).json()
        self.assertEqual(data['running'], True)
        self.assertEqual(data['log'], '== [1/5] git pull ==\n')
        self.assertIn('(', data['title'])
