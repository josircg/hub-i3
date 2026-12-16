# Design — Rotina de cadastro de usuários (`/signup/`)

## Visão geral
O cadastro é uma `CreateView` do Django (`SignUpView`) sobre o `UserCreationForm` do `django-authtools`. Ela cria um
usuário **inativo**, deixa o sinal `post_save` criar o `Profile`, opcionalmente registra o `Subscriber` da newsletter e
envia o e-mail de ativação. O titular ativa a conta em `/activate/<uidb64>/<token>/`, que também autentica a sessão e
executa a `ActivationTask` pendente. Não há tarefa assíncrona: tudo acontece dentro da requisição.

## Arquivos
| Arquivo | Papel |
|---|---|
| `accounts/urls.py` | rotas `signup/`, `signup/done/` (`signup-done`), `delete/` (`delete`) e `activate/<uidb64>/<token>/` (esta última aparece **duas vezes**, idêntica) |
| `accounts/views.py` | `SignUpView` (decorada com `check_honeypot`), `SignUpDoneView` (tela de confirmação, `never_cache`), `SIGNUP_DONE_SESSION_KEY`/`SIGNUP_DONE_TTL`, `activate` e `delete_user` (exclusão da própria conta, O26/O27) |
| `accounts/forms.py` | `SignupForm` (herda `authtools.forms.UserCreationForm`); renderiza o campo honeypot `signup` |
| `accounts/ratelimit.py` | limite de cadastros por IP (`signup_retry_after`, `register_signup`), usado pela view e pelo serializer |
| `accounts/permissions.py` | `PasswordResetOrStaffResendActivation`: fecha `resend_activation` do djoser ao público |
| `accounts/serializers.py` | `UserCreateSerializer` (djoser): e-mail único sem caixa e limite por IP (429) |
| `accounts/tokens.py` | `TokenGenerator` / `account_activation_token` (hash com `pk`, instante, `is_active` e `last_login`; validade por estado da conta: `timeout_seconds`, `valid_days`, `is_unconfirmed`) |
| `accounts/email.py` | `send_new_user_email` (um `try` por mensagem; devolve se a ativação saiu), `_record_email_failure`, `send_activation_email`, `activation_link_context` (link, `valid_days`, `unconfirmed`), `send_welcome_email`; classes djoser (`ActivationEmail`, `ConfirmationEmail`, `PasswordResetEmail`) |
| `accounts/models.py` | `ActivationTask` |
| `accounts/system_user.py` | usuário de sistema do `log_message`: `SYSTEM_USER_EMAIL`, `get_system_user`, `exclude_system_user` |
| `accounts/migrations/0002_system_user.py` | cria o usuário de sistema (e o `Profile`); reversível |
| `accounts/services.py` | `delete_user_account`, `UserDeletionError`, `get_unconfirmed_users`, `delete_unconfirmed_users` |
| `accounts/cron.py` | `SendNotConfirmedUsersCronJob` e `DeleteNotConfirmedUsersCronJob` (só em produção) |
| `accounts/templates/accounts/signup.html`, `confirm-email.html` (tela de `signup/done/`), `confirmation-account.html`, `confirm-error.html` (orienta a se cadastrar de novo, O25), `delete-account.html` (confirmação da exclusão da própria conta, O26) | páginas |
| `accounts/templates/accounts/emails/{pt-br,es,en}/` | `acc_active_email.html`, `welcome_email.html`, `notify_new_user.html`, `acc-reactive.html` |
| `profiles/apps.py`, `profiles/signals.py` | conecta `create_profile_handler` ao `post_save` do usuário |
| `profiles/models.py` | `BaseProfile` / `Profile` |
| `contact/models.py`, `contact/managers.py` | `Subscriber`, `subscribe()` |
| `eucs_platform/__init__.py` | `send_email` |
| `eucs_platform/logger.py` | `log_message` (usa `get_system_user()` quando não há usuário) |

## Formulário (`SignupForm`)
| Campo | Origem | Regras |
|---|---|---|
| `email` | `User.email` | `EmailField`, até 255, único por `get_by_natural_key` (normaliza só o domínio); `input_type=email` |
| `name` | `User.name` | `CharField` até 255, obrigatório |
| `language` | formulário | `ChoiceField(settings.TRANSLATED_LANGUAGES)`, obrigatório; `initial` = idioma da interface (`get_interface_language()`), calculado em `__init__` só se o formulário não está ligado: `get_language()` em minúsculas, variante (`es-ar`) reduzida a `es`, desconhecido em `settings.LANGUAGE_CODE`; um `initial` do chamador prevalece |
| `password1`, `password2` | `UserCreationForm` | iguais; `validate_password` aplicado a `password2` com a instância (validação de similaridade) |
| `orcid` | `Profile.orcid` | `CharField` até 50, opcional; `clean_orcid` aceita o iD ou a URL do orcid.org, grava o iD normalizado e confere formato e dígito verificador (`utilities.clean`), sem acesso à rede |
| `newsletter` | formulário | `BooleanField`, opcional |

O layout (crispy) mostra e-mail, nome, idioma, ORCID, senha, confirmação e newsletter, e o botão "Sign up".

## Fluxo do `POST /signup/`
```mermaid
sequenceDiagram
    participant V as Visitante
    participant S as SignUpView
    participant D as SignUpDoneView
    participant DB as Banco
    participant P as profiles (sinal)
    participant C as contact
    participant M as E-mail
    V->>S: POST /signup/ (CSRF)
    S->>S: AnonymousRequiredMixin; check_honeypot (campo signup)
    alt honeypot ausente ou preenchido
        S-->>V: 400 (nada é criado)
    end
    S->>S: SignupForm.is_valid()
    alt formulário inválido
        S-->>V: 200 com erros (nada é criado)
    else IP acima do limite (signup_retry_after)
        S-->>V: 429 + Retry-After (nada é criado)
    else válido
        rect rgb(235, 245, 235)
        Note over S,C: transaction.atomic()
        S->>DB: form.save(commit=False); is_active=False; user.save() (uma gravacao)
        DB-->>P: post_save(created) -> Profile
        S->>DB: Profile.orcid (cleaned_data, ou None se vazio); language
        opt newsletter marcada
            S->>C: Subscriber.subscribe() (valid=False; vira True na ativacao)
        end
        S->>DB: user.refresh_from_db()
        S->>S: transaction.on_commit(_send_emails)
        end
        DB-->>S: commit
        S->>M: send_new_user_email: ativacao ao usuario (try) e aviso a equipe (outro try)
        M-->>S: activation_sent (True/False); falhas vao ao logger.exception e ao LogEntry
        S->>S: register_signup (conta 1 no IP)
        S->>S: session['signup_done'] = {email, activation_failed, at} (nunca a senha)
        S-->>V: 302 Location: /signup/done/
    end
    V->>D: GET /signup/done/ (cookie de sessao)
    alt sessao com dado valido (ate SIGNUP_DONE_TTL = 10 min)
        D-->>V: 200 confirm-email.html (e-mail digitado; aviso se a ativacao falhou). A chave fica: o F5 repete a tela
    else sem dado, vencido ou malformado
        D-->>V: 302 /signup/ (nada exibido; valor invalido removido da sessao)
    end
```

