import io
import json
import os
import zipfile
from pathlib import PurePosixPath

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.admin.views.main import ChangeList
from django.contrib.admin.widgets import AdminTextareaWidget, AdminURLFieldWidget
from django.contrib.contenttypes.admin import GenericTabularInline
from django.contrib.contenttypes.forms import BaseGenericInlineFormSet
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.clickjacking import xframe_options_sameorigin

from .actions import export_as_csv_action
from .api.serializers import ConceptExportSerializer, SchemaExportSerializer, TranslationExportSerializer
from .forms import SchemaImportForm
from .models import Concept, IndexType, Keyword, Schema, Translation

# Rows of the textarea of the name fields (TextFields in the model), instead of the Django default of 10.
NAME_FIELD_ROWS = 2


class TranslationInlineFormset(BaseGenericInlineFormSet):

    def validate_unique(self):
        """Validates unique language. Form does not have content_type and object_id to do builtin unique validation."""
        forms_to_delete = self.deleted_forms
        valid_forms = [form for form in self.forms if form.is_valid() and form not in forms_to_delete]
        unique = []
        errors = []
        dct = dict(settings.TRANSLATED_LANGUAGES)

        for form in valid_forms:
            unique_data = form.cleaned_data.get('language', '')

            if unique_data:
                if unique_data in unique:
                    errors.append(
                        _('A translation for %s already exists for this object.') % dct.get(unique_data, '')
                    )
                else:
                    unique.append(unique_data)

        if errors:
            raise forms.ValidationError(errors)

        super().validate_unique()


class TranslationInline(GenericTabularInline):
    model = Translation
    extra = 0
    formset = TranslationInlineFormset


class EUCSChangeList(ChangeList):
    """ChangeList to compute results to add a table footer"""

    def get_results(self, request):
        super().get_results(request)
        # Compute total of each field listed on EUCSAdmin.list_totals
        # Only sum is available on this version
        totals = {v: 0 for v in self.model_admin.list_totals}

        for obj in self.result_list:
            for f in self.model_admin.list_totals:
                totals[f] += getattr(obj, f)

        self.footer_result = totals


class EUCSAdmin(admin.ModelAdmin):
    """ModelAdmin with export to csv action and list_totals change_list on table footer"""
    list_totals = []

    def get_actions(self, request):
        actions = super().get_actions(request)
        export_as_csv = export_as_csv_action(fields=self.get_list_display(request))
        actions['export_as_csv'] = (export_as_csv, 'export_as_csv', export_as_csv.short_description)

        return actions

    def get_changelist(self, request, **kwargs):
        return EUCSChangeList


@admin.register(Keyword)
class KeywordAdmin(admin.ModelAdmin):
    list_display = ('keyword', 'enabled')
    search_fields = ('keyword',)
    list_filter = ('enabled',)


@admin.register(IndexType)
class IndexTypeAdmin(admin.ModelAdmin):
    list_display = ('type', 'order')
    ordering = ('order',)


def flatten_errors(errors, name=''):
    """Yield ``(field name, message)`` pairs from the (possibly nested) errors of a serializer."""
    if isinstance(errors, dict):
        for key, value in errors.items():
            if isinstance(key, int):
                yield from flatten_errors(value, f'{name}[{key}]')
            else:
                yield from flatten_errors(value, f'{name}.{key}' if name else key)
        return
    for index, value in enumerate(errors):
        if isinstance(value, (dict, list)):
            yield from flatten_errors(value, f'{name}[{index}]')
        else:
            yield name, str(value)


