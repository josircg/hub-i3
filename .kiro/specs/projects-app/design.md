# Design — App `projects`

## Visão geral
O app segue o padrão do projeto: views em funções (FBV) para o site e views DRF (`APIView`/`ViewSet`) em `api/`.
Formulários são `forms.Form` (não `ModelForm`) e gravam por conta própria. O estado de moderação fica em
`approved`/`hidden`/`featured`. A tradução do conteúdo usa `TranslatedProject` (descrição) e o framework genérico
`utilities.AbstractTranslatedModel` (`Status` e `Topic`). Os sinais cuidam do índice de busca e dos e-mails.

## Arquivos
| Arquivo | Papel |
|---|---|
| `views.py` | 24 views do site, funções de permissão e auxiliares |
| `urls.py` | rotas do site e `include` de `api/urls.py` |
| `forms.py` | `ProjectForm`, `ProjectTranslationForm`, `InviteProjectForm`, `ProjectGeographicLocationForm` |
| `models.py` | `Project`, `Status`, `Topic`, `FundingBody`, `TranslatedProject`, `FollowedProjects`, `Likes`, `Stats`, `ProjectPermission`, `ProjectStatsReport` (proxy), `CustomField` |
| `managers.py` | `ProjectQuerySet` (`approved`, `translated`, `by_user`, `countries_with_content`), `ProjectPermissionQuerySet`, `TopicQuerySet`, `StatusQuerySet` |
| `signals.py` / `apps.py` | notificações e índice de busca (conexão em `ProjectsConfig.ready`) |
| `admin.py` | `ProjectA`, `TopicAdmin`, `StatusAdmin`, `FundingBodyAdmin`, `ProjectStatsReportAdmin` |
| `api/views.py`, `api/serializers.py`, `api/urls.py` | API REST |
| `cron.py` | `UpdateVisaoCronJob` (a cada 5 minutos) |
| `management/commands/populate_visao.py` | sincronização com o Visão |
| `templatetags/project_tags.py` | tags de template |
| `templates/` e `src/templates/` | páginas (`projects.html`, `project.html`, `project_form.html`, `translation_form.html`, `projects/projectpermission_list.html`), cartões e e-mails em `templates/emails/{pt-br,es,en}/` |
| `fixtures/` | `topics`, `status`, `geographicextend`, `difficultylevel`, `hastag` |

## Modelo de dados
- `Project`: criador, nome, URL, descrição (3000), `status` (FK `Status`), `keywords`/`topic`/`fundingBody`/
  `organisation` (M2M), `mainOrganisation` (FK, `PROTECT`), localização (`MultiPolygonField`, latitude e longitude
  com 6 casas, `country`, `geoExtend`), `language`, três imagens com crédito, `approved` (nulo = não moderado),
  `hidden`, `featured`, `translatedProject` (M2M), `editors` (M2M, sem uso nas views), contadores
  (`totalAccesses`, `totalLikes`, `totalFollowers`, `firstAccess`) e `dossierobjects` (relação genérica).
- `ProjectPermission(user, project, accepted)` guarda editores e convites; `ActivationTask` guarda convites a e-mails
  não cadastrados (`task_module='projects.views'`, `task_name='project_invitation'`).
- `Stats(project, day, accesses, likes, follows)`, única por projeto e dia.
- `Project.save()`: aprova na criação se o criador é `is_staff`; se aprovado e com coordenadas e `VISAO_USERNAME`,
  marca os tópicos como `updated=False`. `Project.delete()` tenta remover do Visão.
- Observação de estilo: `models.py` importa `gettext` (não `gettext_lazy`) como `_`.

## Rotas e views do site
Convenção de acesso: **L** = `login_required`, **S** = `is_staff`, **SU** = superusuário, **P** = regra de edição do
projeto, **—** = sem restrição. Coluna "Verif." indica o que foi **executado** (E) ou apenas lido no código (C).

