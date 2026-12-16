# Requisitos — App `resources`

## Contexto

O app `resources` (`src/resources`) cadastra e divulga **recursos** (publicações e materiais) e **recursos de
treinamento**. Os dois tipos são o mesmo model, `Resource`, separados pela flag `isTrainingResource`; o proxy
`TrainingResource` existe para o admin e para os sinais. O app tem listagem com filtros, detalhe, cadastro e edição,
moderação, favoritos, editores colaboradores, grupos curados, exportação em CSV, API REST e admin.

Este documento descreve **o que o app faz hoje**, derivado do código (`views.py`, `forms.py`, `models.py`,
`managers.py`, `signals.py`, `admin.py`, `api/`) e de execuções de verificação. Os itens marcados **(observação)**
descrevem comportamentos que parecem não intencionais, com a evidência em `design.md` (seção "Observações"). Eles
**não** são requisitos a manter.

**Atores:** visitante anônimo, usuário autenticado, criador do recurso, editor (cooperador, via `ResourcePermission`),
usuário `is_staff` (moderador), superusuário.

**Regra de edição** (repetida nas views e na API): pode editar ou excluir o recurso o seu criador, qualquer usuário
`is_staff` ou um cooperador cadastrado em `ResourcePermission`. Diferente de `projects`, **não há convite**: os
cooperadores são gravados diretamente.

**Diferenças em relação a `projects`:** não há contagem de acessos, curtidas nem tradução da descrição por recurso; o
estado "oculto" (`hidden`) é só uma flag.

## User Stories

### Requisito 1 — Listagem e filtros (`resources`, `training_resources`, `clearFilters`)
**User Story:** Como visitante, quero listar e filtrar recursos e recursos de treinamento, para encontrar o material
que preciso.

#### Critérios de Aceitação (EARS)
1. QUANDO o visitante acessa `/resources` O SISTEMA DEVE listar apenas recursos comuns, e QUANDO acessa
   `/training_resources` DEVE listar apenas recursos de treinamento, 16 por página (`page`).
2. ENQUANTO o usuário não é `is_staff` O SISTEMA DEVE listar só recursos com `approved=True` e que não estejam ocultos.
3. SE o usuário é `is_staff` ENTÃO O SISTEMA DEVE listar também os não aprovados quando informa `approved` com o valor
   `approved`, `notApproved` ou `notYetModerated`; sem o parâmetro, lista os aprovados.
4. O SISTEMA NÃO DEVE listar para visitantes e usuários comuns os recursos com `hidden=True`; o `is_staff` continua vendo
   esses recursos na listagem, para poder encontrá-los e desocultá-los.
5. QUANDO `keywords` é informado O SISTEMA DEVE filtrar pelo `SearchIndex` do tipo `resource` ou `training`.
6. QUANDO `inLanguage`, `license`, `theme`, `category` ou `dossier` são informados O SISTEMA DEVE filtrar por eles;
   `theme` e `category` comparam o **texto traduzido** no idioma ativo, e `license` usa busca parcial.
7. QUANDO `orderby` contém `name` O SISTEMA DEVE ordenar por nome; nos demais casos, por `-dateUpdated`.
8. **(observação)** `orderby=featured` **filtra** apenas os destacados, em vez de ordenar (há um comentário
   "Qual é a lógica aqui ?" no código).
9. O SISTEMA DEVE informar os idiomas com conteúdo (`languagesWithContent`) e, ao usuário autenticado, os recursos que
   ele favoritou.
10. SE a consulta falha com `ProgrammingError` ENTÃO O SISTEMA DEVE exibir a lista vazia com contador 0.
11. QUANDO o visitante acessa `/clearfilters_resources` O SISTEMA DEVE redirecioná-lo para `/resources`.

### Requisito 2 — Detalhe (`resource`, `training_resource`)
**User Story:** Como visitante, quero ver os dados de um recurso, para decidir se ele me serve.

#### Critérios de Aceitação (EARS)
1. A rota `training_resource/<pk>` DEVE executar a mesma view `resource` (os dois tipos usam o mesmo model).
2. SE o recurso não está aprovado OU está oculto E o usuário é anônimo, ou não é o criador, nem `is_staff`, nem
   cooperador ENTÃO O SISTEMA DEVE redirecioná-lo para `/resources`. Criador, `is_staff` e cooperadores VEEM o recurso.
3. O SISTEMA DEVE informar se o usuário autenticado favoritou o recurso e quais são os cooperadores.
4. O SISTEMA NÃO DEVE contar acessos do recurso: o model só guarda `totalFollowers` e estatísticas diárias de favoritos.
5. Para um recurso inexistente O SISTEMA DEVE responder 404.

