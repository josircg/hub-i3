from django.core.exceptions import ValidationError
from django.test import TestCase

from utilities.models import Concept, Schema


class ConceptCleanTests(TestCase):
    """The parent concept must belong to the parent schema of the concept schema."""

    @classmethod
    def setUpTestData(cls):
        cls.parent_schema = Schema.objects.create(description='Parent', reference='ref')
        cls.schema = Schema.objects.create(description='Child', reference='ref', parent_schema=cls.parent_schema)
        cls.other_schema = Schema.objects.create(description='Other', reference='ref')
        cls.parent_concept = Concept.objects.create(schema=cls.parent_schema, concept='P', description='d')
        cls.same_schema_concept = Concept.objects.create(schema=cls.schema, concept='S', description='d')
        cls.other_concept = Concept.objects.create(schema=cls.other_schema, concept='O', description='d')

    def build(self, schema, parent_concept=None):
        return Concept(schema=schema, concept='New', description='d', parent_concept=parent_concept)

    def test_accepts_parent_concept_of_the_parent_schema(self):
        self.build(self.schema, self.parent_concept).clean()

    def test_accepts_no_parent_concept(self):
        self.build(self.schema).clean()
        self.build(self.other_schema).clean()

    def test_rejects_parent_concept_of_the_same_schema(self):
        with self.assertRaises(ValidationError) as error:
            self.build(self.schema, self.same_schema_concept).clean()
        self.assertIn('parent_concept', error.exception.message_dict)

    def test_rejects_parent_concept_of_another_schema(self):
        with self.assertRaises(ValidationError):
            self.build(self.schema, self.other_concept).clean()

    def test_rejects_parent_concept_when_the_schema_has_no_parent_schema(self):
        with self.assertRaises(ValidationError):
            self.build(self.other_schema, self.parent_concept).clean()

    def test_skips_validation_without_schema(self):
        Concept(concept='New', description='d', parent_concept=self.parent_concept).clean()
