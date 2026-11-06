# 5. LGPD: o que nunca entra em log

## Por que este é o documento mais importante do serviço

Um microsserviço de predição recebe dado de paciente para calcular e devolve um número. Ele não
precisa guardar nada. A superfície de vazamento, então, quase nunca é o banco: é o **log**, é o
**artefato de modelo** e é a **resposta com campo a mais**. São três lugares onde o dado sai sem
que ninguém tenha decidido que ele deveria sair.

## A regra

Nenhum dado pessoal identificável é persistido no repositório, escrito em log, ou devolvido em
resposta que não precisa dele. Na prática, **não** podem aparecer em log: nome, CPF, telefone,
e-mail, endereço, foto, conteúdo de prontuário, e o corpo da requisição inteiro.

**Podem** aparecer: identificador interno, `tenant_id`, `request_id`, nome da rota, duração,
resultado agregado. Sem o `tenant_id` não há como investigar um incidente por clínica, então ele é
justamente o campo que deve estar lá.

Uma linha existe só por causa dessa distinção. Quando a fonte devolve snapshot de outra clínica ou
de outra pessoa, `app/services/feature_service.py` registra um aviso e recusa. A mensagem nomeia
**qual** eixo divergiu — `tenant_id`, `client_id`, ou os dois — e **nenhum dos valores**: nome de
campo é esquema, e o valor suspeito não precisa ser escrito para o incidente ser encontrado. A
correlação vem do `request_id`, que está sempre no registro; o `tenant_id` entra quando passa pela
sanitização descrita abaixo, e a requisição com tenant fora de forma é justamente a que tem mais
chance de não o ter no log.

O motivo de essa recusa logar não é ser a única que loga — o gateway já registra timeout, falha de
transporte, status de erro e corpo fora do contrato. É ser a única que pode significar dado de uma
clínica chegando a outra, e o operador precisa saber que aconteceu. O ADR
[`0014`](../adr/0014-identidade-conferida-na-resposta-da-fonte.md) registra a decisão.

O corpo da requisição merece menção própria porque o vazamento acontece pela porta mais inocente:
o `logger.debug(payload)` que alguém escreve para depurar e ninguém remove. É por isso que o lint
do projeto tem a família `T20` ligada, que barra `print` no código. Ela não cobre `logger`, e por
isso a regra continua sendo de revisão, mas fecha o caminho mais comum.

## O que já protege hoje

**O `.gitignore`** bloqueia `data/`, `artifacts/`, `mlruns/` e os formatos de artefato de modelo
(`*.pkl`, `*.joblib`, `*.h5`, `*.onnx`). Artefato de modelo é dado derivado: um modelo treinado
carrega estatística da população que o treinou e, dependendo do algoritmo, memoriza exemplo
individual. Versionar artefato é versionar dado de paciente por via indireta.

**O `.env.example`** não carrega segredo real, e declara isso na primeira linha.

**O `/health`** devolve apenas metadados do processo: `status`, `service`, `version`, `environment`
(`app/services/health_service.py`). Nenhum dado de paciente passa por ali, e o tipo de retorno
`HealthStatus` é o que fixa esse limite. O `/metrics` (`app/services/metrics_service.py`) tem a
mesma propriedade, pela mesma razão: identidade do serviço e tempo de vida do processo, nada por
clínica.

**O `response_model`**, declarado em todas as rotas que existem, impede que um campo a mais no
retorno escape para o cliente sem alguém ter declarado que ele faz parte do contrato. A regra vale
para toda rota nova, e vale mais na rota de features: o que a feature store devolve a mais não
chega ao chamador, porque só o que está em `FeatureVector` (`app/models/features.py`) atravessa.

**O log estruturado** (`app/core/logging.py`) emite uma linha JSON por registro, com `timestamp`,
`level`, `logger` e `message`, mais os campos de contexto que estiverem definidos. Quando o
registro carrega uma exceção, entra também um campo `exception` com o traceback formatado: ele é
escrito no log do serviço, nunca devolvido ao chamador. A proteção está na forma da lista:
`ALLOWED_CONTEXT_FIELDS` é uma **allowlist**, não uma lista de bloqueio. Só `request_id` e
`tenant_id` atravessam; qualquer outro campo passado por `extra` é descartado sem aparecer no log.
Por que allowlist, e não o contrário, está no ADR [`0009`](../adr/0009-pii-em-log-por-revisao.md).

Os campos de contexto não dependem de alguém lembrar de passar `extra=`: o
`RequestContextFilter` (`app/core/request_context.py`) os injeta em todo registro que passa pelo
handler, lendo o `request_id` e o `tenant_id` que o middleware publicou para aquela requisição.
Assim até a linha de acesso do uvicorn, que ninguém instrumenta, sai correlacionada.

