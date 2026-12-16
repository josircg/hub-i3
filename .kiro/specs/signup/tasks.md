# Plano de Implementação — Rotina de cadastro de usuários

Esta spec documenta o comportamento atual. As tarefas abaixo são o **backlog das observações** de `design.md`, em
ordem de prioridade. As marcadas `[x]` já foram feitas.

- [x] 0. Documentar a rotina (requisitos, design e roteiro de verificação)
  - `requirements.md` e `design.md` criados a partir do código; a maioria das observações foi verificada por execução

## Antes de começar (decisões que mudam o desenho)
Estas decisões bloqueiam as tarefas 3, 4 e 5. Registrar a escolha aqui antes de implementar.
- [x] D1. Como o titular recupera uma conta nunca confirmada? **Decidido: excluir a conta nunca confirmada após 2 dias**
  (sem reenvio da ativação). O e-mail volta a ficar livre e o titular se cadastra de novo.
- [x] D2. **Decidido: o formulário grava o e-mail sempre em minúsculas e ignora a caixa** na unicidade, no login e no
  bloqueio por tentativas (`get_user_by_email` em `accounts/services.py`). Sem migration de dados nem constraint (banco
  sem duplicidades).
- [x] D3. **Decidido: a newsletter para assinantes só vale para e-mails confirmados.** O assinante do cadastro nasce
  `valid=False` e passa a `valid=True` na ativação; a exclusão da conta apaga o `Subscriber`. Pendente: o tipo 1 (todos os
  usuários ativos).
- [x] D4. **Decidido: honeypot (`django-honeypot`) + limite de cadastros por IP no formulário web; na API
  (`POST /api/auth/users/`) só o limite por IP**, pois honeypot não se aplica a clientes JSON. Sem captcha. Valores do limite
  definidos na tarefa 4: 5 cadastros por IP em 3600 s (`SIGNUP_RATE_LIMIT_MAX`/`SIGNUP_RATE_LIMIT_WINDOW`).

## Prioridade alta
- [x] 1. Gravar o usuário já inativo e dentro de uma transação (O4)
  - Em `SignUpView.form_valid`, não chamar `super().form_valid(form)`; criar o usuário com `is_active=False`, o perfil,
    o `Subscriber` e só depois enviar os e-mails, dentro de `transaction.atomic()`; enviar o e-mail com `transaction.on_commit`
  - _Requisitos: 4.4_
- [x] 2. Recuperar uma conta nunca confirmada (O2) — D1
  - Concluído: `DeleteNotConfirmedUsersCronJob` exclui, após 2 dias, as contas nunca confirmadas, por meio de
    `delete_user_account` (`accounts/services.py`). Falta, se for desejado, o reenvio da ativação (O13); a validade do
    link foi alinhada ao prazo na tarefa 19
  - _Requisitos: 3.4, 10.5 a 10.9, 14_
- [x] 3. Estender a unicidade sem caixa aos pontos restantes (O3) — API, convite, `ActivationTask`, `Subscriber` (D2)
  - Falta apenas, se for desejado, uma constraint em `Lower(email)` no banco.
- [x] 4. Limitar o abuso do cadastro (O1, O20) — D4 decidida
  - Concluído: campo honeypot `signup` no `SignupForm` (400 se ausente ou preenchido) e limite de 5 cadastros concluídos por
    IP por hora (`accounts/ratelimit.py`, cache padrão), no formulário (429 + `Retry-After`) e na API, com cota comum.
    O limite pode ser ajustado ou desligado (`SIGNUP_RATE_LIMIT_MAX=0`) pelo `local.env`.
  - Decidido depois: a API foi fechada ao público (`DJOSER['PERMISSIONS']['user_create']` = `IsAdminUser`); só a equipe cria
    usuários por `POST /api/auth/users/`. `POST /api/auth/users/resend_activation/` também ficou só para a equipe
    (`accounts/permissions.py`); `reset_password` segue público.
  - Limite: janela deslizante por IP no cache `default` (`DatabaseCache`, compartilhado entre os workers). IP obtido como no
    `BruteForceProtectionMiddleware` (1º `X-Forwarded-For`, senão `REMOTE_ADDR`; ver `docs/nginx.conf`). Só cadastros criados
    contam; tentativas inválidas não gastam a cota. Configuração: `SIGNUP_RATE_LIMIT_MAX` (padrão **5**, `0` desliga) e
    `SIGNUP_RATE_LIMIT_WINDOW` (padrão **3600** s). Verificar e contar são passos separados: requisições simultâneas do mesmo
    IP podem passar do limite por poucos cadastros. Sem captcha. Testes: `SignUpAbuseLimitTestCase` em `accounts/tests.py`.
  - _Requisitos: 1.5, 11.2, 11.3, 13.5_
