from types import SimpleNamespace

from django.template import engines
from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase
from django.utils import translation


class CookieNoticeTests(SimpleTestCase):
    """Verify that the cookie notice respects the stored preference."""

    def render_notice(self, cookie=None):
        """Render the real cookielaw tag with an optional consent cookie."""
        request = RequestFactory().get('/')
        if cookie is not None:
            request.COOKIES['cookielaw_accepted'] = cookie
        template = engines['django'].from_string('{% load cookielaw_tags %}{% cookielaw_banner %}')
        return template.render({}, request)

    def test_notice_is_rendered_without_cookie(self):
        with translation.override('pt-br'):
            html = self.render_notice()
        self.assertIn('id="CookielawBanner"', html)
        self.assertIn('data-cookie-accept', html)
        self.assertIn('Tudo bem', html)
        self.assertIn('aria-label="Aviso de cookies"', html)
        self.assertNotIn('onclick="Cookielaw.accept()', html)

    def test_notice_stays_hidden_after_acceptance(self):
        self.assertEqual(self.render_notice('1').strip(), '')

    def test_existing_rejection_preference_is_preserved(self):
        self.assertEqual(self.render_notice('0').strip(), '')


class SubmissionModalTests(SimpleTestCase):
    """Verify the remaining submission options in all supported languages."""

    def test_modal_for_regular_users_and_staff(self):
        routes = ('/newProject', '/newResource', '/newTrainingResource', '/new_event', '/new_organisation')
        descriptions = {
            'en': (
                'Register a project', 'Register a resource', 'Register a course or educational material',
                'Register an event', 'Register your organisation or network',
            ),
            'pt-br': (
                'Cadastre uma iniciativa ou projeto', 'Cadastre um documento', 'Cadastre um curso ou material didático',
                'Cadastre um evento', 'Cadastre sua organização ou rede',
            ),
            'es': (
                'Registrar un proyecto', 'Registrar un recurso', 'Registrar un curso o material educativo',
                'Registrar un evento', 'Registre su organización o red',
            ),
        }
        for language, labels in descriptions.items():
            for is_staff in (False, True):
                with self.subTest(language=language, is_staff=is_staff), translation.override(language):
                    html = render_to_string('_modalsubmit.html', {'user': SimpleNamespace(is_staff=is_staff)})
                    for route in routes:
                        self.assertIn(f'href="{route}"', html)
                    self.assertEqual(html.count('class="menu-item mb-5"'), len(routes))
                    for label in labels:
                        self.assertIn(label, html)
                    self.assertNotIn('newPlatform', html)
                    for legacy_term in ('citizen science', 'ciência cidadã', 'ciencia ciudadana'):
                        self.assertNotIn(legacy_term, html.lower())
