from rest_framework import serializers

from utilities.models import Concept, Keyword, Schema, Translation


class KeywordSerializer(serializers.ModelSerializer):
    class Meta:
        model = Keyword
        fields = '__all__'


class TranslationExportSerializer(serializers.ModelSerializer):
    """Translation without the generic relation fields (they are implied by the parent object)."""

    class Meta:
        model = Translation
        fields = ('language', 'text')


class ParentConceptField(serializers.SlugRelatedField):
    """Parent concept referenced by name, resolved among the concepts of the parent schema of ``context['schema']``."""

    def get_queryset(self):
        """Return the concepts of the parent schema (none when the schema has no parent schema)."""
        schema = self.context.get('schema')
        return Concept.objects.filter(schema_id=schema.parent_schema_id if schema else None)


class ConceptExportSerializer(serializers.ModelSerializer):
    """Concept for export/import, without ids. The schema is implied by the nesting in the schema."""
    parent_concept = ParentConceptField(slug_field='concept', allow_null=True, required=False)
    image = serializers.ImageField(use_url=False, allow_null=True, required=False)
    translations = TranslationExportSerializer(many=True, read_only=True)

    class Meta:
        model = Concept
        fields = ('concept', 'description', 'parent_concept', 'image', 'active', 'translations')


class SchemaExportSerializer(serializers.ModelSerializer):
    """Schema for export/import, without ids, with its concepts."""
    parent_schema = serializers.SlugRelatedField(
        slug_field='description', queryset=Schema.objects.all(), allow_null=True, required=False)
    translations = TranslationExportSerializer(many=True, read_only=True)
    concepts = ConceptExportSerializer(source='concept_set', many=True, read_only=True)

    class Meta:
        model = Schema
        fields = (
            'description', 'reference', 'url', 'external_code', 'parent_schema', 'active', 'translations', 'concepts'
        )