| Rota | View | Método | Acesso | Resultado | Verif. |
|---|---|---|---|---|---|
| `newProject` | `newProject` | GET | L (`/login`) | formulário vazio | C |
| `editProject/<pk>` | `editProject` | GET | L + P (senão redireciona) | formulário preenchido | C |
| `saveProjectAjax` | `saveProjectAjax` | POST | L, **sem P** | JSON 200/406/500 | C |
| `projects` | `projects` | GET | — | lista paginada (16) | E (200) |
| `projects_stats` | `projects_stats` | GET | — | devolve `None` → 500 | E |
| `getProjectTranslation/` | `getProjectTranslation` | POST | L | tradução em JSON ou 404 | C |
| `submitProjectTranslation/` | `submitProjectTranslation` | POST | **—** | 200/406; anônimo → 500 | E |
| `project/<pk>` | `project` | GET | — | detalhe; conta acessos | E (302 p/ não aprovado) |
| `approve_project/<pk>/<status>` | `approve_project` | GET | L + S | aprova e vai ao admin | C |
| `deleteProject/<pk>` | `deleteProject` | GET | SU (senão 403) | exclui e redireciona | E (403 anônimo) |
| `translateProject/<pk>` | `translateProject` | GET | L | formulário de tradução | C |
| `clearfilters/` | `clearFilters` | GET | — | redireciona a `projects` | C |
| `setHidden/` | `setHidden` | POST | S | JSON `{}` | E (200) |
| `setFeatured/` | `setFeatured` | POST | S | **500** | E |
| `setFollowedProject/` | `setFollowedProject` | POST | L | `{Followed, Project}` | C |
| `allowUser/` | `allowUser` | POST | **—** (checa criador/S) | JSON `{}`; e-mail inexistente → 500 | E |
| `downloadProjects` | `downloadProjects` | GET | — | CSV | E (200) |
| `project_invite/` | `project_invite` | POST | L + P (senão 403) | JSON 200/406/503 | C |
| `project_invitation/<project_id>/` | `project_invitation` | GET | L | aceita convite e redireciona | C |
| `project_permissions/<project_id>/` | `project_permission_list` | GET | L, **sem P** | lista de editores | E (200) |
| `delete_project_permission/<permission_id>/` | `delete_project_permission` | POST/GET | L + P | JSON | C |
| `delete_non_registered_user_invitation/<task_id>/` | `delete_non_registered_user_invitation` | POST/GET | L + P | JSON | C |
| `like_project_ajax/` | `like_project_ajax` | POST | L | `{Liked, Project}` | C |
| `generate_project_stats_ajax` | `generate_project_stats_ajax` | POST | **—** | estatísticas em JSON | E (200) |

As funções `has_permission_to_edit_project` (retorna booleano) e `check_permission_to_edit_project` (lança
`PermissionDenied`) implementam a regra de edição.

### Fluxo de `projects` (filtros)
`Project.objects.translated()` → `applyFilters` (keywords via `SearchIndex.full_text_search_ids`, topic/status por
texto traduzido, country, dossier, approved) → `.distinct()` → `hidden=False` → ordenação → `Paginator(…, 16)`.
`applyFilters` é a única função que decide visibilidade: sem `is_staff`, só `approved=True`.

### Fluxo de `saveProjectAjax`
Copia o `POST` → `update_keywords_dict` (cria palavras-chave novas) → `updateFundingBody` (cria órgãos novos) →
`ProjectForm.is_valid()` (inclui geocodificação reversa) → `crop_and_save` das 3 imagens →
`ProjectForm.save()` (cria ou atualiza pelo `projectID`) → e-mails (só na criação) → JSON com `redirect_to`.

### Fluxo de convite de editor
`project_invite` → `InviteProjectForm.clean` (e-mail, não é o próprio usuário, não é o criador, não aceitou ainda) →
em transação: `form.save()` (cria `ProjectPermission` pendente **ou** `ActivationTask`) + e-mail → log. Aceite em
`project_invitation`. No signup, a `ActivationTask` cria a permissão já aceita.

## Sinais
| Sinal | Função | Efeito |
|---|---|---|
| `pre_save` Project | `notify_approved_project` | e-mail de aprovado ou reprovado ao criador e à equipe |
| `post_save` Project | `add_search_index` | grava ou remove do `SearchIndex` |
| `post_delete` Project | `delete_search_index` | remove do `SearchIndex` |
| `m2m_changed` `translatedProject` | `notify_new_translation` | e-mail à equipe (`EMAIL_CIVIS`) |
| (nenhum) | `notify_removed_from_project` | **não conectado** |

## API REST (`api/urls.py`)
| Rota | View | Acesso |
|---|---|---|
| `GET /api/projects/` | `ProjectList` | autenticado (padrão do DRF) |
| `GET, PATCH /api/project/<pk>` | `ProjectDetail` | GET aberto; PATCH só quem pode editar |
| `POST /api/projectCreate/` | `ProjectCreate` | usuário ativo |
| `POST /api/projectTranslate/<pk>` | `ProjectTranslate` | usuário ativo |
| `GET /api/projects/topic/`, `GET /api/projects/status/` | `TopicViewSet`, `StatusViewSet` | aberto (somente leitura) |
| (sem rota) | `approved_project`, `hidden_project`, `set_featured_project`, `follow_project` | — |

Serializers: `ProjectSerializer` (leitura, `fields='__all__'`), `ProjectSerializerCreateUpdate` (criação e
atualização), `ProjectTranslateSerializer` e `ProjectTranslateCreateSerializer`.

## Integração Visão
`Project.save()` apenas marca `Topic.updated=False`. O cron a cada 5 minutos executa `populate_visao --update`, que
cria ou atualiza o dataset de cada tópico pendente e a camada geral (`VISAO_LAYER`), gravando `external_url`.
`Project.delete()` remove o projeto do Visão na hora. Configuração em `VISAO_*` (`local.env`).

