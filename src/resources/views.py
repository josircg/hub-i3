import copy
import csv
from datetime import datetime

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.paginator import Paginator
from django.core.validators import EMPTY_VALUES
from django.db import ProgrammingError, transaction
from django.db.models import F
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.timezone import get_default_timezone
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _
from rest_framework import status

from accounts.system_user import exclude_system_user
from authors.models import Author
from dossiers.models import Dossier
from eucs_platform import send_email
from eucs_platform.logger import log_message
from eucs_platform.utils import get_message_list
from utilities.file import crop_and_save
from utilities.keyword_utils import update_keywords_dict
from utilities.models import SearchIndex, SearchIndexType

from .forms import ResourceForm, ResourcePermissionForm, TrainingResourceForm
from .models import BookmarkedResources, Category, Resource, ResourcePermission, ResourcesGrouped, SavedResources, Theme

User = get_user_model()


def training_resources(request):
    return resources(request, True)


def resources(request, is_training_resource=False):
    user = request.user
    if is_training_resource:
        endPoint = 'training_resources'
    else:
        endPoint = 'resources'

    resources = Resource.objects.all().filter(isTrainingResource=is_training_resource).order_by('-dateUpdated')
    languagesWithContent = Resource.objects.all().filter(
        isTrainingResource=is_training_resource).values_list('inLanguage', flat=True).distinct()

    resources = resources.order_by('id')

    themes = Theme.objects.translated_sorted_by_text()
    categories = Category.objects.translated_sorted_by_text()
    dossier = Dossier.objects.get_approved_dossier(pk=request.GET.get('dossier') or 0)

    filters = {'keywords': '', 'inLanguage': '', 'dossier': ''}
    resources = applyFilters(request, resources, is_training_resource)
    filters = setFilters(request, filters)
    resources = resources.distinct()

    if not user.is_staff:
        resources = resources.approved()

    if user.is_authenticated:
        follows = BookmarkedResources.objects.filter(
            user=user, resource__isTrainingResource=is_training_resource
        ).values_list('resource', flat=True)
    else:
        follows = None
    # Ordering
    if request.GET.get('orderby'):
        orderBy = request.GET.get('orderby')
        if "featured" in orderBy:
            resources = resources.filter(featured=True)
            # Qual é a lógica aqui ?
            # resourcesTopIds = list(resourcesTop.values_list('id', flat=True))
            # resources = resources.exclude(id__in=resourcesTopIds)
            # resources = list(resourcesTop) + list(resources)
        elif "name" in orderBy:
            resources = resources.order_by('name')
        else:
            resources = resources.order_by('-dateUpdated')
        filters['orderby'] = request.GET['orderby']
    else:
        resources = resources.order_by('-dateUpdated')

    try:
        counter = len(resources)
    except ProgrammingError:
        counter = 0
        resources = Resource.objects.none()

    paginator = Paginator(resources, 16)
    page = request.GET.get('page')
    resources = paginator.get_page(page)

    return render(request, 'resources.html', {
        'resources': resources,
        'counter': counter,
        'filters': filters,
        'settings': settings,
        'languagesWithContent': languagesWithContent,
        'themes': themes,
        'categories': categories,
        'isTrainingResource': is_training_resource,
        'endPoint': endPoint,
        'follows': follows,
        'isSearchPage': True,
        'dossier': dossier,
    })


@login_required(login_url='/login')
def newTrainingResource(request):
    return newResource(request, True)


@login_required(login_url='/login')
def newResource(request, isTrainingResource=False):
    form = ResourceForm() if not isTrainingResource else TrainingResourceForm()

    return render(
        request, 'resource_form.html',
        {'form': form, 'settings': settings, 'isTrainingResource': isTrainingResource}
    )


def training_resource(request, pk):
    return resource(request, pk)


