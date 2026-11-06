# ADR 0027 — Sentry no serviço de ML, e o que o evento leva

- **Status:** Aceito
- **Data:** 2026-11-06
- **Atualiza:** o item 1 da decisão do ADR [0008](0008-metricas-em-json-proprio.md), que não deixava
  entrar dependência de instrumentação sem um coletor que a consumisse.
- **Concilia com:** o ADR [0009](0009-pii-em-log-por-revisao.md), cuja regra sobre o texto do log
  passa a valer também para o que vai ao Sentry.

## Contexto

O backend e o frontend da LuxClin mandam erros e transações ao Sentry; o serviço de ML só tinha o
log em JSON. Um erro aqui só era visto por quem fosse procurar a linha no log da réplica certa.

Dois ADRs anteriores tocam o assunto. O 0008 recusou dependência de instrumentação enquanto não
houvesse coletor para ela. O Sentry é um coletor, externo e já usado pelos outros dois
repositórios, então a condição do 0008 passa a estar atendida para erros e transações. O que o 0008
decidiu sobre métricas (o `/metrics` em JSON, sem Prometheus, e a reavaliação do path quando a
US-INFRA-003 definir o coletor de métricas) não muda: o Sentry não é esse coletor.

O 0009 fechou o contexto do log por allowlist e deixou o texto (a mensagem e o traceback) sem
mascaramento, com a proibição de interpolar PII sustentada por revisão. O evento do Sentry carrega
as mesmas duas coisas e mais algumas que o log nunca teve: a requisição recebida, com URL, corpo,
headers e query; o usuário; as variáveis locais de cada frame do stacktrace; o `data` dos
breadcrumbs; e, nas transações, os spans das chamadas HTTP de saída, com a URL chamada. As rotas de
negócio levam o `client_id` no path (`/api/ml/features/{client_id}`,
`/api/ml/next-procedure/{client_id}`), e o gateway da feature store também
(`.../feature-store/clients/{client_id}`), então a URL é dado de paciente.

## Decisão

1. **O Sentry só liga com `ML_SENTRY_DSN` preenchido.** Vazio ou ausente, `configure_sentry` não
   chama o SDK e nada sai do processo; o serviço sobe igual. Com DSN, o SDK é inicializado em
   `create_app()`, logo depois do `configure_logging` (`app/core/sentry.py`). DSN malformado
   não é tratado: o SDK levanta `BadDsn` e o serviço não sobe. É a mesma escolha de `Settings` para
   valor inválido, que recusa a configuração na subida em vez de seguir com um padrão silencioso, e
   aqui o padrão silencioso seria um serviço em produção sem envio de erro nenhum.

2. **A inicialização leva `send_default_pii=False`, a identidade do deploy e os três filtros.**
   `environment` vem de `ML_ENVIRONMENT`, `release` de `ML_RELEASE` (vazio deixa a detecção do
   próprio SDK) e `traces_sample_rate` de `ML_TRACES_SAMPLE_RATE`, com padrão `0.2`, o mesmo do
   backend. `before_send`, `before_send_transaction` e `before_breadcrumb` são funções do serviço.
   As integrações são as que o SDK liga sozinho ao encontrar as bibliotecas instaladas: FastAPI e
   Starlette (erro e transação por rota), httpx (span e breadcrumb da chamada à feature store) e
   logging (breadcrumb de cada registro e evento de cada `ERROR`), além das padrão do SDK. Nenhuma é
   declarada à mão.

   Com tracing ligado, a integração httpx acrescenta os headers `sentry-trace` e `baggage` a toda
   chamada de saída, inclusive à feature store, para que o backend possa continuar o mesmo trace. O
   `sentry-trace` leva o id do trace, o id do span e a decisão de amostragem. O `baggage` leva o id
   do trace, o sorteio e a taxa de amostragem, `environment`, `release`, a chave pública do DSN, o
   id da organização e, quando a origem do nome é a rota, o nome da transação, que pelo item 3 é o
   template (`/api/ml/features/{client_id}`) e não o path. Nenhum desses campos é dado de paciente;
   a chave pública do DSN não é segredo, é a que identifica o projeto no envio.

3. **O evento sai por allowlist, como o contexto do log, e sem regex.** O `before_send` e o
   `before_send_transaction`:
   - tiram o `request` inteiro, inclusive a `url`, porque o path leva o `client_id`;
   - tiram o `user`;
   - mantêm o nome da transação só quando o SDK diz que ele veio do template da rota ou do nome do
     endpoint (`transaction_info.source` igual a `route` ou `component`). Com qualquer outra origem,
     o nome vira a constante `<rota não casada>`. O caso real é a requisição que não casa com rota
     nenhuma, num `404` ou no redirect `307` da barra final: o SDK usa o path cru como nome, com
     origem `url`, e o `client_id` iria junto. É allowlist pela origem, e não inspeção do nome;
   - deixam nas `tags` e no `extra` só `request_id` e `tenant_id`, os mesmos
     `ALLOWED_CONTEXT_FIELDS` do log. São eles que ligam o evento à linha do log;
   - tiram os `vars` de todos os frames, das exceções, das threads e do stacktrace do evento, como o
     `SentryScrubber::scrubFrames` do backend. O traceback do log nunca levou variável local, e o do
     Sentry passa a levar o mesmo que ele: arquivo, função, linha e código-fonte.

   O `before_send_transaction` faz o mesmo e, nos spans, tira o `data` de todos e reduz a descrição
   da chamada HTTP de saída a método e destino (`GET http://host:porta`), sem credencial, path,
   query nem fragmento. O destino sai da URL por corte nos separadores (`://`, `/`, `?`, `#` e o
   último `@`), sem expressão regular e sem `urlsplit`: o SDK entrega a URL com a credencial já
   trocada por `[Filtered]:[Filtered]@`, e o `urlsplit` lê o colchete como endereço IPv6, levanta
   `ValueError` e faz o SDK descartar a transação inteira.