## Observações
Cada item foi verificado **por execução** (E, rodando a view em uma transação desfeita, com usuários temporários) ou
**pela leitura do código** (C). A coluna **Status** diz se o defeito continua aberto. Os números não são reaproveitados:
`tasks.md` usa os mesmos.

### Segurança e autorização
| # | Observação | Verif. | Status |
|---|---|---|---|
| O1 | `saveProjectAjax` não verifica a regra de edição quando recebe `projectID`: qualquer usuário logado pode alterar qualquer projeto. A checagem existe só em `editProject` | C | Aberto |
| O2 | `GET /api/project/<pk>` devolve o projeto sem filtrar aprovação ou ocultação e sem exigir login (200 para projeto não aprovado) | E | Aberto |
| O3 | `project_permissions` lista editores e convites para qualquer usuário logado, sem checar a regra de edição (200 para usuário sem relação com o projeto) | E | Aberto |
| O4 | `test_visao` era pública e devolvia o texto da exceção na falha | E | **Resolvido**: view e rota removidas; o teste de autenticação fica em `populate_visao --auth` |
| O5 | `generate_project_stats_ajax` é pública (200 para anônimo) | E | Aberto |
| O6 | `allowUser` não tem `login_required`; com e-mail inexistente responde 500 (`DoesNotExist`) | E | Aberto |
| O7 | `submitProjectTranslation` não exige login (anônimo → 500). Nem essa view nem `ProjectTranslate` (API) checam a regra de edição | E/C | Aberto |

### Funcionalidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O8 | `setFeatured` responde 500: `@staff_member_required` decora a função auxiliar `setProjectFeatured(id, featured)`, que recebe um id no lugar de `request` | E | Aberto |
| O9 | `projects_stats` devolve `None` (500) | E | Aberto |
| O10 | `project()`: a condição `not perm and not approved or hidden` redireciona projetos ocultos até para editores e `is_staff` | C | Aberto |
| O11 | `downloadProjects` montava `https://%s/project/%s` com `DOMAIN`, que já traz o esquema: saía `https://https://…` | E | **Resolvido**: o link usa `DOMAIN` direto (`http://localhost:8000/project/2` no ambiente local) |
| O12 | `ActivationTask.update_or_create(email=…)` guarda um convite por e-mail: convidar o mesmo e-mail para outro projeto sobrescreve o primeiro convite | C | Aberto |
| O13 | `notify_removed_from_project` não está conectado: o editor removido não recebe e-mail | C | Aberto |
| O14 | `ProjectForm.createProject` não grava `fundingProgram` (só `updateFields` grava) | C | Aberto |
| O15 | `ProjectSerializerCreateUpdate` ignora `fundingBody`: o campo não está em `Meta.fields` | C | Aberto |
| O16 | Quatro views da API sem rota (`approved_project`, `hidden_project`, `set_featured_project`, `follow_project`) | C | Aberto |

### Qualidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O17 | A geocodificação reversa (Nominatim) roda dentro de `ProjectForm.clean()` com `timeout=None`: bloqueia o worker se o serviço travar | C | Aberto |
| O18 | `project_permission_list` pagina querysets sem ordenação (`UnorderedObjectListWarning`) | E | Aberto |
| O19 | `print()` de depuração em `ProjectTranslate.post` e em `ProjectSerializerCreateUpdate.save` | C | Aberto |
| O20 | Código sem uso: `Buffer`, `iter_items` (e `get_headers` e `get_data`, que só `iter_items` chama), `getOtherUsers`, `preFilteredProjects`, o campo `editors` e o model `CustomField` | C | Aberto |
| O21 | `models.py` usa `gettext` em vez de `gettext_lazy`; hoje as migrations saem em inglês, mas os `verbose_name` são fixados no idioma ativo no import | C | Aberto |
| O22 | O app não tem testes | E | Aberto |

### Resumo
Abertos: 20 (O1 a O3, O5 a O10, O12 a O22). Resolvidos: 2 (O4, O11).

### Lição da remoção de `test_visao`
Remover uma view exige remover a rota em `urls.py` e os imports que ficaram sem uso. Depois da remoção só da função,
`manage.py check` falhou com `AttributeError` ao carregar as URLs, e o `ruff` acusaria o import `visao` sem uso em
`views.py`. Depois de qualquer remoção, rode `uv run manage.py check` e `uv run ruff check`.

## Riscos e decisões em aberto
- Definir se as correções de segurança (O1 a O7) entram antes de novas funcionalidades.
- Decidir o destino das views sem rota na API e do código sem uso.
- Decidir se `ProjectDetail` (GET) deve respeitar aprovação e ocultação como a listagem.
