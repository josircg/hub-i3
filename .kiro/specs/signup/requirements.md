# Requisitos — Rotina de cadastro de usuários (`/signup/`)

## Contexto

A rotina de cadastro cria uma conta com e-mail e senha, fica **inativa** até o titular confirmar o e-mail e só então
passa a poder entrar. Ela atravessa quatro apps:

| App | Papel no cadastro |
|---|---|
| `accounts` | formulário, view `SignUpView`, view `activate`, token, e-mails, tarefas pós-ativação (`ActivationTask`) |
| `profiles` | o sinal `post_save` do usuário cria o `Profile` (idioma, ORCID) |
| `contact` | `Subscriber` (assinatura opcional da newsletter) |
| `eucs_platform` | `send_email`, `log_message` |

Este documento descreve **o que a rotina faz hoje**, derivado do código e de execuções de verificação. Os itens
marcados **(observação)** descrevem comportamentos que parecem não intencionais, com a evidência em `design.md`
(seção "Observações"). Eles **não** são requisitos a manter. O backlog de correções está em `tasks.md`.

**Como foi verificado.** As afirmações marcadas **E** em `design.md` foram executadas contra a aplicação com o cliente
de teste do Django, com o back-end de e-mail em memória (nenhuma mensagem real foi enviada) e dentro de transações
desfeitas. As marcadas **C** vêm da leitura do código. Os pontos já corrigidos (transação e e-mail em `on_commit`, honeypot,
limite por IP, API restrita à equipe) têm testes automatizados em `accounts/tests.py`; o restante do cadastro ainda não
(O24).

**Atores:** visitante anônimo, usuário autenticado, titular do e-mail (quem controla a caixa de entrada, e pode ser
diferente de quem preencheu o formulário), equipe (`is_staff`, destinatária de `EMAIL_RECIPIENT_LIST`).

**Estados da conta:**
- **Inexistente** → cadastro → **Inativa (não confirmada)**: `is_active=False`, `last_login` nulo.
- **Inativa** → link de ativação → **Ativa**, já autenticada.
- **Ativa** → desativada pelo administrador, ou pelo bloqueio de força bruta (`BruteForceProtectionMiddleware`) →
  **Inativa (bloqueada)**. As duas inativas não se distinguem no banco.

## User Stories

### Requisito 1 — Acesso à página de cadastro (`GET /signup/`)
**User Story:** Como visitante, quero abrir o formulário de cadastro, para criar minha conta.

#### Critérios de Aceitação (EARS)
1. QUANDO um visitante anônimo acessa `/signup/` O SISTEMA DEVE exibir o formulário com os campos e-mail, nome, idioma,
   ORCID (opcional), senha, confirmação de senha e a opção de newsletter, com o token CSRF.
2. QUANDO um usuário autenticado acessa `/signup/` (GET ou POST) O SISTEMA DEVE redirecioná-lo para a home
   (`/pt-br/`) e NÃO DEVE criar conta (`AnonymousRequiredMixin`).
3. QUANDO acessa `/signup` (sem a barra final) O SISTEMA DEVE redirecionar (301) para `/signup/`.
4. A página DEVE trazer o link para o login e o aviso de aceite dos Termos de Uso e da Política de Privacidade.
5. O formulário DEVE trazer o campo honeypot `signup` (`django-honeypot`), escondido do usuário, e NÃO DEVE ter captcha. SE o POST
   chega sem o campo, ou com ele preenchido, ENTÃO O SISTEMA DEVE responder 400 e NÃO DEVE criar conta nem enviar e-mail.
   **(observação)** O captcha existe no código, comentado (`SignupForm`), e não faz parte da decisão D4.
6. O campo de idioma DEVE ser obrigatório e vir **pré-selecionado com o idioma da interface**: o `initial` é calculado a cada
   instanciação do formulário não ligado (GET), a partir de `get_language()` normalizado para um de `TRANSLATED_LANGUAGES`
   (uma variante como `es-ar` vira `es`; um idioma desconhecido cai em `settings.LANGUAGE_CODE`, pt-br). Um `initial` passado
   pelo chamador prevalece, e o valor enviado no POST nunca é sobreposto.

### Requisito 2 — Validação do formulário (`POST /signup/`)
**User Story:** Como visitante, quero saber o que corrigir quando os dados são inválidos.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE exigir `email` (formato válido, até 255 caracteres), `name` (até 255 caracteres), `language`,
   `password1` e `password2`; `newsletter` é opcional.
2. O valor de `language` DEVE ser um de `TRANSLATED_LANGUAGES`: `pt-br`, `es` ou `en`. Outro valor (por exemplo `fr`) é
   recusado.
3. O SISTEMA DEVE recusar senhas diferentes, e aplicar os 4 validadores de `AUTH_PASSWORD_VALIDATORS` à senha: muito
   parecida com os dados do usuário, menos de 8 caracteres, comum ou inteiramente numérica. As mensagens aparecem no
   campo `password2`. Em pt-br: "Os dois campos de senha não correspondem.", "Esta senha é muito comum.", "Esta senha é
   inteiramente numérica.", "Esta senha é muito curta. Ela precisa conter pelo menos 8 caracteres."
