import os
import re

import requests

ORCID_PATTERN = re.compile(r'^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$')
ORCID_URL_PATTERN = re.compile(r'^(?:https?://)?(?:www\.)?orcid\.org/', re.IGNORECASE)


def normalize_orcid(orcid):
    """
    Return the bare ORCID iD (``0000-0002-1825-0097``) from what the user typed: surrounding spaces, the
    ``https://orcid.org/`` prefix and the case of the final ``X`` are ignored. The format is not checked here.
    """
    return ORCID_URL_PATTERN.sub('', (orcid or '').strip()).rstrip('/').upper()


def validate_orcid(orcid):
    """
    Check the format of an ORCID iD, without contacting orcid.org: four groups of four characters separated by
    hyphens, the last one possibly an ``X``, whose last character is the ISO 7064 mod 11-2 check digit.
    Whether the iD is registered at ORCID is not checked.
    """
    if not orcid or not ORCID_PATTERN.match(orcid):
        return False

    digits = orcid.replace('-', '')
    total = 0
    for char in digits[:-1]:
        total = (total + int(char)) * 2
    check = (12 - total % 11) % 11
    return digits[-1] == ('X' if check == 10 else str(check))


def validate_lattes_id(lattes_id):
    try:
        response = requests.get('https://dgp.cnpq.br/dgp/espelhorh/' + lattes_id)
        if response.status_code == 200:
            # TODO: conferir o nome do pesquisador
            result = response.text.find('/dgp/faces/errorPage.jsf')
            if result == -1:
                return True
    except ConnectionError:
        return True

    return False


def clean_pot_date(filename):
    with open(filename, 'r+') as fp:
        # read an store all lines into list
        lines = fp.readlines()
        # move file pointer to the beginning of a file
        fp.seek(0)
        # truncate the file
        fp.truncate()

        # start writing lines
        for line in lines:
            if not line.startswith('"POT-Creation-Date'):
                fp.write(line)


if __name__ == "__main__":
    for root, dirs, files in os.walk('locale', topdown=True):
        for name in files:
            if name == 'django.po':
                print(os.path.join(root, name))
                clean_pot_date(os.path.join(root, name))
                break
