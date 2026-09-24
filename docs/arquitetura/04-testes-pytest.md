# 4. Estratégia de testes

## O que a suíte é hoje

Trezentos e setenta e três casos em `tests/`, rodando com `pytest`:

- `tests/test_health.py` cobre o `/health`: status `200` e o corpo com `status`, `service` e
  `version`.
- `tests/test_tenancy.py` cobre `require_tenant_id` nos dois caminhos: `400` sem o header e `200`
  com ele, ecoando o `tenant_id`.
- `tests/test_logging.py` cobre o log estruturado: o registro sem contexto, o campo fora da
  allowlist que não pode aparecer, o `exception` vindo do `exc_info`, o valor não serializável que
  não pode derrubar a linha, a normalização de caixa do `ML_LOG_LEVEL` e a recusa de nível
  inválido, mais a limpeza dos handlers do uvicorn.

- `tests/test_request_context.py` cobre o contexto da requisição: o eco do `X-Request-Id`, a geração
  quando ele falta, o descarte do valor fora do formato aceito, o mesmo para o `tenant_id`, a
  precedência de um `extra=` explícito sobre o filtro, o passthrough de scope que não é HTTP e o
  reset no caminho de exceção.

- `tests/test_metrics.py` cobre o `/metrics`: os metadados vindos do `Settings`, o corpo com os
  quatro campos e nada além deles, o `uptime_seconds` crescente e a resposta `200` sem header de
  tenant, sempre com a credencial de serviço presente.

- `tests/test_security.py` cobre a credencial de serviço: o `503` sem `ML_SERVICE_TOKEN`
  configurado, o `401` para credencial ausente, esquema errado, token errado e prefixo do token
  correto, o `200` com o token certo e com o esquema em caixa baixa, o `WWW-Authenticate` nas
  respostas `401`, o token que não pode aparecer no log e o aviso emitido na subida. Cobre também a
  comparação que percorre a lista inteira de tokens mesmo quando o primeiro já acertou, contando as
  chamadas a `hmac.compare_digest`: um `any(...)` no lugar do laço pararia no acerto e deixaria o
  tempo de resposta contar qual token bateu.

- `tests/test_service_token_rotation.py` cobre a lista de tokens do ADR
  [`0019`](../adr/0019-lista-de-tokens-para-rotacao-sem-janela.md): o primeiro e o segundo token
  da lista autenticando, o token fora dela recusado, a lista só com vírgulas e espaços equivalendo
  a token não configurado, nenhum dos tokens aparecendo no log ou no corpo, e a leitura da variável
  de ambiente, que preserva a ordem e descarta entrada em branco. O mesmo descarte vale para a
  lista passada direto ao construtor: só de brancos, ela vira vazia e a rota responde `503`.

- `tests/test_errors.py` cobre o erro não tratado: o `500` ecoando o `request_id` do cliente, o campo
  `error` presente em `local` e ausente fora dele, a mensagem da exceção que não pode aparecer no
  corpo em produção e a linha de log com `request_id` e `exception` do mesmo id. Cobre também a
  exceção que acontece depois de a resposta já ter começado a ser enviada, onde o middleware deixa
  subir em vez de responder de novo: responder duas vezes corromperia o corpo já em trânsito.

- `tests/test_config.py` cobre o `Settings`: os padrões quando o ambiente está vazio, a leitura do
  prefixo `ML_` depois de limpar o cache do `get_settings`, as restrições de `Field` recusando zero
  e negativo, as duas pontas do intervalo fechado de `feature_min_completeness`, e a coerção do
  Pydantic recusando valor não numérico.

- `tests/test_features.py` cobre os schemas de `app/models/features.py`: campo obrigatório, recusa de
  `history_days` negativo e de valor não numérico, a coerção da data ISO para `date`, o cold start
  com `values` vazio, e o campo extra da feature store que o `FeatureSnapshot` ignora em vez de
  propagar.

