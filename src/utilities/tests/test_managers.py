from django.test import TestCase

from utilities.models import Concept, Schema


class ConceptQuerySetTests(TestCase):
    """Concept queryset filters."""

    @classmethod
    def setUpTestData(cls):
        cls.parent_schema = Schema.objects.create(description='Parent', reference='ref')
        cls.schema = Schema.objects.create(description='Child', reference='ref', parent_schema=cls.parent_schema)
        cls.parent_concept = Concept.objects.create(schema=cls.parent_schema, concept='P', description='d')
        cls.concept = Concept.objects.create(schema=cls.schema, concept='C', description='d')

    def test_of_parent_schema_of_returns_concepts_of_the_parent_schema(self):
        self.assertEqual(list(Concept.objects.of_parent_schema_of(self.schema.pk)), [self.parent_concept])

    def test_of_parent_schema_of_is_empty_without_parent_schema(self):
        self.assertFalse(Concept.objects.of_parent_schema_of(self.parent_schema.pk).exists())
