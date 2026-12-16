# Design — App `resources`

## Visão geral
Segue o padrão do projeto: views em funções (FBV) para o site e views DRF em `api/`. Os formulários são `forms.Form`
(não `ModelForm`) e gravam por conta própria. Recursos e recursos de treinamento são **o mesmo model** (`Resource`),
diferenciados por `isTrainingResource`. A moderação usa `approved` (nulo = não moderado), `hidden` e `featured`. Temas,
categorias e públicos usam `utilities.AbstractTranslatedModel` (tradução genérica). Os sinais cuidam do índice de
busca e do e-mail de aprovação.

## Arquivos
| Arquivo | Papel |
|---|---|
| `views.py` (672 linhas) | views do site, funções auxiliares e o gerador de CSV |
| `urls.py` | rotas do site e `include` de `api/urls.py` |
| `forms.py` | `ResourceForm`, `TrainingResourceForm`, `ResourcePermissionForm` |
| `models.py` | `Resource`, `TrainingResource` (proxy), `Theme`, `Audience`, `Category`, `ResourceGroup`, `ResourcesGrouped`, `BookmarkedResources`, `SavedResources`, `ResourcePermission`, `Stats`, `EducationLevel`, `LearningResourceType` |
| `managers.py` | `ResourceQuerySet` (`resources`, `training_resources`, `approved`, `approved_resources`, `approved_training_resources`), `ThemeQuerySet`, `CategoryQuerySet`, `AudienceQuerySet` |
| `signals.py` / `apps.py` | e-mail de aprovação e índice de busca (conexão em `ResourcesConfig.ready`, para `Resource` e `TrainingResource`) |
| `admin.py` | `ResourceAdmin`, `TrainingResourceAdmin`, `ThemeAdmin`, `AudienceAdmin`, `CategoryAdmin`, `ResourceGroupAdmin` |
| `api/views.py`, `api/serializers.py`, `api/urls.py` | API REST |
| `templates/` e `src/templates/` | `resources.html`, `resource.html`, `resource_form.html`, cartões, e-mails em `templates/emails/{pt-br,es,en}/` |
| `fixtures/` | `categories`, `themes`, `audiences` |
| `eucs_platform/views.py` | (a view `curated` foi removida) |

## Modelo de dados
- `Resource`: criador, nome (200), URL, `keywords` e `theme` (M2M obrigatórios no formulário), `abstract` (3000),
  `category` (FK anulável), `authors`, editora, `datePublished` (inteiro, o ano), DOI, `inLanguage`, licença,
  `organisation` e `project` (M2M), 2 imagens com crédito, `isTrainingResource` (anulável, padrão `False`),
  `dateUploaded` (obrigatório, legado), `dateCreated`, `dateUpdated`, `approved` (anulável), `hidden` (anulável, **sem
  padrão**), `featured`, `totalFollowers` e `dossierobjects` (relação genérica).
- `Category.parent` forma a hierarquia de duas camadas; o formulário só aceita categorias de nível superior.
- `ResourcePermission(user, resource)` guarda cooperadores, sem convite nem aceite.
- `BookmarkedResources` (favoritos) e `Stats(resource, day, follows)`, única por recurso e dia.
- `Resource.save()`: aprova na criação se o criador é `is_staff`. `TrainingResource.save()` marca
  `isTrainingResource=True` na criação.
- Pré-requisito de ambiente: os placeholders `void_600.png` e `void_1100.png` devem existir em `MEDIA_ROOT`
  (`install-dev.md` manda copiar `docs/media/*` para `src/media/`).

## Rotas e views do site
Acesso: **L** = `login_required`, **S** = `is_staff`, **P** = regra de edição (criador, `is_staff` ou cooperador),
**—** = sem restrição. "Verif." indica o que foi **executado** (E) ou só lido no código (C).