- [x] 5. Não confirmar a newsletter antes do e-mail (O5) — D3
  - Concluído: `Subscriber` nasce `valid=False`, vira `True` em `activate`; `subscribe` não altera quem já existe; o contato envia a confirmação.
  - _Requisitos: 5.3, 5.4_

## Prioridade média
- [x] 6. Fazer a falha de e-mail visível e recuperável (O12)
  - Concluído: `send_new_user_email` (`accounts/email.py`) tenta o e-mail de ativação e o aviso à equipe em blocos `try`
    separados e devolve se a ativação saiu; cada falha vai ao `logger.exception` (logger `project`, só o id do usuário) e ao
    `LogEntry`, e uma falha ao gravar o `LogEntry` não é propagada. Nenhuma falha de e-mail causa 500 nem desfaz a conta.
  - Desenho: o e-mail continua em `transaction.on_commit` (tarefa 1). Sem `ATOMIC_REQUESTS`, o callback roda ao sair do bloco
    atômico, antes do `render`; por isso a view guarda o retorno e, se a ativação falhou, `confirm-email.html` mostra o aviso
    ("Sua conta foi criada, mas não conseguimos enviar o e-mail de ativação"), com o link do contato (só a equipe reenvia, pela
    API) e a saída da D1: aguardar `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias e se cadastrar de novo. O aviso à equipe diz que a ativação
    falhou. Com transação externa o envio é adiado e a tela é a de sempre (a falha segue registrada).
  - Traduções: entradas novas em `locale/pt_BR` e `locale/es` (o inglês é o idioma do `msgid`; não há `.po` de `en`), compiladas
    com `compilemessages`, sem rodar o `translate.sh`. Testes: `SendNewUserEmailFailureTestCase`, `SignUpEmailFailureViewTestCase`
    e `SignUpEmailFailureDeferredTestCase` em `accounts/tests.py`.
  - _Requisitos: 6.5_
- [x] 7. Corrigir o usuário `sys` do `log_message` (O9)
  - Concluído: o nome deixou de ser a chave. `log_message` sem usuário chama `get_system_user()` (`accounts/system_user.py`), que
    busca por `get_or_create(email='system@hub-i3.invalid')` e cria na hora se a linha faltar. A migration `accounts.0002_system_user`
    (idempotente) cria o usuário com `is_active=False`, senha inutilizável e o `Profile`; a reversão o mantém se ele já assinou
    `LogEntry` (a exclusão apagaria a auditoria em cascata). Um usuário `sys` já existente (o antigo, sem e-mail, ou uma pessoa) não é
    tocado nem reaproveitado.
  - Decisão: não usar o nome como chave, em vez de reservá-lo (exigiria validar o nome no cadastro, na API, no admin e no perfil, e os
    `sys` já gravados continuariam duplicados). Reserva-se só o e-mail: `SignupForm.clean_email` o recusa mesmo sem a linha.
  - Proteções: fora de `get_unconfirmed_users` (o cron de exclusão não o apaga), recusado por `delete_user_account`, fora da contagem
    do aviso de contas não confirmadas, do contador de usuários da home e dos `getOtherUsers` de `projects` e `resources`. Não recebe
    newsletter (inativo) nem aparece na listagem pública (`profileVisible=False`). Limites: o link do admin do aviso ainda o lista, e a ação
    "Send activation email" aplicada a ele falha no envio ao endereço `.invalid`.
  - Sem strings novas com `_()`: nada a traduzir. Testes: `SystemUserTestCase` em `accounts/tests.py` (16 casos).
  - _Requisitos: 6.6_
- [x] 8. Tratar a `ActivationTask` na ativação (O15, O21)
  - Concluído: `run_activation_tasks(request, user)` (`accounts/services.py`), chamada por `activate`, executa **todas** as
    tarefas do e-mail (sem caixa, por ordem de criação), apaga as que deram certo e devolve a primeira resposta (redirect). Cada
    tarefa roda em `transaction.atomic()` + `try/except`: se falha, o que ela gravou é desfeito, o erro vai ao `logger.exception`
    (só ids de tarefa e usuário) e a um `LogEntry` no usuário (id da tarefa e tipo da exceção, sem o texto), a ativação segue normal
    e nunca responde 500.
  - Decisão: sem constraint de uma tarefa por e-mail, pois impediria convites para projetos diferentes (caso legítimo; o `unique_together`
    já inclui `task_kwargs`), e o banco não precisa de migration. A tarefa que falha é **mantida**: continua listada aos editores do projeto
    (que podem removê-la) e `project_invitation` ainda a atende se o usuário abrir o link do convite; apagá-la perderia o convite em silêncio.
    Sem e-mail à equipe (o aviso é o `LogEntry` no admin e o log). Idempotência: o savepoint desfaz a execução parcial, então repetir é seguro.
  - Correção necessária em `projects.views.project_invitation`: a checagem da tarefa por e-mail passou a incluir `task_kwargs__project_id`
    (com dois convites, `get_object_or_404` levantava `MultipleObjectsReturned`, e um convite abria qualquer projeto).
  - Sem strings novas com `_()`: nada a traduzir. Testes: `ActivationTaskActivationTestCase` (13 casos) e `ProjectInvitationActivationTestCase`
    (2 casos) em `accounts/tests.py`.
  - _Requisitos: 9.5, 9.6_
- [x] 9. Gravar o ORCID no cadastro ou remover a leitura (O11)
  - Concluído (decisão do usuário: pôr o campo no formulário): `SignupForm.orcid`, opcional, com `clean_orcid`. Aceita o iD ou a
    URL `https://orcid.org/...` (normalizada para o iD, com `X` maiúsculo) e confere só o **formato** `0000-0000-0000-000X` e o
    dígito verificador (ISO 7064 mod 11-2); não consulta o orcid.org. Valor inválido: erro no campo e nenhuma conta criada.
    Em branco, o perfil fica com `orcid=None`.
  - `utilities.clean.validate_orcid` passou a conferir só o formato e o dígito verificador. Antes ele fazia um `GET` ao
    orcid.org a cada `Profile.save()` (sem `timeout`, e a exceção de rede não era a tratada), o que atrasaria ou derrubaria o
    cadastro; a edição do perfil também deixa de consultar o site. Novas funções: `normalize_orcid`.
  - Traduções: duas entradas novas em `locale/pt_BR` e `locale/es` (placeholder e mensagem de erro), compiladas sem rodar o
    `translate.sh`. Testes: `OrcidFormatTestCase` e `SignUpOrcidTestCase` em `accounts/tests.py`.
  - _Requisitos: 4.5_