Os dois valores chegam por header, ou seja, vêm do cliente e se repetem em toda linha de log da
requisição. Por isso passam por `sanitize_context_value` antes de entrar no contexto. Não há
limpeza nem truncamento: o valor que não casar inteiro com `[A-Za-z0-9._-]` em até 64 caracteres é
**rejeitado por completo**, e os dois campos terminam diferente disso. O `request_id` recusado é
substituído por um id gerado aqui, porque a requisição precisa de correlação de qualquer forma; o
`tenant_id` recusado simplesmente não aparece no log. Sem esse corte, um chamador escreveria
conteúdo arbitrário no log, e um header de 8 KB se repetiria linha após linha. O `tenant_id` que o
filtro escreve é, e só pode ser, dado de observabilidade: quem decide acesso é `require_tenant_id`,
descrito em [02-multi-tenancy.md](02-multi-tenancy.md).

O descarte é silencioso de propósito, e o motivo está no ADR
[`0009`](../adr/0009-pii-em-log-por-revisao.md). Na prática: adicionar campo de contexto é decisão
consciente, que entra em `ALLOWED_CONTEXT_FIELDS` e passa por revisão.

## O limite do que o mecanismo protege

A allowlist protege o **contexto** do registro, não o **texto**, e o texto entra por dois caminhos.
O `message` sai do `record.getMessage()`, que interpola os argumentos do log: escrever
`logger.info("paciente %s", nome)` coloca o nome na linha, e nenhum filtro deste desenho o impede.
O campo `exception` é o segundo: ele carrega a mensagem da exceção, que também é texto livre de
quem a levantou.

Isso é deliberado, e a recusa da redação por expressão regular está argumentada no ADR
[`0009`](../adr/0009-pii-em-log-por-revisao.md), que é também onde mora o gatilho para revisitá-la.
O que vale operacionalmente: **passar PII como argumento de log é proibido por revisão, não por
mecanismo.**

**O erro não tratado** (`app/core/errors.py`) responde `500` com corpo genérico mais o
`request_id`. Stack trace vaza caminho de arquivo, versão de biblioteca e, com frequência, o valor
que causou a exceção, então ele fica no log do servidor e não na resposta. O tipo e a mensagem da
exceção só aparecem no corpo quando `ML_ENVIRONMENT=local`, que é onde quem lê a resposta é a mesma
pessoa que roda o serviço.

Quem investiga um erro em produção parte do `request_id` que o cliente recebeu e acha, no log, a
linha com o `exception` completo. É por isso que o corpo genérico não atrapalha o diagnóstico: ele
não esconde a informação, muda o lugar onde ela vive.

**A credencial de serviço** (`app/core/security.py`) fecha o `/metrics` e o prefixo `/api/ml` para
quem não apresentar um dos tokens de `ML_SERVICE_TOKEN` em `Authorization: Bearer`. A recusa é
logada sem o token recebido, e o acerto não registra qual token da lista autenticou. Sem a variável
configurada a rota responde `503`, e não `200`: esquecer a configuração deixa o endpoint fechado,
nunca aberto. O `/health` segue sem credencial, porque o `HEALTHCHECK` do container depende dele e
ele só devolve estado do processo.

## A segunda saída: o Sentry

Com `ML_SENTRY_DSN` preenchido, o serviço manda também erros e transações ao Sentry
(`app/core/sentry.py`), e o que era linha de log de uma réplica passa a ser evento num serviço de
terceiro. Vazio, o SDK nem é inicializado e nada sai do processo. O SDK sobe com
`send_default_pii=False`, e o resto do evento passa por três hooks do serviço, que todo evento
atravessa antes de sair:

- **`before_send`, nos erros, e `before_send_transaction`, nas transações,** tiram:
  - o `request` inteiro, inclusive a `url`, porque as rotas de negócio levam o `client_id` no path;
  - o `user`;
  - os `vars` de todos os frames, das exceções, das threads e do stacktrace do próprio evento. O
    traceback que sai é o mesmo do log: arquivo, função, linha e código-fonte, sem variável local;
  - o nome da transação que o SDK não tirou do template da rota nem do nome do endpoint
    (`transaction_info.source` diferente de `route` e de `component`). Ele vira a constante
    `<rota não casada>`, porque nesse caso, num `404` ou no redirect da barra final, o nome é o path
    cru, com o `client_id` dentro.
- **Nas `tags` e no `extra`**, os dois hooks deixam só `request_id` e `tenant_id`, a mesma
  `ALLOWED_CONTEXT_FIELDS` do log. Hoje quem os carrega é o evento que nasce de um registro de log,
  como o do erro não tratado; a transação sai com os dois vazios.
- **Nos spans**, o `before_send_transaction` tira o `data` de todos e reduz a descrição da chamada
  HTTP de saída a método e destino (`GET http://host:porta`), sem credencial, path, query nem
  fragmento: o path da feature store também leva o `client_id`.
