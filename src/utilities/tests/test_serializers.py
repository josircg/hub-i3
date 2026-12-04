from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from model_bakery import baker

from utilities.api.serializers import ConceptExportSerializer, SchemaExportSerializer
from utilities.models import Concept, Schema


class SchemaExportSerializerTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.parent = baker.make('utilities.Schema', description='Parent')
        cls.schema = baker.make('utilities.Schema', description='Child', parent_schema=cls.parent)
        cls.parent_concept = baker.make('utilities.Concept', schema=cls.parent, concept='P')
        cls.concept = baker.make('utilities.Concept', schema=cls.schema, concept='C', parent_concept=cls.parent_concept)
        baker.make('utilities.Translation', language='es', text='Hijo', content_object=cls.schema)

    def serialize(self):
        data = SchemaExportSerializer(Schema.objects.for_export(), many=True).data
        return {item['description']: item for item in data}

    def test_has_no_ids(self):
        data = self.serialize()['Child']
        self.assertNotIn('id', data)
        self.assertNotIn('id', data['concepts'][0])
        self.assertNotIn('schema', data['concepts'][0])

    def test_parents_are_referenced_by_description(self):
        data = self.serialize()['Child']
        self.assertEqual(data['parent_schema'], 'Parent')
        self.assertEqual(data['concepts'][0]['parent_concept'], 'P')

    def test_includes_translations_without_generic_relation_fields(self):
        data = self.serialize()
        self.assertEqual([dict(t) for t in data['Child']['translations']], [{'language': 'es', 'text': 'Hijo'}])
        self.assertEqual(data['Parent']['translations'], [])

    def test_export_queries_do_not_grow_with_the_number_of_schemas(self):
        # Fill the ContentType cache first: its lookup is a query that runs once per process, not per schema.
        ContentType.objects.get_for_model(Schema)
        ContentType.objects.get_for_model(Concept)
        with self.assertNumQueries(4):
            list(SchemaExportSerializer(Schema.objects.for_export(), many=True).data)

    def test_for_export_orders_parents_before_children(self):
        grandchild = baker.make('utilities.Schema', description='A grandchild', parent_schema=self.schema)
        names = [schema.description for schema in Schema.objects.for_export()]
        self.assertLess(names.index('Parent'), names.index('Child'))
        self.assertLess(names.index('Child'), names.index(grandchild.description))


class ConceptImportValidationTests(TestCase):
    """The concept serializer resolves the parent concept by name inside the parent schema of the schema."""

    @classmethod
    def setUpTestData(cls):
        cls.parent = baker.make('utilities.Schema', description='Parent')
        cls.other = baker.make('utilities.Schema', description='Other')
        cls.child = baker.make('utilities.Schema', description='Child', parent_schema=cls.parent)
        cls.orphan = baker.make('utilities.Schema', description='Orphan')
        cls.root = baker.make('utilities.Concept', schema=cls.parent, concept='Root')
        baker.make('utilities.Concept', schema=cls.other, concept='Root')

    def validate(self, schema, parent_concept):
        data = {'concept': 'Leaf', 'description': 'd', 'parent_concept': parent_concept}
        serializer = ConceptExportSerializer(data=data, context={'schema': schema})
        serializer.is_valid()
        return serializer

    def test_parent_concept_is_found_in_the_parent_schema_even_if_the_name_repeats_elsewhere(self):
        serializer = self.validate(self.child, 'Root')
        self.assertEqual(serializer.errors, {})
        self.assertEqual(serializer.validated_data['parent_concept'], self.root)

    def test_parent_concept_is_an_error_without_parent_schema_or_outside_of_it(self):
        self.assertIn('parent_concept', self.validate(self.orphan, 'Root').errors)
        self.assertIn('parent_concept', self.validate(self.child, 'Missing').errors)

    def test_parent_concept_is_optional(self):
        self.assertEqual(self.validate(self.orphan, None).errors, {})