def resource(request, pk):
    resource_obj = get_object_or_404(Resource, id=pk)
    isTrainingResource = resource_obj.isTrainingResource
    user = request.user

    if isTrainingResource:
        endPoint = '/training_resources'
    else:
        endPoint = '/resources'

    users = getOtherUsers(resource_obj.creator)
    cooperators = getCooperatorsEmail(pk)
    if not can_view_resource(resource_obj, user):
        return redirect('../resources', {})
    permissionForm = ResourcePermissionForm(initial={
        'usersCollection': users,
        'selectedUsers': cooperators})
    savedResources = SavedResources.objects.all().filter(user_id=user.id).values_list(
        'resource_id', flat=True)

    if user.is_authenticated:
        followed = resource_obj.bookmarkedresources_set.filter(user_id=user.id).exists()
    else:
        followed = None

    ctype = ContentType.objects.get_for_model(Resource)

    return render(request, 'resource.html', {
        'resource': resource_obj,
        'savedResources': savedResources,
        'followed': followed,
        'cooperators': getCooperators(pk),
        'permissionForm': permissionForm,
        'isTrainingResource': isTrainingResource,
        'endPoint': endPoint,
        'isSearchPage': True,
        'ctype_id': ctype.pk
    })


@login_required(login_url='/login')
def editTrainingResource(request, pk):
    return editResource(request, pk)


@login_required(login_url='/login')
def editResource(request, pk):
    resource = get_object_or_404(Resource, id=pk)
    isTrainingResource = resource.isTrainingResource
    user = request.user
    cooperators = getCooperators(pk)
    if user != resource.creator and not user.is_staff and user.id not in cooperators:
        if isTrainingResource:
            return redirect('/training_resources')
        return redirect('../resources', {})

    curatedGroups = list(ResourcesGrouped.objects.all().filter(resource_id=pk).values_list('group_id', flat=True))
    form_cls = ResourceForm if not isTrainingResource else TrainingResourceForm

    # TODO: is needed with image?
    form = form_cls(initial={
        # Main information, mandatory
        'name': resource.name,
        'url': resource.url,
        'keywords': resource.keywords.all,
        'abstract': resource.abstract,
        'category': getCategory(resource.category),
        'categorySelected': resource.category.id,
        'theme': resource.theme.all,
        # Publish information
        'authors': resource.authors.all,
        'publisher': resource.publisher,
        'year_of_publication': resource.datePublished,
        'resource_DOI': resource.resourceDOI,
        'license': resource.license,
        'inLanguage': resource.inLanguage,
        # Training related fields
        # Links
        'project': resource.project.all,
        'organisation': resource.organisation.all,
        # Images
        'image_credit1': resource.imageCredit1,
        'image_credit2': resource.imageCredit2,
        'image1': resource.image1,
        'image2': resource.image2,
        'withImage1': (True, False)[resource.image1 == ""],
        'withImage2': (True, False)[resource.image2 == ""],
    })

    if request.method == 'POST':
        form = form_cls(request.POST, request.FILES)
        if form.is_valid():
            images = setImages(request, form)
            form.save(request, images)
            if isTrainingResource:
                return redirect('/training_resource/' + str(pk))
            return redirect('/resource/' + str(pk))

    return render(request, 'resource_form.html', {
        'form': form,
        'resource': resource,
        'curatedGroups': curatedGroups,
        'user': user,
        'settings': settings,
        'isTrainingResource': isTrainingResource})


# TODO: Verificar se ainda está sendo utilizado
def saveResourceAjax(request):
    request.POST = request.POST.copy()
    request.POST = update_keywords_dict(request.POST)
    request.POST = updateAuthors(request.POST)
    form = ResourceForm(request.POST, request.FILES)

    is_training_resource = request.POST.get('isTrainingResource') == 'True'

    if form.is_valid():
        images = setImages(request, form)
        pk = form.save(request, images)

        if pk and not request.POST.get('resourceID').isnumeric():
            sendResourceEmail(pk, request, is_training_resource, form)
        elif pk and request.POST.get('resourceID').isnumeric():
            if is_training_resource:
                messages.success(request, _('Training Resource updated correctly!'))
            else:
                messages.success(request, _('Resource updated correctly!'))

        if '_save_and_indicate' in request.POST:
            ctype = ContentType.objects.get_for_model(Resource)
            redirect_to = reverse('dossiers:dossier_select', kwargs={'ctype_id': ctype.pk, 'object_id': pk})
        elif is_training_resource:
            redirect_to = reverse('training_resource', kwargs={'pk': pk})
        else:
            redirect_to = reverse('resource', kwargs={'pk': pk})

        return JsonResponse(
            {'ResourceCreated': 'OK', 'Resource': pk, 'redirect_to': redirect_to,
             'messages': get_message_list(request)}, status=status.HTTP_200_OK
        )
    else:
        return JsonResponse(form.errors, status=status.HTTP_406_NOT_ACCEPTABLE)


