from django.db.models import Q
from django.http import Http404
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.response import Response
from rest_framework.status import HTTP_201_CREATED, HTTP_204_NO_CONTENT, HTTP_400_BAD_REQUEST
from rest_framework.views import APIView

from resources.api.serializers import (
    AudienceSerializer,
    CategorySerializer,
    ResourceSerializer,
    ResourceSerializerCreateUpdate,
    ThemeSerializer,
    TrainingResourceSerializer,
    TrainingResourceSerializerCreateUpdate,
)
from resources.models import Audience, Category, Resource, Theme
from resources.views import can_view_resource, getCooperators, setResourceHidden


class AdminPermissionsClass(BasePermission):
    """Read access for everyone; any method that changes data (including PATCH) requires a staff user."""

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


class AudienceViewSet(viewsets.ModelViewSet):
    permission_classes = (AdminPermissionsClass,)
    serializer_class = AudienceSerializer
    queryset = Audience.objects.all()


class ThemeViewSet(viewsets.ModelViewSet):
    permission_classes = (AdminPermissionsClass,)
    serializer_class = ThemeSerializer
    queryset = Theme.objects.all()


class CategoryViewSet(viewsets.ModelViewSet):
    permission_classes = (AdminPermissionsClass,)
    serializer_class = CategorySerializer
    queryset = Category.objects.all()


class ResourceList(APIView):
    serializer_class = ResourceSerializer
    def applyFilters(self, request, resources):
        approvedResources = Resource.objects.approved().values_list('pk', flat=True)

        keywords = request.query_params.get('keywords', None)
        if keywords is not None:
            resources = resources.filter(Q(name__icontains=keywords) |
                                         Q(keywords__keyword__icontains=keywords)).distinct()

        language = request.query_params.get('language', None)
        if language is not None:
            resources = resources.filter(inLanguage=language)

        license = request.query_params.get('license', None)
        if license is not None:
            resources = resources.filter(license__icontains=license)

        theme = request.query_params.get('theme', None)
        if theme is not None:
            resources = resources.filter(theme=theme)

        category = request.query_params.get('category', None)
        if category is not None:
            resources = resources.filter(category=category)

        # Only staff may list resources that are not approved; any other value (or user) lists only approved ones
        approved_check = request.GET.get('approvedCheck') if request.user.is_staff else None
        if approved_check == 'On':
            resources = resources.filter(id__in=approvedResources)
        elif approved_check == 'Off':
            resources = resources.exclude(id__in=approvedResources)
        else:
            resources = resources.filter(id__in=approvedResources)

        return resources

    @extend_schema(operation_id='api_resources_list', responses=ResourceSerializer(many=True))
    def get(self, request, format=None):
        resources = Resource.objects.all().filter(~Q(isTrainingResource=True))
        resources = self.applyFilters(request, resources)
        serializer = ResourceSerializer(resources, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request, format=None):
        serializer = ResourceSerializerCreateUpdate(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(request)
            serializerReturn = ResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                  context={'request': request})
            return Response(serializerReturn.data, status=HTTP_201_CREATED)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)


class PermissionClass(BasePermission):
    def has_permission(self, request, view):
        METHODS_WITH_PERMISSION = ["DELETE", "PUT", "POST"]
        if request.method in METHODS_WITH_PERMISSION:
            return request.user and request.user.is_active
        return True