class ImportResult:
    """Counters, validation errors and the images still to extract of a Schema import."""

    def __init__(self, zip_names=()):
        """
        :param zip_names: names of the files inside the zip
        """
        self.schemas = 0
        self.concepts = 0
        self.missing_images = 0
        self.errors = []
        self.images = set()
        self.zip_names = set(zip_names)
        self.seen_schemas = set()
        self.seen_concepts = set()

    def add_error(self, location, name, message):
        """Add an error found in the object at ``location`` (list of labels, outermost first)."""
        self.errors.append({'location': ' › '.join(location), 'field': name, 'message': message})

    def add_errors(self, location, errors):
        """Add every message of the (possibly nested) errors of a serializer."""
        for name, message in flatten_errors(errors):
            self.add_error(location, name, message)

    def merge(self, unit):
        """Add the result of one schema: only its errors when it failed, otherwise also its counts and images."""
        self.errors.extend(unit.errors)
        if unit.errors:
            return
        self.schemas += unit.schemas
        self.concepts += unit.concepts
        self.missing_images += unit.missing_images
        self.images |= unit.images


@admin.register(Schema)
class SchemaAdmin(admin.ModelAdmin):
    """Schema admin with its Concepts listed on the change form (master-detail, detail edited in a modal)."""
    list_display = ('description', 'external_code', 'active', 'parent_schema')
    list_filter = ('active',)
    search_fields = ('description', 'external_code')
    inlines = (TranslationInline,)
    autocomplete_fields = ('parent_schema',)
    list_select_related = ('parent_schema',)

    def get_urls(self):
        """Add the export and import URLs before the model admin URLs, so they are not taken as an object id."""
        info = self.model._meta.app_label, self.model._meta.model_name
        export_url = path('export/', self.admin_site.admin_view(self.export_view), name='{}_{}_export'.format(*info))
        import_url = path('import/', self.admin_site.admin_view(self.import_view), name='{}_{}_import'.format(*info))
        return [export_url, import_url] + super().get_urls()

    def export_view(self, request):
        """Download a zip with ``schemas.json`` (schemas, concepts and translations) and the concept images."""
        if not self.has_view_permission(request):
            raise PermissionDenied

        schemas = Schema.objects.for_export()
        data = SchemaExportSerializer(schemas, many=True).data
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            zip_file.writestr('schemas.json', json.dumps(data, ensure_ascii=False, indent=2))
            for concept in (c for schema in schemas for c in schema.concept_set.all() if c.image):
                if os.path.exists(concept.image.path):
                    zip_file.write(concept.image.path, concept.image.name)

        response = HttpResponse(buffer.getvalue(), content_type='application/zip')
        response['Content-Disposition'] = 'attachment; filename="schemas.zip"'
        return response

    def has_import_permission(self, request):
        """Return whether the user can add and change both schemas and concepts, as the import does."""
        concept_admin = self.admin_site._registry[Concept]
        return all((
            self.has_add_permission(request), self.has_change_permission(request),
            concept_admin.has_add_permission(request), concept_admin.has_change_permission(request),
        ))

    def import_view(self, request):
        """Upload the zip made by the export and create or update its schemas, listing the ones with errors."""
        if not self.has_import_permission(request):
            raise PermissionDenied

        form = SchemaImportForm(request.POST or None, request.FILES or None)
        errors = []
        if request.method == 'POST' and form.is_valid():
            result = self.import_schemas(form.schemas, form.zip_file)
            if result.schemas or not result.errors:
                self.report_import(request, result)
            if not result.errors:
                return redirect('admin:utilities_schema_changelist')
            errors = result.errors

        context = {
            **self.admin_site.each_context(request),
            'opts': self.model._meta,
            'title': _('Import schemas'),
            'form': form,
            'errors': errors,
            'media': self.media + form.media,
        }
        return TemplateResponse(request, 'admin/utilities/schema/import.html', context)

    def report_import(self, request, result):
        """Tell how many schemas and concepts were imported, and warn about the images that were not found."""
        schemas = ngettext('%(count)d schema', '%(count)d schemas', result.schemas) % {'count': result.schemas}
        concepts = ngettext('%(count)d concept', '%(count)d concepts', result.concepts) % {'count': result.concepts}
        self.message_user(request, _('Imported %(schemas)s and %(concepts)s.') % {
            'schemas': schemas, 'concepts': concepts})
        if result.missing_images:
            self.message_user(request, ngettext(
                '%(count)d image is neither in the zip file nor in the media folder: its concept was imported '
                'without image.',
                '%(count)d images are neither in the zip file nor in the media folder: their concepts were imported '
                'without image.',
                result.missing_images) % {'count': result.missing_images}, messages.WARNING)

    def import_schemas(self, items, zip_file):
        """
        Create or update the schemas of ``items``, each one with its concepts and translations, or none of them.

        A schema with any error is not saved at all, and its errors are listed in the result. The images are
        extracted only after the schemas are saved, because files are not rolled back.

        :param items: list of schema dicts, as exported (parents before children)
        :param zip_file: opened zip with the images
        :return: the :class:`ImportResult`, with the counts of what was saved and the errors of what was not
        """
        result = ImportResult(zip_file.namelist())
        for item in items:
            self.import_schema(item, result)

        for name in sorted(result.images):
            zip_file.extract(name, settings.MEDIA_ROOT)
        return result

    def import_schema(self, item, result):
        """Save one schema of the file (found by its description) with its concepts, or nothing if any is invalid."""
        description = item.get('description')
        key = description if isinstance(description, str) else None
        location = [f'{Schema._meta.verbose_name} "{key}"']
        if key in result.seen_schemas:
            result.add_error(location, 'description', _('Duplicated in the file.'))
            return
        result.seen_schemas.add(key)

        unit = ImportResult(result.zip_names)
        with transaction.atomic():
            self.save_schema(item, key, location, unit)
            if unit.errors:
                transaction.set_rollback(True)
        result.merge(unit)

    def save_schema(self, item, key, location, unit):
        """Save the schema, its translations and its concepts, adding to ``unit`` what was found."""
        instance = Schema.objects.filter(description=key).first() if key else None
        serializer = SchemaExportSerializer(instance, data=item)
        if not serializer.is_valid():
            unit.add_errors(location, serializer.errors)
            return

        schema = serializer.save()
        self.save_translations(schema, item.get('translations'), location, unit)
        unit.schemas += 1
        concepts = item.get('concepts') or []
        if not isinstance(concepts, list):
            unit.add_error(location, 'concepts', _('Must be a list.'))
            return
        for concept_item in concepts:
            self.import_concept(schema, concept_item, location, unit)

    def import_concept(self, schema, item, location, result):
        """Save one concept of a schema (found by its name), its translations and its image."""
        if not isinstance(item, dict):
            result.add_error(location, 'concepts', _('Each concept must be an object.'))
            return

        name = item.get('concept')
        key = name if isinstance(name, str) else None
        location = location + [f'{Concept._meta.verbose_name} "{key}"']
        if (schema.pk, key) in result.seen_concepts:
            result.add_error(location, 'concept', _('Duplicated in the file.'))
            return
        result.seen_concepts.add((schema.pk, key))

        instance = Concept.objects.filter(schema=schema, concept=key).first() if key else None
        data = {key_: value for key_, value in item.items() if key_ != 'image'}
        serializer = ConceptExportSerializer(instance, data=data, context={'schema': schema})
        if not serializer.is_valid():
            result.add_errors(location, serializer.errors)
            return

        concept = serializer.save(schema=schema)
        self.save_translations(concept, item.get('translations'), location, result)
        if 'image' in item:
            self.save_image(concept, item['image'], location, result)
        result.concepts += 1

    @staticmethod
    def save_translations(obj, translations, location, result):
        """Create or update the translations of ``obj`` by language, keeping the ones missing in ``translations``."""
        serializer = TranslationExportSerializer(data=translations or [], many=True)
        if not serializer.is_valid():
            result.add_errors(location, {'translations': serializer.errors})
            return

        content_type = ContentType.objects.get_for_model(obj)
        for translation in serializer.validated_data:
            Translation.objects.update_or_create(
                content_type=content_type, object_id=obj.pk, language=translation['language'],
                defaults={'text': translation['text']})

    @staticmethod
    def is_valid_image_name(name):
        """Return whether ``name`` is a relative path inside the media folder that fits the image field."""
        if not isinstance(name, str) or '\\' in name or len(name) > Concept._meta.get_field('image').max_length:
            return False
        path = PurePosixPath(name)
        if not path.name or path.is_absolute() or '..' in path.parts:
            return False
        try:
            default_storage.path(name)
        except SuspiciousFileOperation:
            return False
        return True

    def save_image(self, concept, name, location, result):
        """
        Point the concept to the image ``name``, or clear it when empty.

        An image missing in the media folder is queued to be extracted from the zip. When the zip does not have it
        either, the concept gets no image.
        """
        if name:
            if not self.is_valid_image_name(name):
                result.add_error(location, 'image', _('Invalid image path.'))
                return
            if not os.path.exists(default_storage.path(name)):
                if name in result.zip_names:
                    result.images.add(name)
                else:
                    result.missing_images += 1
                    name = None

        concept.image = name or None
        concept.save(update_fields=['image'])

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """Use the URLField admin widget for the url (a TextField in the model) and a short textarea for the name."""
        if db_field.name == 'url':
            kwargs['widget'] = AdminURLFieldWidget
        elif db_field.name == 'description':
            kwargs['widget'] = AdminTextareaWidget(attrs={'rows': NAME_FIELD_ROWS})
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        """Add the Concept rows and the user permissions on Concept to the template context."""
        concept_admin = self.admin_site._registry[Concept]
        context.update({
            'detail_opts': Concept._meta,
            'concepts': obj.concept_set.select_related('parent_concept') if not add else [],
            'concept_popup_query': f'?{IS_POPUP_VAR}=1&schema={obj.pk}' if not add else '',
            'master_origin_query': f'?schema={obj.pk}' if not add else '',
            'can_add_concept': concept_admin.has_add_permission(request),
            'can_change_concept': concept_admin.has_change_permission(request),
            'can_delete_concept': concept_admin.has_delete_permission(request),
        })
        return super().render_change_form(request, context, add, change, form_url, obj)


