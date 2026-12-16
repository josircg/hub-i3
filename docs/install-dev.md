# Hub I3 Installation for developers

## Requirements

    sudo apt install python3-pip libpq-dev gettext python-is-python3 libjpeg-dev zlib1g-dev gdal-bin libgdal-dev libcairo2

Install `uv` (dependency and virtualenv manager used by this project):

    curl -LsSf https://astral.sh/uv/install.sh | sh

## Configure postgres

1) If you are going to install postgresql in the app server:

   ```
   sudo apt install postgresql postgis postgresql-12-postgis-3
   ```

Or for postgresql 14 or superior:

   ```
   sudo apt install postgresql postgis
   ```
   

2) Open the psql console as the `postgres` superuser (`sudo -u postgres psql`) and create the
database, the user and the PostGIS extension. The names below
(`hub_i3` and `i3_user`) must match `DATABASE_NAME` and `DATABASE_USER` in your `local.env`;
choose your own password:

```
create user i3_user with encrypted password 'XXX';
create database hub_i3 with owner i3_user;
\connect hub_i3;
create extension postgis;
grant all on public.spatial_ref_sys to i3_user;
```

`create extension` requires a superuser, so it must be run here as `postgres`.
**`manage.py migrate` does not create the database nor the PostGIS extension** — neither exists in
the migrations — so this step must be done before running it. Without them, `migrate` fails
(connection error or missing geometry types).

## Python Installation

1) In source directory:

```
git clone git@git.ibict.br:cgti/hub-i3.git
cd hub-i3
uv sync
cd src
cp eucs_platform/settings/local.sample.reference.env eucs_platform/settings/local.env
```

Copy the default media files (placeholder images used when content has no image):

```
mkdir -p media/images
cp ../docs/media/*.* media/
```

In `local.env`, set `DATABASE_NAME=hub_i3`, `DATABASE_USER=i3_user`, `DATABASE_PASSWORD` (the password chosen above)
and `DATABASE_HOST=localhost` (also update `DATABASE_URL` accordingly).

`uv sync` creates the `.venv` (Python 3.14, downloaded automatically by uv
if not present) and installs runtime + the `dev` dependency group (debug
toolbar, ruff, pre-commit, etc.), without `gunicorn`.

2) Edit local.env with database and email configuration and test your configuration

```
uv run manage.py check
```

3) Install ruff pre-commit hook (optional) to check PEP8 before commit. 
Run `pre-commit install` to set up the git hook scripts (see .pre-commit-config.yaml):

```
uv run pre-commit install
```

To commit without ruff verification just run `commit` with `--no-verify` flag:

```
git commit -m "feat: pre-commit hooks" --no-verify
```

4) To install a empty database, run: 

```
uv run manage.py migrate
uv run manage.py createcachetable
uv run manage.py loaddata projects/fixtures/topics.json
uv run manage.py loaddata projects/fixtures/status.json
uv run manage.py loaddata projects/fixtures/geographicextend.json
uv run manage.py loaddata resources/fixtures/categories.json
uv run manage.py loaddata resources/fixtures/themes.json
uv run manage.py loaddata organisations/fixtures/organisation_types.json
uv run manage.py loaddata utilities/fixtures/areas.json
uv run manage.py loaddata utilities/fixtures/indextypes.json
```

5) To restore a existing database:

```
psql < base.sql
uv run manage.py migrate
uv run manage.py createcachetable
```

## Launch
```
uv run manage.py runserver
```

## Cron jobs commands [4]
```
uv run manage.py runcrons
```

## Config crontab
```
crontab -e
*/5 * * * * cd your-project-path/src && your-project-path/.venv/bin/python manage.py runcrons > your-log-path/cronjob.log 2>&1
```

Calling the `.venv` interpreter directly avoids `uv` having to be on cron's `PATH`.

[1]: https://eu-citizen.science/
[2]: https://www.python.org/
[3]: https://www.djangoproject.com/
[4]: https://pypi.org/project/django-crontab/ 
[5]: https://docs.astral.sh/ruff/
[6]: https://pre-commit.com/#pre-commit-configyaml---hooks
