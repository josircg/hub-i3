# Hub I3

Guia do Claude Code para este repositório. O contexto de produto, estrutura e
stack vem da pasta `.kiro/` (usada também pelo Kiro), importada abaixo: **não
duplique aqui o que já está em `.kiro/`**; edite os arquivos de lá. Este arquivo
traz só o que é específico do Claude Code: os imports, as regras de specs e o Design
System.

Todo o código vive em `src/`: **rode os comandos a partir de `src/`**. **Rebranding em
andamento:** não renomeie `eucs_platform` nem identificadores herdados (ver
`REBRANDING_NOTES.md`).

## Contexto do projeto (steering)

@../.kiro/steering/product.md
@../.kiro/steering/structure.md
@../.kiro/steering/django.md
@../.kiro/steering/code-standards.md
@../.kiro/steering/git-workflow.md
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

## Design System e UI

Ao criar ou alterar telas, templates HTML, CSS ou JavaScript, siga **`.kiro/steering/design.md`** (Bootstrap 5, fontes Poppins/Inter, Bootstrap Icons, marca Hub I3). **Não o leia em tarefas só de backend** (models, managers, migrations, serializers, lógica sem renderização). Para relatórios HTML da sessão, use a skill `make-report-hub-i3`.