Antes de `form_valid`, o decorator `check_honeypot` (`field_name='signup'`) recusa com 400 o POST sem o campo ou com ele preenchido. Em `form_valid`, `signup_retry_after(request)` devolve os segundos até liberar uma vaga quando o IP já tem `SIGNUP_RATE_LIMIT_MAX` cadastros na janela; nesse caso a view reexibe o formulário com 429 e `Retry-After`. `register_signup` conta o cadastro depois do commit. O contador é uma lista de instantes no cache padrão (`DatabaseCache`), chaveada pelo hash do IP; a conferência e a contagem não são atômicas.

Passos de `SignUpView.form_valid` (`accounts/views.py`). Não chama `super().form_valid(form)`, que gravaria o usuário
ativo (padrão do model):
1. Dentro de `transaction.atomic()`: `form.save(commit=False)` (a senha já sai com hash), `is_active=False` e `save()`
   (única gravação); o sinal `post_save` cria o `Profile` na mesma transação; `form.save_m2m()`.
2. `get_object_or_404(Profile, user_id=...)`; grava `orcid` (o iD já normalizado e validado pelo formulário, ou `None`) e `language`.
3. Se `newsletter`, `Subscriber.objects.subscribe(name, email)` (`valid=False`; a ativação marca `valid=True`).
4. `user.refresh_from_db()` e `transaction.on_commit(_send_emails)`: os e-mails só saem se a transação for
   confirmada; uma falha em qualquer passo desfaz usuário, perfil e assinante e não envia e-mail. `_send_emails` chama
   `send_new_user_email(user)` e guarda o retorno (`activation_sent`) em um dicionário local da requisição.
5. Fora da transação, grava `request.session['signup_done'] = {'email': user.email, 'activation_failed': activation_sent is False,
   'at': int(time.time())}` e responde `redirect('accounts:signup-done')` (302). Nenhuma mensagem do framework `messages` é
   enfileirada (a view não usa mais o `FormValidMessageMixin`): a conta está inativa e a tela diz o que fazer.

### Tela de confirmação (`GET /signup/done/`, O18)
`SignUpDoneView` (`AnonymousRequiredMixin` + `TemplateView`, `never_cache`, só GET) lê `request.session['signup_done']`:
- **Dado válido** (`dict` com `email` `str`, `activation_failed` `bool`, `at` `int`, e `0 <= agora - at <= SIGNUP_DONE_TTL`):
  200 com `confirm-email.html` e `signup_email`. SE `activation_failed`, o contexto leva também `activation_email_failed` e
  `unconfirmed_ttl_days` (`settings.UNCONFIRMED_ACCOUNT_TTL_DAYS`), e o template mostra o aviso no lugar do pedido para conferir a caixa.
- **Sem dado, vencido, no futuro ou malformado:** 302 para `accounts:signup`; o valor inválido é removido da sessão. Nada é exibido
  nem levanta 500.

Decisões:
| Ponto | Escolha | Motivo |
|---|---|---|
| Chave da sessão | `signup_done`, com só `email`, `activation_failed` e `at` | o mínimo para a tela; a senha nunca entra |
| Consumir (`pop`) ou prazo | **prazo de 10 min** (`SIGNUP_DONE_TTL`), sem consumir na leitura | o F5 mantém a tela e o aviso de falha do e-mail (com `pop` o aviso se perderia e o titular veria o formulário); o e-mail fica exposto só ao navegador que se cadastrou e só por 10 min. Sem `pop` e sem prazo, o e-mail ficaria na sessão até ela expirar (2 semanas) |
| GET sem dado válido | redirecionar para `/signup/` | quem chega ali sem se cadastrar (favorito, outro navegador, prazo vencido) precisa do formulário; a tela não tem o que mostrar. A home também serviria; o formulário é o passo seguinte natural |
| Exibir o e-mail | sim, escapado, só na tela de `signup/done/` | o usuário confere erro de digitação; risco limitado ao prazo curto e ao navegador do cadastro |
| Cache | `never_cache` | a página traz dado pessoal; o botão "voltar" e proxies não devem guardá-la |
| Rota | `signup/done/`, em `accounts`, fora de `i18n_patterns` | `accounts` vem antes de `pages` (catch-all) e nenhuma outra rota começa com `signup/` |

Não há `ATOMIC_REQUESTS`, então a gravação da sessão (middleware) ocorre depois do commit do usuário. Se a gravação da sessão
falhasse, a conta já existiria e o visitante cairia em `/signup/` pelo GET sem dado (sem 500 na tela de confirmação).

Em teste (`TestCase`), os callbacks de `on_commit` só rodam com `captureOnCommitCallbacks(execute=True)`.

### Falha de e-mail (O12)
O e-mail sai em `on_commit`, depois do commit: um erro de envio não pode desfazer a conta, e a resposta ainda não foi montada.
Como não há `ATOMIC_REQUESTS`, o `on_commit` do bloco `transaction.atomic()` da view roda **ao sair do bloco**, de forma síncrona e
antes do redirect. Por isso o desenho é o mais simples possível: `send_new_user_email` **devolve** se o e-mail de ativação saiu
(`True`/`False`), `_send_emails` guarda o valor e a view o grava na sessão (`activation_failed`) para a tela de confirmação. Descartadas:
- enviar fora do `on_commit`, depois do bloco: perde a garantia da tarefa 1 (não sair e-mail se a transação for desfeita) quando
  houver transação externa;
- usar mensagens do `messages`: a conta está inativa e a tela já orienta; o resultado vai na chave `signup_done` da sessão, junto
  com o e-mail (tarefa 13, O18), e a tela de confirmação (`GET /signup/done/`) mostra o aviso após o redirect;
- fila/tarefa assíncrona: o projeto não tem e a tarefa não pede.

Dentro de `send_new_user_email`, cada mensagem tem seu próprio `try`:
1. e-mail de ativação ao usuário (no idioma do perfil); falha → `activation_sent=False`;
2. aviso à equipe (sempre em pt-br), com `activation_failed` e `ttl_days` no contexto, para a equipe ver que a ativação falhou e pode
   reenviá-la (`resend_activation`, só da equipe). Falha → registrada, sem mudar `activation_sent`.

`_record_email_failure(user, step, error)` roda dentro do `except`: `logger.exception` (logger `project`; mensagem só com a etapa e o id
do usuário, sem nome nem e-mail) e `log_message` (`LogEntry`) dentro de um `try` próprio: se o `LogEntry` falhar (por exemplo, banco indisponível)
o erro vai a um segundo `logger.exception` e nada é propagado. O traceback gravado pelo `logger.exception` é o da exceção do SMTP e pode
conter o endereço, conforme a mensagem do servidor; isso fica no arquivo de log do servidor.

A tela de aviso orienta o titular de forma coerente com a D1: pedir o reenvio pelo contato (só a equipe reenvia) ou esperar
`UNCONFIRMED_ACCOUNT_TTL_DAYS` dias e se cadastrar de novo, porque a conta nunca confirmada é excluída e o e-mail volta a ficar livre.
Se um dia houver transação externa, o callback é adiado e a tela é a de sempre (a falha continua registrada e a equipe é avisada);
`SignUpEmailFailureDeferredTestCase` documenta esse limite.

