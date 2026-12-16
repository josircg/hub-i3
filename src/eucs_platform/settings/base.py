"""
Django settings for eucs_platform project.

For more information on this file, see
https://docs.djangoproject.com/en/dev/topics/settings/

For the full list of settings and their values, see
https://docs.djangoproject.com/en/dev/ref/settings/
"""
import os
from glob import glob
from pathlib import Path

# Use 12factor inspired environment variables or from a file
import environ

# For Bootstrap 3, change error alert to 'danger'
from django.contrib import messages
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

# instalando o GDAL windows
if os.name == 'nt':
    import platform

    OSGEO4W = r"C:\OSGeo4W"
    if '64' in platform.architecture()[0]:
        OSGEO4W += "64"
    assert os.path.isdir(OSGEO4W), "Directory does not exist: " + OSGEO4W
    os.environ['OSGEO4W_ROOT'] = OSGEO4W
    os.environ['GDAL_DATA'] = OSGEO4W + r"\share\gdal"
    os.environ['PROJ_LIB'] = OSGEO4W + r"\share\proj"
    os.environ['PATH'] = OSGEO4W + r"\bin;" + os.environ['PATH']
    gdal_dlls = sorted(glob(os.path.join(OSGEO4W, "bin", "libgdal-*.dll")))
    if gdal_dlls:
        GDAL_LIBRARY_PATH = gdal_dlls[-1]
    geos_dlls = sorted(glob(os.path.join(OSGEO4W, "bin", "libgeos_c*.dll")))
    if geos_dlls:
        GEOS_LIBRARY_PATH = geos_dlls[-1]

# Build paths inside the project like this: BASE_DIR / "directory"
BASE_DIR = Path(__file__).resolve().parent.parent.parent
STATICFILES_DIRS = [str(BASE_DIR / "static")]
MEDIA_ROOT = str(BASE_DIR / "media")
MEDIA_URL = "/media/"
STATIC_ROOT = str(BASE_DIR.parent / "static")
THUMBNAIL_DEBUG = True

LOCALE_PATHS = [
    os.path.join(BASE_DIR, 'locale'),
]

CACHES = {
    # Cache compartilhado entre os workers do gunicorn. LocMemCache é por processo
    # e quebraria o contador do BruteForceProtectionMiddleware (cada worker teria o
    # seu). Crie a tabela uma vez por banco: manage.py createcachetable
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'django_cache',
    },
    # … default cache config and others
    "select2": {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'select2-cache',
        'TIMEOUT': 7200,
        #   "BACKEND": "django_redis.cache.RedisCache",
        #   "LOCATION": "redis://127.0.0.1:6379/2",
        #   "OPTIONS": {
        #       "CLIENT_CLASS": "django_redis.client.DefaultClient",
        #   }
    }
}

# Tell select2 which cache configuration to use:
SELECT2_CACHE_BACKEND = "select2"

# Use Django templates using the new Django 1.8 TEMPLATES settings
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            str(BASE_DIR / "templates"),
            # insert more TEMPLATE_DIRS here
        ],
        "APP_DIRS": False,
        "OPTIONS": {
            "context_processors": [
                # Insert your TEMPLATE_CONTEXT_PROCESSORS here or use this
                # list if you haven't customized them:
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.debug",
                "django.template.context_processors.i18n",
                "django.template.context_processors.media",
                "django.template.context_processors.static",
                "django.template.context_processors.tz",
                "django.contrib.messages.context_processors.messages",
                'django.template.context_processors.request',
                # Wwn
                'eucs_platform.context_processors.global_settings',

            ],
            'loaders': [
                'django.template.loaders.filesystem.Loader',
                'django.template.loaders.app_directories.Loader',
                'admin_tools.template_loaders.Loader',
            ],
        },
    }
]

env = environ.Env(
    FEATURED_MGT=(bool, True),
    ADMIN_EMAIL=(str, ''),
    CARTODB_API=(str, ''),
    DEBUG=(bool, False),
)

# Create a local.env file in the settings directory
# But ideally this env file should be outside the git repo
env_file = Path(__file__).resolve().parent / "local.env"
if env_file.exists():
    environ.Env.read_env(str(env_file))

# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/dev/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
# Raises ImproperlyConfigured exception if SECRET_KEY not in os.environ
SECRET_KEY = env("SECRET_KEY")

ALLOWED_HOSTS = []

ADMIN_EMAIL = env("ADMIN_EMAIL")
CARTODB_API = env("CARTODB_API")

if ADMIN_EMAIL:
    ADMINS = [(email.split('@')[0], email) for email in ADMIN_EMAIL.split(',')]
    MANAGERS = ADMINS