4. O SISTEMA DEVE remover espaços antes e depois do e-mail.
5. SE o formulário é inválido ENTÃO O SISTEMA DEVE responder 200 reexibindo o formulário com as mensagens de erro, e NÃO
   DEVE criar usuário, perfil, assinante nem enviar e-mail.
6. O SISTEMA DEVE ignorar campos que não fazem parte do formulário: `is_staff`, `is_superuser` e `is_active` enviados no
   POST não têm efeito (a conta nasce comum e inativa).
7. QUANDO o POST não traz o token CSRF O SISTEMA DEVE responder 403.
8. O SISTEMA NÃO filtra marcação no nome: `<script>alert(1)</script>` é aceito e gravado como foi enviado. Nos dois e-mails do
   cadastro (usuário e equipe) ele sai escapado (`&lt;script&gt;`). As demais telas que exibem o nome não foram
   verificadas.
9. **(observação)** As validações de senha só valem se as settings carregadas definem `AUTH_PASSWORD_VALIDATORS`. Hoje
   só `production.py` os define; `base.py` não.

### Requisito 3 — Unicidade do e-mail
**User Story:** Como titular de um e-mail, quero uma única conta por endereço.

#### Critérios de Aceitação (EARS)
1. SE já existe usuário com o mesmo e-mail (ativo ou não) ENTÃO O SISTEMA DEVE recusar o cadastro com a mensagem
   "A user with that email already exists." (traduzida) e NÃO DEVE criar usuário nem enviar e-mail.
2. O SISTEMA DEVE normalizar o e-mail antes de comparar, passando o domínio para minúsculas (`normalize_email`):
   `tmp@EXAMPLE.org` é reconhecido como duplicado de `tmp@example.org`.
3. O SISTEMA DEVE remover espaços nas pontas e gravar o e-mail sempre em minúsculas (`Maria@X.ORG` vira `maria@x.org`),
   e DEVE recusar como duplicado um e-mail que difira de uma conta existente só pela caixa, inclusive contas antigas
   gravadas com maiúsculas. O login e o bloqueio por tentativas também ignoram a caixa (`get_user_by_email`).
   O mesmo vale para o cadastro pela API (`/api/auth/users/`, `accounts.serializers.UserCreateSerializer`), para o
   convite de editor de projeto (`InviteProjectForm`, que também grava o e-mail do `ActivationTask` em minúsculas e o
   casa sem diferenciar caixa na ativação e no aceite), para `allowUser` e para a inscrição de assinantes
   (`Subscriber.subscribe` e os `get_or_create` de `contact/views.py`, que gravam em minúsculas).
   **(observação)** Não há constraint no banco.
4. Uma conta inativa e nunca confirmada ocupa o e-mail até ser excluída pela rotina do Requisito 10 (por padrão, 2
   dias depois do cadastro); depois disso o e-mail volta a poder ser cadastrado. **(observação)** Nesses 2 dias, quem
   cadastrou o e-mail de outra pessoa (por engano ou de propósito) ainda impede o titular de se cadastrar.
5. O SISTEMA DEVE revelar, pela mensagem de duplicidade, que o e-mail já está cadastrado. **(observação)** Isso permite
   descobrir quem tem conta.

### Requisito 4 — Criação da conta e do perfil
**User Story:** Como visitante, quero que minha conta seja criada com os dados informados e fique pendente de
confirmação.

#### Critérios de Aceitação (EARS)
1. QUANDO o formulário é válido O SISTEMA DEVE criar o `User` com `is_staff=False`, `is_superuser=False`,
   `is_active=False`, senha gravada com hash (o primeiro hasher configurado em produção é Argon2) e o nome informado.
2. O SISTEMA DEVE criar o `Profile` do usuário pelo sinal `post_save` (`create_profile_handler`), e gravar nele o
   `language` escolhido. `profileVisible` nasce falso (o perfil não entra na busca) e `contentVisible` e `digest`
   nascem verdadeiros.
3. QUANDO a conta é criada O SISTEMA DEVE manter `last_login` nulo e `date_joined` com a data atual.
4. O SISTEMA DEVE gravar o `User` **uma única vez, já com `is_active=False`**, e criar o `Profile` (pelo sinal), gravar o
   idioma e criar o `Subscriber` na **mesma transação** (`transaction.atomic()`): se uma etapa falha, nenhuma linha fica
   (nem usuário, nem perfil, nem assinante) e nenhum e-mail sai. A conta nunca existe ativa. Os e-mails do Requisito 6 são
   enviados por `transaction.on_commit`, só depois de a transação ser confirmada.
5. O formulário DEVE ter o campo `orcid`, opcional. O SISTEMA DEVE aceitar o iD (`0000-0002-1825-0097`) ou a URL
   `https://orcid.org/<iD>`, gravar só o iD (com `X` maiúsculo) no perfil e recusar (200, erro no campo, nenhuma conta
   criada) um valor fora do formato ou com dígito verificador errado (ISO 7064 mod 11-2). NÃO DEVE consultar o orcid.org:
   só o formato é conferido, não a existência. Em branco, o perfil fica com `orcid=None`.