## Estados da conta
| Estado | `is_active` | `last_login` | Como entra | Como sai |
|---|---|---|---|---|
| Inexistente | — | — | — | cadastro válido |
| Inativa (não confirmada) | falso | nulo | cadastro | link de ativação; **exclusão automática após 2 dias**; exclusão pelo admin |
| Ativa | verdadeiro | preenchido ao entrar | ativação | desativação pelo admin; bloqueio por força bruta |
| Inativa (bloqueada) | falso | preenchido ou nulo | admin ou `BruteForceProtectionMiddleware` | link de reativação (`acc-reactive.html` com `?reactivate`) |

## Token de ativação
- `uid` = `urlsafe_base64_encode(pk)`.
- `token` = `PasswordResetTokenGenerator` do Django, com `_make_hash_value = f'{pk}{timestamp}{is_active}{last_login}'`, onde
  `last_login` é vazio se nulo e, senão, sem microssegundos nem fuso (como no Django). O hash usa `SECRET_KEY`; **não** inclui a
  senha nem o e-mail, ao contrário do token padrão de reset (incluí-los mudaria o valor dos links já enviados).
  A mesma instância (`account_activation_token`) gera o link do cadastro, o do `ActivationEmail` do djoser (inclusive o reenvio da
  equipe) e o de reativação por desbloqueio, e confere o da view `activate`.
- Validade (O25): depende do estado da conta, que o próprio hash já amarra (`is_active` e `last_login`). `TokenGenerator.timeout_seconds(user)`:
  conta **nunca confirmada** (`is_unconfirmed`: inativa, `last_login` nulo, sem `is_staff` nem `is_superuser`, o critério do cron) vale
  `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias (padrão 2); qualquer outra (reativação de conta bloqueada que já tinha entrado, conta de equipe)
  mantém `PASSWORD_RESET_TIMEOUT` (padrão do Django 5.2, 259200 s = 3 dias), que segue valendo para os links de redefinição de senha
  (`default_token_generator`, intocado). O link do cadastro deixa de valer exatamente quando o cron passa a selecionar a conta, então
  nunca sobrevive a ela.
  - **Desenho:** um só gerador, com o prazo escolhido em `check_token` pelo estado do usuário, em vez de dois geradores. Com dois, cada ponto
    de uso teria de escolher (`send_activation_email` serve ao cadastro e à reativação) e `activate`, que confere o link, não sabe qual gerador
    o emitiu (o `?reactivate` vem do cliente e não serve de prova). O estado usado é o do hash: um link que ainda confere pertence ao estado em que
    foi emitido, então emissão e conferência concordam. Os outros usos do gerador (`ActivationEmail` do djoser, inclusive o reenvio da equipe;
    `acc-reactive.html` depois do "Esqueci a senha"; a ativação) ficam corretos sem mudar de chamada. O link de desbloqueio por força bruta usa
    `default_token_generator` (redefinição de senha), não este gerador.
  - **`check_token` reescrito:** o Django aplica `PASSWORD_RESET_TIMEOUT` dentro de `check_token`, sem ponto de extensão; um invólucro que só
    somasse um teste mais rígido limitaria `UNCONFIRMED_ACCOUNT_TTL_DAYS` maior que 3 a 3 dias. O método repete as verificações do Django 5.2
    (`_make_token_with_timestamp`, `secret_fallbacks`, `_num_seconds`, `_now`) trocando só o prazo; `.venv` tem Django 5.2.19. Ao subir de
    versão, conferir `PasswordResetTokenGenerator.check_token`.
  - **Efeito nos links já enviados:** um link emitido há mais de `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias, de uma conta que ainda existe (o cron
    roda de hora em hora), passa a ser recusado em vez de valer até o 3º dia. É aceitável: o cron a excluiria em seguida, e a página de
    link inválido (`confirm-error.html`) diz que a conta nova deve ser confirmada em N dias, que depois disso ela é excluída e leva aos
    links de **cadastro** (D1) e de **login** (quem já confirmou). Links de reativação de contas que já entraram e de contas de equipe
    não mudam de prazo. Mudar o setting vale também para links já emitidos (o prazo é lido na conferência).
  - **Texto dos e-mails:** `acc_active_email.html` (pt-br, es, en) diz por quantos dias o link vale (`valid_days`, do mesmo gerador) e, se a conta
    é nunca confirmada (`unconfirmed`), que depois disso o cadastro é excluído e pode ser refeito com o mesmo e-mail. `acc-reactive.html` e o
    e-mail de desbloqueio não mudaram.
- Uso único: ao ativar, `is_active` muda e `activate` autentica o usuário, o que preenche `last_login`; o hash deixa de bater e
  **não volta** a bater se o admin desativar a conta depois (O7 resolvido), porque `last_login` continua preenchido. Um login
  posterior também muda `last_login` e invalida links emitidos antes dele.
- Compatibilidade: com `last_login` nulo o valor do hash é idêntico ao formato anterior (só `pk`, instante e `is_active`), então os links
  já enviados a contas nunca confirmadas continuam válidos (até o prazo de `UNCONFIRMED_ACCOUNT_TTL_DAYS`); só perde a validade o link de quem já tinha entrado, que é justamente o caso
  a fechar. Links de reativação (desbloqueio) enviados antes da mudança a quem já tinha entrado também deixam de valer e a pessoa
  pede outro pelo "Esqueci a senha"; o prazo desses links é curto (3 dias).
- Limite: a conta nunca confirmada que o admin ativa e desativa sem que ninguém entre mantém `last_login` nulo; o link volta a valer
  até o cron excluir a conta (2 dias). Um carimbo de ativação persistente fecharia o caso, mas exige migration e invalidaria os links
  já enviados; foi descartado.
- `activate` usa `auth.login(request, user)` sem informar o backend, o que só funciona porque
  `AUTHENTICATION_BACKENDS` tem um único backend.

## Ativação (`GET /activate/<uidb64>/<token>/`)
1. Decodifica o `uid` e busca o usuário; qualquer `TypeError`, `ValueError`, `OverflowError` ou `DoesNotExist` vira
   "usuário nulo".
2. Token inválido, expirado ou usuário nulo → `confirm-error.html` (200), com `unconfirmed_ttl_days`: a página explica o prazo, manda se cadastrar de novo e leva ao login.
3. Token válido: `is_active=True; save()`; dentro de `translation.override(profile.language)`:
   - se não há `?reactivate`, `send_welcome_email`;
   - `auth.login(request, user)`;
   - `run_activation_tasks(request, user)`: para cada `ActivationTask` do e-mail (`email__iexact`, por `pk`), em `transaction.atomic()` e `try/except`:
     `execute_task(request=request)` → `task.delete()`; a que falha é desfeita, registrada e mantida; devolve a primeira resposta;
   - sem resposta de nenhuma tarefa, `confirmation-account.html`;
   - `set_language_preference(response, language)` (cookie `django_language`).

`ActivationTask.execute_task` importa `task_module`, obtém `task_name` e chama com `task_kwargs` mais `request`.

