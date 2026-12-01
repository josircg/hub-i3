# Requisitos — App `projects`

## Contexto

O app `projects` (`src/projects`) cadastra e divulga projetos de ciência cidadã. É o app mais complexo do Hub I3:
tem listagem com filtros, página de detalhe, cadastro e edição por formulário, tradução, moderação, curtir e seguir,
editores colaboradores por convite, estatísticas por dia, exportação em CSV, integração com o mapa Visão (IBICT),
API REST e admin.

Este documento descreve **o que o app faz hoje**, derivado do código (`views.py`, `forms.py`, `models.py`,
`managers.py`, `signals.py`, `admin.py`, `api/`, `cron.py`, `management/commands/populate_visao.py`). Cada requisito
cobre uma ou mais views; a tabela completa de rotas está em `design.md`.

Os itens marcados **(observação)** descrevem comportamentos que parecem não intencionais, listados com a evidência
em `design.md` (seção "Observações"). Eles **não** são requisitos a manter. Os critérios que cobrem comportamento
correto trazem o nome da view entre parênteses.

**Atores:** visitante anônimo, usuário autenticado, criador do projeto, editor (colaborador com convite aceito),
usuário `is_staff` (moderador), superusuário.

**Regra de edição** (`has_permission_to_edit_project`): pode editar o projeto o seu criador, qualquer usuário
`is_staff`, um editor com convite aceito (`ProjectPermission.accepted=True`) ou um usuário cujo perfil tem
`manageProjectsFromCountry` igual a um dos países do projeto. Usuários sem `profile` nunca podem editar.

## User Stories

### Requisito 1 — Listagem e filtros (`projects`, `clearFilters`)
**User Story:** Como visitante, quero listar e filtrar os projetos, para encontrar iniciativas do meu interesse.

#### Critérios de Aceitação (EARS)
1. QUANDO o visitante acessa `/projects` O SISTEMA DEVE listar projetos com 16 por página (`page`), ordenados por
   `-dateUpdated` quando não há `orderby`.
2. O SISTEMA NÃO DEVE listar projetos com `hidden=True`, para nenhum perfil, inclusive `is_staff`.
3. ENQUANTO o usuário não é `is_staff` O SISTEMA DEVE listar apenas projetos com `approved=True`.
4. SE o usuário é `is_staff` E informa `approved` ENTÃO O SISTEMA DEVE filtrar por `approved` (aprovados),
   `notApproved` (reprovados) ou `notYetModerated` (`approved` nulo); sem o parâmetro, `is_staff` também vê só os
   aprovados.
5. QUANDO `keywords` é informado O SISTEMA DEVE filtrar pelo `SearchIndex` do tipo projeto (busca de texto completo).
6. QUANDO `topic` ou `status` são informados O SISTEMA DEVE filtrar pelo **texto traduzido** no idioma ativo. O
   status `Completed` (traduzido) filtra projetos com `end_date` no passado.
7. QUANDO `country` é informado O SISTEMA DEVE filtrar por país do projeto, da organização principal ou das
   organizações associadas.
8. QUANDO `dossier` é informado O SISTEMA DEVE filtrar projetos ligados ao dossiê por `DossierObject` aprovado,
   e expor o dossiê quando ele está publicado.
9. QUANDO `orderby` contém `featured`, `name`, `totalAccesses` ou `totalLikes` O SISTEMA DEVE ordenar de acordo; com
   `featured`, os destacados vêm primeiro.
10. ENQUANTO o usuário está autenticado O SISTEMA DEVE informar os projetos que ele curtiu e que segue.
11. SE a consulta falha com `ProgrammingError` ENTÃO O SISTEMA DEVE exibir a lista vazia com contador 0.
12. QUANDO o visitante acessa `/clearfilters/` O SISTEMA DEVE redirecioná-lo para `/projects`.

### Requisito 2 — Detalhe do projeto (`project`)
**User Story:** Como visitante, quero ver todos os dados de um projeto, para conhecer a iniciativa.

#### Critérios de Aceitação (EARS)
1. SE o projeto não está aprovado E o usuário não pode editá-lo ENTÃO O SISTEMA DEVE redirecioná-lo para
   `/projects`.