def sendResourceEmail(id, request, isTrainingResource, form):
    if isTrainingResource:
        msg = _('Training Resource added correctly!')
        resource_url = 'training_resource'
        resource_edit_url = 'editTrainingResource'
    else:
        msg = _('Resource added correctly!')
        resource_url = 'resource'
        resource_edit_url = 'editResource'

    messages.success(request, msg)

    to = [request.user.email]

    context = {
        'domain': settings.DOMAIN, 'submissionName': form.cleaned_data['name'], 'resource_url': resource_url,
        'resourceid': id, 'resource_edit_url': resource_edit_url
    }

    send_email(
        subject=_('Your resource "%s" was submitted!') % form.cleaned_data['name'],
        message=render_to_string(f'emails/{get_language()}/new_resource.html', context), to=to,
        reply_to=settings.EMAIL_CONTACT
    )

    with translation.override(settings.LANGUAGE_CODE):
        send_email(
            subject=_('Notification - New resource "%s" submitted') % form.cleaned_data['name'],
            message=render_to_string(f'emails/{settings.LANGUAGE_CODE}/notify_resource.html', context),
            to=settings.EMAIL_CONTACT, reply_to=to
        )


def updateAuthors(dictio):
    authors = dictio.pop('authors', None)
    if (authors):
        for a in authors:
            if not a.isdecimal():
                # This is a new author
                Author.objects.get_or_create(author=a)
                author_id = Author.objects.get(author=a).id
                dictio.update({'authors': author_id})
            else:
                # This author is already in the database
                dictio.update({'authors': a})
    return dictio


def setImages(request, form):
    return [
        crop_and_save(request, form, 'image1', '1'),
        crop_and_save(request, form, 'image2', '2', final_width=1100),
    ]


def deleteResource(request, pk, isTrainingResource):
    obj = get_object_or_404(Resource, id=pk)
    if request.user == obj.creator or request.user.is_staff or request.user.id in getCooperators(pk):
        obj.delete()

    if isTrainingResource:
        return redirect('training_resources')
    else:
        return redirect('resources')


def getOtherUsers(creator):
    users = list(
        exclude_system_user(User.objects.all()).exclude(is_superuser=True).exclude(id=creator.id)
        .values_list('name', 'email'))
    return users


def getCooperators(resourceID):
    users = list(ResourcePermission.objects.all().filter(resource_id=resourceID).values_list('user', flat=True))
    return users


def can_view_resource(resource_obj, user):
    """
    Approved and not hidden resources are public. Any other resource can only be seen by its creator, by staff
    and by its cooperators. Shared by the detail page and by the API detail endpoints.
    """
    if resource_obj.approved and not resource_obj.hidden:
        return True

    return user.is_authenticated and (
        user == resource_obj.creator or user.is_staff or user.id in getCooperators(resource_obj.pk)
    )


def getCooperatorsEmail(resourceID):
    users = getCooperators(resourceID)
    cooperators = ""
    for user in users:
        userObj = get_object_or_404(User, id=user)
        cooperators += userObj.email + ", "
    return cooperators


def clearFilters(request):
    return redirect('resources')


def applyFilters(request, resources, is_training_resource):
    if is_training_resource:
        index_type = SearchIndexType.TRAINING.value
    else:
        index_type = SearchIndexType.RESOURCE.value

    if request.GET.get('keywords'):
        resources = resources.filter(
            pk__in=SearchIndex.objects.full_text_search_ids(request.GET['keywords'], index_type)
        )
    if request.GET.get('inLanguage'):
        resources = resources.filter(inLanguage=request.GET['inLanguage'])
    if request.GET.get('license'):
        resources = resources.filter(license__icontains=request.GET['license'])
    if request.GET.get('theme'):
        theme_qs = Theme.objects.translated().filter(translated_text=request.GET['theme']).values_list('pk')
        resources = resources.filter(theme__pk__in=theme_qs)
    if request.GET.get('category'):
        category_qs = Category.objects.translated().filter(translated_text=request.GET['category']).values_list('pk')
        resources = resources.filter(category__pk__in=category_qs)
    if request.GET.get('dossier'):
        resources = resources.filter(dossierobjects__dossier__pk=request.GET['dossier'], dossierobjects__approved=True)
    if request.GET.get('approved'):
        if request.GET['approved'] == 'approved':
            resources = resources.filter(approved=True)
        if request.GET['approved'] == 'notApproved':
            resources = resources.filter(approved=False)
        if request.GET['approved'] == 'notYetModerated':
            resources = resources.filter(approved__isnull=True)
    else:
        resources = resources.filter(approved=True)

    return resources