@admin.register(Concept)
class ConceptAdmin(admin.ModelAdmin):
    """Concept admin. Also served inside the Schema change form modal (``?_popup=1&schema=<pk>``)."""
    list_display = ('concept', 'schema', 'parent_concept', 'active')
    list_filter = ('schema', 'active')
    list_select_related = ('schema', 'parent_concept')
    search_fields = ('concept', 'description', 'parent_concept__concept')
    inlines = (TranslationInline,)
    autocomplete_fields = ('schema', 'parent_concept')
    # Lookups the parent concept autocomplete accepts in the query string (never apply other keys).
    autocomplete_lookups = ('schema__schema',)
    master_response_template = 'admin/utilities/concept/master_response.html'

    class Media:
        css = {'all': ('site/admin/master-detail/css/master_detail_popup.css',)}
        # autocomplete.js first, so the script below runs after the Django select2 initialization.
        js = ('admin/js/autocomplete.js', 'site/admin/js/autocomplete_params.js')

    @staticmethod
    def get_master_schema_id(request):
        """
        Return the schema id sent by the Schema change form modal, or None for any other request.

        The native related-object popup also sends ``_popup`` but never ``schema``, so it is not affected.
        """
        schema_id = request.GET.get('schema', '')
        if IS_POPUP_VAR in request.GET and schema_id.isdigit():
            return int(schema_id)
        return None

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """Use a short textarea for the concept name (the description keeps the default)."""
        if db_field.name == 'concept':
            kwargs['widget'] = AdminTextareaWidget(attrs={'rows': NAME_FIELD_ROWS})
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    @method_decorator(xframe_options_sameorigin)
    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        """Allow the add and change forms to be framed by the same origin (the Schema modal)."""
        return super().changeform_view(request, object_id, form_url, extra_context)

    @staticmethod
    def get_origin_url(request):
        """
        Return the change page of the Schema the delete was requested from (``?schema=<pk>``), or None.

        The delete runs in a regular page (not in the modal) and the query string is kept by the confirmation form.
        """
        schema_id = request.GET.get('schema', '')
        if schema_id.isdecimal() and Schema.objects.filter(pk=int(schema_id)).exists():
            return reverse('admin:utilities_schema_change', args=[int(schema_id)])
        return None

    def delete_view(self, request, object_id, extra_context=None):
        """Offer a way back to the Schema the delete was requested from."""
        origin_url = self.get_origin_url(request)
        if origin_url:
            extra_context = {**(extra_context or {}), 'origin_url': origin_url}
        return super().delete_view(request, object_id, extra_context)

    def get_search_results(self, request, queryset, search_term):
        """Limit the parent concept autocomplete to the concepts of the parent schema of the chosen schema."""
        queryset, use_distinct = super().get_search_results(request, queryset, search_term)
        opts = Concept._meta
        source = (request.GET.get('app_label'), request.GET.get('model_name'), request.GET.get('field_name'))
        if source != (opts.app_label, opts.model_name, 'parent_concept'):
            return queryset, use_distinct
        for lookup in self.autocomplete_lookups:
            value = request.GET.get(lookup, '')
            queryset = queryset.filter(**{lookup: int(value)}) if value.isdigit() else queryset.none()
        return queryset, use_distinct

    def get_form(self, request, obj=None, change=False, **kwargs):
        """
        Make the parent concept depend on the schema.

        In the Schema modal the schema is locked and hidden, and the parent concept is hidden
        when the parent schema has no concepts.
        """
        form = super().get_form(request, obj, change=change, **kwargs)
        parent_field = form.base_fields['parent_concept']
        # The widget is wrapped by RelatedFieldWidgetWrapper; the query parameter is read from the schema select.
        parent_widget = getattr(parent_field.widget, 'widget', parent_field.widget)
        parent_widget.attrs['data-autocomplete-depends'] = json.dumps({'schema__schema': '#id_schema'})
        schema_id = self.get_master_schema_id(request)
        if schema_id is None:
            return form

        schema_id = obj.schema_id if obj else schema_id
        schema_field = form.base_fields['schema']
        schema_field.queryset = Schema.objects.filter(pk=schema_id)
        schema_field.initial = schema_id
        # A disabled field ignores the submitted value, so the POST cannot change the schema.
        schema_field.disabled = True
        # Hidden, but still in the form: it keeps the unique validation and the ``#id_schema`` the parent concept reads.
        # The admin hides the whole row (label included) when all its fields are hidden.
        schema_field.widget = forms.HiddenInput()
        if not Concept.objects.of_parent_schema_of(schema_id).exists():
            # No parent to choose. Hidden, but still in the form: the current parent is kept and the validation applies.
            # The admin hides the whole row (label included) when all its fields are hidden.
            parent_field.widget = forms.HiddenInput()
        return form

    @staticmethod
    def get_row_data(action, obj):
        """Return the data the Schema form needs to draw the concept row."""
        return {
            'action': action,
            'pk': obj.pk,
            'concept': obj.concept,
            'parent_concept': str(obj.parent_concept) if obj.parent_concept_id else '',
            'active': obj.active,
        }

    def render_master_response(self, request, data):
        """Render the page that tells the Schema form (parent window) what happened in the modal."""
        return TemplateResponse(request, self.master_response_template, {'popup_data': data})

    def response_add(self, request, obj, post_url_continue=None):
        """Notify the Schema form instead of the native popup response when served in its modal."""
        if self.get_master_schema_id(request) is None:
            return super().response_add(request, obj, post_url_continue)
        return self.render_master_response(request, self.get_row_data('add', obj))

    def response_change(self, request, obj):
        """Notify the Schema form instead of the native popup response when served in its modal."""
        if self.get_master_schema_id(request) is None:
            return super().response_change(request, obj)
        return self.render_master_response(request, self.get_row_data('change', obj))

    def response_delete(self, request, obj_display, obj_id):
        """Go back to the Schema the delete was requested from, keeping the native success message."""
        response = super().response_delete(request, obj_display, obj_id)
        origin_url = self.get_origin_url(request)
        if origin_url is None or IS_POPUP_VAR in request.POST:
            return response
        return HttpResponseRedirect(origin_url)