2. SE o projeto está oculto (`hidden`) ENTÃO O SISTEMA DEVE redirecioná-lo para `/projects`. **(observação)** Isso vale
   também para editores e `is_staff`, por causa da precedência da condição.
3. SE o projeto tem `end_date` anterior a agora ENTÃO O SISTEMA DEVE exibir o status `Completed` em vez do status
   gravado.
4. O SISTEMA DEVE indicar se existe tradução do projeto no idioma ativo (`hasTranslation`).
5. SE o usuário está autenticado ENTÃO O SISTEMA DEVE indicar se ele curtiu e se segue o projeto.
6. QUANDO o usuário não é `is_staff` O SISTEMA DEVE incrementar `totalAccesses`, gravar o `firstAccess` na primeira
   visita e somar 1 em `Stats.accesses` do dia, sem alterar `dateUpdated`.
7. SE o projeto tem área geográfica (`projectGeographicLocation`) ENTÃO O SISTEMA DEVE exibi-la no mapa.
8. Para um projeto inexistente O SISTEMA DEVE responder 404.

### Requisito 3 — Cadastro e edição por formulário (`newProject`, `editProject`, `saveProjectAjax`)
**User Story:** Como usuário autenticado, quero cadastrar e editar projetos, para divulgá-los na plataforma.

#### Critérios de Aceitação (EARS)
1. SE o usuário não está autenticado ENTÃO O SISTEMA DEVE redirecioná-lo ao login nas páginas `newProject` e
   `editProject`.
2. QUANDO o usuário abre `editProject` e não pode editar o projeto O SISTEMA DEVE redirecioná-lo para `/projects`.
3. QUANDO o formulário é enviado O SISTEMA DEVE validar: nome (até 200 caracteres) único entre os projetos, URL, descrição
   (até 3000), status, palavras-chave (obrigatórias), tópicos, datas, idioma e imagens.
4. SE as coordenadas não resolvem para um país (consulta de geocodificação reversa) ENTÃO O SISTEMA DEVE recusar
   com erro "Invalid coordinates" e preencher `country` com o código do país quando resolve.
5. QUANDO o formulário é válido O SISTEMA DEVE recortar e gravar até 3 imagens (a terceira com largura final 1320),
   salvar o projeto, os tópicos, as palavras-chave, os órgãos de fomento e as organizações, e responder JSON com
   `redirect_to`.
6. SE um órgão de fomento enviado não é numérico ENTÃO O SISTEMA DEVE criá-lo (`FundingBody`).
7. QUANDO um projeto novo é criado O SISTEMA DEVE enviar e-mail de confirmação ao autor e de notificação à equipe,
   e registrar o log de criação.
8. SE o criador do projeto é `is_staff` ENTÃO O SISTEMA DEVE aprová-lo automaticamente ao criar (`Project.save`);
   caso contrário `approved` fica nulo (não moderado).
9. QUANDO um projeto existente é editado O SISTEMA DEVE desocultá-lo (`hidden=False`) e marcar as traduções como
   `needsUpdate`.
10. SE o formulário traz `_save_and_indicate` ENTÃO O SISTEMA DEVE redirecionar para a seleção de dossiê.
11. SE o formulário é inválido ENTÃO O SISTEMA DEVE responder 406 com os erros; SE ocorre exceção ao salvar ENTÃO
    O SISTEMA DEVE responder 500 e registrar a exceção.
12. **(observação)** `saveProjectAjax` exige apenas login e **não verifica** a regra de edição quando recebe um
    `projectID`; a checagem existe só na página `editProject`.

### Requisito 4 — Tradução da descrição (`translateProject`, `getProjectTranslation`, `submitProjectTranslation`)
**User Story:** Como usuário autenticado, quero traduzir a descrição de um projeto, para que ele seja lido em outros
idiomas.

#### Critérios de Aceitação (EARS)
1. QUANDO o usuário abre `translateProject/<pk>` O SISTEMA DEVE exibir o formulário de tradução (exige login).
2. QUANDO `getProjectTranslation` recebe `projectId` e `language` O SISTEMA DEVE devolver a tradução em JSON, ou 404
   se não existir (exige login).