- [x] 10. Fazer o link de ativação deixar de valer após a ativação mesmo se a conta for desativada (O7)
  - Concluído: `TokenGenerator._make_hash_value` (`accounts/tokens.py`) passou a somar `last_login` (sem microssegundos e sem fuso,
    como o Django) ao valor `pk + instante + is_active`. Ativar a conta autentica o usuário e preenche `last_login`; depois disso o
    link não confere mais, mesmo que o admin desative a conta (o `is_active` voltaria ao valor do link original). Qualquer login
    posterior muda `last_login` e também invalida o link (desejável: vale para o link de desbloqueio por força bruta).
  - Desenho: sem campo novo nem migration. Descartado um carimbo de ativação em coluna (migration só para isto) e a senha/e-mail no
    hash (mudariam o valor de contas não confirmadas). Com `last_login` nulo o valor é **idêntico ao antigo**, então os links já
    enviados a contas nunca confirmadas **continuam valendo** (teste reproduz o hash antigo). Quem já tinha entrado (link de
    desbloqueio) recebe um link novo a cada bloqueio, gerado com o `last_login` atual. A mesma classe serve ao e-mail do cadastro,
    ao `ActivationEmail` do djoser (inclusive o reenvio da equipe) e ao link de reativação, e todos ganham a correção.
  - Limite conhecido: conta nunca confirmada que o admin ativa **sem que ninguém entre** e desativa em seguida não tem marca de
    ativação (`last_login` segue nulo): o link volta a valer nesse intervalo, e o cron exclui a conta nunca confirmada após
    `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias. Fechar isso exigiria um carimbo persistente (migration) e invalidaria os links já enviados.
  - Testes: `ActivationLinkTestCase` (13 casos); a regressão da reativação falha com o `tokens.py` anterior (6 falhas).
  - _Requisitos: 8.4, 8.6_
- [x] ~~11. Dar uma saída de desenvolvimento para `EMAIL_TAG=DEV` (O14)~~ **Não será feita** (decisão do usuário)
  - Fica como está: com `EMAIL_TAG=DEV` a mensagem é descartada e a conta só se ativa pelo admin ou pelo shell
  - _Requisitos: 6.4_
- [x] 12. Corrigir as mensagens do cadastro (O17, O19, O23)
  - Concluído: (1) tradução pt-br de "Account created successfully" corrigida para "Cadastro realizado com sucesso" (es:
    "Registro realizado con éxito", no mesmo tom); (2) `SignUpView` deixou de usar `FormValidMessageMixin` e de enfileirar a
    mensagem: com a conta inativa, a tela `confirm-email.html` (com o aviso de falha do e-mail da tarefa 6) já diz o que fazer, e
    não há outro ponto que faça sentido (a ativação mostra "Thanks, you are in"); o msgid fica sem uso no código, com a tradução
    corrigida no `.po` (um `translate.sh` futuro o marcaria como obsoleto); (3) `SignupForm.__init__` define
    `fields['language'].initial` com o idioma da interface (`get_interface_language()`: `get_language()` em minúsculas, `es-ar` vira
    `es`, desconhecido cai em `LANGUAGE_CODE`) só em formulário não ligado, a cada instanciação; um `initial` passado pelo chamador
    prevalece e o valor enviado no POST não é tocado; (4) `confirm-email.html` deixou de repetir a frase (o msgid mudou, e as duas
    entradas dos `.po` foram atualizadas com as mesmas traduções; no pt-br "contato com a" virou "com o", pois o link agora é "Hub i3")
    e `confirmation-account.html` perdeu o `</div>` sobrando. O "Cívis" fixo já fora trocado na tarefa 6.
  - Traduções: só as entradas necessárias editadas à mão em `locale/pt_BR` e `locale/es` e `compilemessages` (sem `translate.sh`).
    Testes: `SignUpMessagesTestCase` (10 casos); o teste de idioma falha sem o `initial`.
  - _Requisitos: 1.6, 7.3, 7.4_
- [x] 13. Redirecionar para uma página de confirmação após o POST (O18)
  - Concluído: o cadastro concluído responde **302** para `GET /signup/done/` (`accounts:signup-done`, `SignUpDoneView`), padrão
    POST-redirect-GET; atualizar a tela não reenvia mais o formulário (antes o F5 reenviava o POST e caía em "e-mail já existe").
    Só o cadastro concluído redireciona: formulário inválido (200 com erros), honeypot (400) e limite por IP (429) ficam como estavam.
  - Desenho: `form_valid` grava na sessão a chave `signup_done` = `{'email', 'activation_failed', 'at'}` (só isto, nunca a senha; o
    `activation_failed` é o resultado da tarefa 6, `True` só se `send_new_user_email` devolveu `False`; com callback adiado fica `False`
    e a tela é a normal). A tela (`confirm-email.html`, agora com "Email address used: <strong>e-mail</strong>") lê a sessão e mostra o
    e-mail digitado e o aviso `activation_email_failed`/`unconfirmed_ttl_days` da tarefa 6. Continua sem mensagem do `messages` (tarefa 12).
  - Decisões: (1) a chave **não** é consumida (`pop`) na leitura, mas vale `SIGNUP_DONE_TTL` = 10 min (constante em `accounts/views.py`,
    `at` comparado com `time.time()`): o F5 mantém a tela e o aviso de falha, que se perderiam com `pop`, e o e-mail só fica exposto a
    esse navegador por pouco tempo; vencido, no futuro ou malformado, o valor é removido da sessão; (2) GET sem dado válido (visita
    direta, outro navegador, prazo vencido) redireciona (302) para `/signup/`, sem exibir nada e sem 500: é o passo natural de quem chega
    ali sem ter se cadastrado; (3) `never_cache` na tela (mostra o e-mail); (4) `AnonymousRequiredMixin` vale nas duas views; só GET (405).
  - Rota `signup/done/` em `accounts/urls.py`, sem colisão: `accounts` entra antes de `pages` (catch-all) e fora de `i18n_patterns`
    (só a home está dentro); nenhuma outra rota começa com `signup/`.
  - Traduções: uma entrada nova ("Email address used: <strong>%(signup_email)s</strong>") em `locale/pt_BR` e `locale/es` (não há `en`),
    compilada com `compilemessages`, sem `translate.sh`. Testes: `SignUpConfirmationPageTestCase` (25 casos); adaptados, sem enfraquecer,
    os de `SignUpTransactionTestCase`, `SignUpAbuseLimitTestCase`, `SignUpEmailFailureViewTestCase`, `SignUpEmailFailureDeferredTestCase`,
    `SignUpOrcidTestCase` e `SignUpMessagesTestCase` (POST agora 302; o GET seguinte, 200). Sem o redirect, 16 testes falham.
  - _Requisitos: 7.1, 7.2, 7.3_

- [x] 19. Alinhar a validade do link de ativação ao prazo de exclusão (O25)
  - Concluído: `TokenGenerator.check_token` (`accounts/tokens.py`) usa `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias (padrão 2) para a conta nunca
    confirmada (`is_unconfirmed`: inativa, `last_login` nulo, sem staff/superusuário, o critério do cron) e mantém `PASSWORD_RESET_TIMEOUT`
    (3 dias) para as demais. O prazo acompanha o setting, inclusive acima de 3 dias, e o link nunca sobrevive à conta.
  - Desenho: **um só gerador**, com o prazo escolhido pelo estado do usuário (o mesmo do hash: `is_active` e `last_login`), em vez de dois
    geradores. O mesmo `account_activation_token` serve ao e-mail do cadastro, ao `ActivationEmail` do djoser (inclusive o reenvio da equipe),
    ao `acc-reactive.html` (após o "Esqueci a senha") e à view `activate`, que não sabe qual gerador emitiu o link (`?reactivate` vem do cliente).
    Com dois geradores cada ponto de uso teria de escolher. A reativação de conta bloqueada que já tinha entrado (e a conta de equipe) segue com 3
    dias; o desbloqueio por força bruta e a redefinição de senha usam `default_token_generator` e não mudaram. `check_token` repete as verificações do
    Django 5.2.19 (`_make_token_with_timestamp`, `secret_fallbacks`, `_num_seconds`, `_now`) só trocando o prazo, porque o Django lê
    `PASSWORD_RESET_TIMEOUT` ali dentro sem ponto de extensão; um invólucro com teste extra cortaria um prazo maior que 3 dias. `last_login` no hash
    e a compatibilidade com links antigos (valor idêntico com `last_login` nulo) ficaram como na tarefa 10.
  - Efeito nos links já enviados: o link de uma conta nunca confirmada emitido há mais de 2 dias, e cuja conta ainda existe (o cron roda de hora em
    hora), passa a ser recusado em vez de valer até o 3º dia; aceitável, pois o cron a exclui em seguida. Os links dentro do prazo continuam
    valendo. `confirm-error.html` agora diz que a conta nova deve ser confirmada em N dias e que depois é excluída, e traz os links de cadastro (D1)
    e de login (`unconfirmed_ttl_days` no contexto).
  - E-mails: `acc_active_email.html` (pt-br, es, en) diz o prazo (`valid_days`, do mesmo gerador, via `activation_link_context` em `accounts/email.py`)
    e, para conta nunca confirmada, que depois dele o cadastro é excluído e pode ser refeito; sem número fixo. `acc-reactive.html` não cita prazo e não mudou.
  - Traduções: uma entrada nova (com plural) em `locale/pt_BR` e `locale/es`, compilada sem `translate.sh`. Testes: `ActivationLinkDeadlineTestCase`
    (14 casos); dois testes de `ActivationLinkTestCase` passaram a usar o prazo do setting; os de prazo falham (12) com o gerador que usa só `PASSWORD_RESET_TIMEOUT`.
  - _Requisitos: 10.10_