| Rota | View | Método | Acesso | Resultado | Verif. |
|---|---|---|---|---|---|
| `resources` | `resources` | GET | — | lista de recursos comuns (16/pág.) | E (200) |
| `training_resources` | `training_resources` | GET | — | lista de treinamentos | E (200) |
| `resource/<pk>` | `resource` | GET | — (oculto/não aprovado: criador, S, cooperador) | detalhe | E |
| `training_resource/<pk>` | `training_resource` | GET | — | alias de `resource` | C |
| `clearfilters_resources` | `clearFilters` | GET | — | redireciona a `resources` | C |
| `newResource` | `newResource` | GET | L | formulário vazio | E (200) |
| `newTrainingResource` | `newTrainingResource` | GET | L | formulário vazio | E (200) |
| `editResource/<pk>` | `editResource` | GET/POST | L + P | formulário; no POST grava e redireciona | E (200 / 302) |
| `editTrainingResource/<pk>` | `editTrainingResource` | GET/POST | L + P | formulário; no POST grava e redireciona | E (200 / 302) |
| `saveResourceAjax` | `saveResourceAjax` | POST | **— (sem L, sem P)** | JSON 200/406 | C |
| `approve_resource/<pk>/<status>` | `approve_resource` | GET | L + S | aprova e vai ao admin | C |
| `setFeaturedResource/` | `setFeaturedResource` | POST | S | JSON `success` | E (200) |
| `setTrainingResource/` | `setTrainingResource` | POST | S | JSON `success` | C |
| `setHiddenResource/` | `setHiddenResource` | POST | S | JSON `{}` | C |
| `setOwnTraining` | (removida) | — | — | responde 404 (o campo `own` foi removido) | E |
| `deleteResource/<pk><isTrainingResource>` | `deleteResource` | **GET** | — (apaga só P) | exclui e redireciona | E |
| `get_sub_category/` | `get_sub_category` | GET | — | JSON com `<select>` | E |
| `bookmarkResource/` | `bookmarkResource` | POST | L | `{Followed, Resource}` | C |
| `allowUserResource/` | `allowUserResource` | POST | — (checa criador/S) | JSON `{}`; e-mail inexistente → 500 | E |
| `downloadResources` | `downloadResources` | GET | — (S vê tudo) | CSV de recursos aprovados e não ocultos; para S, todos | E |
| (sem rota) | `setTraining` | — | S | — | C |
| `curated/` | (removida) | — | — | agora responde 404 | E |

### Fluxo da listagem
`Resource.objects.filter(isTrainingResource=…)` → `applyFilters` (keywords via `SearchIndex.full_text_search_ids`,
idioma, licença, tema e categoria por texto traduzido, dossiê, `approved`) → `.distinct()` → se não é `is_staff`,
`.approved()` (`approved=True` e `hidden` diferente de `True`) → ordenação → `Paginator(…, 16)`. O `is_staff` não passa por
`.approved()`, então vê também os ocultos.

### Fluxo de gravação (`ResourceForm.save`)
`resourceID` vazio cria (`createResource`, com `dateUploaded=datetime.now()`), preenchido atualiza e desoculta →
`category` → imagens (`setImages`: 2 recortes, a segunda com largura final 1100) → M2M (`theme`, `organisation`,
`project`, `keywords`, `authors`) → listas curadas (só `is_staff`). Os campos de treinamento não são gravados.

## Sinais
| Sinal | Função | Efeito |
|---|---|---|
| `pre_save` Resource e TrainingResource | `notify_approved_resource` | e-mail ao criador e à equipe quando `approved` passa a verdadeiro |
| `post_save` | `add_search_index` | grava no `SearchIndex` se aprovado (tipo `resource` ou `training`), com `is_public=False` quando oculto; se não aprovado, remove |
| `post_delete` | `delete_search_index` | remove do `SearchIndex` |

## API REST (`api/urls.py`)
| Rota | View | Acesso |
|---|---|---|
| `GET, POST /api/resources/` | `ResourceList` | autenticado (padrão do DRF) |
| `GET, PUT, PATCH, DELETE /api/resources/<pk>` | `ResourceDetail` | GET aberto; escrita só criador, S ou cooperador |
| `GET, POST /api/training_resources/` | `TrainingResourceList` | autenticado |
| `GET, PUT, PATCH, DELETE /api/training_resources/<pk>` | `TrainingResourceDetail` | igual ao acima |
| `PUT /api/resources/<pk>/hidden`, `PUT /api/training_resources/<pk>/hidden` | `hidden_resource` | `is_staff` |
| `/api/resources/theme/`, `/api/resources/category/` | `ThemeViewSet`, `CategoryViewSet` (`ModelViewSet`) | leitura aberta; qualquer escrita (POST, PUT, PATCH e DELETE) só S |
| (sem rota) | `AudienceViewSet` | — |