3. QUANDO `submitProjectTranslation` recebe uma tradução válida O SISTEMA DEVE substituir a tradução existente no
   mesmo idioma, criar a nova (`needsUpdate=False`, `creator` = usuário) e responder 200; SE for inválida ENTÃO O SISTEMA
   DEVE responder 406.
4. QUANDO uma tradução é adicionada O SISTEMA DEVE notificar a equipe (`EMAIL_CIVIS`) por e-mail.
5. **(observação)** `submitProjectTranslation` não exige login: uma requisição anônima termina em erro 500.
   Nenhuma das três views, nem a API, verifica a regra de edição do projeto.

### Requisito 5 — Moderação (`approve_project`, `setHidden`, `setFeatured`)
**User Story:** Como moderador, quero aprovar, ocultar e destacar projetos, para controlar o que o público vê.

#### Critérios de Aceitação (EARS)
1. QUANDO um `is_staff` acessa `approve_project/<pk>/<status>` O SISTEMA DEVE gravar `approved` (1 = aprovado,
   outro valor = reprovado), registrar o log e redirecionar para a lista do admin; para não `is_staff` DEVE exibir
   "Only staff can approve object" e redirecionar para `/projects`.
2. QUANDO `approved` muda para aprovado ou para reprovado O SISTEMA DEVE enviar e-mail ao criador e aos endereços de
   `EMAIL_RECIPIENT_LIST`, no idioma do perfil dele; a mudança para "não moderado" não envia e-mail.
3. QUANDO um `is_staff` envia `setHidden` com `project_id` e `hidden` O SISTEMA DEVE gravar `hidden` (`False`, `false`
   e `0` desocultam; qualquer outro valor oculta).
4. QUANDO um `is_staff` envia `setFeatured` O SISTEMA DEVE gravar `featured`. **(observação)** A view responde 500:
   o decorador `staff_member_required` está na função auxiliar `setProjectFeatured`.
5. A moderação também pode ser feita no admin (`ProjectA`), que registra no log a mudança de `approved`.

### Requisito 6 — Exclusão (`deleteProject`)
**User Story:** Como superusuário, quero excluir um projeto, para removê-lo definitivamente.

#### Critérios de Aceitação (EARS)
1. SE o usuário não é superusuário ENTÃO O SISTEMA DEVE responder 403.
2. QUANDO um superusuário exclui um projeto O SISTEMA DEVE registrar o log de remoção, excluir o projeto e
   redirecionar para `/projects`.
3. SE `VISAO_USERNAME` está configurado ENTÃO O SISTEMA DEVE tentar remover o projeto do Visão na exclusão e
   registrar o erro, sem impedir a exclusão.
4. QUANDO um projeto é excluído O SISTEMA DEVE remover o registro dele do `SearchIndex`.
5. No admin, apenas superusuários podem excluir projetos.

### Requisito 7 — Curtir e seguir (`like_project_ajax`, `setFollowedProject`)
**User Story:** Como usuário autenticado, quero curtir e seguir projetos, para demonstrar apoio e acompanhá-los.

#### Critérios de Aceitação (EARS)
1. QUANDO o usuário envia POST em `like_project_ajax` O SISTEMA DEVE alternar a curtida (cria ou remove `Likes`),
   ajustar `totalLikes` e `Stats.likes` do dia e devolver `{Liked, Project}`.
2. QUANDO o usuário envia POST em `setFollowedProject` O SISTEMA DEVE alternar o acompanhamento
   (`FollowedProjects`), ajustar `totalFollowers` e `Stats.follows` do dia e devolver `{Followed, Project}`.
3. QUANDO o usuário passa a seguir um projeto O SISTEMA DEVE enviar e-mail ao criador e aos endereços de
   `EMAIL_RECIPIENT_LIST`, no idioma do perfil dele; falha no e-mail é registrada no log e não desfaz a ação.
4. As contagens DEVEM ser atualizadas com `F()` e sem alterar `dateUpdated`. As duas views exigem login e rodam em
   transação.