6. O SISTEMA NÃO DEVE fazer login automático no cadastro: o usuário só é autenticado ao ativar a conta.

### Requisito 5 — Assinatura da newsletter
**User Story:** Como visitante, quero opcionalmente receber a newsletter.

#### Critérios de Aceitação (EARS)
1. SE `newsletter` não está marcada ENTÃO O SISTEMA NÃO DEVE criar `Subscriber`.
2. SE `newsletter` está marcada ENTÃO O SISTEMA DEVE chamar `Subscriber.objects.subscribe(nome, e-mail)`: cria o assinante
   com `valid=False` e `opt_out=False`, e o e-mail em minúsculas.
3. QUANDO o titular ativa a conta O SISTEMA DEVE marcar `valid=True` nos assinantes pendentes (`valid=False`) do e-mail
   (sem diferenciar caixa). Assim a newsletter para assinantes (tipo 0) só chega a e-mails confirmados. Uma conta nunca
   ativada deixa um assinante `valid=False`, que não recebe nada e é apagado junto com a conta (Requisito 14).
4. SE o e-mail já é assinante ENTÃO `subscribe` DEVE devolvê-lo sem alterar nada: quem saiu (`opt_out=True`) não volta à lista
   porque alguém digitou o e-mail, e `valid` só muda pela confirmação do titular.
5. **(observação)** A newsletter para todos os usuários (tipo 1) vai a todo usuário `is_active=True`, tenha ou não marcado a
   newsletter, e sem link de descadastro. Decisão pendente.
6. O formulário de contato com a newsletter marcada DEVE enviar ao e-mail o link de confirmação (`/confirm_email/...`), a menos
   que o assinante já seja válido ou tenha saído.

### Requisito 6 — E-mails do cadastro
**User Story:** Como titular do e-mail, quero receber o link de ativação; como equipe, quero ser avisada de cada
cadastro.

