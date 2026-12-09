# Deploy em produção

Atualização de um servidor já instalado (ver [install-nginx.md](install-nginx.md)). Tudo é feito pelo script
`deploy.sh`, na raiz do repositório, que pode ser executado de duas formas: **manualmente por SSH** ou **pela tela do
site**. Os passos são os mesmos nas duas.

Caminhos usados (ajuste ao seu servidor): aplicação em `/var/webapp/hub-i3`, usuário `webapp`.

## O que o script faz

1. Pede a **confirmação do migrate** (pulada com `--yes` ou `ASSUME_YES=1`).
2. `git pull`.
3. `uv sync --group prod --locked` (falha se o `uv.lock` estiver desatualizado em relação ao `pyproject.toml`).
4. A partir de `src/`: `migrate`, `compilemessages` e `collectstatic --noinput`.
5. Reinicia o serviço. O script **detecta sozinho** como o Hub foi instalado:
   - existe a unit systemd `hub_i3` → `sudo systemctl restart hub_i3`;
   - senão, existe o programa `hub-i3` no supervisor → `supervisorctl restart hub-i3`;
   - nenhum dos dois → erro e código de saída 1 (use `SKIP_RESTART=1` para pular o restart).

O script para no primeiro erro. Antes de rodar, confira se a mudança já está na `main` (branch de produção) e se as
migrations novas foram revisadas e o backup do banco foi feito.

Variáveis opcionais: `SYSTEMD_SERVICE` (default `hub_i3`), `SUPERVISOR_SERVICE` (default `hub-i3`), `ASSUME_YES`,
`SKIP_RESTART` e `PROJECT_DIR` (default: pasta do script).

## Pré-requisitos no servidor

- `uv` instalado para o usuário `webapp` (o script acrescenta `~/.local/bin` ao `PATH`).
- `webapp` consegue fazer `git pull` (chave SSH/deploy key configurada).
- Instalação com **systemd**: o `webapp` precisa de `sudo` sem senha para `systemctl restart hub_i3`.
- Instalação com **supervisor**: o `webapp` reinicia o programa direto, sem `sudo`.
- Para a tela do site: a pasta `logs/` do projeto deve ser gravável pelo `webapp` (o log do deploy fica em
  `logs/deploy.log`).

## Deploy manual (SSH)

```
ssh <usuario>@<servidor> -p <porta>
sudo -iu webapp
cd /var/webapp/hub-i3
./deploy.sh
```

O script pergunta se deve aplicar o `migrate`; responda `y` (ou `s`). Para não perguntar: `./deploy.sh --yes`.

## Deploy pelo site

1. Entre no site com um usuário **staff**.
2. No admin (Painel de gestão), módulo **Administração**, clique em **Atualização do sistema**
   (ou acesse `/system_update/`).
3. Marque a confirmação de que as migrations serão aplicadas ao banco de produção e clique em **Executar
   atualização**.
4. Acompanhe o log na própria página. Ao final o serviço reinicia e o site pode ficar indisponível por alguns
   segundos; a página volta a responder sozinha.

Observações:

- O deploy roda em segundo plano (o gunicorn encerraria uma requisição longa) e só um deploy por vez é aceito.
- O log da última execução fica em `logs/deploy.log` e continua visível ao recarregar a página, com a data da execução no título.
- Por usar `sudo`, a tela pressupõe que o processo do gunicorn (usuário `webapp`) pode executar
  `sudo -n systemctl restart hub_i3` quando a instalação é com systemd. Se isso falhar, use o deploy manual.

## Depois do deploy

- `systemctl status hub_i3` ou `supervisorctl status hub-i3`.
- Logs: `journalctl -u hub_i3` (systemd) ou `/var/webapp/hub-i3/logs/gunicorn-error.log` (supervisor).
- Abra o site e confira a página alterada.

## Se algo falhar

O script para no erro e mostra qual passo falhou. Corrija a causa e rode de novo (`git pull`, `uv sync`,
`collectstatic` e `compilemessages` podem ser repetidos sem problema).

Rollback: volte para o commit anterior (`git checkout <commit>`), rode `uv sync --group prod --locked` e reinicie o
serviço. As migrations **não** são revertidas automaticamente; se alguma foi aplicada, reverta-a manualmente
(`manage.py migrate <app> <migration_anterior>`) antes de voltar o código.
