# Requisitos — View `home` (página inicial)

## Contexto

A view `home` (`src/eucs_platform/views.py`) é a página inicial do Hub I3 e a única rota com prefixo de idioma
(`i18n_patterns`). Ela agrega um resumo dos conteúdos aprovados de vários apps. Exibe eventos, projetos, recursos e recursos de
treinamento, exibe o banner com a busca global e a navegação por tipo de conteúdo
(`searchNav`), e mantém o idioma escolhido pelo visitante.

Este documento descreve **o que a home faz hoje**, derivado do código (`views.py`, `templates/home.html`,
`templates/_subnavbar_finder.html`, `templates/_latest_*.html`). Os trechos marcados **(observação)** descrevem
comportamentos que parecem não intencionais e **não** são requisitos a manter; ficam registrados para decisão futura.

Atores: **visitante anônimo**, **usuário autenticado**.

## User Stories

### Requisito 1 — Acesso, URL e idioma
**User Story:** Como visitante, quero abrir a página inicial no meu idioma, para navegar na plataforma em pt-br, es ou en.

#### Critérios de Aceitação (EARS)
1. QUANDO o visitante acessa `/` O SISTEMA DEVE redirecioná-lo para `/<idioma>/` (por exemplo `/pt-br/`), usando o
   `LocaleMiddleware`, e responder `200` nessa URL.
2. QUANDO o visitante acessa `/all/` O SISTEMA DEVE executar a mesma view `home` (a rota `all` é um alias).
3. SE o idioma ativo é diferente do cookie de idioma E o visitante é anônimo ENTÃO O SISTEMA DEVE gravar o cookie de
   idioma na resposta (`set_language_preference`).
4. ENQUANTO o usuário está autenticado O SISTEMA DEVE manter o idioma definido no perfil e NÃO DEVE alterar o cookie
   de idioma na home.

### Requisito 2 — Conteúdo exibido e moderação
**User Story:** Como visitante, quero ver os conteúdos mais recentes de cada tipo, para descobrir o que há na plataforma.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE listar projetos aprovados (`Project.objects.translated().approved()`), do mais recente para o mais
   antigo (`-dateCreated`).
2. O SISTEMA DEVE listar recursos aprovados (`approved_resources()`, por `-dateUpdated`) e recursos de treinamento
   aprovados (`approved_training_resources()`, por `-dateUpdated`) em seções separadas.
3. A view DEVE calcular as organizações com `approved=True`, ordenadas por `id`, mas a home NÃO DEVE exibi-las: o
   partial `_latest_organisations.html` não é incluído em `home.html`.
4. O SISTEMA NÃO DEVE exibir uma seção de plataformas na home. A view ainda calcula a lista e o total
   (`platforms`, `counterPlatforms`), mas nenhum template da home os usa.
5. O SISTEMA DEVE listar eventos aprovados que estão em andamento ou futuros, com os destacados (`featured`) primeiro,
   depois por `start_date` e `end_date`.
6. O SISTEMA NÃO DEVE exibir na home conteúdo não aprovado, inativo ou oculto, mesmo para usuários `is_staff`.
7. O SISTEMA DEVE exibir as seções nesta ordem: banner com busca, "Sobre a plataforma", eventos, mapa (se houver),
   projetos, recursos, recursos de treinamento.
8. Cada seção da home DEVE ter um `div.container-fluid` com `id` próprio, para ancoragem e estilo: `banner`,
   `div-sobre`, `div-events` (só renderizado se há eventos), `div-projects`, `div-resources` e
   `div-training-resources`. O partial
   `_latest_organisations.html` (não incluído na home) usa `div-organisations`.

### Requisito 3 — Paginação das listas
**User Story:** Como visitante, quero ver poucos itens por seção, para ter uma visão geral rápida.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE exibir 4 itens por página em cada seção (`items_per_page = 4`).
2. QUANDO o parâmetro `page` é informado na URL O SISTEMA DEVE aplicá-lo a **todas** as seções ao mesmo tempo (os
   paginadores compartilham o mesmo parâmetro).
3. SE o valor de `page` está fora do intervalo ENTÃO O SISTEMA DEVE usar a página válida mais próxima, sem erro
   (`Paginator.get_page`).
4. O SISTEMA DEVE expor o total de cada tipo (`counterprojects`, `counterresources`, `countertresources`,
   `counterorganisations`, `counterPlatforms`) e de usuários (`counterUsers`, total de perfis).

### Requisito 4 — Busca global no banner
**User Story:** Como visitante, quero buscar em toda a plataforma a partir da página inicial, para encontrar um conteúdo
sem saber em qual seção ele está.