class ResourceDetail(APIView):
    serializer_class = ResourceSerializer
    permission_classes = (PermissionClass,)

    def get_object(self, pk):
        try:
            return Resource.objects.get(pk=pk)
        except Resource.DoesNotExist:
            raise Http404

    @extend_schema(operation_id='api_resources_detail')
    def get(self, request, pk, format=None):
        resource = self.get_object(pk)
        if not can_view_resource(resource, request.user):
            raise Http404
        serializer = ResourceSerializer(resource, context={'request': request})
        return Response(serializer.data)

    def put(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            serializer = ResourceSerializerCreateUpdate(resource, data=request.data, context={'request': request})
            if serializer.is_valid():
                serializer.update(resource, serializer.validated_data, request.data)
                serializerReturn = ResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                      context={'request': request})
                return Response(serializerReturn.data)
        else:
            return Response({"This user can't update this resource"}, status=HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            serializer = ResourceSerializerCreateUpdate(
                resource, data=request.data, partial=True, context={'request': request}
            )
            if serializer.is_valid():
                serializer.update(resource, serializer.validated_data, request.data)
                serializerReturn = ResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                      context={'request': request})
                return Response(serializerReturn.data)
        else:
            return Response({"This user can't update this resource"}, status=HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            resource.delete()
            return Response(status=HTTP_204_NO_CONTENT)
        else:
            return Response({"This user can't delete this resource"}, status=HTTP_400_BAD_REQUEST)


class TrainingResourceList(APIView):
    serializer_class = TrainingResourceSerializer

    def applyFilters(self, request, resources):
        approvedResources = Resource.objects.approved().values_list('pk', flat=True)

        keywords = request.query_params.get('keywords', None)
        if keywords is not None:
            resources = resources.filter(Q(name__icontains=keywords) |
                                         Q(keywords__keyword__icontains=keywords)).distinct()

        language = request.query_params.get('language', None)
        if language is not None:
            resources = resources.filter(inLanguage=language)

        license = request.query_params.get('license', None)
        if license is not None:
            resources = resources.filter(license__icontains=license)

        theme = request.query_params.get('theme', None)
        if theme is not None:
            resources = resources.filter(theme=theme)

        category = request.query_params.get('category', None)
        if category is not None:
            resources = resources.filter(category=category)

        # Only staff may list resources that are not approved; any other value (or user) lists only approved ones
        approved_check = request.GET.get('approvedCheck') if request.user.is_staff else None
        if approved_check == 'On':
            resources = resources.filter(id__in=approvedResources)
        elif approved_check == 'Off':
            resources = resources.exclude(id__in=approvedResources)
        else:
            resources = resources.filter(id__in=approvedResources)

        return resources

    @extend_schema(operation_id='api_training_resources_list', responses=TrainingResourceSerializer(many=True))
    def get(self, request, format=None):
        resources = Resource.objects.filter(isTrainingResource=True)
        resources = self.applyFilters(request, resources)
        serializer = TrainingResourceSerializer(resources, many=True, context={'request': request})
        return Response(serializer.data)

    def post(self, request, format=None):
        serializer = TrainingResourceSerializerCreateUpdate(data=request.data, context={'request': request})
        if serializer.is_valid():
            serializer.save(request)
            serializerReturn = TrainingResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                          context={'request': request})
            return Response(serializerReturn.data, status=HTTP_201_CREATED)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)


class TrainingResourceDetail(APIView):
    serializer_class = TrainingResourceSerializer
    permission_classes = (PermissionClass,)

    def get_object(self, pk):
        try:
            return Resource.objects.get(pk=pk)
        except Resource.DoesNotExist:
            raise Http404

    @extend_schema(operation_id='api_training_resources_detail')
    def get(self, request, pk, format=None):
        resource = self.get_object(pk)
        if not can_view_resource(resource, request.user):
            raise Http404
        serializer = TrainingResourceSerializer(resource, context={'request': request})
        return Response(serializer.data)

    def put(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            serializer = TrainingResourceSerializerCreateUpdate(
                resource, data=request.data, context={'request': request}
            )
            if serializer.is_valid():
                serializer.update(resource, serializer.validated_data, request.data)
                serializerReturn = TrainingResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                              context={'request': request})
                return Response(serializerReturn.data)
        else:
            return Response({"This user can't update this resource"}, status=HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)

    def patch(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            serializer = TrainingResourceSerializerCreateUpdate(
                resource, data=request.data, partial=True, context={'request': request}
            )
            if serializer.is_valid():
                serializer.update(resource, serializer.validated_data, request.data)
                serializerReturn = TrainingResourceSerializer(Resource.objects.get(pk=serializer.data.get('id')),
                                                              context={'request': request})
                return Response(serializerReturn.data)
        else:
            return Response({"This user can't update this resource"}, status=HTTP_400_BAD_REQUEST)
        return Response(serializer.errors, status=HTTP_400_BAD_REQUEST)

    def delete(self, request, pk, format=None):
        resource = self.get_object(pk)
        if request.user == resource.creator or request.user.is_staff or request.user.id in getCooperators(pk):
            resource.delete()
            return Response(status=HTTP_204_NO_CONTENT)
        else:
            return Response({"This user can't delete this resource"}, status=HTTP_400_BAD_REQUEST)


# @api_view(['PUT'])
# @permission_classes([AdminPermissionsClass])
# def approved_resource(request, pk):
#    approved = request.data.get('value')
#    setResourceApproved(pk, approved)
#    return Response(status=HTTP_204_NO_CONTENT)

@extend_schema(exclude=True)
@api_view(['PUT'])
@permission_classes([AdminPermissionsClass])
def hidden_resource(request, pk):
    hidden = request.data.get('value')
    setResourceHidden(pk, hidden)
    return Response(status=HTTP_204_NO_CONTENT)

# @api_view(['PUT'])
# @permission_classes([AdminPermissionsClass])
# def set_featured_resource(request, pk):
#    featured = request.data.get('value')
#    setResourceFeatured(pk, featured)
#    return Response(status=HTTP_204_NO_CONTENT)

# @api_view(['PUT'])
# @permission_classes([IsAuthenticated])
# def save_resource(request, pk):
#    userId = request.user.id
#    save = request.data.get('value')
#    Resource(pk, userId, save)
#    return Response(status=HTTP_204_NO_CONTENT)