### Requisito 3 — Cadastro e edição (`newResource`, `newTrainingResource`, `editResource`, `editTrainingResource`, `saveResourceAjax`)
**User Story:** Como usuário autenticado, quero cadastrar e editar recursos, para divulgá-los na plataforma.

#### Critérios de Aceitação (EARS)
1. SE o usuário não está autenticado ENTÃO O SISTEMA DEVE redirecioná-lo ao login nas páginas de cadastro e edição.
2. QUANDO o usuário abre a página de edição e não é criador, `is_staff` nem cooperador O SISTEMA DEVE redirecioná-lo
   para a listagem do tipo correspondente.
3. QUANDO o formulário é enviado O SISTEMA DEVE validar: nome (até 200 caracteres), URL, palavras-chave (obrigatórias),
   descrição (`abstract`, até 3000), categoria de nível superior, temas e idioma (obrigatórios); e aceitar autores,
   DOI, ano, licença, editora, organizações aprovadas, projetos aprovados e até 2 imagens com recorte.
4. QUANDO um recurso é criado O SISTEMA DEVE gravar o usuário como criador e `dateUploaded` com a data atual; SE o
   criador é `is_staff` ENTÃO O SISTEMA DEVE aprová-lo automaticamente (`Resource.save`), senão `approved` fica nulo.
5. QUANDO um recurso existente é salvo O SISTEMA DEVE desocultá-lo (`hidden=False`).
6. QUANDO o usuário `is_staff` salva O SISTEMA DEVE gravar as listas curadas escolhidas (`curatedList`); usuários comuns
   não alteram os grupos.
7. QUANDO um recurso novo é criado por `saveResourceAjax` O SISTEMA DEVE enviar e-mail de confirmação ao autor e de
   notificação à equipe (`EMAIL_CONTACT`); QUANDO é atualizado DEVE exibir a mensagem de sucesso.
8. SE o formulário traz `_save_and_indicate` ENTÃO O SISTEMA DEVE redirecionar para a seleção de dossiê.
9. SE o formulário é inválido ENTÃO O SISTEMA DEVE responder 406 com os erros (`saveResourceAjax`).
10. As páginas `newTrainingResource` e `editTrainingResource` DEVEM abrir e gravar com o `TrainingResourceForm`, que
    reaproveita o `ResourceForm` e só troca rótulos e textos de ajuda para treinamento.
11. **(observação)** `saveResourceAjax` não tem `login_required` e não verifica a regra de edição quando recebe
    `resourceID`. O código tem o comentário "TODO: Verificar se ainda está sendo utilizado".
12. **(observação)** Os campos de treinamento do formulário (`time_required`, `conditions_of_access`) não são gravados.

### Requisito 4 — Moderação (`approve_resource`, `setFeaturedResource`, `setHiddenResource`, `setTrainingResource`)
**User Story:** Como moderador, quero aprovar, destacar, ocultar e reclassificar recursos, para controlar o catálogo.

#### Critérios de Aceitação (EARS)
1. QUANDO um `is_staff` acessa `approve_resource/<pk>/<status>` O SISTEMA DEVE gravar `approved` (1 = aprovado, outro
   valor = reprovado), registrar o log e redirecionar para a lista do admin do tipo correspondente; para quem não é
   `is_staff`, DEVE exibir "Only staff can approve object" e redirecionar para a listagem.
2. QUANDO `approved` muda para aprovado O SISTEMA DEVE enviar e-mail ao criador e aos endereços de
   `EMAIL_RECIPIENT_LIST`, no idioma do perfil do criador. O sistema NÃO envia e-mail quando o recurso é reprovado.
3. QUANDO um `is_staff` envia `setFeaturedResource` com `resourceId` e `featured=true` O SISTEMA DEVE destacar o
   recurso; qualquer outro valor remove o destaque.
4. QUANDO um `is_staff` envia `setHiddenResource` com `resource_id` e `hidden` O SISTEMA DEVE gravar `hidden` (`False`,
   `false` e `0` desocultam; qualquer outro valor oculta).
5. QUANDO um `is_staff` envia `setTrainingResource` com `isTraining=true` O SISTEMA DEVE marcar o recurso como de
   treinamento; qualquer outro valor o devolve a recurso comum. O admin também oferece essa troca (`migrate_resource`).
6. O SISTEMA NÃO DEVE ter o atributo `own` nem a rota `setOwnTraining`: o campo, a view e a rota foram removidos
   (migration `resources/0004_remove_resource_own`).
7. A moderação também pode ser feita no admin (`ResourceAdmin` e `TrainingResourceAdmin`).