### Requisito 8 — Editores colaboradores (`project_invite`, `project_invitation`, `project_permissions`, `delete_project_permission`, `delete_non_registered_user_invitation`, `allowUser`)
**User Story:** Como criador ou editor, quero convidar outras pessoas para editar o projeto, para dividir a
manutenção.

#### Critérios de Aceitação (EARS)
1. QUANDO um usuário que pode editar envia `project_invite` com um e-mail válido O SISTEMA DEVE gravar o convite e
   enviar o e-mail dentro de uma transação; SE o envio falha ENTÃO O SISTEMA DEVE desfazer o convite e responder 503
   com os contatos de `EMAIL_CIVIS`. Quem não pode editar recebe 403.
2. SE o e-mail pertence a um usuário cadastrado ENTÃO O SISTEMA DEVE criar um `ProjectPermission` pendente
   (`accepted=False`); SE não pertence ENTÃO DEVE criar uma `ActivationTask` para ser executada na ativação da
   conta.
3. O SISTEMA DEVE recusar o convite quando o e-mail é do próprio usuário, do criador do projeto ou de quem já aceitou.
4. QUANDO o convidado acessa `project_invitation/<id>/` logado O SISTEMA DEVE marcar `accepted=True`, registrar o
   log e redirecionar ao projeto; para um convite a e-mail não cadastrado, DEVE criar a permissão aceita a partir da
   `ActivationTask`; sem convite, 404.
5. QUANDO um usuário logado acessa `project_permissions/<id>/` O SISTEMA DEVE listar editores e convites pendentes
   (20 por página) e indicar se ele pode editar. **(observação)** Qualquer usuário logado vê essa lista; a
   permissão só controla o formulário de convite.
6. QUANDO um usuário que pode editar acessa `delete_project_permission/<id>/` ou
   `delete_non_registered_user_invitation/<id>/` O SISTEMA DEVE remover o editor ou o convite, registrar o log e devolver
   JSON; sem permissão, 403.
7. `allowUser` (rota legada: o JavaScript de `project.html` que a chama depende do campo `#id_usersAllowed`, que a
   página não renderiza) DEVE substituir todas as permissões do projeto pelos e-mails recebidos, apenas para o
   criador ou `is_staff`. **(observação)** A view não exige login e responde 500 se algum e-mail não existe.

### Requisito 9 — Estatísticas (`generate_project_stats_ajax`, `projects_stats`)
**User Story:** Como criador ou administrador, quero ver acessos, curtidas e seguidores por dia, para acompanhar o
alcance do projeto.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE manter uma linha `Stats` por projeto e por dia, com `accesses`, `likes` e `follows`
   (única por `project` e `day`).
2. QUANDO `generate_project_stats_ajax` recebe `project_id` O SISTEMA DEVE devolver as estatísticas do projeto em
   JSON, da mais recente para a mais antiga. **(observação)** A view é pública.
3. O admin DEVE oferecer o relatório somente leitura `ProjectStatsReport`, com totais de acessos, curtidas e
   seguidores, e filtro por tópico.
4. **(observação)** A rota `projects_stats` existe, mas a view devolve `None` e responde 500.

### Requisito 10 — Exportação em CSV (`downloadProjects`)
**User Story:** Como integrador, quero baixar os projetos com coordenadas, para alimentar camadas de mapa.

#### Critérios de Aceitação (EARS)
1. QUANDO qualquer visitante acessa `downloadProjects` O SISTEMA DEVE responder um CSV `projects.csv`, separado por
   `;`, com colunas `nome_camada;nome_ponto;coordenadas;descricao_ponto`, só com projetos aprovados e não ocultos que
   têm latitude.
2. Cada linha DEVE trazer a camada `Projeto`, o nome, as coordenadas `[lat,lon]` e um link para o projeto.
3. O link DEVE usar o valor de `DOMAIN` como ele é, já com o esquema (por exemplo `https://dominio/project/<id>`). Corrigido: antes o código acrescentava `https://` e gerava `https://https://…`.

### Requisito 11 — Integração Visão (cron, `populate_visao`)
**User Story:** Como administrador, quero sincronizar os projetos com o Visão, para exibi-los em mapas temáticos.

