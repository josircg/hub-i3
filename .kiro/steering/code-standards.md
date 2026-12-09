# Padrões de Código — Hub I3

Regras de estilo e de estrutura para código novo e alterado. Para stack e comandos, ver
`#django`; para git, migrations e commits, ver `#git-workflow`.

**Consistência acima de tudo.** Ao modificar código existente, siga o estilo e a nomenclatura já usados no arquivo. Não refatore código alheio "de passagem": se notar algo a melhorar, comente ao final da resposta em vez de alterar. Em conflito entre estas regras e o código existente, priorize o código existente e sinalize a inconsistência.

## Idioma, nomes e estilo

- **Código em inglês**: nomes de classes, variáveis, funções, módulos e docstrings. Mensagens voltadas ao usuário final (templates, strings traduzíveis) usam o sistema de traduções do Django (`{% trans %}`, `gettext`).
- `snake_case` para variáveis, funções, métodos, módulos, arquivos, tabelas, colunas e campos de model; `PascalCase` para classes; `UPPER_SNAKE_CASE` para constantes de módulo.
- PEP 8 com **linha até 120 caracteres** (o ruff aplica: `uv run ruff check`).
- **Aspas simples** em strings inline; **aspas duplas** em strings multilinha e em todas as docstrings (`"""..."""`). Se a string contiver aspas simples, use duplas para evitar escape.
- **Nunca** adicione o cabeçalho `# coding: utf-8` (resquício do Python 2); ao editar um arquivo que o tenha, remova-o.

## Imports

Sem `import *`. A ordem e o agrupamento (stdlib → terceiros → locais) são aplicados pelo ruff (regra `I`): rode `uv run ruff check --fix` depois de editar.

## Clean code (com bom senso, não como dogma)

- Nomes revelam intenção (`days_until_due`, não `d`). Uma função faz uma coisa: se a descrição pede "e", são duas funções.
- Funções curtas: idealmente até ~20 linhas; acima de 40, considere extrair.
- Comentários explicam o *porquê*, não o *quê*. Nada de comentário óbvio.
- DRY com moderação: duplicação é melhor que abstração errada; só extraia quando o padrão estiver claro (regra do 3).
- Prefira *early return* a `if`s profundamente aninhados. Números mágicos viram constantes (`MAX_ATTEMPTS = 3`).

## Type hints

Opcionais. Se o arquivo já usa type hints, mantenha o padrão nas funções novas dele. Ao adicionar hints a uma função, hinte **todos** os parâmetros e o retorno, nunca pela metade.

## Docstrings

- **Obrigatórias** em toda classe e função/método público de código novo. Em casos simples, uma linha basta.
- Estilo reST: primeira linha curta no **imperativo** (`Return...`, não `This function returns...`), depois `:param`, `:return` e `:raises` quando aplicável.
- Não documente o óbvio: se o nome do parâmetro já se explica (`project_id`), não escreva `:param project_id: id do projeto`.

```python
def get_visible_projects(language):
    """Return the approved and visible projects translated to a language.

    :param language: language code, e.g. ``pt-br``
    :return: queryset of projects
    :raises ValueError: if the language is not supported
    """
```

## Estrutura de app

- **`managers.py`**: todo `QuerySet`/`Manager` customizado mora aqui (já existe em vários apps), nunca em `models.py`. Em código novo, a lógica de filtro e consulta fica nos QuerySets (ex.: `Project.objects.approved()`); as views chamam métodos do QuerySet e não montam filtros diretamente.
- **`api/`**: subpackage dedicado quando o app expõe REST. Não misture views HTML e views de API no mesmo `views.py`.
- **`tests/`**: pasta com `__init__.py` e um arquivo por módulo testado (`test_models.py`, `test_views.py`, `test_managers.py`). Existem `profiles/tests.py` e `eucs_platform/tests/`; código novo segue a convenção.
- **`apps.py`**: o settings já define `DEFAULT_AUTO_FIELD = "django.db.models.AutoField"`, então não declare `default_auto_field` no `AppConfig` de app novo. `dossiers/apps.py` e `pages/apps.py` usam `BigAutoField` por legado: não os altere.
- Não crie camadas extras (`services.py`, `selectors.py`) sem pedido explícito.

## Ao gerar código

- Antes de criar um padrão novo, procure no projeto um similar e siga-o. Se houver mais de um para o mesmo problema, **pergunte** qual é o atual e qual é legado.
- **Não introduza dependências novas** sem sinalizar explicitamente; declare-as em `pyproject.toml`/`uv.lock`.
- Inclua a docstring obrigatória em view, manager ou model novo, mesmo que simples.
- Diante de ambiguidade (idioma, estrutura, requisito não especificado, vários padrões possíveis, decisão de design não óbvia), **pergunte antes** de prosseguir com suposições silenciosas.
