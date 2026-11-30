# Design — View `home` (página inicial)

## Visão geral
A `home` é uma view baseada em função (FBV) que executa uma consulta por tipo de conteúdo, pagina cada resultado com
`Paginator` e renderiza `home.html`. O `home.html` estende `base.html`, monta o banner (com o `searchNav` e a busca) no
bloco `splash` e as seções de resumo no bloco `list_of_items`. A busca global usa o `SearchIndex` por meio de
`home_autocomplete`.

## Arquivos
| Arquivo | Papel |
|---|---|
| `src/eucs_platform/views.py` | `home`, `all` (alias) e `home_autocomplete` |
| `src/eucs_platform/urls.py` | `path("", views.home)` dentro de `i18n_patterns`; `all/`; `home_autocomplete/` e `home_autocomplete/<index_type>/` |
| `src/templates/home.html` | Layout: metadados, banner, "Sobre", seções |
| `src/templates/_subnavbar_finder.html` | `searchNav` e formulário de busca `#searchTop` (include compartilhado) |
| `src/templates/_latest_{events,projects,resources,training_resources}.html` | Seções de resumo (cada `container-fluid` tem `id`) |
| `src/templates/_latest_organisations.html` | Partial de organizações, hoje não incluído na home |
| `src/templates/_mapa_interativo.html` | Mapa Visão (condicional) |
| `src/templates/_subnavbar.html` | Versão antiga do `searchNav`; **não é incluída em nenhum template** |
| `src/static/site/js/bootstrap-autocomplete.js` | Autocomplete do campo `#keywords` |

## Fluxo de dados
1. `get_language()` identifica o idioma da URL. O `LocaleMiddleware` redireciona `/` para `/<idioma>/`.
2. Para cada tipo, a view monta o queryset (managers `approved*`/filtros), cria um `Paginator` com 4 itens e chama
   `get_page(request.GET.get('page'))`. O mesmo `page` vale para todos.
3. Eventos: `approved_events().ongoing_events()` unido (`union(..., all=True)`) a `upcoming_events()`, ordenado por
   `-featured, start_date, end_date`.
4. Se `VISAO_USERNAME` existe, monta `visao_endpoint` e `project_topics`; senão, `None` e `[]`.
5. Se o usuário está autenticado, busca os ids de curtidas, projetos seguidos e recursos favoritados.
6. Renderiza `home.html` com `isSearchPage=True` (habilita o formulário de busca no include).
7. Para anônimos com idioma diferente do cookie, grava o cookie na resposta.

## Contexto do template
| Variável | Origem |
|---|---|
| `projects`, `resources`, `trainingResources`, `organisations`, `platforms`, `events` | páginas de 4 itens |
| `counterprojects`, `counterresources`, `countertresources`, `counterorganisations`, `counterPlatforms`, `counterUsers` | totais |
| `total` | soma de contadores (ver observações) |
| `filters` | `{'keywords': ''}` (valor inicial do campo de busca) |
| `visao_endpoint`, `compare_topics_endpoint`, `project_topics` | integração Visão |
| `project_likes`, `project_follows`, `resource_follows` | só para usuário autenticado |
| `isSearchPage` | sempre `True` |

## `searchNav` e busca (`_subnavbar_finder.html`)
- Atalhos, em ordem: Projetos (`projects`), Recursos (`resources`), Treinamento (`training_resources`),
  Organizações (`organisations`), Eventos (`events`) e Todos (`home`).
- **Plataformas e Usuários foram removidos do `searchNav`.** As rotas `platforms` e `/users/` continuam existindo.
- O destaque do atalho ativo vem de `{% active_link '<url_name>' %}`.
- O formulário `#searchTop` escolhe `action` e `data-url` por trechos do caminho (`'all'`, `'resources'`,
  `'organisations'`, `'platforms'`, `'users'`, `'events'`...). Os ramos de `platforms` e `users` permanecem, porque as
  páginas `/platforms` e `/users/` ainda usam este include.
- Na home (`/<idioma>/`), o `data-url` é `home_autocomplete` (global) e o placeholder é "Search the entire platform...".

## Impacto da alteração do `searchNav`
O include é usado por 7 templates: `home.html`, `events.html`, `projects.html`, `resources.html`,
`organisations.html`, `platforms/templates/platforms.html` e `profiles/templates/profiles/usersSearch.html`.
- As páginas de plataformas e de usuários continuam mostrando o `searchNav`, mas sem o próprio atalho destacado.
- A seção de plataformas foi removida da home (include e `_latest_platforms.html` apagados; `platforms_cards.html`
  continua em uso pela página de plataformas). Plataformas e usuários passam a ter acesso apenas por URL direta;
  usuários também pelos cartões de membros (`horizontal_card_member.html`).

## Observações (comportamentos a decidir; não alterados)
1. `total = countertresources + counterprojects + countertresources + counterorganisations` conta os recursos de
   treinamento duas vezes e não conta os recursos comuns.
2. O parâmetro `keywords` na home filtra apenas organizações.
3. O formulário de busca da home envia para `/projects`, enquanto o autocomplete é global.
4. A view ainda monta `organisations`, `platforms`, `counter_platforms` e `counterUsers`, sem uso nos templates da home.
5. `home` calcula contagens e listas de todos os tipos mesmo quando alguns blocos não são exibidos (por exemplo, o
   mapa). Há um `# TODO: Clean this` no código.
6. `_subnavbar_finder.html` usa `{% trans %}` sem `{% load i18n %}` próprio; funciona porque a tag é resolvida pelo
   ambiente dos templates que o incluem.

## Ids das seções
`home.html` e os partials `_latest_*` usam `id` em cada `div.container-fluid`: `banner`, `div-sobre`, `div-events`,
`div-projects`, `div-resources`, `div-training-resources` (e `div-organisations` no partial não incluído). Os dois
`container-fluid` de `base.html` (layout geral) não foram alterados.

## Internacionalização
Textos do `searchNav` e da busca usam `{% trans %}` (Projects, Resources, Training, Organisations, Events, All, Search...,
Advanced search). Os textos do banner e de "Sobre" estão em pt-br no próprio msgid. A remoção dos atalhos não exige
alterar os `.po`: `Platforms` e `Users` continuam em uso em outros templates.

## Riscos e decisões em aberto
- Definir onde a busca de usuários (`/users/`) deve ser alcançada, já que deixa de ter atalho.
- Decidir se a view deve parar de calcular `platforms` e `counterUsers`, agora sem uso na home.
- Corrigir ou manter as observações 1 a 3.