#### Critérios de Aceitação (EARS)
1. QUANDO um projeto aprovado com latitude e longitude é salvo e `VISAO_USERNAME` está configurado O SISTEMA DEVE
   marcar os tópicos dele como `updated=False`. O `save()` não envia nada ao Visão.
2. A cada 5 minutos o cron `UpdateVisaoCronJob` (`eucs_platform.update_visao`) DEVE executar
   `populate_visao --update`, que sincroniza os tópicos pendentes.
3. O comando `populate_visao` DEVE aceitar `--auth`, `--create_visao`, `--create_dataset`, `--info`,
   `--create_topics`, `--update` e `--delete`.
4. O SISTEMA NÃO DEVE expor uma rota web para testar a autenticação no Visão: a rota pública `test_visao` foi
   removida. O teste é feito pela linha de comando, com `populate_visao --auth`.

### Requisito 12 — Índice de busca e e-mails (sinais)
**User Story:** Como visitante, quero achar projetos pela busca global, e como equipe quero ser avisada dos eventos
importantes.

#### Critérios de Aceitação (EARS)
1. QUANDO um projeto é salvo E está aprovado e não oculto O SISTEMA DEVE gravar no `SearchIndex` o nome, a descrição,
   as traduções, as palavras-chave e os tópicos (com suas traduções); caso contrário DEVE removê-lo do índice.
2. O SISTEMA DEVE enviar e-mails nos idiomas pt-br, es e en (`templates/emails/<idioma>/`) para: novo projeto,
   notificação à equipe, aprovado, não aprovado, seguido, convite de editor e nova tradução.
3. **(observação)** O sinal `notify_removed_from_project` existe, mas não está conectado no `apps.py`: o editor
   removido não recebe e-mail.

### Requisito 13 — API REST (`/api/…`)
**User Story:** Como integrador, quero consultar e cadastrar projetos por API, para integrar sistemas externos.

#### Critérios de Aceitação (EARS)
1. `GET /api/projects/` DEVE exigir autenticação e listar os projetos; `is_staff` pode filtrar com `approvedCheck`
   (`On`/`Off`); os demais veem só os aprovados e não ocultos. Aceita `keywords`, `topic`, `status` e `country`.
2. `GET /api/project/<pk>` DEVE devolver o projeto. **(observação)** Não filtra aprovação nem ocultação, e é aberto a
   anônimos.
3. `PATCH /api/project/<pk>` DEVE atualizar parcialmente apenas se o usuário pode editar o projeto; senão responde 400.
4. `POST /api/projectCreate/` DEVE criar um projeto para usuário ativo, responder 201 e atribuir o usuário como
   criador; a aprovação segue a regra do Requisito 3.8.
5. `POST /api/projectTranslate/<pk>` DEVE adicionar uma tradução e responder 201, para usuário ativo.
6. `GET /api/projects/topic/` e `GET /api/projects/status/` DEVEM listar tópicos e status (somente leitura, públicos).
7. Os endpoints de criação e tradução ficam fora da documentação (`/schema/`, `/swagger/`, `/redoc/`).
8. **(observação)** Quatro views da API (`approved_project`, `hidden_project`, `set_featured_project` e
   `follow_project`) existem no código sem rota.

### Requisito 14 — Admin (`ProjectA` e demais)
**User Story:** Como administrador, quero gerir projetos e seus cadastros de apoio no admin, para manter a base
atualizada.

#### Critérios de Aceitação (EARS)
1. O admin DEVE oferecer `Project` com filtro por status e aprovação, busca por criador e nome, e os campos
   principais editáveis, e `approved` mostrando "Not moderated" para o estado nulo.
2. O admin DEVE oferecer `Topic` (com traduções e projetos associados), `Status` (com traduções), `FundingBody` e
   `ProjectStatsReport`.
3. O admin DEVE mostrar os editores do projeto em modo somente leitura e permitir associar organizações.

## Fora de escopo
- Mudar as regras de moderação, a busca global (`SearchIndex`) ou o formato dos e-mails.
- Corrigir as observações (ver `tasks.md`, itens do backlog).
- Remover rotas legadas (`allowUser`) ou código sem uso.

## Impacto em dados
Nenhum. Esta spec não altera models nem migrations.