- `tests/test_feature_store_gateway.py` cobre o gateway: o identificador inválido recusado antes de
  qualquer chamada HTTP e o válido no limite, o `404` virando `ClientNotFoundError` e não
  indisponibilidade, o `500` e o timeout virando indisponibilidade, o corpo sem campo e o corpo que
  não é JSON virando indisponibilidade sem expor a causa, o `X-Tenant-Id` enviado com o valor
  recebido, o `Bearer` presente com `ML_FEATURE_STORE_TOKEN` configurado e ausente sem ele, o
  `ML_FEATURE_STORE_TIMEOUT_SECONDS` que precisa chegar na chamada, a tradução do corpo no
  contrato para `FeatureSnapshot`, e a data de corte: omitida, a chamada sai sem query nenhuma;
  informada, sai como `feature_date` em ISO. Cobre ainda a falha de transporte que não é timeout,
  como conexão recusada, que vira indisponibilidade pelo mesmo caminho sem passar por erro interno,
  e as duas pernas do aviso de subida sobre a credencial de saída: ele aparece sem
  `ML_FEATURE_STORE_TOKEN` configurado e cala com ele presente.

- `tests/test_feature_service.py` cobre a regra de janela mínima: a fronteira `>=` do histórico, o
  `insufficient_data` verdadeiro descartando os valores e a propagação de `feature_date` e
  `feature_version` vindos do snapshot. São os dois eixos que o vetor de features carrega: o terceiro
  do ADR [`0005`](../adr/0005-rastreabilidade-de-modelo.md), `model_version`, identifica a inferência
  e por isso só aparece nos testes de propensão. Cobre também as duas guardas do corte temporal do ADR
  [`0012`](../adr/0012-data-de-corte-como-parametro-de-saida.md): a recusa de data futura, que
  acontece antes de a fonte ser chamada, com a data de hoje aceita do outro lado dessa fronteira, e
  as três fronteiras da guarda de honra, onde snapshot anterior ao corte pedido e snapshot igual a
  ele são aceitos e só o posterior é recusado, porque nem todo dia gera materialização. Há teste
  para o `feature_date` devolvido ser sempre o que a fonte informou, e nunca o que foi pedido.
  Cobre ainda a guarda de identidade do ADR
  [`0014`](../adr/0014-identidade-conferida-na-resposta-da-fonte.md), nos três padrões de
  divergência — só o `tenant_id`, só o `client_id`, e os dois —, o log da recusa nomeando o eixo que
  divergiu sem escrever nenhum dos valores, a ausência de log de completude quando a identidade não
  bate, e a precedência sobre a guarda de data: snapshot que diverge na identidade e também está
  fora do corte pedido sai como erro de identidade, nunca de data. O `client_id` vindo do snapshot,
  e não copiado do parâmetro, tem caso próprio, isolado porque com a guarda ativa os dois valores
  são sempre iguais quando dá certo.

- `tests/test_feature_completeness.py` cobre o log de completude: a fração calculada sobre as cinco
  features sempre preenchidas, com a feature ausente contando como não preenchida igual à nula, e
  as chaves esparsas `procedure_*` que não mexem na fração, poucas ou muitas; a severidade
  que só sobe a aviso com histórico suficiente, o desligamento em `0` e a ausência de nome de
  feature nula na linha. Cobre também a janela de histórico que passou a entrar na linha, nos dois
  ramos e nos dois níveis: com features e com o vetor vazio, em aviso quando o histórico é
  suficiente e em informativo quando não é. É o par de números que explica o nível escolhido, sem o
  qual um aviso sobre vetor vazio aparece sem nada que o justifique.

