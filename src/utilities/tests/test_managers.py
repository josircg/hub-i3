from django.test import TestCase
from model_bakery import baker

from utilities.models import Concept


class ConceptQuerySetTests(TestCase):
    """Concept queryset filters."""

    @classmethod
    def setUpTestData(cls):
        cls.parent_schema = baker.make('utilities.Schema')
        cls.schema = baker.make('utilities.Schema', parent_schema=cls.parent_schema)
        cls.parent_concept = baker.make('utilities.Concept', schema=cls.parent_schema)
        cls.concept = baker.make('utilities.Concept', schema=cls.schema)

    def test_of_parent_schema_of_returns_concepts_of_the_parent_schema(self):
        self.assertEqual(list(Concept.objects.of_parent_schema_of(self.schema.pk)), [self.parent_concept])

    def test_of_parent_schema_of_is_empty_without_parent_schema(self):
        self.assertFalse(Concept.objects.of_parent_schema_of(self.parent_schema.pk).exists())