- [x] 20. Corrigir a exclusão da própria conta (O26, O27)
  - Concluído: `delete_user` (`accounts/views.py`) exige login (`login_required`, redirect ao login), aceita só GET/HEAD/POST (405 nos demais) e é
    `never_cache`. GET mostra `accounts/delete-account.html` (o que será apagado, formulário POST com `{% csrf_token %}`, link Cancelar para
    `profiles:show_self`) e não exclui. POST (CSRF do middleware) chama `delete_user_account(user, reason='deleted by the user',
    deleted_by=request.user)` sobre uma instância recarregada de `request.user`; sucesso: `auth.logout`, `messages.success` e redirect para `home`.
  - `UserDeletionError`: nada é excluído, a sessão fica e vai `messages.error(request, ...)` (chamada real; as atribuições `messages.error = ...`
    saíram), com texto próprio quando o bloqueio é `projects.Project` e outro para os demais, e redirect para `profiles:show_self`. Exceções
    inesperadas não são mais engolidas (resultam em 500, com a transação desfeita).
  - Segurança: sem id na URL e sem `next` lido (`id`, `user`, `pk`, `next` na query/corpo são ignorados; destinos fixos), então a conta excluída
    é sempre a de quem está logado e não há redirect aberto. Usuário de sistema: recusado por `delete_user_account` (e inativo, não loga). Superusuário
    e staff, inclusive o único superusuário: aceitos, como decide `delete_user_account` (Requisito 14.9).
  - Links: nenhum template, JS ou `.py` do repositório apontava para `/delete/` (nem por `accounts:delete`); não havia botão a trocar, e não foi criado
    um em `profiles` (fora do escopo). A rota segue em `accounts/urls.py` (`name="delete"`, `delete/`).
  - Traduções: oito entradas novas em `locale/pt_BR` e `locale/es` (o "Cancel" já existia), compiladas sem `translate.sh`. Testes:
    `DeleteOwnAccountTestCase` (16 casos); com a view antiga, 22 verificações falham e 2 dão erro.
  - _Requisitos: 14.11_