- `tests/test_features_route.py` cobre a rota `/api/ml/features/{client_id}`: `feature_date` e
  `feature_version` no corpo, os quatro mapeamentos de erro de origem gateway do ADR
  [`0011`](../adr/0011-erro-de-dominio-para-status-http.md), o `500` da exceção base sem tradução, a
  fronteira do cold start, as duas guardas, o gateway real que o provider devolve ligado ao cliente
  do `lifespan`, e o `RuntimeError` quando a app sobe sem esse cliente. Os três mapeamentos de
  origem serviço daquela tabela estão cobertos: o `400` da data futura, o `502` do snapshot fora do
  corte e o `502` do snapshot de outra clínica ou outra paciente, este último com asserção de que
  nenhum identificador aparece no corpo da resposta. Há também um caso de `422` para `feature_date`
  fora do formato ISO, que fixa só o status: data malformada é erro de entrada e não `500`. Ele se
  sobrepõe ao "não testa o framework" mais abaixo, e a sobreposição é reconhecida em vez de
  justificada: o tipo declarado já está preso pelos dois casos do corte, que quebram se ele mudar,
  então o que resta de exclusivo neste é o parser do FastAPI. Fica por ser contrato de rota barato
  de manter, e é o primeiro a sair se algum dia custar manutenção.

- `tests/test_propensity.py` cobre os schemas de `app/models/propensity.py`: a faixa com limites
  invertidos recusada e a de limites iguais aceita, o teto configurável de idade, os três eixos de
  identidade obrigatórios nas duas respostas, as flags de decisão sem default — que evita uma
  resposta sair com `low_confidence` falso por omissão —, o `age_band` nulo aceito na do paciente e
  recusado na da faixa, `share` e `propensity_score` fora de `0..1`, e a evidência obrigatória em
  cada recomendação, com `share_percent` e `sample_size` presos aos seus limites.

- `tests/test_propensity_service.py` cobre a propensão do paciente: o casamento da idade na faixa, as
  três situações que fazem a resposta recair no agregado geral da clínica com `age_band` nulo, a
  recomendação vazia com baixa confiança quando não há nem o geral, a recusa de agregado de outra
  clínica, de outra versão ou posterior ao snapshot, e o log dos três eixos sem idade nem
  `client_id`. Cobre também as duas guardas novas: idade abaixo de `ML_PROPENSITY_MIN_AGE` — a
  negativa inclusive — barrando **sem consultar agregado**, e `rank_procedures` devolvendo lista
  vazia na amostra logo abaixo de `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` e ranqueando na amostra
  exatamente no piso. O log da recusa de agregado tem teste próprio, que exige o nome do eixo
  divergente na mensagem e proíbe ali o valor pedido e o recebido.

- `tests/test_age_band_propensity_service.py` cobre o ranking de uma faixa sem recorte de paciente: o
  rótulo fora de `ML_AGE_BANDS` recusado, o `low_confidence` pela comparação
  estrita contra `ML_PROPENSITY_MIN_SAMPLE`, a célula abaixo do piso de divulgação saindo sem
  recomendação nenhuma, e a ausência de recaída no agregado geral — este último com asserção de que
  a fonte é chamada uma vez só e sempre com a faixa, que é o que separa esta rota da do paciente.

- `tests/test_propensity_route.py` cobre as duas rotas de propensão: os três eixos no corpo, as duas
  guardas em cada uma, o `tenant_id` do header chegando à fonte, o `65+` aceito percent-encoded na
  query — e o mesmo rótulo sem encoding virando espaço e respondendo `400`, que é o comportamento de
  query string, não de path —, o `200` com `recommendations` vazio quando a clínica não tem agregado
  nenhum, a faixa fora de `ML_AGE_BANDS` respondendo `400` **sem que a fonte seja chamada**, e os
  mapeamentos novos do ADR
  [`0011`](../adr/0011-erro-de-dominio-para-status-http.md). Há um caso que fixa o roteamento: as
  duas rotas dividem o mesmo path base, e `/api/ml/procedure-propensity` sem o `age_band` responde
  `422`, porque o parâmetro é obrigatório — se alguém tornar a faixa opcional, o caso avisa. O piso
  de divulgação do [ADR 0015](../adr/0015-supressao-de-celula-pequena.md) é exercido nas duas rotas,
  e no caso suprimido a asserção é sobre o corpo inteiro: `propensity_score` não aparece em lugar
  nenhum do JSON. A evidência e o `below_minimum_age` entram pelo caso principal de cada rota, com a
  frase do `summary` conferida na faixa aberta e na recaída ao agregado geral.