## Exclusão de contas (`accounts/services.py`)
### Função `delete_user_account(user, *, reason='', deleted_by=None)`
1. `pk` nulo → `ValueError`.
2. Se o usuário é o usuário de sistema (e-mail reservado, O9), levanta `UserDeletionError(pk, {'accounts.SystemUser'})`: excluí-lo
   apagaria em cascata os `LogEntry` que ele assinou.
   Se é `creator` de algum `Project`, levanta `UserDeletionError(pk, {'projects.Project'})` sem excluir nada. Nenhum
   projeto é excluído por esta função.
3. `transaction.atomic()`: `user.delete()`; `connection.check_constraints()`.
4. `ProtectedError` e `RestrictedError` viram `UserDeletionError(pk, blockers)`, com os rótulos dos models bloqueadores.
   `IntegrityError` (restrição do banco, relação `DO_NOTHING` de `Digest.creator`) vira `UserDeletionError(pk)` e o `pk` da instância é
   restaurado. Nos dois casos a transação é desfeita.
5. Em caso de sucesso, `logger.info` com id, motivo, quem pediu e a contagem removida (sem dados pessoais); devolve a contagem.

`check_constraints()` está lá porque as chaves estrangeiras do Django são `DEFERRABLE INITIALLY DEFERRED`: sem ele a violação só
apareceria no `commit`, fora da função (e, em teste ou dentro de outra transação, depois dela).
`check_constraints()` verifica a conexão toda: se a transação do chamador já tem uma violação pendente de outra operação, a
função falha com a mesma mensagem genérica.

### Relações do `User` na exclusão
| Regra | Models | Efeito |
|---|---|---|
| `CASCADE` (26) | `Event`, `Organisation`, `Platform`, `Project`, `Resource`, `TranslatedProject`, `Profile`, `Likes`, `FollowedProjects`, `BookmarkedResources`, `SavedResources`, `ProjectPermission`, `ResourcePermission`, `OrganisationPermission`, `LogEntry`, `Token`, `DashboardPreferences`, tokens e aplicações OAuth/OIDC | são apagados junto |
| `PROTECT` (2) | `DossierCurator.curator`, `DossierObject.creator` | bloqueiam |
| `RESTRICT` (1) | `Policy.creator` | bloqueia |
| `DO_NOTHING` (1) | `Digest.creator` | o banco recusa (`IntegrityError`) |
| `SET_NULL` (1) | `oidc_provider.Client.owner` | fica sem dono |
| M2M | `Project.editors`, `Dossier.users`, `Post.authors` | só a ligação sai; o conteúdo permanece |

Bloqueio indireto: a organização de um usuário é apagada em cascata, e `Project.mainOrganisation` é `PROTECT`; se um projeto de
**outra pessoa** usa essa organização, a exclusão do usuário é bloqueada (`blockers = ('projects.Project',)`).

### Job `DeleteNotConfirmedUsersCronJob`
- `code='eucs_platform.delete_not_confirmed_users'`, `RUN_EVERY_MINS=60`, registrado em `production.py`. O `runcrons` precisa
  ser chamado por um agendador externo, como os demais jobs.
- `do()` chama `delete_unconfirmed_users()` e **devolve um texto**: o `django_cron` grava o retorno em `CronJobLog.message` e
  chama `len()` nele (retornar `None` quebraria o registro).
- `get_unconfirmed_users`: `is_active=False`, `last_login` nulo, `date_joined` anterior a `now - TTL`, sem `is_staff` nem
  `is_superuser` e sem o usuário de sistema (O9). O TTL vem de `settings.UNCONFIRMED_ACCOUNT_TTL_DAYS` (`base.py`, variável de ambiente, padrão 2).
- `delete_unconfirmed_users`: lista os `pk`; para cada um, `transaction.atomic()` + `select_for_update()` com a mesma consulta (se a
  conta foi confirmada entre a listagem e a exclusão, ela sai da consulta e é pulada) + `delete_user_account`. `UserDeletionError`
  vira um aviso no log e a conta é contada como falha.
- O e-mail liberado volta a poder ser cadastrado. `delete_user_account` apaga também o `Subscriber` do e-mail (sem diferenciar caixa); o `ActivationTask` não é tocado.

### Exclusão da própria conta (`/delete/`, O26, O27)
`delete_user` (`accounts/views.py`) usa `@login_required` (redireciona o anônimo para `LOGIN_URL?next=/delete/`, em GET e em POST),
`@require_http_methods(['GET', 'HEAD', 'POST'])` (405 para os demais) e `@never_cache`.
```mermaid
sequenceDiagram
    participant U as Usuário
    participant V as delete_user
    participant S as delete_user_account
    U->>V: GET /delete/
    alt anônimo
        V-->>U: 302 /login/?next=/delete/
    else logado
        V-->>U: 200 delete-account.html (texto do que será apagado, formulário POST com CSRF, link Cancelar para profiles:show_self). Nada é excluído
    end
    U->>V: POST /delete/ (csrfmiddlewaretoken)
    alt sem token CSRF
        V-->>U: 403 (middleware; nada é excluído)
    else anônimo
        V-->>U: 302 /login/?next=/delete/
    else logado
        V->>S: delete_user_account(user, reason='deleted by the user', deleted_by=request.user)
        alt UserDeletionError
            S-->>V: nada excluído (rollback)
            V-->>U: 302 profiles:show_self + messages.error (continua logado)
        else sucesso
            S-->>V: contagem removida
            V->>V: auth.logout(request); messages.success
            V-->>U: 302 home
        end
    end
```
- **Sem id e sem destino na requisição:** a conta excluída é sempre `request.user` (recarregada do banco em outra instância, porque a função
  limpa o `pk`); `id`, `user`, `pk` e `next` na query ou no corpo são ignorados, e os dois redirects são fixos (`profiles:show_self`, `home`), então
  não há redirect aberto. Só o `?next=` que o `login_required` põe no redirect ao login existe, e o `LoginView` do Django o valida.
- **Mensagens:** `messages.error(request, ...)` e `messages.success(request, ...)` são chamadas reais (a atribuição `messages.error = '...'` do código
  anterior foi removida). Erro, conforme `UserDeletionError.blockers`: com `projects.Project`, "Your account cannot be deleted because you
  registered projects. Please contact the Hub i3 team."; nos demais casos, "Your account cannot be deleted because other content depends on it.
  Please contact the Hub i3 team." (os rótulos dos models bloqueadores não vão à tela). Sucesso: "Your account has been deleted." O logout vem
  **antes** do `messages.success`, porque `logout` limpa a sessão. Textos em pt-br, es e en (`.po` de `pt_BR` e `es`).
- **Quem decide quem pode ser excluído:** `delete_user_account`. O usuário de sistema é recusado (e é inativo, então nem chega à view);
  superusuário e conta de staff são aceitos (Requisito 14.9), inclusive o único superusuário; a view não acrescenta regra.
  Quem criou projeto é recusado (`UserDeletionError`), com a mensagem acima.
- **Exceções inesperadas** (por exemplo o banco fora do ar) não são mais engolidas por um `except Exception` com mensagem errada: a transação
  da função é desfeita e a requisição responde 500, como em qualquer outra view.
