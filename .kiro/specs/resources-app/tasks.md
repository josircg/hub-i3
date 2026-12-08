# Plano de Implementação — App `resources`

Esta spec documenta o comportamento atual. As tarefas abaixo são o **backlog das observações** de `design.md`, em
ordem de prioridade. Concluídas: 1, 2, 3, 4, 5, 6, 7 e 11 (a página `curated` foi removida). As demais não foram iniciadas.

- [x] 0. Documentar o app (requisitos e design)
  - `requirements.md` e `design.md` criados a partir do código; a maioria das observações foi verificada por execução

## Prioridade alta
- [x] 1. Corrigir `TrainingResourceForm` para não acessar o campo removido (O10)
  - Concluído: trecho de `description_citizen_science_aspects` removido de `forms.py`; as duas páginas respondem 200 e a
    edição de um treinamento grava
  - _Requisitos: 3.10_
- [x] 2. Proteger o `PATCH` de `ThemeViewSet` e `CategoryViewSet`, incluindo todos os métodos de escrita (O1)
  - Concluído: `AdminPermissionsClass` usa `SAFE_METHODS`; PATCH anônimo 401, usuário comum 403, staff 200
  - _Requisitos: 12.7_
- [x] 3. Filtrar `downloadResources` por aprovação e ocultação (O2)
  - Concluído: quem não é `is_staff` recebe só aprovados e não ocultos; `is_staff` continua vendo tudo
  - _Requisitos: 9.2_
- [x] 4. Aplicar `hidden` na listagem, na home, no índice de busca e na API (O11)
  - Concluído: `ResourceQuerySet.approved()` exclui `hidden=True`; `add_search_index` grava `is_public=False` para ocultos
  - **Ao publicar:** se já existirem recursos ocultos, rodar uma vez no servidor, a partir de `src/`:
    `uv run --no-sync manage.py shell -c "from resources.models import Resource; [r.save() for r in Resource.objects.filter(hidden=True)]"`
    (regrava o índice; `save()` não envia e-mail, porque o aviso só dispara quando `approved` muda)
  - _Requisitos: 1.4, 11.2_
- [x] 5. Restringir `GET` de detalhe da API à regra de visibilidade da página (O3)
  - Concluído: função `can_view_resource` usada pela página e pelos dois detalhes da API; quem não pode ver recebe 404
  - _Requisitos: 12.3_
- [x] 6. Restringir `approvedCheck` a `is_staff` (O4)
  - Concluído: nas duas listas da API; valor desconhecido também cai em "somente aprovados"
  - _Requisitos: 12.2_
- [x] 7. Impedir `featured` na criação e na atualização por usuário comum (O5)
  - Concluído: `StaffOnlyFeaturedMixin` nos dois serializers; o valor de quem não é `is_staff` é ignorado
  - _Requisitos: 12.6_
  - Tornar os campos somente leitura para quem não é `is_staff`
  - _Requisitos: 12.6_

## Prioridade média
- [ ] 8. Exigir login e a regra de edição em `saveResourceAjax`, ou removê-la se não for usada (O6)
  - _Requisitos: 3.11_
- [ ] 9. Trocar a exclusão por GET por POST com CSRF e corrigir a rota de dois inteiros (O7, O23)
  - _Requisitos: 5.4_
- [ ] 10. Corrigir `setResourceHidden` para aceitar booleanos JSON (O8); remover ou
  rotear `setTraining` (O14; `own` e `setOwnTraining` já foram removidos)
  - _Requisitos: 4.6, 12.8_
- [x] 11. Filtrar aprovação e ocultação na página `curated` (O9)
  - Substituída pela remoção da página (view, rota, template e referências no menu)
  - _Requisitos: 10.2_
- [ ] 12. Decidir o destino de `allowUserResource` e do formulário de permissões; tratar e-mail inexistente (O13)
  - _Requisitos: 7.2_
- [ ] 13. Corrigir `orderby=featured` para ordenar em vez de filtrar (O12)
  - _Requisitos: 1.8_
- [ ] 14. Gravar `time_required` e `conditions_of_access`, ou removê-los do formulário (O15)
  - _Requisitos: 3.12_
- [ ] 15. Corrigir `AudienceQuerySet.default_field` para `audience` (O16)
- [ ] 16. Validar `category` em `get_sub_category` e escapar o texto das opções (O17)
  - _Requisitos: 8.2_
- [ ] 17. Corrigir `ResourceSerializerCreateUpdate.update` (`authors`) e as rotas da API (O19, O20)
  - _Requisitos: 12_
- [ ] 18. Avaliar o e-mail de reprovação (O21)
  - _Requisitos: 4.2_
- [ ] 25. Corrigir o `PATCH` sem `keywords`, que dá 500 (O29)
  - Em `update_keywords`, só converter `keywords` quando o campo vier na requisição, nos dois serializers
  - _Requisitos: 12.6_

## Prioridade baixa
- [ ] 19. Remover o carregamento de usuários e cooperadores no detalhe, se o formulário não for usado (O18)
- [ ] 20. Tornar as páginas tolerantes à falta dos placeholders de imagem (O22)
- [ ] 21. Remover modelos e campos sem uso, após decidir o futuro de treinamento (O24)
- [ ] 22. Usar `timezone.now()` (O25) e revisar a nulidade de `hidden` e `isTrainingResource` (O26)
- [ ] 23. Criar testes do app, começando por listagem e visibilidade, regra de edição, moderação, favoritos e API (O27)

## Fora do app
- [ ] 24. Corrigir `profiles.views.resources` (`values_list('resource_id')` em `Resource`), que dá 500 em `/users/me/resources` (O28)

## Verificação
Para cada tarefa: `uv run manage.py check`, `uv run manage.py makemigrations --check --dry-run`,
`uv run ruff check` e o teste correspondente (`uv run manage.py test resources`).
Depois de remover uma view, remova também a rota e os imports que ficaram sem uso.
