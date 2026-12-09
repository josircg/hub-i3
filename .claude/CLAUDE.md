# Hub I3

Guia do Claude Code para este repositório. O contexto de produto, estrutura e
stack vem da pasta `.kiro/` (usada também pelo Kiro), importada abaixo: **não
duplique aqui o que já está em `.kiro/`**; edite os arquivos de lá. Este arquivo
traz o que é específico do Claude Code: comandos, configuração, padrões de código
e regras de git.

Todo o código vive em `src/`: **rode os comandos a partir de `src/`**. **Rebranding em
andamento:** não renomeie `eucs_platform` nem identificadores herdados (ver
`REBRANDING_NOTES.md`).

## Contexto do projeto (steering)

@../.kiro/steering/product.md
@../.kiro/steering/structure.md
@../.kiro/steering/django.md
@../.kiro/steering/django-spec-template.md

> Os cabeçalhos `inclusion:` (front-matter) e a sintaxe `#[[file:...]]` dos
> arquivos de steering são recursos do Kiro. O Claude Code os ignora; trate os
> arquivos acima como sempre carregados.

## Specs

- As specs ficam em `.kiro/specs/<feature>/` (`requirements.md`, `design.md`,
  `tasks.md`). Não crie specs em outro lugar.
- Para features não-triviais, siga o template `django-spec-template.md`.
- Antes de implementar uma feature com spec, leia os três arquivos dela.
- Ao concluir uma tarefa, marque-a em `tasks.md` com `- [x]`. Não altere a
  estrutura dos arquivos.

## Comandos

Stack, ambiente (uv) e dependências: ver `django.md`.

```bash
uv sync                              # cria .venv e instala runtime + grupo dev (na raiz do repositório)
cd src

uv run manage.py runserver           # ATENÇÃO: usa settings.production por padrão (ver Configuração)
uv run manage.py migrate
uv run manage.py check
uv run manage.py makemigrations --check --dry-run   # detecta drift entre models e migrations
uv run manage.py runcrons            # executa os CRON_CLASSES (django-cron)

# Testes (test runner do Django) — profiles/tests.py e eucs_platform/tests/
uv run manage.py test                # toda a suíte
uv run manage.py test profiles       # um app

# Lint (ruff; config em [tool.ruff] no pyproject.toml — line-length=120)
uv run ruff check                    # lint (E, W, F, I, PL)
uv run ruff check --fix              # aplica correções automáticas (inclui ordenação de imports)

# Traduções (LANGUAGE_CODE = pt-br; também en, es)
./translate.sh                       # makemessages --all, utilities/clean.py e compilemessages (via uv run)
```

`pre-commit install` ativa o hook do ruff (`.pre-commit-config.yaml`); para commitar pulando o lint: `git commit --no-verify`. Não há `fabfile.py` neste repositório (o `fabric` está no grupo `dev`, mas sem uso). Não há busca Haystack/Whoosh nem fórum django-machina neste projeto — não procure por `rebuild_index` nem `machina_apps/`.

Deploy: ver `django.md` e `docs/deploy.md`. O app é WSGI (`eucs_platform/wsgi.py`) — não usar workers ASGI.

## Configuração

Settings, `local.env`, `development.py` (**se existir, use-o** em todo comando `manage.py`) e banco
PostGIS: ver `django.md`. Instalação do banco e das fixtures iniciais: `docs/install-dev.md`.

## Padrões de código

**Consistência acima de tudo.** Ao modificar código existente, siga o estilo e a nomenclatura já usados no arquivo. Não refatore código alheio "de passagem": se notar algo a melhorar, comente ao final da resposta em vez de alterar. Em conflito entre estas regras e o código existente, priorize o código existente e sinalize a inconsistência.

### Idioma, nomes e estilo

- **Código em inglês**: nomes de classes, variáveis, funções, módulos e docstrings. Mensagens voltadas ao usuário final (templates, strings traduzíveis) usam o sistema de traduções do Django (`{% trans %}`, `gettext`).
- `snake_case` para variáveis, funções, métodos, módulos, arquivos, tabelas, colunas e campos de model; `PascalCase` para classes; `UPPER_SNAKE_CASE` para constantes de módulo.
- PEP 8 com **linha até 120 caracteres** (o ruff aplica: `uv run ruff check`).
- **Aspas simples** em strings inline; **aspas duplas** em strings multilinha e em todas as docstrings (`"""..."""`). Se a string contiver aspas simples, use duplas para evitar escape.
- **Nunca** adicione o cabeçalho `# coding: utf-8` (resquício do Python 2); ao editar um arquivo que o tenha, remova-o.

### Imports

Sem `import *`. A ordem e o agrupamento (stdlib → terceiros → locais) são aplicados pelo ruff (regra `I`): rode `uv run ruff check --fix` depois de editar.

### Clean code (com bom senso, não como dogma)