- **Quem chama a URL:** nenhum template, JavaScript ou código do repositório linkava `/delete/` (busca por `delete`, `accounts:delete` e `/delete/` em
  `*.html`, `*.js` e `*.py`); a única entrada era digitar a URL. Não foi criado botão em `profiles`: a tela de confirmação (`GET`) serve de destino de um
  link futuro, e o botão que efetiva é o formulário POST dela.
## Usuário de sistema (`accounts/system_user.py`, O9)
`log_message(instance, message, user=None)` grava um `LogEntry` (que exige um usuário). Sem `user`, o autor é o **usuário de sistema**:
- **Identificado pelo e-mail reservado** `system@hub-i3.invalid` (`SYSTEM_USER_EMAIL`), nunca pelo nome. O domínio `.invalid` (RFC 2606) não
  recebe e-mail. `name='sys'` é só um rótulo e pode se repetir (a unicidade é do e-mail).
- `is_active=False`, senha inutilizável (`make_password(None)`), sem `is_staff`/`is_superuser`; o `Profile` tem `profileVisible=False`.
  Não faz login, não recebe a newsletter (tipo 1 usa `is_active=True`), não entra na listagem pública de perfis nem no índice de busca.
- **Criação:** a migration `accounts.0002_system_user` (idempotente) cria o usuário e o `Profile` (modelos históricos não disparam o
  `post_save`, e a lista de usuários do admin lê `user.profile`). `get_system_user()` usa `get_or_create(email=...)`: cria na hora se a linha
  sumiu (por exemplo depois do `flush` de um `TransactionTestCase` ou de uma exclusão pelo admin) e é segura sob concorrência (e-mail único).
  Sem cache: uma consulta por chamada.
- **Reversão:** a migration remove o usuário só se ele não assinou nenhum `LogEntry` (`LogEntry.user` é `CASCADE`: remover apagaria a auditoria);
  senão ele fica e a migração para frente o encontra de novo.
- **Usuário `sys` já existente** (criado pela versão antiga com e-mail vazio, ou uma pessoa que se cadastrou com esse nome): fica intacto e
  não é reaproveitado; o usuário de sistema é outro, com e-mail próprio.
- **Decisão (reservar o nome × não usar o nome como chave):** não usar o nome como chave. Reservar o nome exigiria validar o nome no
  cadastro, na API, no admin e no perfil, e ainda deixaria `MultipleObjectsReturned` possível para os `sys` já gravados; a chave por e-mail
  usa a unicidade que o banco já garante. O que se reserva é o **e-mail**: `SignupForm.clean_email` recusa `system@hub-i3.invalid` mesmo
  se a linha não existir (a API de criação é só da equipe; um e-mail já existente é recusado pela unicidade do banco).
- **Onde o usuário de sistema é excluído de propósito:** `get_unconfirmed_users` (o `DeleteNotConfirmedUsersCronJob` não o apaga, embora
  seja inativo e nunca tenha logado), `delete_user_account` (recusa), a contagem do `SendNotConfirmedUsersCronJob`, o contador de usuários
  da home (`Profile.objects`) e os seletores de usuários de `projects` e `resources` (`getOtherUsers`). **Limites:** o link do e-mail ao
  administrador (`?last_login__isnull=True&is_active=False`) ainda lista o usuário de sistema; e a ação "Send activation email" do admin,
  se aplicada a ele, tenta enviar para o endereço `.invalid` (falha e é registrada, sem efeito).

## E-mails
| Mensagem | Quando | Destinatário | Idioma | Template | Assunto (en) |
|---|---|---|---|---|---|
| Ativação | cadastro | usuário | do perfil | `accounts/emails/<lang>/acc_active_email.html` | `[TAG] Activate your account!` |
| Aviso de cadastro | cadastro | `EMAIL_RECIPIENT_LIST` (1 mensagem) | `LANGUAGE_CODE` (pt-br) | `.../pt-br/notify_new_user.html` | `[TAG] Cadastro de novo usuário` (pt) |
| Boas-vindas | ativação | usuário | do perfil | `.../<lang>/welcome_email.html` | `[TAG] Welcome!` |
| Reativação | desbloqueio | usuário | idioma ativo | `.../<lang>/acc-reactive.html` | `[TAG] Activate your account!` |

`send_email` prefixa o assunto com `[EMAIL_TAG]` e **não envia nada** quando `EMAIL_TAG == 'DEV'`. As duas mensagens do
cadastro estão em blocos `try` separados (O12): uma falha na primeira não impede a segunda, e nenhuma falha é propagada.

## Dados afetados
| Tabela / model | Efeito |
|---|---|
| `authtools.User` | linha nova, `is_active=False`; gravada uma vez, na mesma transação do perfil e do assinante |
| `profiles.Profile` | criado pelo sinal; `language` e `orcid` gravados pela view |
| `contact.Subscriber` | criado `valid=False` quando `newsletter` marcada (um existente não é alterado); `valid=True` na ativação |
| `accounts.ActivationTask` | lidas e executadas na ativação; apagadas se deram certo, mantidas se falharam |
| `admin.LogEntry` | `log_message` em falha de e-mail (ativação ou aviso à equipe); assinado pelo usuário de sistema (`system@hub-i3.invalid`, criado pela migration `accounts.0002`, ou na hora se faltar) |

## Configuração relevante
| Configuração | Valor / efeito |
|---|---|
| `PASSWORD_RESET_TIMEOUT` | 259200 s (padrão do Django, não definido em `base.py`); validade dos links de redefinição de senha e do desbloqueio por força bruta e do link de ativação das contas que não são "nunca confirmadas" (reativação, equipe) |
| `AUTH_PASSWORD_VALIDATORS` | 4 validadores, **só em `production.py`** |
| `PASSWORD_HASHERS` | Argon2 primeiro, **só em `production.py`** |
| `EMAIL_TAG` | prefixo do assunto; `DEV` desliga o envio |
| `EMAIL_RECIPIENT_LIST` | destinatários do aviso de cadastro (`.env`, lista) |
| `DOMAIN` | prefixo do link de ativação; precisa incluir o esquema (`https://...`) |
| `UNCONFIRMED_ACCOUNT_TTL_DAYS` | 2 (padrão); prazo para a exclusão de contas nunca confirmadas **e validade do link de ativação delas** (O25); também é o prazo dito nos e-mails e na página de link inválido |
| `ATOMIC_REQUESTS` | falso |
| `SIGNUP_RATE_LIMIT_MAX` / `SIGNUP_RATE_LIMIT_WINDOW` | 5 cadastros por 3600 s por IP (`base.py`, variáveis de ambiente); `0` desliga o limite |
| `CACHES['default']` | `DatabaseCache` (`django_cache`), compartilhado entre workers do gunicorn; guarda o contador do limite |
| `DJOSER` | `SEND_ACTIVATION_EMAIL=True`, e-mails customizados em `accounts.email`, `PERMISSIONS.user_create=IsAdminUser` (criação de usuário só pela equipe), `PERMISSIONS.password_reset=accounts.permissions.PasswordResetOrStaffResendActivation` (`resend_activation` só pela equipe; `reset_password` público) |