- **O `before_breadcrumb`** tira o `data` de todo breadcrumb, onde ficam a URL chamada e o `extra=`
  do registro de log, e mantém tipo, categoria, nível e mensagem.

Erro e transação do `/health` são descartados. A decisão, com o que fica de fora dela, está no ADR
[`0027`](../adr/0027-sentry-no-servico-de-ml.md).

O limite é o mesmo da seção anterior: os hooks tratam campo, e não texto. A mensagem da exceção, a
do registro de log que vira evento e a do breadcrumb de log saem como foram escritas, e interpolar
PII nelas continua proibido por revisão, agora sabendo que o texto sai do processo. Os `contexts`, o
`server_name` e a lista de módulos passam como o SDK os monta; hoje nenhum deles leva dado de
paciente, e a atualização do `sentry-sdk` precisa conferir que continua assim.

## As duas guardas da rota de negócio

A rota de features (`app/api/routes/features.py`) é a primeira decisão de acesso a dado de paciente
do serviço, e carrega as **duas** guardas, não uma: `require_tenant_id` para saber de qual clínica
é o dado, e `require_service_token` para saber quem está pedindo. A credencial é dependência do
router, então roda antes do tenant: quem não se identifica não descobre nada sobre a existência de
clínica nenhuma.

O que a rota devolve ao chamador em caso de erro é texto fixo, escrito no
`DOMAIN_ERROR_STATUS` de `app/api/error_translation.py`: nenhuma mensagem de exceção, corpo de
resposta da fonte ou valor de feature vira `detail` de `HTTPException`. O mapa de erro para status
está no [ADR 0011](../adr/0011-erro-de-dominio-para-status-http.md).

### O critério que o ADR 0009 deixou em aberto

O [ADR 0009](../adr/0009-pii-em-log-por-revisao.md) previu que o risco de PII em log cresceria com a
primeira rota de negócio, e cobrou isso como critério de aceite da história que a criasse. Foi
cumprido em quatro pontos, todos verificáveis no código:

- **O `422` existe, e é inofensivo aqui.** A rota não tem corpo: recebe o `client_id` no path, o
  `X-Tenant-Id` no header e o `feature_date` opcional na query. Os dois primeiros não produzem erro
  de validação — identificador fora de forma é recusado pelo gateway e vira `400` com texto fixo. O
  `feature_date` produz: tipado como `date`, um valor malformado devolve `422` do FastAPI com o
  valor recebido ecoado. O que o chamador escreveu ali é uma data que ele próprio montou, não dado
  de paciente, então o eco não vaza nada. O gatilho para refazer a avaliação não é "aceitar corpo":
  é qualquer campo validado cujo valor venha do cadastro da paciente. Um `cpf` tipado na query
  produziria o mesmo eco sem corpo nenhum.
- **A cadeia de exceção é cortada onde carregaria dado.** No gateway, o ramo que recebe corpo fora do
  contrato levanta com `from None`: a mensagem do Pydantic cita o valor recebido, que descreve uma
  paciente, e o `__cause__` a levaria inteira para o campo `exception` do log.
- **Nenhum `detail` deriva de exceção**, que é o parágrafo acima.
- **O log de completude não nomeia feature nula.** `app/services/feature_completeness.py` registra
  fração, mínimo, contagens (quantas das cinco features sempre preenchidas vieram com valor), o
  histórico em dias que veio do snapshot e a janela mínima aplicada.
  Nenhum deles é valor de feature. Nome de feature isolado é esquema, mas
  "esta veio nula para este cliente" é propriedade da paciente, correlacionável ao `client_id` pelo
  `request_id`, e num domínio clínico é dado de saúde inferido sem escrever valor.

O aviso de completude tem uma limitação conhecida, e ela é de observabilidade, não de LGPD: ele sai
**por requisição**, então uma materialização quebrada no Laravel gera volume proporcional ao
tráfego, e não ao número de incidentes. O sinal agregado por tenant é trabalho próprio — exige
decidir estado por clínica, janela de agregação e comportamento com múltiplos workers — e o ponto de
partida é o ADR [`0008`](../adr/0008-metricas-em-json-proprio.md), que já decidiu o formato das
métricas.

## Quando houver modelo

Duas regras que não são óbvias e que pertencem a este documento tanto quanto ao de ML:

- **A explicação de uma predição também é dado.** "Recomendado porque pacientes com este histórico
  costumam aderir" é agregado; devolver o histórico que gerou a recomendação é vazamento com outro
  nome.
- **Dado de treino não volta pela resposta.** Modelo que devolve exemplo vizinho, ou o registro mais
  parecido, está devolvendo dado de outro paciente, possivelmente de outra clínica.