### Requisito 5 — Exclusão (`deleteResource`)
**User Story:** Como criador, quero excluir meu recurso, para retirá-lo da plataforma.

#### Critérios de Aceitação (EARS)
1. QUANDO o criador, um `is_staff` ou um cooperador acessa `deleteResource` O SISTEMA DEVE excluir o recurso e
   redirecionar para a listagem do tipo informado.
2. SE o usuário não tem essa condição ENTÃO O SISTEMA NÃO DEVE excluir o recurso, e redireciona do mesmo modo.
3. QUANDO um recurso é excluído O SISTEMA DEVE remover o registro dele do `SearchIndex`.
4. **(observação)** A exclusão acontece em uma requisição **GET**, e a rota concatena dois inteiros
   (`deleteResource/<int:pk><int:isTrainingResource>`, por exemplo `/deleteResource/121` = recurso 12, tipo 1).

### Requisito 6 — Favoritos (`bookmarkResource`)
**User Story:** Como usuário autenticado, quero favoritar recursos, para encontrá-los depois.

#### Critérios de Aceitação (EARS)
1. QUANDO o usuário envia POST em `bookmarkResource` O SISTEMA DEVE alternar o favorito (`BookmarkedResources`),
   ajustar `totalFollowers` e o contador diário `Stats.follows`, e devolver `{Followed, Resource}`.
2. QUANDO o usuário favorita um recurso O SISTEMA DEVE enviar e-mail ao criador e aos endereços de
   `EMAIL_RECIPIENT_LIST`, no idioma do perfil do criador; a falha do e-mail é registrada e não desfaz o favorito.
3. A view DEVE exigir login e executar em transação, e a contagem DEVE usar `F()` sem alterar `dateUpdated`.

### Requisito 7 — Cooperadores (`allowUserResource`)
**User Story:** Como criador, quero indicar quem pode editar meu recurso, para dividir a manutenção.

#### Critérios de Aceitação (EARS)
1. QUANDO o criador ou um `is_staff` envia `allowUserResource` com uma lista de e-mails O SISTEMA DEVE substituir todas
   as permissões do recurso por essa lista; para outros usuários, redireciona para a listagem.
2. **(observação)** A view não exige login e responde 500 se um e-mail não existe. A página de detalhe não renderiza o
   formulário de permissões, e nenhuma tela chama essa rota.

### Requisito 8 — Subcategorias (`get_sub_category`)
**User Story:** Como usuário que cadastra um recurso, quero ver as subcategorias da categoria escolhida, para
classificá-lo melhor.

#### Critérios de Aceitação (EARS)
1. QUANDO `category` é informado O SISTEMA DEVE devolver em JSON um `<select id="id_subcategory">` com as subcategorias
   (filhas pela chave `parent`); sem subcategorias ou sem `category`, devolve o `<select>` desabilitado.
2. **(observação)** A rota é pública; `category` não numérico causa erro 500; o texto da categoria entra no HTML sem
   escape.

### Requisito 9 — Exportação em CSV (`downloadResources`)
**User Story:** Como integrador, quero baixar os recursos, para analisá-los fora da plataforma.

#### Critérios de Aceitação (EARS)
1. QUANDO qualquer visitante acessa `downloadResources` O SISTEMA DEVE responder um CSV `resources.csv` em streaming, com as
   colunas `id, name, abstract, keywords, inLanguage, category, url, license, authors, publisher, datePublished, theme,
   resourceDOI`.
2. ENQUANTO o usuário não é `is_staff` O SISTEMA DEVE exportar só recursos aprovados e não ocultos; para `is_staff`, DEVE
   exportar todos. O mesmo critério (`ResourceQuerySet.approved()`) vale para a home, o sitemap e o digest.

### Requisito 10 — Grupos curados
**User Story:** Como moderador, quero agrupar recursos em listas curadas, para destacar seleções temáticas.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE manter `ResourceGroup` (nome e descrição) e `ResourcesGrouped` (vínculo único por grupo e recurso),
   editáveis no admin e, para `is_staff`, no formulário do recurso.
2. O SISTEMA NÃO DEVE ter página pública de grupos curados: a rota `curated/`, a view e o template `curated.html` foram
   removidos. Os grupos continuam existindo como dados (admin e formulário), sem nenhuma página que os exiba.

### Requisito 11 — Índice de busca e e-mails (sinais)
**User Story:** Como visitante, quero achar recursos pela busca global, e como equipe quero ser avisada.