## Rotas relacionadas
| Rota | Observação |
|---|---|
| `GET, POST /signup/` | `SignUpView`; usuário logado é redirecionado; o POST concluído responde 302 para `/signup/done/` |
| `GET /signup/done/` | `SignUpDoneView`; só com o dado da sessão do cadastro (até 10 min), senão 302 para `/signup/`; usuário logado é redirecionado |
| `GET /activate/<uid>/<token>/` | `activate`; link vencido ou inválido → `confirm-error.html` |
| `GET, POST /delete/` | `delete_user`: exige login; GET mostra a confirmação, POST (com CSRF) exclui a própria conta (O26) |
| `POST /api/auth/users/` | cadastro do djoser, só equipe (Requisito 13) |
| `POST /login/` | mensagem específica para conta inativa |
| `POST /password-reset/` | não atende conta inativa |

## Observações
Cada item foi verificado **por execução** (E: cliente de teste, e-mail em memória, transação desfeita) ou **pela leitura
do código** (C). A coluna **Status** diz se o defeito continua aberto. Os números não são reaproveitados; `tasks.md` usa
os mesmos. Estão corrigidas as marcadas **Resolvido** (e **Parcialmente resolvido**, O2, com a exclusão automática da decisão D1); as demais seguem abertas.

### Segurança e abuso
| # | Observação | Verif. | Status |
|---|---|---|---|
| O1 | Sem limite, captcha nem honeypot no cadastro: 12 cadastros seguidos do mesmo cliente criaram 12 contas e 24 e-mails (1 ao endereço informado e 1 à equipe, por cadastro) | E | **Resolvido** (D4): honeypot `signup` no formulário e limite por IP (5 por hora) em `accounts/ratelimit.py`; sem captcha. Quem usa vários IPs ainda passa, e a conferência e a contagem não são atômicas (requisições simultâneas do mesmo IP podem exceder o limite por poucos cadastros). Testes: `SignUpAbuseLimitTestCase` |
| O2 | Conta inativa e nunca confirmada ocupava o e-mail para sempre: o cadastro repetido é recusado, não há reenvio e nenhuma rotina expirava a conta. Quem cadastra o e-mail alheio bloqueava o titular | E | **Parcialmente resolvido**: o job exclui a conta após 2 dias e o e-mail volta a poder ser cadastrado. Nos 2 dias de espera o bloqueio continua, e o reenvio da ativação (O13) segue sem existir |
| O3 | `User.email` não é case-insensitive: `TMP-P1@example.org` e `tmp-p1@example.org` viraram duas contas (o domínio em maiúsculas é normalizado e recusado) | E | Resolvido no código (formulário, login, bloqueio, API, convite, `ActivationTask`, `Subscriber`); sem constraint no banco |
| O4 | O usuário era gravado primeiro com `is_active=True` e só depois desativado (`post_save` observado: `[(criado, ativo), (existente, inativo)]`), sem transação. Quem conhecesse a senha escolhida poderia entrar na janela, e uma falha no meio deixava usuário em estado parcial | E | **Resolvido**: uma única gravação com `is_active=False`, tudo em `transaction.atomic()` e e-mail em `transaction.on_commit`; `post_save` agora é `[(criado, inativo)]` (testes em `accounts/tests.py`) |
| O5 | A newsletter era gravada como `valid=True` no cadastro, antes de confirmar o e-mail, e o cadastro punha `opt_out=False` em quem já se descadastrou | E | Resolvido (D3) |
| O6 | A mensagem de e-mail duplicado revela quem tem conta (enumeração) | E | Aberto |
| O7 | O token usa `pk`, instante e `is_active`: depois que o administrador desativa uma conta já ativada, o link de ativação **antigo** volta a valer por até 3 dias e a reativa | E | **Resolvido** (tarefa 10): `last_login` entrou no hash (vazio se nulo). A ativação preenche `last_login`, então o link antigo não confere mais, mesmo com a conta desativada, e um login posterior também o invalida. Para `last_login` nulo o valor é o do formato anterior, e os links já enviados a contas nunca confirmadas seguem válidos. Limite: conta ativada e desativada pelo admin sem ninguém entrar (ver "Token de ativação"). Testes: `ActivationLinkTestCase` |
| O8 | A ativação (GET) altera a conta e abre sessão; qualquer cliente que abra o link a aciona | C | Aberto |
| O9 | `log_message` usava `User.objects.get_or_create(name='sys')`. O nome é livre no cadastro: com 2 usuários `sys`, `log_message` sem usuário levantava `MultipleObjectsReturned` e o `LogEntry` não era gravado; um cadastro com o nome `sys` também seria tomado pelo `log_message` como autor. A primeira falha de e-mail criava um usuário `sys` ativo e sem e-mail | E | **Resolvido**: ver "Usuário de sistema" abaixo. O usuário `sys` antigo (e-mail vazio, ativo) não é tocado nem reaproveitado; seus `LogEntry` seguem com ele. Testes: `SystemUserTestCase` |
| O10 | `AUTH_PASSWORD_VALIDATORS` e `PASSWORD_HASHERS` só existem em `production.py`; outro módulo de settings (por exemplo um `development.py` local) aceita senhas fracas e usa o hasher padrão | C | Aberto |

### Funcionalidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O11 | O ORCID nunca era gravado no cadastro: a view lia `cleaned_data.get('orcid')`, mas o formulário não tinha o campo | E | **Resolvido**: o campo `orcid` (opcional) entrou no formulário, com conferência de formato e dígito verificador, sem consulta ao orcid.org. `validate_orcid` deixou de fazer um `GET` ao site a cada `Profile.save()` |
| O12 | Falha no envio do e-mail era engolida: o usuário via "Falta pouco!", a conta ficava presa e a equipe também não recebia o aviso (mesmo `try`). Só havia registro no `LogEntry` | E | **Resolvido**: `send_new_user_email` usa um `try` por mensagem e devolve se a ativação saiu; a tela avisa o usuário (contato ou esperar o prazo da D1); o aviso à equipe sai mesmo com a ativação falha e diz que ela falhou; cada falha vai ao `logger.exception` (só o id do usuário) e ao `LogEntry`; nenhuma falha de e-mail, nem a do registro, vira 500. Testes: `SendNewUserEmailFailureTestCase`, `SignUpEmailFailureViewTestCase`, `SignUpEmailFailureDeferredTestCase` |
| O13 | O visitante não tem como reenviar o e-mail de ativação: o login manda procurar o e-mail e "Esqueci a senha" responde "não possui uma conta de usuário associada", igual a um e-mail inexistente. Só a equipe reenvia, por `POST /api/auth/users/resend_activation/` (fechado ao público na tarefa 4, para não permitir e-mails a terceiros) | E | Aberto |
| O14 | Com `EMAIL_TAG=DEV` (indicado no `local.sample` para desenvolvimento) nenhum e-mail sai e a conta só pode ser ativada pelo admin ou pelo shell | E | **Não será tratado** (decisão do usuário; tarefa 11 descartada) |
| O15 | Duas `ActivationTask` para o mesmo e-mail: a ativação responde 500 depois de ativar a conta e consumir o token (`get()` com `MultipleObjectsReturned`; depois da tarefa 3 a view usava `filter().first()` e só a primeira executava, e `project_invitation` ainda levantava `MultipleObjectsReturned` com dois convites) | E | **Resolvido** (tarefa 8): `run_activation_tasks` executa todas as tarefas do e-mail (sem caixa, por ordem de criação), apaga as que deram certo e devolve a primeira resposta. Sem constraint: um e-mail pode ter convites para projetos diferentes. `project_invitation` passou a casar também o `project_id` (o convite não abre outro projeto). Testes: `ActivationTaskActivationTestCase`, `ProjectInvitationActivationTestCase` |
| O16 | A `ActivationTask` casa pelo e-mail exato: convite feito com outra caixa de letras nunca executa e fica pendente | E | Aberto |
| O17 | A mensagem de sucesso é exibida com a conta ainda inativa; em pt-br sai "Cadastrado realizado com sucesso" (erro no `.po`, linha 207) e em es "Cuenta creada" | E | **Resolvido** (tarefa 12): o cadastro não enfileira mais a mensagem (a tela de confirmação já orienta); o `.po` ficou "Cadastro realizado com sucesso" (pt-br) e "Registro realizado con éxito" (es), embora o msgid não tenha mais uso no código. Testes: `SignUpMessagesTestCase` |
| O18 | O cadastro responde 200 em vez de redirecionar após o POST (sem PRG); atualizar a página reenvia o POST | C | **Resolvido** (tarefa 13): o cadastro concluído responde 302 para `/signup/done/`; a sessão guarda só `{email, activation_failed, at}` (chave `signup_done`, nunca a senha) por 10 min, sem consumir na leitura, então o F5 mantém a tela e o aviso de falha; GET sem dado válido redireciona para `/signup/`, sem 500. Inválido (200), honeypot (400) e limite por IP (429) não redirecionam. Testes: `SignUpConfirmationPageTestCase` |
| O19 | O campo `language` não tem valor inicial: o navegador pré-seleciona `pt-br`, mesmo com a interface em outro idioma | C | **Resolvido** (tarefa 12): `initial` = idioma da interface, calculado na instanciação do formulário não ligado (variante reduzida; desconhecido em `LANGUAGE_CODE`) |
| O20 | O cadastro pela API (`/api/auth/users/`) era aberto a anônimos, ignora idioma, newsletter e ORCID e repetia O1 a O3 | E | **Resolvido**: a criação é restrita à equipe (`IsAdminUser`; anônimo recebe 401, usuário comum 403) e mantém o limite por IP e a unicidade sem caixa. Idioma, newsletter e ORCID continuam ignorados, sem efeito para o visitante |
| O21 | Uma exceção na tarefa pós-ativação não é tratada | C | **Resolvido** (tarefa 8): cada tarefa roda em `transaction.atomic()` e `try/except`; a falha é desfeita, vai ao `logger.exception` (só ids) e ao `LogEntry` do usuário (id da tarefa e tipo da exceção), e a **tarefa é mantida** para nova tentativa (convite ainda listado aos editores e atendido por `project_invitation`). A ativação segue normal, sem 500. Sem e-mail à equipe. Sem strings novas com `_()`. Testes: `ActivationTaskActivationTestCase` |

