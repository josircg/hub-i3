import io
import json
import os
import tempfile
import zipfile

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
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
        response = self.client.get(reverse('admin:utilities_concept_delete', args=[self.child.pk]))
        self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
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

    def test_row_delete_url_carries_the_schema_of_origin(self):
        response = self.client.get(reverse('admin:utilities_schema_change', args=[self.schema.pk]))
        self.assertContains(response, f'/delete/?schema={self.schema.pk}"')

    def test_delete_returns_to_the_schema_it_was_requested_from(self):
        url = reverse('admin:utilities_concept_delete', args=[self.child.pk]) + f'?schema={self.schema.pk}'
        response = self.client.post(url, {'post': 'yes'})
        self.assertRedirects(response, reverse('admin:utilities_schema_change', args=[self.schema.pk]))
        self.assertFalse(Concept.objects.filter(pk=self.child.pk).exists())

    def test_delete_keeps_the_default_redirect_without_a_valid_schema(self):
        for number, query in enumerate(('', '?schema=999999', '?schema=abc')):
            concept = Concept.objects.create(schema=self.schema, concept=f'Temporary {number}', description='d')
            url = reverse('admin:utilities_concept_delete', args=[concept.pk]) + query
            response = self.client.post(url, {'post': 'yes'})
            self.assertRedirects(response, reverse('admin:utilities_concept_changelist'), fetch_redirect_response=False)

    def test_blocked_delete_links_back_to_the_schema_of_origin(self):
        url = reverse('admin:utilities_concept_delete', args=[self.parent_root.pk])
        origin_url = reverse('admin:utilities_schema_change', args=[self.schema.pk])
        response = self.client.get(f'{url}?schema={self.schema.pk}')
        self.assertContains(response, f'href="{origin_url}" class="button md-back-link"')
        self.assertNotContains(self.client.get(url), 'md-back-link')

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

    def test_modal_hides_the_parent_concept_when_the_parent_schema_has_no_concepts(self):
        without_concepts = baker.make('utilities.Schema', description='Schema C', parent_schema=baker.make(
            'utilities.Schema', description='Empty parent'))
        cases = ((self.schema, False), (self.other_schema, True), (without_concepts, True))
        for schema, hidden in cases:
            form = self.client.get(self.popup_url('add', schema=schema)).context['adminform'].form
            self.assertEqual(form.fields['parent_concept'].widget.is_hidden, hidden, schema)
        regular = self.client.get(reverse('admin:utilities_concept_add')).context['adminform'].form
        self.assertFalse(regular.fields['parent_concept'].widget.is_hidden)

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


def schema_item(description, concepts=(), **extra):
    """Return an exported schema dict (as in schemas.json)."""
    item = {'description': description, 'reference': 'ref', 'url': None, 'external_code': None,
            'parent_schema': None, 'active': True, 'translations': [], 'concepts': list(concepts)}
    return {**item, **extra}


def concept_item(concept, **extra):
    """Return an exported concept dict (as in schemas.json)."""
    item = {'concept': concept, 'description': f'{concept} description', 'parent_concept': None, 'image': None,
            'active': True, 'translations': []}
    return {**item, **extra}


