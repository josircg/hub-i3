# Plano de Implementação — View `home`

- [x] 1. Documentar a view `home` (requisitos e design)
  - `requirements.md` e `design.md` criados a partir do código
  - _Requisitos: 1 a 8_

- [x] 2. Remover os atalhos Plataformas e Usuários do `searchNav`
  - Editar `src/templates/_subnavbar_finder.html`, removendo os dois `<li class="nav-item">`
  - Não alterar `_subnavbar.html` (não é incluído em nenhum template), as rotas `platforms` e `/users/`, nem os `.po`
  - _Requisitos: 5_

- [x] 3. Verificação
  - `uv run manage.py check` (a partir de `src/`)
  - Renderizar a home e conferir que o `searchNav` não tem os links `/platforms` nem `/users/` e mantém os demais
  - Renderizar `/platforms` e `/users/` para confirmar que as páginas continuam abrindo (sem erro de template)
  - `uv run ruff check`
  - _Requisitos: 5_

- [x] 4. Remover a seção de plataformas da home e identificar os `container-fluid`
  - Removido o include em `home.html` e apagado `_latest_platforms.html`
  - Adicionados `id`s: `div-events`, `div-projects`, `div-resources`, `div-training-resources`, `div-organisations`
  - _Requisitos: 2, 5_

## Pendências fora desta entrega
- Corrigir a soma `total` na `home` (recursos de treinamento contados duas vezes).
- Decidir o novo ponto de acesso à busca de usuários e de plataformas.
- Avaliar remover da view `home` o cálculo de `platforms` e `counterUsers`, sem uso na home.