### Qualidade
| # | Observação | Verif. | Status |
|---|---|---|---|
| O22 | A rota `activate/<uidb64>/<token>/` está declarada duas vezes em `accounts/urls.py` | C | Aberto |
| O23 | `confirm-email.html` repete a mesma frase duas vezes e usa "Cívis" fixo; `confirmation-account.html` tem `</div>` sobrando | C | **Resolvido**: o "Cívis" fixo saiu na tarefa 6 (agora "Hub i3"); na tarefa 12 a frase deixou de se repetir (msgid atualizado nos `.po` de pt_BR e es) e o `</div>` sobrando foi removido |
| O24 | O cadastro tem cobertura parcial: `accounts/tests.py` cobre a transação e o `on_commit` (O4), o honeypot, o limite por IP e a API restrita (O1, O20); falta o restante (validação do formulário, unicidade, newsletter, ativação, `ActivationTask`) | E | Aberto |
| O25 | O link de ativação valia 3 dias (`PASSWORD_RESET_TIMEOUT`) e a conta é excluída em 2: entre o 2º e o 3º dia o link era recusado ("Activation link invalid or expired!"), embora o e-mail dissesse que bastava clicar | C | **Resolvido** (tarefa 19): `TokenGenerator.check_token` usa `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias para a conta nunca confirmada (o prazo do cron) e mantém `PASSWORD_RESET_TIMEOUT` para as demais (reativação de conta que já entrou, equipe). O e-mail de ativação diz o prazo real (`valid_days`) e a página de link inválido manda se cadastrar de novo (D1) ou entrar. Links emitidos há mais de 2 dias de uma conta ainda existente passam a ser recusados (o cron a exclui em seguida). Testes: `ActivationLinkDeadlineTestCase` |
| O26 | `delete_user` (`GET /delete/`) excluía a conta do usuário logado **na hora**, por GET, sem confirmação, sem POST e sem CSRF: qualquer página, e-mail ou prévia que carregasse a URL (por exemplo `<img src="/delete/">`) apagava a conta de quem estivesse logado. Também não usava `delete_user_account` | E | **Resolvido** (tarefa 20): `login_required`; GET só mostra `delete-account.html`; POST com CSRF chama `delete_user_account`, faz logout e redireciona à home com `messages.success`. Sem id nem `next` lidos da requisição. Testes: `DeleteOwnAccountTestCase` |
| O27 | Em `delete_user`, o ramo de erro fazia `messages.error = '...'` (atribuía texto à função do módulo): depois de um acesso anônimo a `/delete/`, `messages.error` passava a ser `str` em **todo o processo** e as 6 chamadas a `messages.error(...)` (eventos, contato, perfil, organizações) levantavam `TypeError` até o worker reiniciar | E | **Resolvido** (tarefa 20): as atribuições saíram; `UserDeletionError` vira `messages.error(request, ...)` (chamada real) com redirect a `profiles:show_self`, sem apagar nada e sem encerrar a sessão |
| O28 | `profiles/signals.py` gravava `New user profile for <nome> <e-mail> created` no logger `project` a cada cadastro (dado pessoal no arquivo de log de produção) | E | **Resolvido** (tarefa 21): a linha agora é `New user profile for user id=<id> created`. Os arquivos de log antigos ainda têm os dados |

### Resumo
Abertos: 7 (O6, O8, O10, O13, O16, O22 e O24). Não serão tratados: 1 (O14). Parcialmente resolvido: 1 (O2). Resolvidos: 19 (O1, O3, O4, O5, O7, O9, O11, O12, O15, O17, O18, O19, O20, O21, O23, O25, O26, O27, O28).

## Roteiro para reproduzir as verificações
Ambiente: `cd src` e `uv run manage.py shell`. Em todos os casos, envolver o teste em `transaction.atomic()` e desfazer no
fim (`raise Rollback`), usar `override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
EMAIL_TAG='TST')` e ler `django.core.mail.outbox`. Nunca rodar contra uma caixa real.
- **Cadastro:** `Client(HTTP_HOST='localhost').post('/signup/', {email, name, language, password1, password2, newsletter, signup: ''}, secure=True)`; o campo `signup` é o honeypot e
  precisa ir vazio, senão a resposta é 400. Para vários cadastros a partir do mesmo IP, ver o limite abaixo.
- **Ativação:** extrair `/activate/<uid>/<token>/` do corpo do primeiro e-mail da caixa em memória e fazer `GET`.
- **Falha de e-mail (O12):** `mock.patch('accounts.email.send_email', side_effect=smtplib.SMTPException('smtp'))`. Para ver a tela de aviso
  no cliente de teste é preciso commit real (`TransactionTestCase`), senão o `on_commit` é adiado; esperado: 302 para `/signup/done/` e, no GET seguinte, 200 com "could not send the
  activation email" na página, conta inativa mantida, um `logger.exception`, um `LogEntry` e o aviso à equipe com "não pôde ser enviado".
  Falha só do aviso à equipe: a tela é a de sempre e o e-mail ao usuário sai. Falha também de `accounts.email.log_message`: segue 302 e depois 200.
- **Usuário de sistema (O9):** `uv run manage.py test accounts.tests.SystemUserTestCase` (precisa de PostGIS descartável). Manualmente: criar dois usuários com `name='sys'` e chamar `log_message(obj, 'x')`: o `LogEntry` sai com `user.email == 'system@hub-i3.invalid'`; `get_system_user().is_active` é `False`; `DeleteNotConfirmedUsersCronJob().do()` com `date_joined` antigo não o apaga; `SignupForm` com esse e-mail é recusado.
- **Redirect e tela de confirmação (O18):** `uv run manage.py test accounts.tests.SignUpConfirmationPageTestCase`. Manualmente (cliente de
  teste, `secure=True`): `POST /signup/` válido responde 302 para `/signup/done/` e `client.session['signup_done']` tem só `email`,
  `activation_failed` e `at`; `GET /signup/done/` responde 200 com "Email address used" e o e-mail, e de novo 200 no F5; com outro cliente
  (sem sessão) responde 302 para `/signup/`; com `mock.patch('accounts.views.time', Mock(time=lambda: at + 601))` responde 302 e a chave some;
  formulário inválido, honeypot e limite por IP não redirecionam e não gravam a chave.
- **Honeypot (O1):** `POST /signup/` sem o campo `signup`, ou com ele preenchido; esperado: 400 e nenhuma conta nem e-mail.
- **Limite por IP (O1):** `override_settings(SIGNUP_RATE_LIMIT_MAX=2)`, `cache.clear()` e `REMOTE_ADDR='203.0.113.7'`; o 3º cadastro válido
  responde 429 com `Retry-After`, nada é criado, outro IP segue livre; com `HTTP_X_FORWARDED_FOR` vale o 1º valor; `SIGNUP_RATE_LIMIT_MAX=0` desliga.
- **API (O20):** `POST /api/auth/users/` com JSON `{email, name, password}`: anônimo 401, usuário comum 403, equipe 201 (conta inativa);
  `POST /api/auth/users/resend_activation/`: 401/403 para quem não é da equipe, 204 para a equipe; `reset_password` segue 204 para qualquer um.
- **Tarefas pós-ativação (O15, O21):** `uv run manage.py test accounts.tests.ActivationTaskActivationTestCase accounts.tests.ProjectInvitationActivationTestCase`.
  Manualmente: criar duas `ActivationTask` (`projects.views.project_invitation`, `task_kwargs={'project_id': N}`) com o e-mail do usuário em caixas
  diferentes e ativar: as duas executam e somem, e o redirect vai ao primeiro projeto. Com `mock.patch.object(ActivationTask, 'execute_task', side_effect=RuntimeError)`:
  200, conta ativa, tarefa mantida, um `logger.exception` e um `LogEntry` "Activation task N (...) failed: RuntimeError".
- **Link e desativação (O7):** `uv run manage.py test accounts.tests.ActivationLinkTestCase`. Manualmente: cadastrar, ativar pelo link
  (200, `last_login` preenchido), `User.objects.filter(pk=...).update(is_active=False)` e abrir o mesmo link com outro cliente: esperado
  "Activation link invalid or expired!", conta inativa e sem sessão. Para ver o link antigo de uma conta nunca confirmada, gerar o token
  com uma subclasse que use só `pk + timestamp + is_active` e conferir com `account_activation_token.check_token` (deve valer).
- **Mensagens e idioma (O17, O19, O23):** `uv run manage.py test accounts.tests.SignUpMessagesTestCase`. Manualmente: `GET /signup/` com
  `Accept-Language: es` (o `<option value="es">` sai `selected`; `fr` cai em pt-br) e `POST` válido: 302 e, seguindo o redirect, 200 com `confirm-email.html`, a frase
  de confirmação uma vez e nenhuma mensagem em `get_messages(request)`.
- **Prazo do token (O25):** `uv run manage.py test accounts.tests.ActivationLinkDeadlineTestCase`. Manualmente: gerar o token de uma conta nunca confirmada e
  conferir com `mock.patch.object(type(account_activation_token), '_now', lambda self: datetime.now() + timedelta(days=2, minutes=1))` (recusa) e
  `days=1, hours=23` (aceita); com `override_settings(UNCONFIRMED_ACCOUNT_TTL_DAYS=5)` o link vale até 5 dias, acima dos 3 de `PASSWORD_RESET_TIMEOUT`;
  uma conta com `last_login` preenchido e inativa (bloqueada) aceita o link até 3 dias. Para o texto, `send_new_user_email(user)` com o perfil em `en`, `es` e `pt-br` e
  ler `mail.outbox[0].body`: "valid for 2 days", "válido durante 2 días", "válido por 2 dias".
- **Exclusão da própria conta (O26, O27):** `uv run manage.py test accounts.tests.DeleteOwnAccountTestCase`. Manualmente (cliente de teste, `secure=True`): `GET /delete/` anônimo
  e `POST /delete/` anônimo respondem 302 para `/login/?next=/delete/`; logado, `GET` responde 200 com o formulário e a conta continua; `Client(enforce_csrf_checks=True)`
  sem token responde 403; `POST` com token (e `Referer` em HTTPS) responde 302 para a home, a conta some e a sessão também; com
  `mock.patch('accounts.views.delete_user_account', side_effect=UserDeletionError(user.pk, {'projects.Project'}))` responde 302 para `/me/`, a conta e a sessão ficam e
  `get_messages` traz um erro; depois disso `django.contrib.messages.error` continua sendo função.
- **Caixa do e-mail (O3):** cadastrar `tmp@example.org` e depois `TMP@example.org`.
- **Sequência de gravações (O4):** conectar um `post_save` temporário ao `User` e registrar `(created, is_active)`; o esperado é `[(True, False)]`. Para ver os e-mails, executar os callbacks de `on_commit` (`captureOnCommitCallbacks(execute=True)`).

## Riscos e decisões em aberto
- Decidir como o titular recupera uma conta nunca confirmada (reenvio, expiração e exclusão, ou os dois).
- Decidir a regra de unicidade do e-mail (normalizar tudo em minúsculas vale também para os dados já existentes).
- Decidir se a newsletter só é validada depois da confirmação do e-mail.
- `EMAIL_TAG=DEV` precisa de uma saída para desenvolvimento (por exemplo, back-end de console).
