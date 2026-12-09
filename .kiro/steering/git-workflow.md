# Fluxo Git — Hub I3

Branches, migrations e commits. Para stack e comandos, ver `#django`; para estilo de código, ver
`#code-standards`.

## Branches e PRs

- Repositório: `github.com/josircg/hub-i3` (remote `origin`).
- **`main`**: branch de produção e padrão.
- **`develop`**: branch de integração. Recebe merge direto das branches `release_NNN`, **sem PR**.
- Antes de implementar, confira a branch atual (`git branch --show-current`). Se não houver branch para a
  task, pergunte se deve criá-la.
- **Novas branches partem da `main`** e o nome **deve ser `release_NNN`** (`NNN` é o número usado como
  prefixo dos commits, ex.: `release_27` → `27: ...`):

  ```
  git fetch origin
  git switch -c release_NNN origin/main
  ```

- Nunca implemente direto na `main` nem em branch de outra task.
- A **PR é aberta para a `main`** só depois que o usuário validar a feature.

## Migrations

- **Nunca rode `makemigrations` nem `migrate`** sem pedido explícito. Alterar um model **não** autoriza gerar ou aplicar a migration: informe que ela é necessária, diga qual app está envolvido e aguarde o pedido. `makemigrations --check --dry-run` (só leitura) continua liberado.
- Quando pedido, rode **sempre para um app** (`makemigrations <app>`, `migrate <app>`); se o app não foi informado, pergunte. Sem argumento o comando varre todos os apps.
- Não adicione nem commite arquivos de migration sem pedido. Nunca rode `migrate` em banco de produção sem confirmar.

## Commits

Formato:

```
NNN: <descrição>

- <detalhe da alteração>
- <detalhe da alteração>
```

- `NNN` vem do nome da branch (`release_27` → `27: ...`). Se a branch não tiver número e o usuário não informou um, pergunte; se ele não quiser, siga sem prefixo.
- Use a descrição dada pelo usuário; se não houver, derive-a do diff e só pergunte se a intenção não ficar clara. Nunca invente.
- Subject e linhas da descrição com **no máximo 72 caracteres**; subject no imperativo, claro e em alto nível; descrição em tópicos com as mudanças principais, sem detalhes técnicos desnecessários.
- Mostre a mensagem e **execute o commit só depois que o usuário validar**.
- **Nunca** adicione linhas `Co-Authored-By` nas mensagens de commit ou descrições de PR, nem qualquer assinatura de ferramenta (ex.: `Generated with Claude Code`). A mensagem contém só o conteúdo da task.
- Torne a branch explícita no push (`git push origin <branch>`).