def setFilters(request, filters):
    if request.GET.get('keywords'):
        filters['keywords'] = request.GET['keywords']
    if request.GET.get('inLanguage'):
        filters['inLanguage'] = request.GET['inLanguage']
    if request.GET.get('license'):
        filters['license'] = request.GET['license']
    if request.GET.get('theme'):
        filters['theme'] = request.GET['theme']
    if request.GET.get('category'):
        filters['category'] = request.GET['category']
    if request.GET.get('approved'):
        filters['approved'] = request.GET['approved']
    if request.GET.get('dossier'):
        filters['dossier'] = request.GET['dossier']
    filters['has_active_filters'] = any([v not in EMPTY_VALUES for k, v in filters.items() if k != 'orderby'])

    return filters


def get_sub_category(request):
    category = request.GET.get("category")
    options = '<select id="id_subcategory" class="select form-control">'
    response = {}

    if category:
        sub_categories = Category.objects.filter(parent=category)
        sub_categories = sub_categories.values_list("id", "text")
        tupla_sub_categories = tuple(sub_categories)
        if tupla_sub_categories:
            for sub_category in tupla_sub_categories:
                options += '<option value = "%s">%s</option>' % (
                    sub_category[0],
                    sub_category[1]
                )
            options += '</select>'
            response['sub_categories'] = options
        else:
            response['sub_categories'] = '<select id="id_subcategory" class="select form-control" disabled></select>'
    else:
        response['sub_categories'] = '<select id="id_subcategory" class="select form-control" disabled></select>'
    return JsonResponse(response)


def getCategory(category):
    if category.parent:
        return category.parent
    else:
        return category


@login_required
@transaction.atomic
def bookmarkResource(request):
    # TODO: Make a generic view to handle this operation
    if request.method == 'POST':
        resource_id = request.POST.get("object_id")
        resource_obj = get_object_or_404(Resource, pk=resource_id)
        user = request.user
        follow, created = resource_obj.bookmarkedresources_set.get_or_create(user=user)
        stats = resource_obj.stats.get_or_create(day=datetime.now(get_default_timezone()))[0]
        # First, we check if the user has already followed the resource
        if not created:
            # If the user has followed the resource, we remove the follow
            follow.delete()
            # This way will not change dateUpdated
            Resource.objects.filter(pk=resource_id).update(totalFollowers=F('totalFollowers') - 1)
            # We also update the stats to know how many follows we have per day
            stats.follows = F('follows') - 1
            stats.save()
        else:
            # If the user has not followed the resource, we add the follow
            Resource.objects.filter(pk=resource_id).update(totalFollowers=F('totalFollowers') + 1)
            # We also update the stats to know how many follows we have per day
            stats.follows = F('follows') + 1
            stats.save()

            if resource_obj.isTrainingResource:
                resource_url = 'training_resource'
            else:
                resource_url = 'resource'

            to = copy.copy(settings.EMAIL_RECIPIENT_LIST)
            to.append(resource_obj.creator.email)
            try:
                language = resource_obj.creator.profile.language
                with translation.override(language):
                    send_email(
                        subject=_("Your resource \"%s\" was added as a favourite!") % resource_obj.name,
                        message=render_to_string(f'emails/{language}/library_resource.html', {
                            'domain': settings.DOMAIN, 'name': resource_obj.name,
                            'id': resource_obj.pk, 'resource_url': resource_url
                        }), to=to)
            except Exception as e:
                log_message(resource_obj, f'bookmarkResourceEmail error: {e}')

        return JsonResponse({'Followed': created, 'Resource': resource_obj.pk}, status=status.HTTP_200_OK)