Serializers: `ResourceSerializer` e `TrainingResourceSerializer` (leitura), `ResourceSerializerCreateUpdate` e
`TrainingResourceSerializerCreateUpdate` (criação e atualização; `featured` só é gravado para `is_staff`, pelo `StaffOnlyFeaturedMixin`).

## Observações
Cada item foi verificado **por execução** (E, rodando a view em uma transação desfeita com usuários temporários, e com
os placeholders de imagem em um `MEDIA_ROOT` temporário) ou **pela leitura do código** (C). A coluna **Status** diz se
o defeito continua aberto. Os números não são reaproveitados; `tasks.md` usa os mesmos.

### Segurança e autorização
| # | Observação | Verif. | Status |
|---|---|---|---|
| O1 | `PATCH /api/resources/theme/<id>/` e `/category/<id>/` sem login alterava o registro (200). `AdminPermissionsClass` só protegia `DELETE`, `PUT` e `POST` | E | **Resolvido**: a classe libera só `SAFE_METHODS`; qualquer outro método exige `is_staff`. `PATCH` anônimo → 401, usuário comum → 403, staff → 200 |
| O2 | `downloadResources` era público e exportava **todos** os recursos, incluindo não aprovados e ocultos | E | **Resolvido**: quem não é `is_staff` recebe só `approved=True` e `hidden` diferente de `True`; `is_staff` continua recebendo tudo |
| O3 | `GET /api/resources/<pk>` e `/api/training_resources/<pk>` eram abertos a anônimos, sem filtro de aprovação ou ocultação (200 para recurso não aprovado); as duas rotas servem os dois tipos | E | **Resolvido**: o `GET` usa `can_view_resource`, a mesma regra da página de detalhe; quem não pode ver recebe 404. As duas rotas ainda servem os dois tipos |
| O4 | `approvedCheck=Off` em `GET /api/resources/` listava os não aprovados para qualquer autenticado (a lista de treinamentos usava o mesmo código) | E | **Resolvido**: o parâmetro só vale para `is_staff`; para os demais é ignorado |
| O5 | Usuário comum criava e editava recursos pela API com `featured=true` (`approved` já era ignorado). O campo `own`, que também era gravável no treinamento, foi removido | E | **Resolvido**: `StaffOnlyFeaturedMixin` descarta `featured` quando o usuário não é `is_staff`; os 6 pontos de criação e atualização passam o `request` no contexto |
| O6 | `saveResourceAjax` não tem `login_required` e, com `resourceID`, não verifica a regra de edição; o código traz "TODO: Verificar se ainda está sendo utilizado" | C | Aberto |
| O7 | `deleteResource` apaga em requisição GET (criador excluiu com um GET; outro usuário não) | E | Aberto |
| O8 | `PUT …/hidden` com JSON `{"value": false}` **oculta** o recurso (`hidden` fica `True`), porque `setResourceHidden` compara com textos | E | Aberto |
| O9 | A página `curated` listava os recursos dos grupos sem filtrar aprovação nem ocultação | C | **Resolvido**: a página foi removida |

### Funcionalidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O10 | `newTrainingResource` e `editTrainingResource` respondiam 500: `TrainingResourceForm.__init__` acessava `fields['description_citizen_science_aspects']` (campo removido; `KeyError`) | E | **Resolvido**: o trecho foi removido; as duas páginas respondem 200 e a edição de um treinamento grava (302) |
| O11 | `hidden` só valia no detalhe. Um recurso aprovado e oculto continuava na lista pública, na home, no `SearchIndex` (busca e autocomplete) e na API | E | **Resolvido**: `ResourceQuerySet.approved()` passou a excluir `hidden=True` (vale para lista, home, sitemap, digest, CSV e API) e o índice grava `is_public=False` para ocultos |
| O12 | `orderby=featured` filtra só os destacados (há um comentário "Qual é a lógica aqui ?") | C | Aberto |
| O13 | `allowUserResource` responde 500 com e-mail inexistente e nenhuma tela a chama (o formulário de permissões não é renderizado) | E/C | Aberto |
| O14 | `setOwnTraining` gravava texto cru em `own` (valor inválido → 500). `setTraining` não tem rota | E/C | **Parcialmente resolvido**: `own` e `setOwnTraining` foram removidos; falta decidir o destino de `setTraining` (view sem rota) |
| O15 | `time_required` e `conditions_of_access` do formulário não são gravados | C | Aberto |
| O16 | `Audience.objects.translated()` levanta `FieldError`: `AudienceQuerySet.default_field='text'`, mas o campo é `audience` | E | Aberto |
| O17 | `get_sub_category` com `category` não numérico → 500; o texto da categoria entra no HTML sem escape | E | Aberto |
| O18 | `resource()` consulta todos os usuários (`getOtherUsers`) e os cooperadores a cada visita, para um formulário que não é renderizado (o HTML não contém essa lista) | E/C | Aberto |
| O19 | API: o nome de rota `hide_resource` está duplicado; há rotas comentadas; `AudienceViewSet` não tem rota | C | Aberto |
| O20 | `ResourceSerializerCreateUpdate.update` faz `instance.authors = None`, atribuição direta a M2M que levanta `TypeError` | C | Aberto |
| O21 | Reprovar um recurso não envia e-mail (o sinal só trata aprovação) | C | Aberto |

### Qualidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O22 | Sem os placeholders `void_*.png` em `MEDIA_ROOT`, as páginas de lista, detalhe e formulário respondem 500 (`InvalidImageFormatError`) | E | Aberto |
| O23 | A rota `deleteResource/<int:pk><int:isTrainingResource>` cola dois inteiros; só funciona porque o último dígito vira o tipo | E | Aberto |
| O24 | Sem uso: `EducationLevel`, `LearningResourceType` e os campos `educationLevel`, `learningResourceType`, `timeRequired`, `conditionsOfAccess`; `SavedResources` é legado (TODO "copy SavedResources table to Bookmarked resources") | C | Aberto |
| O25 | `datetime.now()` sem fuso em `createResource` e na API (`RuntimeWarning` com `USE_TZ`) | E | Aberto |
| O26 | `hidden` e `isTrainingResource` são `BooleanField` anuláveis; `hidden` nasce `None` | E | Aberto |
| O27 | O app não tem testes | E | Aberto |
| O28 | Fora do app: `profiles.views.resources` (`/users/me/resources`) chama `Resource.objects.approved().values_list('resource_id')`, e `Resource` não tem esse campo: `FieldError` (500) para qualquer usuário logado. Já existia antes da mudança do item 4 | E | Aberto |
| O29 | `PATCH` sem o campo `keywords` responde 500 (`KeyError: 'keywords'` em `update_keywords`), embora a atualização seja parcial. Vale para recursos e treinamentos | E | Aberto |

### Resumo
Abertos: 21 (O6 a O8, O12 a O29). Resolvidos: 8 (O1, O2, O3, O4, O5, O9, O10 e O11).

## Decisões tomadas nas correções
- `featured` na API (O5): o valor de quem não é `is_staff` é **ignorado** em vez de recusado, como acontece com `approved`
  (que nem consta nos campos). Assim clientes existentes que enviam `featured` não passam a receber erro. A regra é um
  mixin único usado pelos dois serializers de criação e atualização, e falha de forma segura (sem `request` no contexto,
  descarta o valor).
- `hidden` (O11): um recurso oculto some das superfícies públicas (lista, home, sitemap, digest, CSV, API de listagem,
  busca e autocomplete). O `is_staff` continua vendo na lista e achando na busca (`SearchIndex.is_public=False`, o mesmo
  campo que eventos e organizações usam). O detalhe não mudou: redireciona visitantes e abre para criador, cooperador e
  `is_staff`. A regra fica em um só lugar, `ResourceQuerySet.approved()`.
- **Reindexação em produção:** o índice só muda quando o recurso é salvo. Recursos que já estavam ocultos antes do deploy
  continuam com `is_public=True` até serem salvos de novo; é preciso corrigi-los uma vez (ver `tasks.md`, item 4).
- `downloadResources`: `is_staff` continua exportando tudo, como na listagem do site. Os demais recebem só o que é
  aprovado e não oculto (`exclude(hidden=True)`, para tratar também o `hidden` nulo).
- `AdminPermissionsClass`: a regra passou de uma lista de métodos protegidos para uma lista de métodos **seguros**
  (`SAFE_METHODS`), então métodos novos ficam protegidos por padrão. Vale também para `hidden_resource` e para o
  `AudienceViewSet` (que não tem rota).

## Riscos e decisões em aberto
- Decidir se `saveResourceAjax` ainda é usado (o TODO do código pergunta isso) e se pode ser removido.
- Decidir se a exclusão por GET vira POST com CSRF.
- Decidir o destino do suporte a treinamento: corrigir o formulário (O10) ou remover os campos legados.
