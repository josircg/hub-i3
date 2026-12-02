import io
import json
import tempfile
import zipfile

from django.contrib.admin.widgets import AdminURLFieldWidget
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from model_bakery import baker

from utilities.models import Concept, Schema

User = get_user_model()

POPUP = '?_popup=1&schema={}'
# Management form of the Translation generic inline (its prefix is not 'translations').
TRANSLATIONS_MANAGEMENT_FORM = {
    'utilities-translation-content_type-object_id-TOTAL_FORMS': 0,
    'utilities-translation-content_type-object_id-INITIAL_FORMS': 0,
}


class MasterDetailTestCase(TestCase):
    """Schema change form listing its Concepts, edited in a modal served by the ConceptAdmin."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = baker.make(User, is_staff=True, is_superuser=True)
        cls.parent_schema = baker.make('utilities.Schema', description='Parent schema')
        cls.parent_root = baker.make('utilities.Concept', schema=cls.parent_schema, concept='Parent Root')
        cls.schema = baker.make('utilities.Schema', description='Schema A', parent_schema=cls.parent_schema)
        cls.other_schema = baker.make('utilities.Schema', description='Schema B')
        cls.root = baker.make('utilities.Concept', schema=cls.schema, concept='Root')
        cls.child = baker.make('utilities.Concept', schema=cls.schema, concept='Child', parent_concept=cls.parent_root)
        cls.foreign = baker.make('utilities.Concept', schema=cls.other_schema, concept='Foreign')

    def setUp(self):
        self.client.force_login(self.admin)

    def popup_url(self, name, *args, schema=None):
        return reverse(f'admin:utilities_concept_{name}', args=args) + POPUP.format((schema or self.schema).pk)

    def test_new_schema_has_detail_disabled(self):
        response = self.client.get(reverse('admin:utilities_schema_add'))
        self.assertTrue(response.context['add'])
        self.assertContains(response, 'md-locked')
        self.assertNotContains(response, 'data-url-add')

    def test_saved_schema_lists_only_its_concepts(self):
        response = self.client.get(reverse('admin:utilities_schema_change', args=[self.schema.pk]))
        self.assertFalse(response.context['add'])
        self.assertEqual(set(response.context['concepts']), {self.root, self.child})
        self.assertContains(response, f'data-url-add="{reverse("admin:utilities_concept_add")}?_popup=1')

    def test_buttons_follow_concept_permissions(self):
        user = baker.make(User, is_staff=True)
        user.user_permissions.set(Permission.objects.filter(
            codename__in=['view_schema', 'change_schema', 'view_concept', 'change_concept']))
        self.client.force_login(user)
        response = self.client.get(reverse('admin:utilities_schema_change', args=[self.schema.pk]))
        self.assertFalse(response.context['can_add_concept'])
        self.assertTrue(response.context['can_change_concept'])
        self.assertFalse(response.context['can_delete_concept'])
        self.assertNotContains(response, 'data-md-action="add"')
        self.assertNotContains(response, 'data-md-action="delete"')

    def test_modal_forms_can_be_framed_by_same_origin_only_in_concept_admin(self):
        response = self.client.get(self.popup_url('add'))
        self.assertEqual(response.headers['X-Frame-Options'], 'SAMEORIGIN')
        response = self.client.get(self.popup_url('delete', self.child.pk))
        self.assertEqual(response.headers['X-Frame-Options'], 'SAMEORIGIN')
        response = self.client.get(reverse('admin:utilities_schema_change', args=[self.schema.pk]))
        self.assertEqual(response.headers['X-Frame-Options'], 'DENY')

    def test_modal_locks_schema(self):
        response = self.client.get(self.popup_url('add'))
        form = response.context['adminform'].form
        self.assertTrue(form.fields['schema'].disabled)
        self.assertEqual(list(form.fields['schema'].queryset), [self.schema])

    def test_modal_ignores_submitted_schema(self):
        response = self.client.post(self.popup_url('add'), {
            'schema': self.other_schema.pk, 'concept': 'New', 'description': 'd', 'active': 'on',
            **TRANSLATIONS_MANAGEMENT_FORM,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Concept.objects.get(concept='New').schema, self.schema)
        self.assertEqual(response.context['popup_data']['action'], 'add')
        self.assertContains(response, 'master-detail-data')

    def test_modal_rejects_duplicated_concept(self):
        response = self.client.post(self.popup_url('add'), {
            'schema': self.schema.pk, 'concept': 'Root', 'description': 'd',
            **TRANSLATIONS_MANAGEMENT_FORM,
        })
        self.assertContains(response, 'errornote')
        self.assertEqual(Concept.objects.filter(concept='Root').count(), 1)

    def test_modal_change_returns_row_data(self):
        response = self.client.post(self.popup_url('change', self.child.pk), {
            'schema': self.schema.pk, 'concept': 'Child 2', 'description': 'd',
            'parent_concept': self.parent_root.pk, **TRANSLATIONS_MANAGEMENT_FORM,
        })
        data = response.context['popup_data']
        self.assertEqual(data, {'action': 'change', 'pk': self.child.pk, 'concept': 'Child 2',
                                'parent_concept': 'Parent Root', 'active': False})

    def test_modal_delete_returns_pk(self):
        response = self.client.post(self.popup_url('delete', self.child.pk), {'post': 'yes'})
        self.assertEqual(response.context['popup_data'], {'action': 'delete', 'pk': self.child.pk})
        self.assertFalse(Concept.objects.filter(pk=self.child.pk).exists())

    def test_modal_delete_is_blocked_by_protected_children(self):
        response = self.client.get(self.popup_url('delete', self.parent_root.pk))
        # The protected page lists the blocking objects and has no confirmation form (text depends on the language).
        self.assertContains(response, 'Child')
        self.assertNotContains(response, 'name="post"')

    def test_regular_page_keeps_schema_editable(self):
        for url in (reverse('admin:utilities_concept_add'), reverse('admin:utilities_concept_add') + '?_popup=1'):
            form = self.client.get(url).context['adminform'].form
            self.assertFalse(form.fields['schema'].disabled)
            self.assertEqual(Schema.objects.count(), form.fields['schema'].queryset.count())

    def test_regular_page_creates_concept_in_any_schema(self):
        response = self.client.post(reverse('admin:utilities_concept_add'), {
            'schema': self.other_schema.pk, 'concept': 'Regular', 'description': 'd',
            **TRANSLATIONS_MANAGEMENT_FORM,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Concept.objects.get(concept='Regular').schema, self.other_schema)

    def autocomplete(self, **params):
        response = self.client.get(reverse('admin:autocomplete'), {
            'app_label': 'utilities', 'model_name': 'concept', 'field_name': 'parent_concept', **params})
        return {int(result['id']) for result in response.json()['results']}

    def test_schema_url_uses_the_url_field_widget(self):
        form = self.client.get(reverse('admin:utilities_schema_add')).context['adminform'].form
        self.assertIsInstance(form.fields['url'].widget, AdminURLFieldWidget)

    def test_parent_concept_autocomplete_lists_concepts_of_the_parent_schema(self):
        self.assertEqual(self.autocomplete(schema__schema=self.schema.pk), {self.parent_root.pk})

    def test_parent_concept_autocomplete_is_empty_without_parent_schema_or_schema(self):
        self.assertEqual(self.autocomplete(schema__schema=self.other_schema.pk), set())
        self.assertEqual(self.autocomplete(), set())
        self.assertEqual(self.autocomplete(schema__schema='x'), set())

    def test_parent_concept_autocomplete_ignores_other_lookups(self):
        ids = self.autocomplete(schema__schema=self.schema.pk, schema=self.other_schema.pk)
        self.assertEqual(ids, {self.parent_root.pk})

    def test_other_autocompletes_are_not_filtered(self):
        response = self.client.get(reverse('admin:autocomplete'), {
            'app_label': 'utilities', 'model_name': 'concept', 'field_name': 'schema'})
        self.assertEqual(len(response.json()['results']), Schema.objects.count())

    def test_parent_concept_widget_depends_on_the_schema(self):
        for url in (reverse('admin:utilities_concept_add'), self.popup_url('add')):
            form = self.client.get(url).context['adminform'].form
            widget = form.fields['parent_concept'].widget.widget
            self.assertEqual(widget.attrs['data-autocomplete-depends'], '{"schema__schema": "#id_schema"}')

    def test_modal_rejects_parent_concept_outside_the_parent_schema(self):
        response = self.client.post(self.popup_url('add'), {
            'schema': self.schema.pk, 'concept': 'New', 'description': 'd', 'parent_concept': self.root.pk,
            **TRANSLATIONS_MANAGEMENT_FORM,
        })
        self.assertContains(response, 'errornote')
        self.assertFalse(Concept.objects.filter(concept='New').exists())

    def test_modal_accepts_parent_concept_of_the_parent_schema(self):
        response = self.client.post(self.popup_url('add'), {
            'schema': self.schema.pk, 'concept': 'New', 'description': 'd', 'parent_concept': self.parent_root.pk,
            **TRANSLATIONS_MANAGEMENT_FORM,
        })
        self.assertEqual(response.context['popup_data']['parent_concept'], 'Parent Root')
        self.assertEqual(Concept.objects.get(concept='New').parent_concept, self.parent_root)


class SchemaExportTestCase(TestCase):
    """Export of schemas, concepts and concept images as a zip, linked from the Schema changelist."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = baker.make(User, is_staff=True, is_superuser=True)
        cls.staff = baker.make(User, is_staff=True)
        cls.parent = baker.make('utilities.Schema', description='Parent schema')
        cls.child = baker.make('utilities.Schema', description='Child schema', parent_schema=cls.parent)
        baker.make('utilities.Concept', schema=cls.parent, concept='Root')

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('admin:utilities_schema_export')

    def read_zip(self, response):
        return zipfile.ZipFile(io.BytesIO(response.content))

    def test_changelist_links_to_export(self):
        response = self.client.get(reverse('admin:utilities_schema_changelist'))
        self.assertContains(response, f'<a href="{self.url}" class="historylink">')

    def test_export_returns_zip_with_json_without_ids(self):
        response = self.client.get(self.url)
        self.assertEqual(response['Content-Type'], 'application/zip')
        self.assertIn('attachment', response['Content-Disposition'])
        data = json.loads(self.read_zip(response).read('schemas.json'))
        self.assertEqual([s['description'] for s in data], ['Parent schema', 'Child schema'])
        self.assertNotIn('id', data[0])
        self.assertEqual(data[1]['parent_schema'], 'Parent schema')
        self.assertEqual(data[0]['concepts'][0]['concept'], 'Root')
        self.assertNotIn('id', data[0]['concepts'][0])

    def test_export_includes_existing_concept_images(self):
        with override_settings(MEDIA_ROOT=self.enterContext(tempfile.TemporaryDirectory())):
            concept = Concept.objects.get(concept='Root')
            concept.image.save('logo.png', ContentFile(b'png-bytes'))
            zip_file = self.read_zip(self.client.get(self.url))
            self.assertEqual(zip_file.read(concept.image.name), b'png-bytes')
            data = json.loads(zip_file.read('schemas.json'))
            self.assertEqual(data[0]['concepts'][0]['image'], concept.image.name)

    def test_export_requires_view_permission(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
