# Plano de Implementação — App `projects`

Esta spec documenta o comportamento atual. As tarefas abaixo são o **backlog das observações** de `design.md`, em
ordem de prioridade. Concluídas: 4 (parte `test_visao`) e 9. As demais não foram iniciadas.

- [x] 0. Documentar o app (requisitos e design)
  - `requirements.md` e `design.md` criados a partir do código; parte das observações verificada por execução

## Prioridade alta: autorização
- [ ] 1. Exigir a regra de edição em `saveProjectAjax` quando há `projectID` (O1)
  - Usar `check_permission_to_edit_project`; responder 403 em JSON
  - _Requisitos: 3.12_
- [ ] 2. Filtrar `GET /api/project/<pk>` por aprovação e ocultação, como `Project.objects.approved()` (O2)
  - Mantendo a visão completa para quem pode editar e para `is_staff`
  - _Requisitos: 13.2_
- [ ] 3. Restringir `project_permissions` à regra de edição (O3)
  - _Requisitos: 8.5_
- [ ] 4. Proteger `generate_project_stats_ajax` (login e regra de edição) (O5)
  - O4 resolvido: a view e a rota `test_visao` foram removidas
  - _Requisitos: 9.2_
- [ ] 5. Exigir login em `allowUser` e `submitProjectTranslation`, tratar e-mail inexistente e checar a regra de edição
  nas traduções (web e API) (O6, O7)
  - _Requisitos: 4.5, 8.7_

## Prioridade média: defeitos funcionais
- [ ] 6. Corrigir `setFeatured`: remover `@staff_member_required` de `setProjectFeatured` (O8)
  - _Requisitos: 5.4_
- [ ] 7. Corrigir ou remover a rota `projects_stats` (O9)
  - _Requisitos: 9.4_
- [ ] 8. Corrigir a condição de visibilidade em `project()` para editores e `is_staff` verem projetos ocultos (O10)
  - _Requisitos: 2.2_
- [x] 9. Corrigir a URL do CSV para não duplicar o esquema de `DOMAIN` (O11)
  - Concluído: o link usa `DOMAIN` direto; conferido gerando o CSV de um projeto aprovado com coordenadas
  - _Requisitos: 10.3_
- [ ] 10. Permitir vários convites pendentes por e-mail, incluindo o `project_id` na chave da `ActivationTask` (O12)
  - _Requisitos: 8.2_
- [ ] 11. Conectar `notify_removed_from_project` (O13)
  - _Requisitos: 12.3_
- [ ] 12. Gravar `fundingProgram` na criação e tratar `fundingBody` na API (O14, O15)
  - _Requisitos: 3.5, 13.4_
- [ ] 13. Decidir e aplicar o destino das 4 views da API sem rota (O16)
  - _Requisitos: 13.8_

## Prioridade baixa: qualidade
- [ ] 14. Definir `timeout` na geocodificação reversa e tratar a falha com mensagem ao usuário (O17)
- [ ] 15. Ordenar os querysets paginados em `project_permission_list` (O18)
- [ ] 16. Remover os `print()` e o código sem uso (O19, O20)
- [ ] 17. Trocar `gettext` por `gettext_lazy` em `models.py` e conferir as migrations (O21)
- [ ] 18. Criar testes do app, começando por listagem e visibilidade, regra de edição, moderação, convites e API (O22)

## Verificação
Para cada tarefa: `uv run manage.py check`, `uv run manage.py makemigrations --check --dry-run`,
`uv run ruff check` e o teste correspondente (`uv run manage.py test projects`).
