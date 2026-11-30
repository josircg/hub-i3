import copy

from django.conf import settings
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext as _

from eucs_platform import send_email


def notify_approved_resource(sender, instance, **kwargs):
    if instance.pk:
        old_instance = sender.objects.get(pk=instance.pk)
        language = instance.creator.profile.language

        with translation.override(language):
            if instance.approved and old_instance.approved != instance.approved:
                if instance.isTrainingResource:
                    resource_url = 'training_resource'
                else:
                    resource_url = 'resource'

                to = copy.copy(settings.EMAIL_RECIPIENT_LIST)
                to.append(instance.creator.email)

                send_email(
                    subject=_('Your resource "%s" was approved!') % instance.name,
                    message=render_to_string(
                        f'emails/{language}/approved_resource.html',
                        {"domain": settings.DOMAIN, "name": instance.name, "id": instance.pk,
                         'resource_url': resource_url}
                    ),
                    to=to
                )


def add_search_index(sender, instance, created, **kwargs):
    from utilities.models import SearchIndexType, add_searchindex_text

    if instance.isTrainingResource:
        index_type_value = SearchIndexType.TRAINING.value
    else:
        index_type_value = SearchIndexType.RESOURCE.value

    if instance.approved:
        text = f'{instance.name} {instance.abstract}'

        for keyword in instance.keywords.values_list('keyword', flat=True):
            text += f' {keyword}'

        # Hidden resources stay searchable by staff only (SearchIndex.is_public)
        add_searchindex_text(index_type_value, instance.pk, instance.name, text, is_public=not instance.hidden)
    else:
        delete_search_index(None, instance)


def delete_search_index(sender, instance, **kwargs):
    from utilities.models import SearchIndexType, delete_searchindex

    if instance.isTrainingResource:
        index_type_value = SearchIndexType.TRAINING.value
    else:
        index_type_value = SearchIndexType.RESOURCE.value

    delete_searchindex(index_type_value, instance.pk)