# Application definition
INSTALLED_APPS = (
    "admin_tools",
    "admin_tools.dashboard",

    "django.contrib.auth",
    "django.contrib.admin",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    "django.contrib.postgres",
    "authtools",
    "crispy_forms",
    "crispy_bootstrap3",
    "easy_thumbnails",
    "profiles",
    "accounts",
    "projects",
    "policies",
    "resources",
    "digest",
    "dossiers",
    "platforms",
    "django_select2",
    "blog",
    "leaflet",
    "django_countries",
    "authors",
    "contact",
    'django.contrib.sites',
    'cookielaw',
    'events',
    'rest_framework',
    'rest_framework.authtoken',
    'djoser',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'captcha',
    'active_link',
    'django.contrib.gis',
    'pages',
    'honeypot',

    'organisations',
    "django_cron",
    'ckeditor',
    'ckeditor_uploader',

    'django_cleanup.apps.CleanupConfig',

    'utilities',
)

if os.name == 'nt':
    INSTALLED_APPS = tuple(
        app for app in INSTALLED_APPS if app not in ("admin_tools", "admin_tools.dashboard")
    )
    TEMPLATES[0]["OPTIONS"]["loaders"] = [
        loader for loader in TEMPLATES[0]["OPTIONS"]["loaders"]
        if loader != "admin_tools.template_loaders.Loader"
    ]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    'django.middleware.locale.LocaleMiddleware',
    'accounts.middleware.BruteForceProtectionMiddleware'
]

ROOT_URLCONF = "eucs_platform.urls"

WSGI_APPLICATION = "eucs_platform.wsgi.application"

# Database
# https://docs.djangoproject.com/en/dev/ref/settings/#databases

DATABASES = {
    'default': {
        # 'ENGINE': 'django.db.backends.postgresql_psycopg2',
        'ENGINE': 'django.contrib.gis.db.backends.postgis',
        'NAME': env("DATABASE_NAME"),
        'USER': env("DATABASE_USER"),
        'PASSWORD': env("DATABASE_PASSWORD"),
        'HOST': env('DATABASE_HOST'),
        'PORT': '5432',
        # Optional. By default Django creates "test_<NAME>". Set DATABASE_TEST_NAME when the user cannot create
        # databases, and run "manage.py test --keepdb" so that this database is reused instead of dropped.
        'TEST': {'NAME': env('DATABASE_TEST_NAME', default=None)},
    }
}

# Internationalization
# https://docs.djangoproject.com/en/dev/topics/i18n/

LANGUAGE_CODE = "pt-br"

TRANSLATED_LANGUAGES = (
    ('pt-br', _('Brazilian Portuguese')),
    ('es', _('Spanish')),
    ('en', _('English')),
)

LANGUAGE_CODES = [
    'pt-br',
    'es',
    'en'
]

LANGUAGES = [
    ('pt-br', _('Brazilian Portuguese')),
    ('es', _('Spanish')),
    ('en', _('English')),
]

TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True
FORMAT_MODULE_PATH = 'formats'

# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/dev/howto/static-files/

STATIC_URL = "/static/"

ALLOWED_HOSTS = ["*"]

# Crispy Form Theme - Bootstrap 3
CRISPY_TEMPLATE_PACK = "bootstrap3"

MESSAGE_TAGS = {
    messages.DEBUG: 'alert-secondary',
    messages.INFO: 'alert-info',
    messages.SUCCESS: 'alert-success',
    messages.WARNING: 'alert-warning',
    messages.ERROR: 'alert-danger',
}
# Authentication Settings
AUTH_USER_MODEL = "authtools.User"
LOGIN_REDIRECT_URL = reverse_lazy("home")
LOGIN_URL = reverse_lazy("accounts:login")

THUMBNAIL_EXTENSION = "png"  # Or any extn for your thumbnails

LEAFLET_CONFIG = {
    'DEFAULT_CENTER': (-15.125159, -57.636719),
    'DEFAULT_ZOOM': 3,
    'MIN_ZOOM': 2,
    'RESET_VIEW': False,
    'MAX_ZOOM': 18,
    'TILES': [
        (
            'CartoDB Positron',
            'https://basemaps.cartocdn.com/rastertiles/light_all/{z}/{x}/{y}{r}.png?key=' + CARTODB_API,
            {
                'attribution': (
                    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors '
                    '&copy; <a href="https://carto.com/attributions">CARTO</a>'
                ),
                'maxZoom': 20,
            },
        ),
    ],
}

# EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = env("HOST_EMAIL")
EMAIL_HOST_USER = env("FROM_EMAIL")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD")
EMAIL_PORT = '587'
EMAIL_USE_TLS = True
# EMAIL_BACKEND = 'django_ses.SESBackend'
DEFAULT_FROM_EMAIL = env("FROM_EMAIL")
SERVER_EMAIL = DEFAULT_FROM_EMAIL
# These are optional -- if they're set as environment variables they won't need to be set here as well
# AWS_ACCESS_KEY_ID = env('AWS_ACCESS_KEY_ID')
# AWS_SECRET_ACCESS_KEY = env('AWS_SECRET_ACCESS_KEY')
# Additionally, if you are not using the default AWS region of us-east-1,
# you need to specify a region, like so:
# AWS_SES_REGION_NAME = env('AWS_SES_REGION_NAME')
# AWS_SES_REGION_ENDPOINT = env('AWS_SES_REGION_ENDPOINT')

SITE_NAME = 'HUB I3'
EMAIL_CONTACT = env.list('EMAIL_CONTACT', default=['civis@ibict.br'])
EMAIL_RECIPIENT_LIST = env.list('EMAIL_RECIPIENT_LIST', default=['civis@apps.ibict.br'])
EMAIL_CONTACT_RECIPIENT_LIST = env.list('EMAIL_CONTACT_RECIPIENT_LIST', default=['civis@apps.ibict.br'])
EMAIL_TAG = env('EMAIL_TAG')
HOST = env('HOST')
DOMAIN = env('DOMAIN')
USE_GUIDE = env('USE_GUIDE')


# Debug Options
DEBUG = env('DEBUG')
ADMIN_EMAIL = env('ADMIN_EMAIL')
TEMPLATES[0]["OPTIONS"].update({"debug": DEBUG})

# django-debug-toolbar (grupo "dev" do pyproject): só é ativado com DEBUG ligado
# e se o pacote estiver instalado. O app precisa estar em INSTALLED_APPS porque
# a toolbar define models (HistoryEntry).
if DEBUG:
    try:
        import debug_toolbar  # noqa: F401
    except ImportError:
        pass
    else:
        INSTALLED_APPS += ("debug_toolbar",)
        MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")
        INTERNAL_IPS = ["127.0.0.1"]

# GDAL < 3.9 (ex.: Ubuntu 24.04 traz 3.8.4): o Django avisa que não há proteção
# contra referências espaciais maliciosas. O sistema não processa arquivos
# geoespaciais de terceiros; remover quando o GDAL for atualizado.
SILENCED_SYSTEM_CHECKS = ["gis.W001"]

SITE_ID = 1
NEWSLETTER_TYPE = 'Local'  # Accepts Local or Mailchimp

REST_FRAMEWORK = {
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.TokenAuthentication',
        'rest_framework.authentication.SessionAuthentication'
    ),
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
        'utilities.renderers.CSVRenderer',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    )
}

SPECTACULAR_SETTINGS = {
    'TITLE': f'{SITE_NAME} API',
    'DESCRIPTION': f'{SITE_NAME} API',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'SERVE_PUBLIC': False,
    'SERVE_PERMISSIONS': ['rest_framework.permissions.IsAuthenticated'],
    'DEFAULT_GENERATOR_CLASS': 'utilities.inspectors.SchemaGenerator',
    'PREPROCESSING_HOOKS': ['utilities.inspectors.keep_get_endpoints_only'],
    'SWAGGER_UI_DIST': 'SIDECAR',  # shorthand to use the sidecar instead
    'SWAGGER_UI_FAVICON_HREF': 'SIDECAR',
    'REDOC_DIST': 'SIDECAR',
    'ENUM_NAME_OVERRIDES': {
        'CountryEnum': 'django_countries.countries',
        'LanguageEnum': 'eucs_platform.settings.base.LANGUAGES',
    },
}

DJOSER = {
    'PASSWORD_RESET_CONFIRM_URL': '/password-reset/',
    'EMAIL': {
        'activation': 'accounts.email.ActivationEmail',
        'confirmation': 'accounts.email.ConfirmationEmail',
        'password_reset': 'accounts.email.PasswordResetEmail',
    },
    'SEND_ACTIVATION_EMAIL': True,
    # Sign-up through the API is closed to the public (djoser default is AllowAny): only staff can create users here.
    # Visitors sign up through /signup/, which has the honeypot and the per-IP limit.
    'PERMISSIONS': {
        'user_create': ['rest_framework.permissions.IsAdminUser'],
        # djoser uses this slot for reset_password (public) and resend_activation (staff only)
        'password_reset': ['accounts.permissions.PasswordResetOrStaffResendActivation'],
    },
    'SERIALIZERS': {
        'user_create': 'accounts.serializers.UserCreateSerializer',
    },
}

# Swagger
LOGOUT_URL = 'rest_framework:logout'

RECAPTCHA_PUBLIC_KEY = env("RECAPTCHA_PUBLIC_KEY")
RECAPTCHA_PRIVATE_KEY = env("RECAPTCHA_PRIVATE_KEY")