class SchemaImportTestCase(TestCase):
    """Import of the zip made by the export: upsert, all or nothing, errors listed, images extracted."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = baker.make(User, is_staff=True, is_superuser=True)
        cls.staff = baker.make(User, is_staff=True)

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse('admin:utilities_schema_import')
        self.changelist_url = reverse('admin:utilities_schema_changelist')

    @staticmethod
    def make_upload(schemas, files=None, name='schemas.zip', raw=None):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as zip_file:
            if schemas is not None:
                zip_file.writestr('schemas.json', raw if raw is not None else json.dumps(schemas))
            for filename, content in (files or {}).items():
                zip_file.writestr(filename, content)
        return SimpleUploadedFile(name, buffer.getvalue(), content_type='application/zip')

    def post(self, schemas, **kwargs):
        # English, so the messages do not depend on the compiled catalogs.
        data = {'file': self.make_upload(schemas, **kwargs)}
        return self.client.post(self.url, data, headers={'accept-language': 'en'})

    @staticmethod
    def messages_of(response):
        return [str(message) for message in get_messages(response.wsgi_request)]

    def test_changelist_links_to_import(self):
        response = self.client.get(self.changelist_url)
        self.assertContains(response, f'<a href="{self.url}" class="historylink">')

    def test_get_shows_the_form_accepting_only_zip(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'accept=".zip"')

    def test_creates_schemas_concepts_and_translations_then_redirects(self):
        parent = schema_item(
            'Parent schema', [concept_item('Root', translations=[{'language': 'es', 'text': 'Raiz'}])],
            translations=[{'language': 'en', 'text': 'Parent'}])
        child = schema_item('Child schema', [concept_item('Leaf', parent_concept='Root')],
                            parent_schema='Parent schema')
        response = self.post([parent, child])

        self.assertRedirects(response, self.changelist_url, fetch_redirect_response=False)
        self.assertEqual(self.messages_of(response), ['Imported 2 schemas and 2 concepts.'])
        schema = Schema.objects.get(description='Child schema')
        self.assertEqual(schema.parent_schema.description, 'Parent schema')
        leaf = schema.concept_set.get()
        self.assertEqual(leaf.parent_concept, Concept.objects.get(concept='Root'))
        self.assertEqual(Concept.objects.get(concept='Root').translations.get().text, 'Raiz')
        self.assertEqual(Schema.objects.get(description='Parent schema').translations.get().text, 'Parent')

    def test_updates_existing_objects_and_merges_translations(self):
        schema = baker.make('utilities.Schema', description='Parent schema', external_code='OLD')
        concept = baker.make('utilities.Concept', schema=schema, concept='Root', description='old')
        baker.make('utilities.Translation', language='es', text='viejo', content_object=schema)
        baker.make('utilities.Translation', language='pt-br', text='antigo', content_object=schema)

        response = self.post([schema_item(
            'Parent schema', [concept_item('Root', description='new')], external_code='NEW',
            translations=[{'language': 'es', 'text': 'nuevo'}, {'language': 'en', 'text': 'new'}])])

        self.assertRedirects(response, self.changelist_url, fetch_redirect_response=False)
        self.assertEqual(Schema.objects.count(), 1)
        self.assertEqual(Concept.objects.count(), 1)
        schema.refresh_from_db()
        concept.refresh_from_db()
        self.assertEqual(schema.external_code, 'NEW')
        self.assertEqual(concept.description, 'new')
        self.assertEqual(dict(schema.translations.values_list('language', 'text')),
                         {'es': 'nuevo', 'en': 'new', 'pt-br': 'antigo'})

    def test_round_trip_of_the_export(self):
        parent = baker.make('utilities.Schema', description='Parent schema')
        child = baker.make('utilities.Schema', description='Child schema', parent_schema=parent)
        root = baker.make('utilities.Concept', schema=parent, concept='Root')
        baker.make('utilities.Concept', schema=child, concept='Leaf', parent_concept=root)
        baker.make('utilities.Translation', language='es', text='Hijo', content_object=child)
        export_url = reverse('admin:utilities_schema_export')
        exported = self.client.get(export_url).content

        Concept.objects.update(parent_concept=None)
        Concept.objects.all().delete()
        Schema.objects.update(parent_schema=None)
        Schema.objects.all().delete()
        upload = SimpleUploadedFile('schemas.zip', exported, content_type='application/zip')
        response = self.client.post(self.url, {'file': upload})

        self.assertRedirects(response, self.changelist_url, fetch_redirect_response=False)
        again = self.client.get(export_url).content
        self.assertEqual(zipfile.ZipFile(io.BytesIO(again)).read('schemas.json'),
                         zipfile.ZipFile(io.BytesIO(exported)).read('schemas.json'))

    def test_saves_the_valid_schemas_and_lists_the_errors_of_the_others(self):
        valid = schema_item('Valid schema', [concept_item('Root')])
        invalid = schema_item('Invalid schema', [concept_item('Leaf')], parent_schema='Unknown')
        del invalid['reference']
        response = self.post([valid, invalid])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(Schema.objects.values_list('description', flat=True)), ['Valid schema'])
        self.assertEqual(list(Concept.objects.values_list('concept', flat=True)), ['Root'])
        errors = {(error['location'], error['field']) for error in response.context['errors']}
        self.assertEqual(errors, {('Schema "Invalid schema"', 'reference'),
                                  ('Schema "Invalid schema"', 'parent_schema')})
        self.assertContains(response, 'Invalid schema')
        self.assertEqual(self.messages_of(response), ['Imported 1 schema and 1 concept.'])

    def test_schema_with_an_invalid_concept_is_not_saved_at_all(self):
        schema = baker.make('utilities.Schema', description='Existing schema', external_code='OLD')
        concept = baker.make('utilities.Concept', schema=schema, concept='Root', description='old')
        broken = schema_item('Existing schema', [concept_item('Root', description='new'),
                                                 concept_item('Leaf', parent_concept='Nope')],
                             external_code='NEW', translations=[{'language': 'es', 'text': 'x'}])
        broken_new = schema_item('New schema', [concept_item('Leaf', parent_concept='Nope')])
        response = self.post([broken, broken_new, schema_item('Good schema')])

        self.assertEqual(response.status_code, 200)
        schema.refresh_from_db()
        concept.refresh_from_db()
        self.assertEqual((schema.external_code, concept.description), ('OLD', 'old'))
        self.assertFalse(schema.translations.exists())
        self.assertEqual(set(Schema.objects.values_list('description', flat=True)),
                         {'Existing schema', 'Good schema'})
        self.assertEqual(Concept.objects.count(), 1)

    def test_child_of_a_schema_that_was_not_saved_fails_too(self):
        broken = schema_item('Parent schema')
        del broken['reference']
        child = schema_item('Child schema', parent_schema='Parent schema')
        response = self.post([broken, child])

        errors = {(error['location'], error['field']) for error in response.context['errors']}
        self.assertEqual(errors, {('Schema "Parent schema"', 'reference'), ('Schema "Child schema"', 'parent_schema')})
        self.assertFalse(Schema.objects.exists())
        self.assertEqual(self.messages_of(response), [])

    def test_parent_concept_must_be_a_concept_of_the_parent_schema(self):
        baker.make('utilities.Concept', schema=baker.make('utilities.Schema'), concept='Elsewhere')
        parent = schema_item('Parent schema', [concept_item('Root')])
        child = schema_item('Child schema', [concept_item('Leaf', parent_concept='Elsewhere')],
                            parent_schema='Parent schema')
        orphan = schema_item('Orphan schema', [concept_item('Leaf', parent_concept='Root')])
        response = self.post([parent, child, orphan])

        errors = {(error['location'], error['field']) for error in response.context['errors']}
        self.assertEqual(errors, {('Schema "Child schema" › Concept "Leaf"', 'parent_concept'),
                                  ('Schema "Orphan schema" › Concept "Leaf"', 'parent_concept')})

    def test_duplicates_in_the_file_are_errors(self):
        response = self.post([
            schema_item('Same', [concept_item('Root'), concept_item('Root')]), schema_item('Same')])

        errors = {(error['location'], error['field']) for error in response.context['errors']}
        self.assertEqual(errors, {('Schema "Same" › Concept "Root"', 'concept'), ('Schema "Same"', 'description')})
        self.assertFalse(Schema.objects.exists())

    def test_invalid_translation_language_is_an_error(self):
        response = self.post([schema_item('Schema', translations=[{'language': 'xx', 'text': 'x'}])])

        self.assertEqual([error['field'] for error in response.context['errors']], ['translations[0].language'])
        self.assertFalse(Schema.objects.exists())

    def test_rejects_file_that_is_not_a_zip(self):
        upload = SimpleUploadedFile('schemas.json', b'[]', content_type='application/json')
        response = self.client.post(self.url, {'file': upload})
        self.assertFormError(response.context['form'], 'file', 'Only zip files are accepted.')

    def test_rejects_zip_without_schemas_json(self):
        response = self.post(None, files={'other.json': '[]'})
        self.assertFormError(response.context['form'], 'file', 'The zip file has no schemas.json.')

    def test_rejects_invalid_json_and_json_that_is_not_a_list_of_objects(self):
        response = self.post(None, files={'schemas.json': '{bad'})
        self.assertFormError(response.context['form'], 'file', 'schemas.json is not a valid JSON file.')
        response = self.post({'description': 'x'})
        self.assertFormError(response.context['form'], 'file', 'schemas.json must contain a list of schemas.')
        response = self.post(['x'])
        self.assertFormError(response.context['form'], 'file', 'schemas.json must contain a list of schemas.')

    def test_extracts_missing_images_and_keeps_existing_ones(self):
        media = self.enterContext(tempfile.TemporaryDirectory())
        with override_settings(MEDIA_ROOT=media):
            default_storage.save('images/old.png', ContentFile(b'old'))
            concepts = [concept_item('New', image='images/new.png'), concept_item('Old', image='images/old.png')]
            response = self.post([schema_item('Schema', concepts)],
                                 files={'images/new.png': b'new', 'images/old.png': b'overwritten'})

            self.assertRedirects(response, self.changelist_url, fetch_redirect_response=False)
            with open(f'{media}/images/new.png', 'rb') as new, open(f'{media}/images/old.png', 'rb') as old:
                self.assertEqual((new.read(), old.read()), (b'new', b'old'))
            self.assertEqual(Concept.objects.get(concept='New').image.name, 'images/new.png')
            self.assertEqual(Concept.objects.get(concept='Old').image.name, 'images/old.png')

    def test_only_the_images_of_the_saved_schemas_are_extracted(self):
        media = self.enterContext(tempfile.TemporaryDirectory())
        with override_settings(MEDIA_ROOT=media):
            good = schema_item('Good', [concept_item('Root', image='images/good.png')])
            bad = schema_item('Bad', [concept_item('Root', image='images/bad.png')], parent_schema='Unknown')
            self.post([good, bad], files={'images/good.png': b'good', 'images/bad.png': b'bad'})

            self.assertEqual(os.listdir(f'{media}/images'), ['good.png'])

    def test_image_missing_in_zip_and_in_media_imports_concept_without_image(self):
        with override_settings(MEDIA_ROOT=self.enterContext(tempfile.TemporaryDirectory())):
            response = self.post([schema_item('Schema', [concept_item('Root', image='images/none.png')])])

        self.assertRedirects(response, self.changelist_url, fetch_redirect_response=False)
        self.assertFalse(Concept.objects.get(concept='Root').image)
        self.assertEqual(len(self.messages_of(response)), 2)
        self.assertIn('1 image is neither in the zip file nor in the media folder', self.messages_of(response)[1])

    def test_unsafe_image_paths_are_rejected_and_nothing_is_written(self):
        media = self.enterContext(tempfile.TemporaryDirectory())
        with override_settings(MEDIA_ROOT=f'{media}/media'):
            for path in ('../escape.png', '/tmp/escape.png', 'images/../../escape.png', 'images\\escape.png'):
                with self.subTest(path=path):
                    response = self.post([schema_item('Schema', [concept_item('Root', image=path)])],
                                         files={path: b'x'})
                    self.assertEqual([error['field'] for error in response.context['errors']], ['image'])
                    self.assertFalse(Schema.objects.exists())
        self.assertEqual(os.listdir(media), [])

    def test_requires_add_and_change_permissions_on_schema_and_concept(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {'file': self.make_upload([])}).status_code, 403)

        self.staff.user_permissions.set(Permission.objects.filter(
            codename__in=['view_schema', 'add_schema', 'change_schema', 'add_concept']))
        self.client.force_login(User.objects.get(pk=self.staff.pk))
        self.assertEqual(self.client.get(self.url).status_code, 403)

        self.staff.user_permissions.add(Permission.objects.get(codename='change_concept'))
        self.client.force_login(User.objects.get(pk=self.staff.pk))
        self.assertEqual(self.client.get(self.url).status_code, 200)