- `tests/test_error_translation.py` cobre o mapa de tradução direto, sem subir `TestClient`: cada
  erro no seu status e `detail`, a precedência por MRO que mantém o timeout em `504` mesmo herdando
  de indisponível, o erro fora do mapa escapando intacto para o middleware, a `HTTPException`
  levantada dentro do escopo saindo sem reembrulho, e a causa original preservada no `__cause__`, de
  que o log do middleware depende.

O `tests/conftest.py` guarda o que os arquivos compartilham: o cliente já com a credencial de
serviço, montado pela variável `ML_SERVICE_TOKEN` para passar pelo mesmo parser de produção, a
leitura da última linha JSON emitida, a fábrica de logger capturado e a restauração dos loggers do
uvicorn.

Cinco casos carregam mais peso que os outros. **O primeiro** é o mais novo: o que prova que o
`tenant_id` recebido no header é exatamente o que chega ao `fetch_snapshot`
(`tests/test_features_route.py`). Ele é a única prova **ponta a ponta** de que uma clínica não lê o
dado de outra — as camadas do meio têm as suas
(`test_repassa_tenant_id_e_client_id_recebidos_para_a_fonte` no serviço e
`test_envia_header_de_tenant_com_o_valor_recebido` no gateway), mas nenhuma delas cobre o caminho do
header até a chamada à fonte. **O segundo**, o do campo fora da allowlist, impede que uma mudança
distraída em `ALLOWED_CONTEXT_FIELDS` transforme o log em vazamento de PII. **O terceiro**, o que
prova que o contexto não vaza entre requisições consecutivas, é o que separa o log de uma clínica do
log de outra: se ele quebrar, o `tenant_id` de uma aparece na linha da seguinte. **O quarto** prova
que o handler montado por `configure_logging` carrega o filtro de contexto: sem ele, apagar uma
linha em `app/core/logging.py` deixaria a suíte inteira verde e o log de produção sairia sem
`request_id`. E **o quinto** prova que `/health` continua respondendo `200` quando o
`/metrics` responde `503` por falta de token: a assimetria entre as duas rotas é decisão do ADR
[`0010`](../adr/0010-credencial-de-servico-no-metrics.md), e sem esse teste um refactor bem
intencionado uniformiza as duas e derruba o healthcheck do container.

```bash
poetry run pytest         # rápido, sem cobertura, para iterar
poetry run pytest --cov   # com cobertura e o piso de 85%
```

O `--cov` fica fora do `addopts` de propósito: se estivesse lá, rodar um arquivo só
(`pytest tests/test_health.py`) reprovaria por cobertura baixa, e a ferramenta passaria a atrapalhar
justamente o uso mais frequente dela.

## Como os testes são escritos

**Nome em pt-BR descrevendo o comportamento.** `test_rejeita_requisicao_sem_tenant` diz o que
quebrou quando falha; `test_tenancy_1` obriga a abrir o arquivo. O nome é a documentação que
aparece na saída do runner.

**Sem comentário dentro do teste.** Se o teste parece precisar de um comentário, a causa costuma ser
uma de três: o nome está vago (renomeie), o teste cobre mais de um comportamento (divida), ou uma
fixture está críptica (extraia uma variável com nome). A única exceção é a docstring que registra o
limite de um *double*, porque esse limite é invisível no código.