CKEDITOR_UPLOAD_PATH = "uploads/"
CKEDITOR_BASEPATH = "/static/ckeditor/ckeditor/"
CKEDITOR_REQUIRE_STAFF = False

CKEDITOR_CONFIGS = {
    'default': {
        'removePlugins': 'exportpdf',
        'toolbar': 'default_custom',
        'toolbar_default_custom': [
            {'name': 'basicstyles',
             'items': ['Bold', 'Italic', 'Underline', 'Strike', 'Subscript', 'Superscript', '-', 'RemoveFormat']},
            {'name': 'paragraph',
             'items': ['NumberedList', 'BulletedList', '-', 'Outdent', 'Indent', '-', 'Blockquote', 'CreateDiv', '-',
                       'JustifyLeft', 'JustifyCenter', 'JustifyRight', 'JustifyBlock', '-', 'BidiLtr', 'BidiRtl',
                       'Language']},
            {'name': 'links', 'items': ['Link', 'Unlink', 'Anchor']},
            {'name': 'insert', 'items': ['Image']},
            '/',
            {'name': 'styles', 'items': ['Styles', 'Format', 'FontSize']},
            {'name': 'colors', 'items': ['TextColor', 'BGColor']},
        ],
    },
    'frontpage': {
        'toolbar': 'Custom',
        'toolbar_Custom': [
            ['Bold', 'Italic', 'Underline'],
            ['NumberedList', 'BulletedList', '-', 'Outdent', 'Indent',
             '-', 'JustifyLeft', 'JustifyCenter', 'JustifyRight', 'JustifyBlock'],
            ['Link', 'Unlink'],
            ['RemoveFormat']
        ]
    },
    'admin': {
        'removePlugins': 'exportpdf',
        'toolbar': 'default_custom',
        'toolbar_default_custom': [
            {'name': 'basicstyles',
             'items': ['Bold', 'Italic', 'Underline', 'Strike', 'Subscript', 'Superscript', '-', 'RemoveFormat']},
            {'name': 'paragraph',
             'items': ['NumberedList', 'BulletedList', '-', 'Outdent', 'Indent', '-', 'Blockquote', 'CreateDiv', '-',
                       'JustifyLeft', 'JustifyCenter', 'JustifyRight', 'JustifyBlock', '-', 'BidiLtr', 'BidiRtl',
                       'Language', 'Source']},
            {'name': 'links', 'items': ['Link', 'Unlink', 'Anchor']},
            {'name': 'insert', 'items': ['Image']},
            '/',
            {'name': 'styles', 'items': ['Styles', 'Format', 'FontSize']},
            {'name': 'colors', 'items': ['TextColor', 'BGColor']},
        ],
        'extraAllowedContent': 'span(*);',
    },
}

# https://django-cron.readthedocs.io/en/latest/introduction.html
CRON_CLASSES = [
    "utilities.cron.CleanExpiredCaptchaCronJob",
    "utilities.cron.ClearSessions",
]

FEATURED_MGT = env('FEATURED_MGT')

# django-countries override. Diplomatic solition.
COUNTRIES_OVERRIDE = {
    "FK": _("Falkland Islands (Malvinas)"),
}

ADMIN_TOOLS_INDEX_DASHBOARD = 'eucs_platform.dashboard.CustomIndexDashboard'
ADMIN_TOOLS_APP_INDEX_DASHBOARD = 'eucs_platform.dashboard.CustomAppIndexDashboard'

# geopy Nominatim user agent
USER_AGENT = env('USER_AGENT')

DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
# Allow only 4 failed login attempts
BRUTE_FORCE_THRESHOLD = 4
# User failed attempts cache timeout
BRUTE_FORCE_TIMEOUT = 600
# Accounts whose e-mail is not confirmed within this many days are deleted
# (accounts.cron.DeleteNotConfirmedUsersCronJob)
UNCONFIRMED_ACCOUNT_TTL_DAYS = env.int('UNCONFIRMED_ACCOUNT_TTL_DAYS', default=2)

# Sign-up limit per client IP (web form /signup/ and POST /api/auth/users/): at most SIGNUP_RATE_LIMIT_MAX completed
# sign-ups within SIGNUP_RATE_LIMIT_WINDOW seconds (default 5 per hour). 0 disables the limit. The counter lives in the
# default cache (accounts.ratelimit)
SIGNUP_RATE_LIMIT_MAX = env.int('SIGNUP_RATE_LIMIT_MAX', default=5)
SIGNUP_RATE_LIMIT_WINDOW = env.int('SIGNUP_RATE_LIMIT_WINDOW', default=3600)

DATA_UPLOAD_MAX_NUMBER_FIELDS = 2000