4. **O breadcrumb fica, sem o `data`.** No breadcrumb HTTP o `data` leva a URL chamada e a query; no
   de log, os campos do `extra=`. O `before_breadcrumb` tira o `data` de todos e mantém tipo,
   categoria, nível e mensagem.

5. **Erro e transação do `/health` são descartados.** O `HEALTHCHECK` da imagem chama a rota a cada 30
   segundos (`Dockerfile`), e a transação dele não diz nada além de que o serviço está de pé.

6. **O texto segue a regra do 0009.** A mensagem da exceção, a mensagem do registro de log que vira
   evento e a mensagem do breadcrumb de log não são mascaradas. Interpolar PII nelas continua
   proibido, e a proibição continua sustentada por revisão, agora sabendo que o texto sai do
   processo.

7. **O DSN em `secrets.ML_ENV` é tarefa do humano.** O deploy reescreve o `ml.env` a partir desse
   secret, e a chave está no `.env.example`. Até o DSN ser posto lá, o serviço em produção não envia
   nada, e é esse o comportamento esperado.

## Alternativas consideradas

- **Limpar a requisição em vez de removê-la, como o backend.** O `SentryScrubber` do backend mantém
  `url`, `query_string`, headers e corpo e mascara os valores com o `PiiScrubber`, que reconhece PII
  por padrão de texto. Descartada pelo mesmo motivo do 0009: o reconhecimento por padrão erra no
  formato que ninguém previu, e o identificador que vaza aqui é o `client_id` no path, que não tem
  forma de CPF nem de e-mail. Quando a requisição casa com uma rota, o nome da transação é o
  template (`/api/ml/next-procedure/{client_id}`), e é tudo o que o diagnóstico precisa da URL;
  quando não casa, o nome vem do path cru e é trocado pela constante do item 3.
- **Desligar as variáveis locais na inicialização (`include_local_variables=False`).** Teria o
  mesmo efeito sobre os frames, mas deixaria a garantia na configuração do SDK, e não no hook que
  todo evento atravessa. O hook é o lugar onde as outras remoções já estão, e onde o review procura.
- **Desligar a integração httpx.** Resolveria o vazamento da URL de saída sem tocar nos spans, ao
  custo de perder o tempo da chamada à feature store na transação, que é justamente o que mais pesa
  na latência das rotas de negócio.
- **Mandar ao Sentry só os erros, sem transações.** Descartada por alinhamento com o backend; a taxa
  de amostragem é configurável e pode ir a `0` sem deploy de código.

## Consequências

**Positivas:** erros do serviço passam a aparecer no mesmo lugar que os do backend e do frontend,
e o evento que nasce de um registro de log, como o do erro não tratado, leva o `request_id` que o
liga à linha do log; o que sai do processo é decidido por allowlist, que erra engolindo campo, e não
deixando passar.

**Negativas:**

- **O traceback sai do processo.** No 0009 ele ficava no log da réplica; agora vai também a um
  terceiro. A regra é a mesma, mas o preço de uma mensagem de exceção com PII sobe: deixa de ser uma
  linha num log interno e passa a ser um dado de paciente num serviço externo.
- **O evento perde a requisição inteira.** Método, query e headers que ajudariam a reproduzir um
  erro não estão lá. Quem investiga parte do `request_id` e vai ao log só no evento que nasce de um
  registro de log: o erro que a integração captura sem passar pelo log, como o `502` de
  `HTTPException`, sai com o `extra` vazio, e o caminho até o log fica sendo o horário. É o mesmo
  trabalho futuro do item abaixo, sobre a requisição sem rota: pôr o `request_id` como tag no
  escopo do Sentry.
- **O descarte é silencioso, como no log.** Campo novo posto em `tags` ou `extra` some do evento sem
  aviso até entrar na allowlist.
- **O que não é filtrado depende de o SDK não mudar.** `contexts` (runtime, trace e status da
  resposta), `server_name` e a lista de módulos passam como o SDK os monta, e o nome da transação
  passa quando o SDK declara origem `route` ou `component`. Hoje nenhum leva dado de paciente; uma
  integração nova, uma versão nova do SDK ou um nome de transação posto à mão com origem
  `component` pode mudar isso, e a atualização do `sentry-sdk` merece a mesma leitura que este ADR
  fez.
- **Toda requisição sem rota cai num nome só.** Os `404` e os redirects aparecem no Sentry agrupados
  em `<rota não casada>`, sem dizer qual path foi pedido. A transação também não leva o
  `request_id`: o `RequestContextMiddleware` publica o contexto só para o log, e as `tags` e o
  `extra` da transação saem vazios. O `request_id` só chega ao Sentry no `extra` do evento que nasce
  de um registro de log, como o do erro não tratado, que o `ErrorHandlingMiddleware` registra com
  `ERROR`. Da transação, quem precisar do path só tem o horário para procurar a linha no log. Fica
  como trabalho futuro pôr o `request_id` como tag no escopo do Sentry, no
  `RequestContextMiddleware`, e a allowlist do item 3 já o deixa passar.
- **A release depende do deploy.** Sem `ML_RELEASE` no `ml.env`, a release é a que o SDK detecta
  sozinho, e na imagem de produção ela pode não existir.