@login_required(login_url='/login')
def approve_resource(request, pk, status):
    resource = get_object_or_404(Resource, id=pk)
    if request.user.is_staff:
        resource.approved = status == 1
        resource.save()
        if resource.isTrainingResource:
            title = _('Training Resource')
            endpoint = 'trainingresource'
        else:
            title = _('Resource')
            endpoint = 'resource'

        if resource.approved:
            message = '%s %s' % (title, _('approved'))
        else:
            message = '%s %s' % (title, _('not approved'))

        log_message(resource, message, request.user)
        messages.success(request, message)
        return redirect(f'/admin/resources/{endpoint}/')
    else:
        messages.success(request, _('Only staff can approve object'))
        return redirect('../resources', {})


@staff_member_required()
def setFeaturedResource(request):
    resourceId = request.POST.get("resourceId")
    resource = get_object_or_404(Resource, id=resourceId)
    if request.POST.get("featured") in ['true']:
        resource.featured = True
    else:
        resource.featured = False
    resource.save()

    return JsonResponse({"success": "Updated featured resource"}, safe=False)


@staff_member_required()
def setTrainingResource(request):
    resourceId = request.POST.get("resourceId")
    resource = get_object_or_404(Resource, id=resourceId)
    if request.POST.get("isTraining") in ['true']:
        resource.isTrainingResource = True
    else:
        resource.isTrainingResource = False
    resource.save()

    return JsonResponse({"success": "Updated training resource"}, safe=False)


@staff_member_required()
def setHiddenResource(request):
    response = {}
    id = request.POST.get("resource_id")
    hidden = request.POST.get("hidden")
    setResourceHidden(id, hidden)
    return JsonResponse(response, safe=False)


def setResourceHidden(id, hidden):
    resource = get_object_or_404(Resource, id=id)
    resource.hidden = False if hidden in ['False', 'false', '0'] else True
    resource.save()


@staff_member_required()
def setTraining(request):
    response = {}
    id = request.POST.get("resource_id")
    status = request.POST.get("status")
    resource = get_object_or_404(Resource, id=id)
    resource.isTrainingResource = status
    resource.save()
    return JsonResponse(response, safe=False)


def allowUserResource(request):
    response = {}
    resourceId = request.POST.get("resource_id")
    users = request.POST.get("users")
    resource = get_object_or_404(Resource, id=resourceId)

    if request.user != resource.creator and not request.user.is_staff:
        # TODO return JsonResponse with error code
        return redirect('../resources', {})

    # Delete all
    objs = ResourcePermission.objects.all().filter(resource_id=resourceId)
    if (objs):
        for obj in objs:
            obj.delete()

    # Insert all
    users = users.split(',')
    for user in users:
        fUser = User.objects.filter(email=user)[:1].get()
        resourcePermission = ResourcePermission(resource=resource, user=fUser)
        resourcePermission.save()

    return JsonResponse(response, safe=False)


# Download all resources in a CSV file
def downloadResources(request):
    resources = Resource.objects.get_queryset()
    # Only staff may export resources that are not approved or are hidden
    if not request.user.is_staff:
        resources = resources.approved()

    response = StreamingHttpResponse(
        streaming_content=(iter_items(resources, Buffer())),
        content_type='text/csv',
    )
    response['Content-Disposition'] = 'attachment; filename="resources.csv"'
    return response


def get_headers():
    return [
        'id', 'name', 'abstract', 'keywords', 'inLanguage', 'category', 'url', 'license', 'authors', 'publisher',
        'datePublished', 'theme', 'resourceDOI'
    ]


def get_data(item):
    keywordsList = list(item.keywords.all().values_list('keyword', flat=True))
    authorsList = list(item.authors.all().values_list('author', flat=True))
    themeList = list(item.theme.all().values_list('theme', flat=True))

    return {
        'id': item.id,
        'name': item.name,
        'abstract': item.abstract,
        'keywords': keywordsList,
        'inLanguage': item.inLanguage,
        'category': item.category,
        'url': item.url,
        'license': item.license,
        'authors': authorsList,
        'publisher': item.publisher,
        'datePublished': item.datePublished,
        'theme': themeList,
        'resourceDOI': item.resourceDOI,
    }


class Buffer(object):
    def write(self, value):
        return value


def iter_items(items, pseudo_buffer):
    writer = csv.DictWriter(pseudo_buffer, fieldnames=get_headers())
    yield ','.join(get_headers()) + '\r\n'

    for item in items:
        yield writer.writerow(get_data(item))
