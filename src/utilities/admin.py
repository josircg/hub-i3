import io
import json
import os
import zipfile

from django import forms
from django.conf import settings
from django.contrib import admin
from django.contrib.admin.options import IS_POPUP_VAR
from django.contrib.admin.views.main import ChangeList
from django.contrib.admin.widgets import AdminURLFieldWidget
from django.contrib.contenttypes.admin import GenericTabularInline
from django.contrib.contenttypes.forms import BaseGenericInlineFormSet
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin

from .actions import export_as_csv_action
from .api.serializers import SchemaExportSerializer
from .models import Concept, IndexType, Keyword, Schema, Translation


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
        """Add the export URL before the model admin URLs, so it is not taken as an object id."""
        info = self.model._meta.app_label, self.model._meta.model_name
        export_url = path('export/', self.admin_site.admin_view(self.export_view), name='{}_{}_export'.format(*info))
        return [export_url] + super().get_urls()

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

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """Use the URLField admin widget for the url, which is a TextField in the model."""
        if db_field.name == 'url':
            kwargs['widget'] = AdminURLFieldWidget
        return super().formfield_for_dbfield(db_field, request, **kwargs)

    def render_change_form(self, request, context, add=False, change=False, form_url='', obj=None):
        """Add the Concept rows and the user permissions on Concept to the template context."""
        concept_admin = self.admin_site._registry[Concept]
        context.update({
            'detail_opts': Concept._meta,
            'concepts': obj.concept_set.select_related('parent_concept') if not add else [],
            'concept_popup_query': f'?{IS_POPUP_VAR}=1&schema={obj.pk}' if not add else '',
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
    search_fields = ('concept', 'description')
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

    @method_decorator(xframe_options_sameorigin)
    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        """Allow the add and change forms to be framed by the same origin (the Schema modal)."""
        return super().changeform_view(request, object_id, form_url, extra_context)

    @method_decorator(xframe_options_sameorigin)
    def delete_view(self, request, object_id, extra_context=None):
        """Allow the delete confirmation to be framed by the same origin (the Schema modal)."""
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
        """Make the parent concept depend on the schema and lock the schema when served in the Schema modal."""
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
        for flag in ('can_add_related', 'can_change_related', 'can_delete_related', 'can_view_related'):
            setattr(schema_field.widget, flag, False)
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
        """Notify the Schema form instead of the native popup response when served in its modal."""
        if self.get_master_schema_id(request) is None:
            return super().response_delete(request, obj_display, obj_id)
        return self.render_master_response(request, {'action': 'delete', 'pk': obj_id})
