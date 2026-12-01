from django.db.models import Q, QuerySet

from utilities.managers import TranslationBaseQuerySet


class ResourceQuerySet(QuerySet):

    def resources(self):
        return self.filter(~Q(isTrainingResource=True))

    def training_resources(self):
        return self.filter(isTrainingResource=True)

    def approved_resources(self):
        return self.resources().approved()

    def approved_training_resources(self):
        return self.training_resources().approved()

    def approved(self):
        """Resources visible to the public: approved and not hidden (hidden can be null)."""
        return self.filter(approved=True).exclude(hidden=True)


class ThemeQuerySet(TranslationBaseQuerySet):
    default_field = 'theme'


class CategoryQuerySet(TranslationBaseQuerySet):
    default_field = 'text'


class AudienceQuerySet(TranslationBaseQuerySet):
    default_field = 'text'