- Nomes revelam intenção (`days_until_due`, não `d`). Uma função faz uma coisa: se a descrição pede "e", são duas funções.
- Funções curtas: idealmente até ~20 linhas; acima de 40, considere extrair.
- Comentários explicam o *porquê*, não o *quê*. Nada de comentário óbvio.
- DRY com moderação: duplicação é melhor que abstração errada; só extraia quando o padrão estiver claro (regra do 3).
- Prefira *early return* a `if`s profundamente aninhados. Números mágicos viram constantes (`MAX_ATTEMPTS = 3`).

### Type hints

Opcionais. Se o arquivo já usa type hints, mantenha o padrão nas funções novas dele. Ao adicionar hints a uma função, hinte **todos** os parâmetros e o retorno, nunca pela metade.

### Docstrings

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

### Estrutura de app

- **`managers.py`**: todo `QuerySet`/`Manager` customizado mora aqui (já existe em vários apps), nunca em `models.py`. Em código novo, a lógica de filtro e consulta fica nos QuerySets (ex.: `Project.objects.approved()`); as views chamam métodos do QuerySet e não montam filtros diretamente.
- **`api/`**: subpackage dedicado quando o app expõe REST. Não misture views HTML e views de API no mesmo `views.py`.
- **`tests/`**: pasta com `__init__.py` e um arquivo por módulo testado (`test_models.py`, `test_views.py`, `test_managers.py`). Existem `profiles/tests.py` e `eucs_platform/tests/`; código novo segue a convenção.
- **`apps.py`**: o settings já define `DEFAULT_AUTO_FIELD = "django.db.models.AutoField"`, então não declare `default_auto_field` no `AppConfig` de app novo. `dossiers/apps.py` e `pages/apps.py` usam `BigAutoField` por legado: não os altere.
- Não crie camadas extras (`services.py`, `selectors.py`) sem pedido explícito.

### Ao gerar código

- Antes de criar um padrão novo, procure no projeto um similar e siga-o. Se houver mais de um para o mesmo problema, **pergunte** qual é o atual e qual é legado.
- **Não introduza dependências novas** sem sinalizar explicitamente; declare-as em `pyproject.toml`/`uv.lock`.
- Inclua a docstring obrigatória em view, manager ou model novo, mesmo que simples.
- Diante de ambiguidade (idioma, estrutura, requisito não especificado, vários padrões possíveis, decisão de design não óbvia), **pergunte antes** de prosseguir com suposições silenciosas.

## Design System e UI

Ao criar ou alterar telas, templates HTML, CSS ou JavaScript, siga **`.claude/DESIGN.md`** (Bootstrap 5, fontes Poppins/Inter, Bootstrap Icons, marca Hub I3). **Não o leia em tarefas só de backend** (models, managers, migrations, serializers, lógica sem renderização). Para relatórios HTML da sessão, use a skill `make-report-hub-i3`.

## Git, commits e PRs

### Branches e PRs

Fluxo de branches (`main`, `develop`, `release_NNN`) e PR: ver "Remote git" em `django.md`.

- Antes de implementar, confira a branch atual (`git branch --show-current`). Se não houver branch para a task, pergunte se deve criá-la.
- Nunca implemente direto na `main` nem em branch de outra task.

### Migrations

- **Nunca rode `makemigrations` nem `migrate`** sem pedido explícito. Alterar um model **não** autoriza gerar ou aplicar a migration: informe que ela é necessária, diga qual app está envolvido e aguarde o pedido. `makemigrations --check --dry-run` (só leitura) continua liberado.
- Quando pedido, rode **sempre para um app** (`makemigrations <app>`, `migrate <app>`); se o app não foi informado, pergunte. Sem argumento o comando varre todos os apps.
- Não adicione nem commite arquivos de migration sem pedido. Nunca rode `migrate` em banco de produção sem confirmar.

### Commits

Formato:

```
NNN: <descrição>

- <detalhe da alteração>
- <detalhe da alteração>
```

- `NNN` vem do nome da branch (`release_27` → `27: ...`). Se a branch não tiver número e o usuário não informou um, pergunte; se ele não quiser, siga sem prefixo.
- Use a descrição dada pelo usuário; se não houver, derive-a do diff e só pergunte se a intenção não ficar clara. Nunca invente.
- Subject e linhas da descrição com **no máximo 72 caracteres**; subject no imperativo, claro e em alto nível; descrição em tópicos com as mudanças principais, sem detalhes técnicos desnecessários.
- Mostre a mensagem e **execute o commit só depois que o usuário validar**.
- **Nunca** adicione linhas `Co-Authored-By` nas mensagens de commit ou descrições de PR, nem qualquer assinatura de ferramenta (ex.: `Generated with Claude Code`). A mensagem contém só o conteúdo da task.
- Torne a branch explícita no push (`git push origin <branch>`).