#### Critérios de Aceitação (EARS)
1. QUANDO um recurso é salvo E está aprovado O SISTEMA DEVE gravar no `SearchIndex` (tipo `resource` ou `training`, por
   `isTrainingResource`) o nome, a descrição e as palavras-chave; SE não está aprovado ENTÃO DEVE removê-lo do índice.
2. SE o recurso está oculto (`hidden=True`) ENTÃO O SISTEMA DEVE mantê-lo no índice com `is_public=False`: a busca global e
   o autocomplete só o mostram a `is_staff`. Ao desocultar, o índice volta a `is_public=True`.
3. Os sinais DEVEM estar conectados ao model `Resource` e ao proxy `TrainingResource`.
4. O SISTEMA DEVE enviar e-mails nos idiomas pt-br, es e en (`templates/emails/<idioma>/`) para: novo recurso,
   notificação à equipe, recurso aprovado e recurso favoritado.

### Requisito 12 — API REST (`/api/…`)
**User Story:** Como integrador, quero consultar e cadastrar recursos por API, para integrar sistemas externos.

#### Critérios de Aceitação (EARS)
1. `GET /api/resources/` e `GET /api/training_resources/` DEVEM exigir autenticação e listar apenas os respectivos tipos,
   com filtros `keywords`, `language`, `license`, `theme`, `category` e `approvedCheck`. Sem `approvedCheck`, ou com
   `approvedCheck=On`, DEVEM listar só recursos aprovados e não ocultos.
2. SOMENTE o `is_staff` PODE usar `approvedCheck` (`On` lista os aprovados e não ocultos, `Off` lista o restante); para
   os demais usuários, e para qualquer outro valor, o parâmetro é ignorado e a lista traz só os aprovados.
3. `GET /api/resources/<pk>` e `GET /api/training_resources/<pk>` DEVEM seguir a mesma regra de visibilidade da página
   de detalhe (`can_view_resource`): recurso aprovado e não oculto é público, inclusive para anônimos; qualquer outro só
   para o criador, `is_staff` e cooperadores. Quem não pode ver recebe 404. **(observação)** As duas rotas servem os
   dois tipos de recurso.
4. `PUT`, `PATCH` e `DELETE` nesses endpoints DEVEM exigir que o usuário seja criador, `is_staff` ou cooperador; senão
   respondem 400.
5. `POST /api/resources/` e `POST /api/training_resources/` DEVEM criar o recurso para o usuário autenticado e responder
   201, com o usuário como criador. O recurso nasce sem aprovação (`approved=None`), salvo criador `is_staff`.
6. SOMENTE o `is_staff` PODE gravar `featured` na criação e na atualização pela API. Para qualquer outro usuário o valor é
   ignorado, sem erro (como já ocorre com `approved`): o recurso é criado ou atualizado normalmente, o destaque não muda e o
   criador não consegue tirar um destaque dado pelo staff. Sem o `request` no contexto do serializer o valor também é ignorado.
   **(observação)** Um `PATCH` sem `keywords` responde 500 (`KeyError`), mesmo sendo atualização parcial.
7. `GET /api/resources/theme/` e `GET /api/resources/category/` DEVEM listar temas e categorias, abertos a todos.
   Qualquer método que altera dados (`POST`, `PUT`, `PATCH` e `DELETE`) DEVE exigir `is_staff`.
8. `PUT /api/resources/<pk>/hidden` e `/api/training_resources/<pk>/hidden` DEVEM ocultar ou desocultar (só `is_staff`).
   **(observação)** O valor JSON `false` oculta o recurso, porque a comparação é feita com textos.
9. A documentação (`/schema/`, `/swagger/`, `/redoc/`) DEVE omitir o endpoint de ocultação (`extend_schema(exclude=True)`).

### Requisito 13 — Admin
**User Story:** Como administrador, quero gerir recursos e seus cadastros de apoio no admin, para manter a base.

#### Critérios de Aceitação (EARS)
1. O admin DEVE oferecer `Resource` (só recursos comuns) e `TrainingResource` (só treinamentos), com busca por nome,
   filtro por aprovação e `approved` mostrando "Not moderated" para o estado nulo.
2. O admin DEVE permitir converter um recurso em treinamento e o inverso (`migrate_resource`), registrando o log.
3. O admin DEVE oferecer `Theme`, `Audience` e `Category` com traduções, e `ResourceGroup` com os recursos agrupados.

## Fora de escopo
- Mudar as regras de moderação, a busca global (`SearchIndex`) ou o formato dos e-mails.
- Corrigir as observações (ver `tasks.md`).
- Criar contagem de acessos ou fluxo de convite de editores para recursos.

## Impacto em dados
Nenhum. Esta spec não altera models nem migrations.