#### Critérios de Aceitação (EARS)
1. ENQUANTO a URL é a home de um idioma (`/<idioma>/`) O SISTEMA DEVE exibir o banner com o título, o link "Explore as
   políticas" e o `searchNav` (inclusão de `_subnavbar_finder.html`).
2. QUANDO o visitante digita pelo menos 3 caracteres no campo de busca O SISTEMA DEVE consultar o autocomplete global
   (`home_autocomplete`, sem filtro de tipo) e sugerir resultados de todos os tipos indexados, exceto blog.
3. QUANDO o visitante seleciona uma sugestão O SISTEMA DEVE submeter o formulário `#searchTop`.
4. O campo de busca DEVE exibir o texto de ajuda "Search the entire platform..." na home e o botão "Advanced search",
   com a dica de busca avançada do idioma ativo.
5. ENQUANTO o usuário não é `is_staff` O SISTEMA DEVE sugerir apenas itens públicos (`is_public`); para `is_staff`
   inclui os não públicos.
6. **(observação)** Na home o `action` do formulário cai no caso padrão e envia a busca para `/projects`, enquanto o
   autocomplete é global. O parâmetro `keywords` na própria home só filtra **organizações** (`name__icontains`).

### Requisito 5 — Navegação por tipo (`searchNav`)
**User Story:** Como visitante, quero atalhos para cada tipo de conteúdo, para ir direto à lista que me interessa.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE exibir no `searchNav` os atalhos, nesta ordem: **Projetos, Recursos, Treinamento, Organizações,
   Eventos e Todos**.
2. O `searchNav` NÃO DEVE exibir atalhos para **Plataformas** nem para **Usuários**. Essas páginas continuam
   existindo e acessíveis por URL (`/platforms`, `/users/`).
3. SE há `keywords` na URL ENTÃO O SISTEMA DEVE repassar o termo, com `urlencode`, para o destino de cada atalho.
4. QUANDO o visitante está em uma das páginas de listagem O SISTEMA DEVE destacar o atalho ativo
   (`active_link`).
5. O `searchNav` é um include compartilhado (`_subnavbar_finder.html`): a mesma alteração vale para a home, projetos,
   recursos, treinamento, organizações, eventos, plataformas e usuários.
6. A home NÃO DEVE ter link para a lista de plataformas nem para `/users/`. As duas páginas continuam acessíveis
   apenas por URL direta (`/platforms`, `/users/`) e, no caso de usuários, pelos cartões de membros.

### Requisito 6 — Mapa interativo (integração Visão)
**User Story:** Como visitante, quero ver os projetos em um mapa temático, para comparar iniciativas por tópico.

#### Critérios de Aceitação (EARS)
1. SE `VISAO_USERNAME` está configurado ENTÃO O SISTEMA DEVE montar `visao_endpoint` e `project_topics` (tópicos com
   `external_url`, ordenados pelo texto traduzido) e incluir `_mapa_interativo.html`.
2. SE `VISAO_USERNAME` não está configurado ENTÃO O SISTEMA DEVE omitir o mapa (`visao_endpoint = None`,
   `project_topics = []`).
3. `compare_topics_endpoint` é sempre `None` (recurso desativado no código).

### Requisito 7 — Usuário autenticado
**User Story:** Como usuário autenticado, quero ver minhas curtidas e meus favoritos nos cartões, para saber o que já
acompanho.

#### Critérios de Aceitação (EARS)
1. SE o usuário está autenticado ENTÃO O SISTEMA DEVE fornecer aos templates os ids de projetos curtidos
   (`project_likes`), de projetos seguidos (`project_follows`) e de recursos favoritados (`resource_follows`).
2. SE o visitante é anônimo ENTÃO O SISTEMA DEVE fornecer esses três valores como `None`.

### Requisito 8 — Metadados e SEO
**User Story:** Como mantenedor, quero metadados corretos na página inicial, para que ela apareça bem em buscadores e
em compartilhamentos.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE definir `description`, Open Graph (`og:title`, `og:description`, `og:url`, `og:image`) e Twitter Card
   a partir de textos traduzíveis.
2. A imagem de compartilhamento DEVE ser `site/img/background-header-1200x627.png`, com o prefixo `DOMAIN`.

## Fora de escopo
- Alterar as regras de moderação, a busca (`SearchIndex`) ou as páginas de lista de cada tipo.
- Corrigir as observações do Requisito 4 e a contagem `total` (ver `design.md`).
- Remover as páginas de plataformas e de usuários, ou as rotas `/platforms` e `/users/`.
- Remover o template legado `_subnavbar.html`, que não é incluído em nenhum lugar.

## Impacto em dados
Nenhum. Não há models, migrations nem fixtures novos.
