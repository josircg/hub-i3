from django_countries.serializer_fields import CountryField
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from PIL import Image
from rest_framework import serializers

from organisations.models import Organisation
from projects.models import FundingBody, Project, Status, Topic, TranslatedProject
from utilities.api.serializers import KeywordSerializer
from utilities.file import save_image_with_path
from utilities.keyword_utils import keywords_list


class TopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = Topic
        fields = '__all__'


class StatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Status
        fields = '__all__'


class FundingBodySerializer(serializers.ModelSerializer):
    class Meta:
        model = FundingBody
        fields = '__all__'


class OrganisationSerializer(serializers.ModelSerializer):
    country = CountryField(required=False)

    class Meta:
        model = Organisation
        fields = 'id', 'name', 'url', 'country'
        ref_name = 'ProjectOrganisation'


class ProjectTranslateSerializer(serializers.ModelSerializer):
    class Meta:
        model = TranslatedProject
        fields = '__all__'


@extend_schema_field(OpenApiTypes.STR)
class GeometryEWKTField(serializers.ModelField):
    """Serialize a GIS model field as an EWKT string, e.g. ``SRID=4326;MULTIPOLYGON (((0 0, 0 1, 1 1, 0 0)))``."""


class ProjectSerializer(serializers.ModelSerializer):
    projectGeographicLocation = GeometryEWKTField(
        model_field=Project._meta.get_field('projectGeographicLocation'), required=False, allow_null=True)
    topic = TopicSerializer(many=True, required=False)
    status = StatusSerializer(many=False)
    keywords = KeywordSerializer(many=True, required=False)
    fundingBody = FundingBodySerializer(many=True, required=False)
    country = CountryField(required=False)
    start_date = serializers.DateTimeField(format="%Y-%m-%d", required=False)
    end_date = serializers.DateTimeField(format="%Y-%m-%d", required=False)
    mainOrganisation = OrganisationSerializer(many=False, required=False)
    organisation = OrganisationSerializer(many=True, required=False)
    translatedProject = ProjectTranslateSerializer(many=True, required=False)

    class Meta:
        model = Project
        fields = '__all__'


class ProjectSerializerCreateUpdate(serializers.ModelSerializer):
    status = serializers.PrimaryKeyRelatedField(queryset=Status.objects.all())
    keywords = serializers.CharField(required=True)
    start_date = serializers.DateField(format="%Y-%m-%d", required=False)
    end_date = serializers.DateField(format="%Y-%m-%d", required=False)
    topic = serializers.PrimaryKeyRelatedField(queryset=Topic.objects.all(), many=True)
    mainOrganisation = serializers.PrimaryKeyRelatedField(
        queryset=Organisation.objects.filter(approved=True),
        many=False,
        required=False)
    organisation = serializers.PrimaryKeyRelatedField(
        queryset=Organisation.objects.filter(approved=True),
        many=True,
        required=False)
    fundingProgram = serializers.CharField(required=False)

    class Meta:
        model = Project
        fields = [
            'id', 'name', 'description', 'keywords', 'status', 'start_date', 'end_date', 'topic',
            'author', 'author_email', 'mainOrganisation', 'organisation', 'fundingProgram',
            'image1', 'image2', 'image3'
        ]

    def updateKeywords(self):
        self.validated_data['keywords'] = keywords_list(self.validated_data['keywords'])

    def save(self, args, **kwargs):
        fundingBody = self.validated_data.get('fundingBody')
        self.updateKeywords()
        if (fundingBody):
            fundingBody, exist = FundingBody.objects.get_or_create(body=fundingBody)

        image1 = self.validated_data.get('image1')
        print(self.validated_data)
        if (image1):
            photo = image1
            image = Image.open(photo)
            image_path = save_image_with_path(image, photo.name)
            image1 = image_path

        image2 = self.validated_data.get('image2')
        if (image2):
            photo = image2
            image = Image.open(photo)
            image_path = save_image_with_path(image, photo.name)
            image2 = image_path

        image3 = self.validated_data.get('image3')
        if (image3):
            photo = image3
            image = Image.open(photo)
            image_path = save_image_with_path(image, photo.name)
            image3 = image_path

        moreItems = [('creator', args.user)]
        data = dict(list(self.validated_data.items()) + list(moreItems))
        self.instance = self.create(data)
        return "success"

    def update(self, instance, validated_data, requestData):
        self.updateKeywords()
        fundingBodySent = False
        mainOrganisationSent = False
        organisationSent = False
        image1Sent = False
        image2Sent = False
        image3Sent = False

        if 'fundingBody' in requestData:
            if requestData.get('fundingBody'):
                fundingBody = validated_data.pop('fundingBody')
                fundingBodySent = True
            else:
                instance.fundingBody = None

        if 'mainOrganisation' in requestData:
            if requestData.get('mainOrganisation'):
                mainOrganisation = validated_data.pop('mainOrganisation')
                mainOrganisationSent = True
            else:
                instance.mainOrganisation = None

        if 'organisation' in requestData:
            organisation = ""
            if requestData.get('organisation'):
                organisation = validated_data.pop('organisation')
            organisationSent = True

        if 'image1' in requestData:
            if requestData.get('image1'):
                image1 = validated_data.pop('image1')
            image1Sent = True

        if 'image2' in requestData:
            if requestData.get('image2'):
                image2 = validated_data.pop('image2')
            image2Sent = True

        if 'image3' in requestData:
            if requestData.get('image3'):
                image3 = validated_data.pop('image3')
            image3Sent = True

        super().update(instance, validated_data)

        if (fundingBodySent):
            fundingBody, exist = FundingBody.objects.get_or_create(body=fundingBody)
            instance.fundingBody = fundingBody

        if (mainOrganisationSent):
            instance.mainOrganisation = mainOrganisation

        if (organisationSent):
            instance.organisation.set(organisation)

        if (image1Sent):
            if (image1):
                photo = image1
                image = Image.open(photo)
                image_path = save_image_with_path(image, photo.name)
                instance.image1 = image_path

        if (image2Sent):
            if (image2):
                photo = image2
                image = Image.open(photo)
                image_path = save_image_with_path(image, photo.name)
                instance.image2 = image_path

        if (image3Sent):
            if (image3):
                photo = image3
                image = Image.open(photo)
                image_path = save_image_with_path(image, photo.name)
                instance.image3 = image_path
        instance.save()
        return instance


class ProjectTranslateCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = TranslatedProject
        fields = ['translatedDescription', 'inLanguage']

    def save(self, args, pk):
        project = Project.objects.get(id=pk)
        moreItems = [('creator', args.user)]
        data = dict(list(self.validated_data.items()) + list(moreItems))
        self.instance = self.create(data)
        project.translatedProject.add(self.instance)
        print(self.instance)
        return self.instance.id