#### Critérios de Aceitação (EARS)
1. QUANDO a conta é criada O SISTEMA DEVE enviar ao usuário o e-mail de ativação, em HTML, no idioma do perfil
   (`accounts/emails/{pt-br,es,en}/acc_active_email.html`), com o assunto traduzido ("Ative sua conta", "¡Active su
   cuenta!", "Activate your account!") precedido de `[EMAIL_TAG]`.
2. O e-mail DEVE trazer o link `DOMAIN + /activate/<uid>/<token>/` em duas formas (link e texto), o aviso de que quem não
   se cadastrou deve ignorar a mensagem e o contato da plataforma.
3. QUANDO a conta é criada O SISTEMA DEVE enviar uma mensagem de aviso à equipe, **sempre em pt-br**
   (`settings.LANGUAGE_CODE`), com o assunto "Cadastro de novo usuário", para os endereços de `EMAIL_RECIPIENT_LIST`
   (uma única mensagem com vários destinatários). SE o e-mail de ativação falhou (item 5), a mensagem traz um aviso em destaque:
   a conta continua inativa, a equipe pode reenviar a ativação (Requisito 13.6) e, se ninguém o fizer, a conta é excluída em
   `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias.
4. SE `EMAIL_TAG` é `DEV` ENTÃO O SISTEMA NÃO DEVE enviar nenhum e-mail (`send_email` ignora o envio): o cadastro
   continua funcionando e a conta fica inativa, sem como ser ativada pelo usuário.
5. SE o envio falha (por exemplo, SMTP fora do ar) ENTÃO O SISTEMA DEVE:
   1. manter a conta criada: os e-mails saem depois do commit e a falha não desfaz o cadastro;
   2. tentar cada mensagem em bloco `try` separado (`send_new_user_email`): a falha do e-mail de ativação não impede o aviso à
      equipe, e a falha do aviso à equipe não esconde nem altera o resultado do e-mail de ativação;
   3. registrar cada falha com `logger.exception` (logger `project`, com o traceback e só o id do usuário na mensagem, sem nome
      nem e-mail) **e** com `log_message` (`LogEntry`); uma falha ao gravar o `LogEntry` também é registrada com
      `logger.exception` e não é propagada;
   4. NÃO responder 500 por falha de e-mail (de ativação, de aviso, ou do registro da falha);
   5. SE o e-mail de ativação falhou, a tela de confirmação (`GET /signup/done/`, após o 302 do POST; Requisito 7.1 e 7.2) mostra `confirm-email.html` em versão de aviso: "Sua conta foi criada, mas
      não conseguimos enviar o e-mail de ativação", com o link para o contato (pedir o reenvio, que só a equipe faz) e a
      alternativa de aguardar `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias e se cadastrar de novo com o mesmo e-mail (a conta nunca
      confirmada é excluída nesse prazo, Requisito 10.5). A tela não promete o reenvio automático: `resend_activation` é só da equipe.
   6. SE só o aviso à equipe falhou, a tela é a de sempre ("Falta pouco!").
   **(observação)** O aviso na tela depende de o resultado já existir quando a resposta é montada. Sem transação externa
   (`ATOMIC_REQUESTS` falso, o caso de produção) o `on_commit` roda ao sair do bloco atômico, antes da resposta. Se um dia houver
   transação externa, o envio é adiado, a tela volta a ser a de sempre e só o registro e o aviso à equipe informam a falha.
6. QUANDO `log_message` é chamado sem usuário O SISTEMA DEVE gravar o `LogEntry` em nome do **usuário de sistema**
   (`accounts/system_user.py`), identificado pelo e-mail reservado `system@hub-i3.invalid` e nunca pelo nome:
   1. o usuário de sistema DEVE ser criado pela migration `accounts.0002_system_user` (idempotente, com `Profile`), com
      `is_active=False`, senha inutilizável, sem `is_staff` nem `is_superuser` e perfil não visível; SE a linha não existir,
      `log_message` DEVE criá-la na hora, sem erro;
   2. a existência de usuários comuns com o nome `sys` (um, dois ou mais, inclusive o `sys` ativo e sem e-mail criado pela versão
      antiga) NÃO DEVE impedir a gravação do `LogEntry` nem fazer o usuário de sistema ser confundido com eles; a migration NÃO DEVE
      alterá-los;
   3. o cadastro (`SignupForm`) DEVE recusar o e-mail reservado, com a mensagem de e-mail duplicado, mesmo que a linha do usuário de
      sistema não exista;
   4. o usuário de sistema NÃO DEVE receber a newsletter nem aparecer na listagem pública de perfis, na busca, no contador de
      usuários da home nem nos seletores de usuários de projetos e recursos;
   5. NÃO DEVE ser excluído: nem pelo `DeleteNotConfirmedUsersCronJob` (é inativo e nunca fez login, mas fica fora de
      `get_unconfirmed_users`) nem por `delete_user_account` (recusa), e NÃO DEVE entrar na contagem do aviso de contas não confirmadas;
   6. a reversão da migration DEVE manter o usuário se ele já assinou algum `LogEntry` (a exclusão apagaria a auditoria em cascata).
   **(observação)** O link do e-mail de contas não confirmadas (filtro do admin) ainda lista o usuário de sistema, e a ação "Send
   activation email" do admin, aplicada a ele, falha ao enviar ao endereço `.invalid` (registrado, sem efeito).

### Requisito 7 — Resposta ao visitante após o cadastro
**User Story:** Como visitante, quero saber o que fazer depois de me cadastrar.

#### Critérios de Aceitação (EARS)
1. QUANDO o cadastro é concluído O SISTEMA DEVE responder **302** para `GET /signup/done/` (rota `accounts:signup-done`,
   padrão POST-redirect-GET; `success_url` não é usado) e gravar na sessão do navegador, na chave `signup_done`, só o e-mail
   cadastrado (já em minúsculas, como foi gravado), o booleano `activation_failed` e o instante (`at`, em segundos). A senha
   nunca vai à sessão. O envio do e-mail de ativação ocorre antes do redirect; o resultado vai no booleano. Só o cadastro
   **concluído** redireciona: formulário inválido (inclusive e-mail já existente) responde 200 com erros, honeypot 400 e
   limite por IP 429, sem gravar a chave.
2. QUANDO o navegador pede `GET /signup/done/` com a chave da sessão válida O SISTEMA DEVE responder 200 exibindo a tela
   "Falta pouco!" (`confirm-email.html`) com "Endereço de e-mail usado: <e-mail>" (para o titular conferir erro de digitação;
   o valor sai escapado), o pedido para conferir a caixa de entrada e o contato da plataforma se a mensagem não chegar. SE
   `activation_failed` é verdadeiro, a mesma tela exibe o aviso do Requisito 6.5 no lugar do pedido para conferir a caixa.
   A chave **não** é consumida na leitura: atualizar a tela (F5) por até `SIGNUP_DONE_TTL` (10 minutos, constante em
   `accounts/views.py`) mostra a mesma tela e o mesmo aviso, e não reenvia o formulário. Depois do prazo, ou se o valor da
   sessão estiver malformado (tipos errados, instante no futuro), a chave é removida da sessão. A resposta usa `never_cache`.
   - SE não há dado válido na sessão (visita direta, outro navegador, prazo vencido, valor malformado) ENTÃO O SISTEMA DEVE
     redirecionar (302) para `/signup/` sem exibir nenhum dado e sem responder 500. Escolha: o formulário é o próximo passo
     natural de quem chega aí sem ter se cadastrado, e a tela não tem conteúdo útil sem o estado.
   - A rota só aceita GET (405 para POST) e vale o `AnonymousRequiredMixin`: usuário autenticado é redirecionado.
   - Dado só no navegador que se cadastrou: o e-mail só aparece a quem tem a sessão que fez o cadastro e por, no máximo,
     10 minutos; depois disso a tela some. Em navegador compartilhado, a exposição é limitada a esse prazo.
   **(observação)** O aviso depende de o resultado já existir ao fim do POST; com transação externa (callback adiado) o
   resultado é desconhecido, `activation_failed` fica falso e a tela é a de sempre (a falha continua registrada).
3. O SISTEMA NÃO DEVE enfileirar mensagem de sucesso do framework `messages` no cadastro: a conta ainda está inativa, e a
   própria tela de confirmação diz o que fazer. Nem o POST (302) nem a tela de confirmação deixam mensagens, e a sessão não
   tem `_messages`. O msgid `Account created successfully` não é mais usado no código; a tradução segue correta no `.po` (pt-br "Cadastro realizado com sucesso", es "Registro realizado
   con éxito").
4. O texto de `confirm-email.html` DEVE trazer a frase de confirmação **uma única vez**, com o link de contato "Hub i3" (nome
   neutro, sem "Cívis" fixo), e `confirmation-account.html` DEVE ter os `<div>` balanceados.

### Requisito 8 — Ativação da conta (`GET /activate/<uidb64>/<token>/`)
**User Story:** Como titular do e-mail, quero confirmar minha conta pelo link recebido.

#### Critérios de Aceitação (EARS)
1. QUANDO o link é válido O SISTEMA DEVE gravar `is_active=True`, autenticar o usuário na sessão (login automático),
   enviar o e-mail de boas-vindas no idioma do perfil e exibir "Thanks, you are in" (`confirmation-account.html`).
2. O SISTEMA DEVE gravar o cookie de idioma (`django_language`) com o idioma do perfil.
3. SE a URL traz o parâmetro `reactivate` ENTÃO O SISTEMA NÃO DEVE enviar o e-mail de boas-vindas (uso do desbloqueio por
   força bruta); o restante é igual.
4. O token DEVE ser calculado sobre o `pk`, o instante de emissão, o valor de `is_active` e o `last_login` (vazio enquanto nulo,
   sem microssegundos), e a validade DEVE depender do estado da conta (Requisito 10.10): `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias (padrão 2) para
   conta nunca confirmada e `PASSWORD_RESET_TIMEOUT` (3 dias, 259200 s) para as demais. Por incluir `is_active` e `last_login`, o
   link **deixa de valer** ao ativar a conta: o mesmo link usado de novo é recusado e não reenvia boas-vindas. Com `last_login`
   nulo o valor é o mesmo do formato anterior, então os links já enviados a contas nunca confirmadas continuam válidos dentro do prazo.
5. SE o `uid` ou o token estão adulterados, o `uid` é inválido ou inexistente, o usuário foi excluído ou o prazo
   expirou ENTÃO O SISTEMA DEVE responder 200 com "Activation link invalid or expired!" (`confirm-error.html`), sem
   erro 500 e sem alterar a conta.
6. SE o administrador (ou o bloqueio por força bruta) desativa uma conta depois de ativada ENTÃO o link de ativação **antigo NÃO
   DEVE** reativá-la: a ativação deixou `last_login` preenchido, e o link responde "Activation link invalid or expired!" sem
   alterar a conta nem abrir sessão. Um login posterior também invalida links emitidos antes dele; o link de reativação (desbloqueio)
   é emitido com o `last_login` do momento e vale até ser usado. **(observação)** O token continua sem considerar a senha e o
   e-mail (acrescentá-los mudaria o valor dos links já enviados). Limite: a conta nunca confirmada que o admin ativa e desativa
   **sem que ninguém entre** não tem marca de ativação (`last_login` nulo) e o link volta a valer nesse intervalo; o job do
   Requisito 10.5 exclui essa conta após `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias.
7. **(observação)** A ativação muda o estado e autentica por uma requisição GET. Programas que abrem links de e-mail
   (antivírus, prévias) podem ativar a conta e abrir sessão. É um comportamento comum a esse padrão e fica registrado.

### Requisito 9 — Tarefas pós-ativação (`ActivationTask`)
**User Story:** Como usuário convidado por e-mail antes de ter conta, quero que o convite valha quando eu me cadastrar.

#### Critérios de Aceitação (EARS)
1. QUANDO a conta é ativada O SISTEMA DEVE buscar **todas** as `ActivationTask` do e-mail do usuário (sem diferenciar
   caixa), por ordem de criação, executar cada uma como `task_module.task_name(**task_kwargs, request=request)` e apagar
   a que deu certo (`run_activation_tasks`, em `accounts/services.py`).
2. SE uma tarefa devolve uma resposta (por exemplo, um redirecionamento) ENTÃO O SISTEMA DEVE devolver a **primeira** delas no
   lugar da página de confirmação, com o cookie de idioma (as demais tarefas executam do mesmo modo; suas respostas são descartadas). Hoje a única tarefa é `projects.views.project_invitation`: ela cria a
   permissão de editor já aceita e redireciona para `/project/<id>`.
3. SE não há tarefa ENTÃO O SISTEMA DEVE exibir a página de confirmação.
4. **(observação)** A busca é por e-mail **exato** (diferencia maiúsculas). Se o convite foi feito com o e-mail em
   outra caixa, a tarefa nunca executa e fica pendente.
5. O model permite várias tarefas por e-mail (`unique_together` inclui `task_kwargs`), e isso é legítimo: o titular pode
   ter sido convidado para projetos diferentes. SE há mais de uma tarefa ENTÃO O SISTEMA DEVE executar todas (item 1); NÃO
   DEVE responder 500 nem deixar tarefas para trás. Não há constraint de uma tarefa por e-mail (ela proibiria o segundo convite).
   Para isso `projects.views.project_invitation` passou a casar a tarefa também pelo `project_id` (antes, com dois convites,
   `get_object_or_404` levantava `MultipleObjectsReturned`, e um convite valia para qualquer projeto).
6. SE a execução de uma tarefa levanta exceção (inclusive `Http404`, ou função inexistente) ENTÃO O SISTEMA DEVE desfazer
   o que essa tarefa gravou (savepoint próprio), registrar com `logger.exception` (só os ids da tarefa e do usuário na
   mensagem, sem nome nem e-mail), gravar um `LogEntry` no usuário (assinado pelo usuário de sistema) com o id da tarefa e o
   **tipo** da exceção, **manter** a tarefa para nova tentativa e seguir com as demais e com o fluxo normal de ativação
   (conta ativa, sessão aberta, página de confirmação ou a resposta de outra tarefa; nunca 500). A tarefa mantida continua
   listada aos editores do projeto (que podem removê-la) e `project_invitation` ainda a atende se o usuário abrir o link do
   convite. Não há e-mail à equipe: o aviso é o `LogEntry` no admin e o log. Falha ao gravar o `LogEntry` também não é propagada.

### Requisito 10 — Conta nunca confirmada
**User Story:** Como titular que não recebeu ou perdeu o e-mail de ativação, quero conseguir me cadastrar de novo,
e como mantenedor quero que contas nunca confirmadas não se acumulem nem ocupem e-mails.

#### Critérios de Aceitação (EARS)
1. QUANDO uma conta inativa tenta entrar O SISTEMA DEVE responder com a mensagem de que o e-mail já consta no banco mas
   ainda não foi confirmado, orientando a procurar a mensagem na caixa de entrada ou no spam.
2. **(observação)** O visitante não tem forma de reenviar o e-mail de ativação (a saída é esperar a exclusão do item 5 e se cadastrar
   de novo). Só a equipe reenvia, por `POST /api/auth/users/resend_activation/` (Requisito 13.6), que não é público:
   - repetir o cadastro é bloqueado pela unicidade do e-mail;
   - "Esqueci a senha" não atende contas inativas e mostra "Este endereço de e-mail não possui uma conta de usuário
     associada. Tem certeza de que você se registrou?", a mesma mensagem de um e-mail que nunca existiu;
   - a tela de sucesso só manda procurar o contato da plataforma.
3. O SISTEMA DEVE enviar à equipe, a cada 24 h (somente em produção, `SendNotConfirmedUsersCronJob`), a contagem de
   usuários com `last_login` nulo e `is_active=False`, com link para o admin.
4. **(observação)** Os usuários bloqueados por força bruta que nunca entraram também entram na contagem do item 3.
5. O SISTEMA DEVE excluir as contas nunca confirmadas depois de `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias (padrão **2**, variável de
   ambiente de mesmo nome) por meio do job `accounts.cron.DeleteNotConfirmedUsersCronJob`, registrado só em produção, que
   roda a cada 60 minutos e grava em `CronJobLog` o texto "N unconfirmed user(s) deleted, M could not be deleted".
6. Uma conta é "nunca confirmada" quando `is_active=False`, `last_login` é nulo, `date_joined` é anterior ao prazo e o
   usuário não é `is_staff`, `is_superuser` nem o usuário de sistema (Requisito 6.6). Confirmar o e-mail ativa a conta e abre a sessão (`last_login` é preenchido), então
   contas ativadas, bloqueadas depois de terem entrado, de equipe e de administradores nunca são selecionadas.
7. QUANDO uma conta é excluída pelo job O SISTEMA DEVE manter o `Subscriber` e as `ActivationTask` do mesmo e-mail (convites
   pendentes continuam valendo para um novo cadastro) e liberar o e-mail para um novo cadastro, que cria uma conta nova.
8. O SISTEMA DEVE excluir uma conta por vez, cada uma em sua transação, e conferir de novo, sob bloqueio da linha, se ela
   continua nunca confirmada antes de excluir: uma conta confirmada entre a listagem e a exclusão é mantida.
9. SE uma conta não pode ser excluída (Requisito 14) ENTÃO O SISTEMA DEVE registrar um aviso e seguir com as demais; a
   conta fica para a próxima execução.
10. O link de ativação de uma conta nunca confirmada DEVE valer `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias a partir da emissão (acompanha o
    setting, inclusive acima de `PASSWORD_RESET_TIMEOUT`), o mesmo prazo do item 5, para nunca sobreviver à conta. Depois disso DEVE
    receber "Activation link invalid or expired!", e a página orienta a se cadastrar de novo (item 5) ou a entrar. Os links de outras
    contas (reativação de conta bloqueada que já tinha entrado, conta de equipe), de redefinição de senha e de desbloqueio mantêm
    `PASSWORD_RESET_TIMEOUT`. O e-mail de ativação (pt-br, es, en) DEVE informar o prazo real e, para a conta nunca confirmada, que depois
    dele o cadastro é excluído e pode ser refeito. Efeito: um link emitido há mais de `UNCONFIRMED_ACCOUNT_TTL_DAYS` dias de uma conta que ainda
    existe passa a ser recusado (o job a exclui em seguida).
11. **(observação)** Uma conta criada pelo administrador como inativa, sem nunca ter entrado, atende ao critério do item 6 e
    também seria excluída.

### Requisito 11 — Abuso e limites
**User Story:** Como mantenedor, quero que o cadastro não seja usado para sobrecarregar a equipe ou terceiros.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE exigir o token CSRF no POST (Requisito 2.7).
2. O SISTEMA DEVE limitar os cadastros **concluídos** por IP do cliente a `SIGNUP_RATE_LIMIT_MAX` (padrão 5) dentro de
   `SIGNUP_RATE_LIMIT_WINDOW` segundos (padrão 3600), com janela deslizante guardada no cache padrão (`accounts/ratelimit.py`);
   `SIGNUP_RATE_LIMIT_MAX=0` desliga o limite. O IP é o primeiro valor de `X-Forwarded-For` (o nginx de `docs/nginx.conf` envia
   um único valor confiável) ou `REMOTE_ADDR`. O formulário e a API **dividem a mesma cota**.
3. SE o IP já atingiu o limite ENTÃO O SISTEMA DEVE responder 429 com `Retry-After` (segundos até liberar uma vaga), exibir
   "Too many sign-ups from your network. Please try again later." (traduzida) e NÃO DEVE criar conta nem enviar e-mail. Só
   cadastros criados contam: tentativas inválidas, duplicadas ou recusadas pelo honeypot não gastam a cota. A conferência e a
   contagem não são atômicas, então requisições simultâneas do mesmo IP podem passar do limite por poucas unidades.
4. **(observação)** O `BruteForceProtectionMiddleware` só atua no POST de login. Cada cadastro ainda envia um e-mail a um
   endereço escolhido por quem preenche o formulário (uso para "e-mail bombing") e um à equipe; o limite por IP reduz o volume,
   mas não impede quem usa vários IPs.

### Requisito 12 — Idioma
**User Story:** Como visitante, quero usar a plataforma e receber e-mails no meu idioma.

#### Critérios de Aceitação (EARS)
1. O idioma da página de cadastro DEVE vir da requisição (`LocaleMiddleware`: cookie e `Accept-Language`), e NÃO do campo
   `language` do formulário; o campo vem pré-selecionado com esse idioma (Requisito 1.6).
2. O campo `language` DEVE definir o idioma do perfil, o idioma do e-mail de ativação e de boas-vindas e, ao ativar, o
   cookie de idioma.
3. Os e-mails de ativação e de boas-vindas DEVEM existir nos três idiomas (`pt-br`, `es`, `en`).
4. O e-mail à equipe DEVE sair sempre em `settings.LANGUAGE_CODE`.

### Requisito 13 — Cadastro paralelo pela API (djoser)
**User Story:** Como integrador da equipe, quero criar contas pela API; o visitante se cadastra só pelo site.

#### Critérios de Aceitação (EARS)
1. `POST /api/auth/users/` (djoser) DEVE ser restrito à equipe (`DJOSER['PERMISSIONS']['user_create']` =
   `IsAdminUser`): sem autenticação responde 401 e, com usuário comum, 403, sem criar conta nem enviar e-mail. Para
   usuário da equipe DEVE aceitar `email`, `name` e `password` e responder 201 criando um usuário **inativo**
   (`SEND_ACTIVATION_EMAIL=True`).
2. O SISTEMA DEVE aplicar os validadores de senha (400 para senha fraca) e recusar e-mail repetido (400, "usuário com
   este endereço de email já existe.").
3. O perfil criado DEVE ficar com o idioma padrão (`pt-br`), sem newsletter e sem ORCID.
4. O SISTEMA DEVE enviar o e-mail de ativação (`accounts.email.ActivationEmail`) no idioma do perfil, com o link
   `DOMAIN/activate/<uid>/<token>/` da mesma view de ativação do site. NÃO DEVE avisar a equipe.
5. O SISTEMA DEVE aplicar a esse caminho o mesmo limite por IP do Requisito 11.2 e 11.3 (429 com `Retry-After`, só
   depois de os campos serem validados) e NÃO DEVE exigir honeypot, que não se aplica a clientes JSON. **(observação)** Não
   há captcha, e valem as observações de conta nunca confirmada.
6. `POST /api/auth/users/resend_activation/` DEVE ser restrito à equipe (`accounts.permissions.PasswordResetOrStaffResendActivation`):
   sem autenticação responde 401 e, com usuário comum, 403, sem enviar e-mail. Para a equipe responde 204 e reenvia o e-mail de
   ativação de uma conta inativa. O djoser usa a mesma permissão (`password_reset`) para `reset_password` e `resend_activation`;
   a classe própria só restringe a segunda.
7. **(observação)** As demais rotas do djoser continuam públicas: `reset_password` (204 mesmo para e-mail inexistente),
   `activation` e `token/login`. Fora o `reset_password`, o djoser não tem rota de reenvio aberta ao visitante (O13).

### Requisito 14 — Exclusão de usuários (função reutilizável)
**User Story:** Como desenvolvedor, quero uma única função para excluir um usuário com segurança, para reutilizá-la em
rotinas, no admin e em pedidos de exclusão da própria conta.

#### Critérios de Aceitação (EARS)
1. O SISTEMA DEVE oferecer `accounts.services.delete_user_account(user, *, reason='', deleted_by=None)`, que exclui o usuário e
   tudo o que depende dele em uma única transação e devolve `{'app_label.Model': quantidade}` com todas as linhas removidas.
2. A exclusão DEVE levar junto o que o usuário criou (eventos, organizações, plataformas, recursos) e os registros de uso (curtidas, favoritos, permissões, tokens, aplicações e consentimentos OAuth, preferências do
   painel e entradas do log do admin).
3. SE o usuário é criador de algum projeto ENTÃO O SISTEMA NÃO DEVE excluir nada e DEVE levantar `UserDeletionError` com
   `blockers == ('projects.Project',)`. Só usuários que nunca registraram um projeto podem ser excluídos; a função nunca
   exclui projetos.
4. SE outros registros impedem a exclusão ENTÃO O SISTEMA NÃO DEVE excluir nada e DEVE levantar
   `UserDeletionError`, com o atributo `blockers` listando os models bloqueadores. Bloqueiam: curador de dossiê e itens de
   dossiê criados pelo usuário (`PROTECT`), políticas criadas por ele (`RESTRICT`), digests criados por ele (restrição do
   banco), e organizações do usuário que são a organização principal de projeto de outra pessoa.
5. Depois de uma falha a instância passada pelo chamador DEVE continuar com o `pk` original; depois de um sucesso, `pk` é
   `None`, como em qualquer instância excluída.
6. SE o usuário não foi salvo ENTÃO O SISTEMA DEVE levantar `ValueError`.
7. O SISTEMA DEVE registrar a exclusão no logger `project` com o id, o motivo, quem pediu (`system` quando é automática) e a
   contagem removida, **sem nome nem e-mail**.
8. A exclusão DEVE apagar também o `Subscriber` do e-mail do usuário (sem diferenciar caixa) e contá-lo em
   `contact.Subscriber` no resultado.
9. Além da regra dos projetos (item 3), a função NÃO DEVE decidir quem pode ser excluído: staff e superusuários são aceitos.
   Quem chama decide (o job do Requisito 10 exclui só contas nunca confirmadas e de usuários comuns).
10. O SISTEMA DEVE oferecer `get_unconfirmed_users(max_age_days=None)` e `delete_unconfirmed_users(max_age_days=None)`, que
   implementam os itens 6 a 9 do Requisito 10 e devolvem `(apagados, falhas)`.
11. A view `delete_user` (`/delete/`, exclusão da própria conta) DEVE exigir login (o anônimo vai ao login, em GET e em POST) e só excluir em
    `POST` com CSRF; `GET` mostra uma página de confirmação (o que será apagado, botão que faz o POST, link para cancelar) e não exclui; os demais
    métodos recebem 405. A exclusão DEVE usar `delete_user_account` (`reason='deleted by the user'`, `deleted_by` o próprio usuário), sempre da conta de
    `request.user`: nenhum id nem destino vem da requisição (sem redirect aberto). Em caso de sucesso DEVE encerrar a sessão e redirecionar à home com
    `messages.success`. SE `delete_user_account` levanta `UserDeletionError` ENTÃO nada é excluído, o usuário continua logado e recebe um
    `messages.error` (texto próprio para quem registrou projetos e outro para os demais bloqueios), com redirect para o próprio perfil. O módulo
    `messages` NÃO DEVE ser alterado (as atribuições `messages.error = ...` foram removidas). As regras de quem pode ser excluído seguem as do item 9
    (o usuário de sistema é recusado; superusuário e staff são aceitos).

## Fora de escopo
- Login, logout, redefinição e troca de senha, exclusão de conta e bloqueio por força bruta (ver `accounts/views.py`).
- Edição do perfil e inscrição na newsletter fora do cadastro (fluxo de confirmação de `contact`).
- Corrigir as observações (ver `tasks.md`), exceto a exclusão de contas não confirmadas, já implementada.
- Convites de editor de projetos além de como a `ActivationTask` é executada na ativação.

## Impacto em dados
Nenhuma migration. O job apaga linhas de `User` (e do que depende dele) e só ele altera dados.