- [x] 21. Tirar o nome e o e-mail do log de criação do perfil (O28)
  - Concluído: `create_profile_handler` (`profiles/signals.py`) registra `New user profile for user id=<id> created` no logger
    `project`, com formatação preguiçosa; antes interpolava `str(instance)` (nome e e-mail). Teste: `ProfileCreationLogTestCase`
    em `accounts/tests.py` (falha com o código anterior). Linhas de log já gravadas em produção continuam com os dados; girar ou
    apagar esses arquivos é uma ação operacional, fora do código.

## Prioridade baixa
- [ ] 14. Declarar uma vez a rota `activate` (O22)
- [ ] 15. Mover `AUTH_PASSWORD_VALIDATORS` e `PASSWORD_HASHERS` para `base.py` (O10)
  - _Requisitos: 2.9_
- [ ] 16. Expor a ativação por POST (botão na página) em vez de GET, se for um requisito (O8)
  - _Requisitos: 8.7_
- [ ] 17. Reavaliar a mensagem de e-mail duplicado (O6)
  - _Requisitos: 3.5_
- [ ] 18. Criar testes do cadastro (O24)
  - Cobrir: formulário válido e inválido, unicidade (inclusive caixa), perfil e idioma, newsletter, e-mails (com
    `locmem`), ativação (token válido, usado, adulterado, expirado), `ActivationTask` e falha de e-mail
  - _Requisitos: todos_

## Verificação
Para cada tarefa: `uv run manage.py check`, `uv run manage.py makemigrations --check --dry-run`,
`uv run ruff check` e o teste correspondente (`uv run manage.py test accounts`). Repetir o roteiro de `design.md`
para a observação tratada.
