import json
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from django.core.management.base import BaseCommand, CommandError

from utilities.models import Schema

DEFAULT_URL = 'https://catalogo.ipea.gov.br/areas-tematicas'
SCHEMA_EXTERNAL_CODE = 'AREA'
OUTPUT_FILE = Path(__file__).resolve().parents[2] / 'fixtures' / 'areas.json'


class Command(BaseCommand):
    help = (
        'Scrapes the thematic areas of the IPEA catalog and writes a fixture of utilities.Concept '
        'for the schema with external_code "AREA" in utilities/fixtures/areas.json. '
        'Load it afterwards with: manage.py loaddata areas.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--url', default=DEFAULT_URL, help='Page with the thematic areas.')

    def handle(self, *args, **options):
        try:
            schema_id = Schema.objects.get(external_code=SCHEMA_EXTERNAL_CODE).pk
        except Schema.DoesNotExist:
            raise CommandError(f'No Schema with external_code={SCHEMA_EXTERNAL_CODE!r} found.')
        except Schema.MultipleObjectsReturned:
            raise CommandError(f'More than one Schema with external_code={SCHEMA_EXTERNAL_CODE!r} found.')

        areas = self.scrape(options['url'])
        if not areas:
            raise CommandError('No thematic areas found on the page.')

        existing = [] # set(Concept.objects.filter(schema_id=schema_id).values_list('concept', flat=True))
        records = []
        for area in areas:
            if area['name'] in existing:
                self.stdout.write(f'Skipping (already in schema {schema_id}): {area["name"]}')
                continue
            records.append({
                'model': 'utilities.concept',
                'fields': {
                    'schema': schema_id,
                    'concept': area['name'],
                    'parent_concept': None,
                    'description': area['name'],
                    'image': '',
                    'active': True,
                },
            })

        OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTPUT_FILE, 'w', encoding='utf-8') as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        self.stdout.write(self.style.SUCCESS(
            f'{len(records)} concepts written to {OUTPUT_FILE}. Load with: manage.py loaddata areas'))

    def scrape(self, url):
        """Return the thematic areas as a list of {'name', 'url'}, in page order."""
        try:
            response = requests.get(url, timeout=30, headers={'User-Agent': 'Mozilla/5.0'})
            response.raise_for_status()
        except requests.RequestException as e:
            raise CommandError(f'Could not fetch {url}: {e}')

        soup = BeautifulSoup(response.content, 'html.parser')
        areas, seen = [], set()
        for link in soup.select('a[href*="area-tematica/"]'):
            title = link.find('h2')
            if not title:
                continue
            name = title.get_text(strip=True)
            if name and name not in seen:
                seen.add(name)
                areas.append({'name': name, 'url': urljoin(url, link['href'])})
        return areas
