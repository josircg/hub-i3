from html import unescape

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models
from django.utils.html import strip_tags
from django.utils.translation import gettext_lazy as _

from .file import uuid_image_upload_to
from .managers import ConceptQuerySet, SchemaQuerySet, SearchIndexQuerySet


class Translation(models.Model):
    language = models.CharField(max_length=5, choices=settings.TRANSLATED_LANGUAGES, verbose_name=_('Language'))
    text = models.TextField(verbose_name=_('Translated Text'))
    content_type = models.ForeignKey('contenttypes.ContentType', on_delete=models.PROTECT)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey()

    class Meta:
        indexes = [
            models.Index(fields=['object_id', 'content_type'])
        ]
        unique_together = ('language', 'content_type', 'object_id')
        db_table = 'translation'
        verbose_name = _('Translation')
        verbose_name_plural = _('Translations')

    def __str__(self):
        return self.text


class AbstractTranslatedModel(models.Model):
    """Base model with translated representation. str_field must be the field used in __str__ method."""
    str_field = None
    translations = GenericRelation('utilities.Translation')

    class Meta:
        abstract = True

    def __str__(self):
        if hasattr(self, 'translated_text'):
            return self.translated_text
        else:
            return str(getattr(self, self.str_field))


class SearchIndexType(models.TextChoices):
    """Choices for IndexType.type"""
    PROJECT = 'project', _('Projects')
    RESOURCE = 'resource', _('Resources')
    TRAINING = 'training', _('Training Resources')
    ORGANISATION = 'organisation', _('Organisations')
    PLATFORM = 'platform', _('Platforms')
    POLICY = 'policy', _('Public Policies')
    PROFILE = 'profile', _('Users')
    EVENT = 'event', _('Events')
    BLOG = 'blog', _('Blog')


class IndexType(models.Model):
    """Helper class to handle type sorting"""
    type = models.CharField(choices=SearchIndexType.choices, max_length=20, unique=True)
    order = models.PositiveIntegerField()

    class Meta:
        verbose_name = _('Search Index Type')
        verbose_name_plural = _('Search Index Types')

    def __str__(self):
        return self.get_type_display()


class SearchIndex(models.Model):
    """
    Class used to perform full-text search.
    Does not use content_type as there may be types that do not correspond to classes implemented in Django.
    """
    type = models.ForeignKey(IndexType, max_length=20, on_delete=models.PROTECT)
    object_id = models.CharField(max_length=40)
    object_repr = models.CharField(max_length=255)
    language = models.CharField(max_length=5, choices=settings.TRANSLATED_LANGUAGES, verbose_name=_('Language'),
                                default=settings.LANGUAGE_CODE)
    text = models.TextField()
    # Admin has full access and non admin has access only to items marked as public
    is_public = models.BooleanField(default=True)

    objects = SearchIndexQuerySet.as_manager()

    class Meta:
        unique_together = ('type', 'object_id', 'language')
        db_table = 'search'
        verbose_name = _('Search Index')
        verbose_name_plural = _('Search Indexes')

    def __str__(self):
        return f'{self.type} {self.object_id}'


def add_searchindex_text(searchindex_type, object_id, object_repr, text, **extra_fields):
    """Create or update SearchIndex for a given type and object_id"""
    from unidecode import unidecode
    # Text without html tags and special characters
    normalized_text = unidecode(unescape(strip_tags(text).replace('&nbsp;', ' ')))

    defaults = {'object_repr': object_repr, 'text': normalized_text}
    defaults.update(extra_fields)

    type = IndexType.objects.get(type=searchindex_type)

    return SearchIndex.objects.update_or_create(type=type, object_id=object_id, defaults=defaults)


def delete_searchindex(searchindex_type, object_id):
    return SearchIndex.objects.filter(type__type=searchindex_type, object_id=object_id).delete()


class Keyword(models.Model):
    """Term created without a controlled vocabulary."""
    keyword = models.TextField(unique=True)
    enabled = models.BooleanField(default=True)

    class Meta:
        verbose_name = _('Keyword')
        verbose_name_plural = _('Keywords')
        ordering = ['keyword']

    def __str__(self):
        return self.keyword

    def save(self, *args, **kwargs):
        self.keyword = self.keyword.lower()
        super().save(*args, **kwargs)

    def validate_unique(self, exclude=None):
        # Temporarily store the text in lowercase to validate unique
        if self.keyword:
            self.keyword = self.keyword.lower()
        return super().validate_unique(exclude)


class Schema(AbstractTranslatedModel):
    """Foundational cognitive framework that aids in organizing and understanding concepts."""
    description = models.TextField(_('Description'), unique=True)
    reference = models.TextField(_('Reference'))
    url = models.TextField(blank=True, null=True, validators=[URLValidator()])
    external_code = models.CharField(_('External Code'), max_length=20, blank=True, null=True)
    parent_schema = models.ForeignKey('Schema', blank=True, null=True, on_delete=models.PROTECT)
    active = models.BooleanField(_('Active'), default=True)

    str_field = 'description'
    objects = SchemaQuerySet.as_manager()

    class Meta:
        verbose_name = _('Schema')
        verbose_name_plural = _('Schemas')
        ordering = ['description',]


class Concept(AbstractTranslatedModel):
    """Term that categorizes objects based on a predefined schema."""
    schema = models.ForeignKey(Schema, on_delete=models.CASCADE)
    concept = models.TextField(_('Concept'))
    parent_concept = models.ForeignKey('Concept', related_name='children', on_delete=models.PROTECT,
                                       blank=True, null=True, verbose_name=_('Parent Concept'))
    description = models.TextField(_('Description'))
    image = models.ImageField(_('Image'), upload_to=uuid_image_upload_to, blank=True, null=True)
    active = models.BooleanField(_('Active'), default=True)

    str_field = 'concept'
    objects = ConceptQuerySet.as_manager()

    class Meta:
        unique_together = ('schema', 'concept', )
        verbose_name = _('Concept')
        verbose_name_plural = _('Concepts')
        ordering = ('concept', )

    def clean(self):
        """Validate that the parent concept belongs to the parent schema of the concept schema.

        :raises ValidationError: if the parent concept is not a concept of the parent schema
        """
        super().clean()
        if not (self.schema_id and self.parent_concept_id):
            return

        allowed = Concept.objects.of_parent_schema_of(self.schema_id).filter(pk=self.parent_concept_id)
        if not allowed.exists():
            raise ValidationError(
                {'parent_concept': _('The parent concept must belong to the parent schema of the concept schema.')}
            )