**Sem rastro de task.** Nada de `LUX-119`, `CA 01` ou `RN 03` em nome de teste, comentário ou
docstring. O critério é renumerado, absorvido ou descartado num refinamento, e o comentário vira uma
mentira que nenhum teste pega. O mapeamento entre teste e critério pertence ao PR, não ao repositório.

**Fixture em vez de montagem repetida.** `tests/test_tenancy.py` monta um app mínimo com uma rota
protegida via fixture, em vez de depender da aplicação real. Isso mantém o teste da dependência
válido independentemente de quais rotas o serviço venha a ter.

## O que a suíte se recusa a fazer

**Não toca a rede.** Toda dependência externa é um *double*. Uma suíte que passa porque a máquina do
dev tem um serviço no ar não está verde, está apenas não falsificada. A chamada externa existe:
`HttpFeatureStoreGateway` (`app/gateways/feature_store.py`) busca o snapshot na feature store.

O duplo entra em dois níveis, e confundi-los deixa um buraco. Quem testa a regra ou a rota
(`tests/test_feature_service.py`, `tests/test_features_route.py`) dobra o `Protocol` `FeatureSource`
com um objeto em memória: nesse nível não há HTTP nenhum para interceptar. Quem testa o próprio
gateway (`tests/test_feature_store_gateway.py`) não pode fazer isso, porque o gateway **é** o HTTP;
ali o duplo é um `httpx.MockTransport` injetado no `AsyncClient` que o teste passa ao construtor. É
esse transporte que impede o socket, e é ele que o próximo gateway vai precisar copiar.

A prova é rodar a suíte com `ML_FEATURE_STORE_URL` apontando para endereço inalcançável e mostrar o
resultado igual.

**Não testa o framework.** FastAPI valida tipo, aplica `response_model` e resolve dependência. O
projeto testa a *sua* regra, não o motor embaixo dela. A exceção é o `422` de `feature_date`
malformado, em `tests/test_features_route.py`, e ela está declarada como exceção no bullet daquele
arquivo.

**Não infla.** Cobertura não é placar. A suíte certa é a menor que ainda pega uma regressão real;
cada caso a mais é custo em toda mudança futura do repositório. "Nada a acrescentar" é um resultado
legítimo e esperado quando o checkpoint não introduziu comportamento.

## Cobertura

Medida sobre `app/`, com `branch = true` e piso de 85% (`pyproject.toml`). O modo de ramo existe
porque em código preditivo o *if* é o que decide: cold start, fallback, dado insuficiente. Cobertura
de linha dá 100% num trecho cujo ramo de exceção nunca foi exercitado, que é exatamente o ramo que
quebra em produção.

**Nenhum arquivo** fica fora da medição: não há `omit` configurado. `app/main.py` já é exercitado
pelos testes que sobem o app, e é onde os dois middlewares são registrados, na ordem que faz o
contexto envolver o tratamento de erro, ou seja, o último arquivo que deveria ficar fora da conta
num serviço cujo risco principal é vazamento. O que ele registra mora em `app/core/`: o contexto da
requisição em `middleware.py`, o tratamento de erro em `errors.py`, e o filtro que injeta o contexto
no log em `request_context.py`.

Exclusão existe só no nível de **linha**, pelo `exclude_also` do `pyproject.toml`: `if TYPE_CHECKING:`
e `raise NotImplementedError`, somados aos padrões do coverage (entre eles o `# pragma: no cover`).
O `exclude_also` é deliberado: o `exclude_lines` **substituiria** a lista padrão e desligaria o
`# pragma: no cover` sem avisar ninguém.

## Quem escreve

No ritual assistido deste repositório, quem escreve e roda os testes é o agente de QA; quem
implementa produção não escreve teste. O contrato completo é o do plugin de workflow do Luxclin,
que é de onde o ritual vem. A consequência
prática para quem lê o histórico: um commit que muda `app/` e `tests/` junto deve ter passado pelos
dois papéis, não por um só.
