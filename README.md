# luxclin-ml-service

Microsserviço de **análise preditiva** da LuxClin. Serve os modelos de ML em
FastAPI, isolado do monólito Laravel e com deploy próprio.

## Stack

- Python 3.11+ · FastAPI · Uvicorn
- Poetry para dependências e empacotamento
- Docker / Docker Compose

## Estrutura

```
app/
  api/routes/      # rotas HTTP (camada de entrega)
  core/            # configuração, multi-tenant, log, contexto e tratamento de erro
  services/        # regras de aplicação
  gateways/        # acesso a fonte externa, hoje a feature store
  training/        # comando de treino do modelo do próximo procedimento
  evaluation/      # comando da avaliação offline do próximo procedimento
  models/          # schemas Pydantic; os modelos de ML vivem em services/next_procedure_models.py e training/
docs/arquitetura/  # padrões do serviço, com o porquê de cada decisão
docs/adr/          # decisões de arquitetura versionadas
scripts/dev/       # ferramentas só de desenvolvimento, fora da imagem
tests/             # testes automatizados
```

## Setup local

```bash
poetry install
cp .env.example .env
poetry run uvicorn app.main:app --reload --port 8001
```

O serviço sobe em `http://localhost:8001`. Documentação interativa em `/docs`.

## Rodando com Docker

```bash
docker compose up --build
curl http://localhost:8001/health
```

Resposta esperada (HTTP 200):

```json
{
  "status": "ok",
  "service": "luxclin-ml-service",
  "version": "0.1.0",
  "environment": "local"
}
```

O `docker-compose.yml` é só de desenvolvimento. A imagem de produção é a mesma do `Dockerfile`, e o
caminho dela até a VPS está em [08-pipeline-de-deploy.md](docs/arquitetura/08-pipeline-de-deploy.md).

## Testes

```bash
poetry run pytest         # suíte
poetry run pytest --cov   # suíte com relatório de cobertura (mínimo de 85%)
```

## Qualidade

```bash
poetry run ruff check .            # lint
poetry run ruff format .           # formata os arquivos
poetry run ruff format --check .   # só verifica a formatação, sem reescrever
poetry run mypy                    # type-check estrito
```

O CI (`.github/workflows/ci.yml`) roda os comandos de **verificação** a cada push e pull request
para `main` e `develop`: `ruff check`, `ruff format --check`, `mypy`, `pytest --cov` e
`poetry check --lock`. O build reprova se qualquer um deles falhar, inclusive por cobertura abaixo
de 85%. O `ruff format` sem `--check` reescreve arquivos e por isso é só local.

O job `sonarcloud` do mesmo workflow analisa o serviço no SonarCloud, no projeto
`GabrielKaring_luxclin-ml-service` da organização `gabhenkar`, configurado em
`sonar-project.properties`. Ele roda só em pull request que não é draft, contra `main` ou
`develop`, depois do job `qualidade`, de quem recebe o `coverage.xml` em vez de rodar a suíte de
novo, e reprova quando o quality gate do projeto reprova. Os gates locais acima continuam sendo o
piso: o Sonar se soma a eles. O projeto no SonarCloud e o secret `SONAR_TOKEN` do repositório são
criados à mão, fora deste repositório; sem eles, o job falha em todo PR elegível. A decisão está no
[ADR 0026](docs/adr/0026-sonarcloud-no-servico-de-ml.md), que substitui o
[ADR 0007](docs/adr/0007-sem-analise-estatica-externa.md).

## Rotas

| Rota | Tenant | Credencial | O que devolve |
| --- | --- | --- | --- |
| `GET /health` | não exige | aberta | `status`, `service`, `version` e `environment` |
| `GET /metrics` | não exige | `Authorization: Bearer <ML_SERVICE_TOKEN>` | identidade do serviço e `uptime_seconds` do processo |
| `GET /api/ml/features/{client_id}` | exige `X-Tenant-Id` | `Authorization: Bearer <ML_SERVICE_TOKEN>` | vetor de features, com `feature_date`, `feature_version` e `insufficient_data` |
| `GET /api/ml/procedure-propensity/{client_id}` | exige `X-Tenant-Id` | `Authorization: Bearer <ML_SERVICE_TOKEN>` | procedimentos ranqueados pela faixa etária do paciente, com os três eixos de identidade, `age_band`, `low_confidence` e a evidência agregada de cada recomendação |
| `GET /api/ml/procedure-propensity?age_band=` | exige `X-Tenant-Id` | `Authorization: Bearer <ML_SERVICE_TOKEN>` | procedimentos ranqueados de uma faixa etária da clínica, sem recorte por paciente, com a mesma evidência agregada por recomendação |
| `GET /api/ml/next-procedure/{client_id}` | exige `X-Tenant-Id` | `Authorization: Bearer <ML_SERVICE_TOKEN>` | o último procedimento da paciente e o que a coorte dela costuma fazer depois, com a janela em datas e a coorte de cada sugestão, os três eixos de identidade, `age_band` e `low_confidence` |
| `GET /api/ml/next-procedure?procedure_id=&age_band=` | exige `X-Tenant-Id` | `Authorization: Bearer <ML_SERVICE_TOKEN>` | as sequências que partem de um procedimento numa faixa etária da clínica, com `confidence`, `lift`, os percentis de dias e a evidência agregada de cada uma |

As duas primeiras são rotas de processo, e por isso não dependem de `require_tenant_id`: elas falam
do serviço, não de dado de clínica. As de features, de propensão e de próximo procedimento são de
negócio e dependem das duas coisas, tenant e credencial de serviço, como manda
[02-multi-tenancy.md](docs/arquitetura/02-multi-tenancy.md).

Nas duas rotas de propensão, `low_confidence` falso promete sempre a mesma coisa: o ranking servido é
do recorte etário pedido **e** tem pelo menos `ML_PROPENSITY_MIN_SAMPLE` casos por trás. O que muda é
o que o verdadeiro significa.

Na do paciente ele diz que o ranking **não** é da faixa dele, o que acontece em três situações: a
idade não casou em faixa nenhuma (ausente, fora do plausível, abaixo da primeira faixa, ou acima da
última quando ela for fechada), a faixa casou mas a fonte não tem agregado dela, ou tem mas com
amostra abaixo do mínimo. Nas três a resposta recai no agregado geral da clínica e `age_band` vem
nulo; `missing_age` separa a primeira das outras duas, dizendo que a fonte não trouxe idade
utilizável para este paciente. Se a clínica não tiver nem o agregado geral, a resposta ainda é
`200`, com `recommendations` vazio: ausência de base para recomendar não é erro do chamador.

Antes de tudo isso vem uma guarda dura: idade abaixo de `ML_PROPENSITY_MIN_AGE` não recebe
recomendação nenhuma, e a resposta sai com `below_minimum_age` verdadeiro e `recommendations` vazio,
sem sequer consultar agregado. É a parte da RN 03 que não depende de saber quais procedimentos são
restritos a adultos — esse metadado ainda não tem fonte neste serviço, então a guarda é grossa de
propósito. Ela depende de a fonte expor `age_band_years`, que não é a idade em anos e sim o limite
inferior da faixa etária da paciente (0 para menor de idade, 18, 25, 35, 45, 55 e 65): com
`ML_PROPENSITY_MIN_AGE` fora desses limites, a guarda barra a faixa inteira do mínimo, inclusive
quem já o alcançou. Paciente sem idade não é barrado por ela e cai no agregado geral, como qualquer
um sem faixa. Idade que a fonte devolveu acima do plausível também não barra — cai no geral —, mas
idade negativa barra, por ser menor que o mínimo, o que é o lado conservador de errar. Com
`below_minimum_age` verdadeiro as outras flags não afirmam nada sobre ranking, porque não houve
ranking: `low_confidence` vem falso e nenhum agregado chega a ser consultado.

Com `ML_PROPENSITY_CLINICAL_FILTER_ENABLED` ligado, a rota do paciente ainda tira do ranking todo
procedimento cuja faixa de idade permitida (`min_age`/`max_age`, que a fonte manda por procedimento)
não contém a faixa etária inteira da paciente. A exigência é a faixa inteira porque a idade
conhecida é a faixa: um procedimento vetado a partir dos 60 sai para toda a faixa `55-64`, inclusive
para quem tem 58. Procedimento sem `min_age` tem a restrição não declarada e sai para todas; o
liberado para qualquer idade é o que o cadastro marca com `min_age` zero, o único que chega a
paciente sem faixa. O filtro só remove, sem recalcular o percentual dos que ficam, e a resposta não
diz o que foi removido. A rota de faixa etária não filtra, porque serve a coorte e não uma paciente.
Desligado, o padrão, nenhuma das duas rotas filtra.

Cada recomendação carrega a evidência que a sustenta: o percentual da faixa que realizou aquele
procedimento, o tamanho da amostra por trás dele e uma frase pronta para a tela. Só agregado, nunca
dado de outra paciente. Abaixo de `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` a célula **não sai de forma
alguma** — nem evidência, nem `propensity_score` —, porque "100% das 2 pacientes de 65 anos ou mais"
deixa de ser estatística e vira dado de saúde de gente identificável, e o score sozinho diria o
mesmo. O porquê está no [ADR 0015](docs/adr/0015-supressao-de-celula-pequena.md).

Na de faixa etária não há recaída nenhuma — quem pede a faixa recebe a faixa — e o verdadeiro diz só
que a faixa pedida tem amostra curta. A faixa precisa estar em `ML_AGE_BANDS`: rótulo fora da
configuração responde `400` sem sequer consultar a fonte, e clínica sem agregado para aquela faixa
responde `404`, em vez de um ranking vazio sem identidade.

As duas aceitam `?feature_date=AAAA-MM-DD` para pedir o snapshot de uma data de corte; omitido, o
snapshot é o mais recente. Data posterior a hoje responde `400`: pedir o futuro é pedir uma resposta
que só existiria com informação posterior ao corte. A feature store honra o parâmetro: devolve o
snapshot vigente na data pedida, o mais recente com `feature_date` até ela, e o histórico de uma
data passada existe quando o backend o materializa com `ml:build-features --date=AAAA-MM-DD`, que
só conta atendimento iniciado até o fim daquele dia. O snapshot devolvido pode ser anterior ao
corte, porque nem todo dia gera materialização, e responde `200` com a `feature_date` dele. O
serviço continua conferindo a data que voltou: snapshot posterior ao corte responde `502`, em vez de
servir dado mais novo como se fosse do dia pedido. O porquê do parâmetro ter sido escolhido deste lado está no
[ADR 0012](docs/adr/0012-data-de-corte-como-parametro-de-saida.md).

Cliente sem registro na feature store responde `404`, identificador fora de forma responde `400`,
fonte fora do ar ou respondendo fora do contrato responde `502` e fonte que estourou o tempo de
espera responde `504`. Também responde `502` o snapshot que **não corresponde ao pedido**: o serviço
confere a clínica e o cliente declarados pela fonte contra os que foram pedidos, e recusa em vez de
servir o vetor de outra pessoa rotulado com o identificador pedido. Na propensão a mesma conferência
vale para o agregado, que é recusado quando vem de outra clínica, de outra faixa, de outra
`feature_version` ou de uma `feature_date` posterior à do snapshot. O mapa inteiro está no
[ADR 0011](docs/adr/0011-erro-de-dominio-para-status-http.md). Histórico abaixo de
`ML_FEATURE_MIN_HISTORY_DAYS` responde `200` com `insufficient_data` verdadeiro e nenhum valor, em
vez de imputar número sobre a média da população.

As duas rotas de próximo procedimento servem a regra de associação do
[ADR 0020](docs/adr/0020-modelo-de-proximo-procedimento-por-coorte.md), na versão do
[ADR 0022](docs/adr/0022-lista-da-faixa-completada-pela-coorte-geral.md), com a contagem do
[ADR 0024](docs/adr/0024-transicao-para-o-dia-seguinte-de-atendimento.md),
`age-band-sequence-0.3.0`, lida da rota `procedure-sequences` da feature store. A contagem anda por
transições: um dia de atendimento da paciente e o dia de atendimento seguinte dela, até 180 dias
depois. Para um procedimento X, cada procedimento Y que as pacientes da coorte fizeram no
atendimento seguinte a um dia com X vira uma sugestão com `confidence` (das que fizeram X e
voltaram, a fração que fez Y no atendimento seguinte), `lift` (quanto ter feito X aumenta a chance
de fazer Y no atendimento seguinte, comparado com o atendimento seguinte a um dia qualquer da
coorte) e os percentis p25, mediana e p75 dos dias entre o dia com X e o dia com Y. A lista sai por
`confidence` decrescente, com desempate pelo `procedure_id`.

A coorte é a da faixa quando ela tem pelo menos `ML_NEXT_PROCEDURE_MIN_SUPPORT` pacientes; abaixo
disso, ou sem linha na fonte, a resposta recai no geral da clínica com `low_confidence` verdadeiro e
`age_band` nulo, nas duas rotas. Sequência com menos pacientes que esse piso não vira sugestão. O
piso de divulgação da propensão também vale aqui: coorte abaixo de
`ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` não publica sugestão nenhuma, sequência abaixo dele também não
sai, e o `lift` vem nulo quando a base de comparação da faixa fica abaixo dele, porque junto com a
`confidence` ele deixaria calcular essa base. Na rota por faixa, `cohort_size` vem nulo abaixo do
mesmo piso.

Na do paciente, quando a faixa é servida e sai com menos de três sugestões, a lista é completada
pelas sugestões do geral da clínica para o mesmo último procedimento, depois das da faixa e sem
repetir procedimento. O geral só é pedido à fonte nesse caso, e só completa a lista quando o
`cohort_size` dele menos o da faixa alcança `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE`: abaixo disso, a
diferença entre as duas coortes sairia na mesma resposta, e a lista fica curta. Os pisos e o filtro
clínico valem igual para as duas coortes. Cada sugestão traz o `age_band` da coorte que a sustenta,
nulo quando ela vem do geral, e a evidência dela diz essa coorte no texto. A lista não é cortada em
três.

O último procedimento é o de menos dias em `procedure_<uuid>_days_since_last` no
snapshot. A faixa, `missing_age`, a guarda de `ML_PROPENSITY_MIN_AGE` e o filtro de restrição
clínica funcionam como na propensão. A janela sai em datas, contadas a partir do último
procedimento: `expected_from`, `expected_on` e `expected_to` são a data dele somada aos três
percentis, arredondados para o dia mais próximo (30,5 dias viram 31). `window_status` situa a
`feature_date` do snapshot nessa janela (`upcoming`, `open` ou `overdue`), e nunca o relógio.
Paciente sem nenhum procedimento no snapshot responde `200` com `last_procedure` nulo e nenhuma
sugestão. Se a clínica não tiver agregado nem para o geral, ou se a paciente estiver abaixo de
`ML_PROPENSITY_MIN_AGE`, a resposta também é `200`: `last_procedure` vem preenchido, com
`procedure_name` nulo, porque o nome só chega pelo agregado, e a lista vem vazia. `low_confidence`
vem verdadeiro quando há recuo para o geral na resposta: o geral foi servido no lugar da faixa,
mesmo que nenhuma sugestão tenha saído, ou completou a lista da faixa. Ele vem falso quando a faixa
foi servida sem nada do geral e quando nada foi servido.

A rota por faixa descreve a coorte e não filtra por restrição clínica. `procedure_id` fora de forma
e faixa fora de `ML_AGE_BANDS` respondem `400`. Ela responde `404` quando a faixa não pode ser
servida e nem o geral existe na fonte para aquele procedimento. As duas aceitam `?feature_date=`,
com as mesmas regras da propensão. Também recusam com `502` o agregado de outra clínica, de outro
procedimento, de outra faixa ou de `feature_version` diferente de `v3`, a da contagem que esta
versão lê: a materialização ainda em `v2` responde `502` até ser refeita. Na do paciente, a recusa
vale ainda para o agregado de outra `feature_version` ou de `feature_date` posterior à do snapshot,
e vale também para o geral que foi pedido para completar a lista da faixa.

**O modelo servido na rota do paciente.** `ML_NEXT_PROCEDURE_SERVED_MODEL` escolhe quem responde
`GET /api/ml/next-procedure/{client_id}`. Com `rule`, o padrão, toda clínica é servida pela v0.3
descrita acima, e nenhum artefato é lido. Com `trained`, a clínica que tem artefato em
`ML_NEXT_PROCEDURE_MODEL_DIR/<tenant_id>/` é servida pelo modelo treinado do
[ADR 0025](docs/adr/0025-modelo-treinado-do-proximo-procedimento.md), gravado pelo
[comando de treino](#treino-do-próximo-procedimento). A clínica sem artefato recai na v0.3, e o
recuo é declarado no `model_version`: a resposta dela traz `age-band-sequence-0.3.0`, e a da clínica
com artefato traz o do artefato, `trained-next-procedure-0.4.0+<sha8>`. A rota por faixa serve a
regra nos dois casos.

O modelo treinado ordena os candidatos pela probabilidade dele, e só sai a sugestão cujo par (último
procedimento → sugerido) a coorte da faixa, ou o geral da clínica, divulgaria. Valem o piso de
`ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` e o filtro clínico, como na v0.3, e não vale o piso de
`ML_NEXT_PROCEDURE_MIN_SUPPORT`. O par sai da faixa quando ela o divulga, e do geral quando não; com
a faixa servida, o geral só entra se a diferença entre as duas coortes também alcança o piso de
divulgação. A lista tem no máximo três
sugestões. `confidence` é a probabilidade do modelo, `lift` vem nulo, a janela vem dos percentis do
agregado de onde o par saiu, e a evidência ganha o prefixo `Modelo treinado com N retornos desta
clínica;`, em que N é a soma dos pesos do treino, o `training_units` do manifest. Snapshot de
`feature_version` diferente da do artefato responde `502`.

Com `trained`, os artefatos são carregados na subida, e o serviço **recusa subir** quando:

- o diretório de `ML_NEXT_PROCEDURE_MODEL_DIR` não existe;
- o `manifest.json` de uma clínica está ilegível ou incompleto, ou um dos dois arquivos falta;
- o subdiretório não tem nome de identificador válido, é link simbólico, ou o arquivo resolve para
  fora dele;
- o sha256 do `model.joblib` diverge do manifest, ou o `model_version` não corresponde a ele;
- as colunas gravadas não são as que as faixas de `ML_AGE_BANDS` configuradas dão, ou as classes do
  modelo divergem das do manifest;
- o `tenant_id` do manifest falta ou difere do nome do subdiretório;
- dois artefatos têm o mesmo `model_version`, o que inclui o mesmo artefato em duas clínicas.

O diretório existente e vazio sobe e serve a regra a todas as clínicas, e o subdiretório sem
`manifest.json` e sem `model.joblib`, como o de uma gravação interrompida, é ignorado. O log da
subida diz quantas clínicas foram carregadas e o `model_version` de cada uma. O `joblib` executa
código ao carregar: o sha256 é conferido antes da carga, e o diretório só deve receber artefato do
comando de treino. O padrão de `ML_NEXT_PROCEDURE_MODEL_DIR` é `artifacts/next-procedure`, relativo
ao diretório de trabalho do processo, e o `.gitignore` bloqueia `artifacts/`.

**A v0.4 não é servida.** Ela foi medida uma vez, na massa da semente 202, e reprovou no critério
do ADR 0023 e na condição para ser servida; o padrão de `ML_NEXT_PROCEDURE_SERVED_MODEL` continua
`rule`, e o código do modelo treinado fica no repositório, desligado. Os números estão em "Resultado
medido da tentativa 2", no [ADR 0025](docs/adr/0025-modelo-treinado-do-proximo-procedimento.md).

O `/health` fica aberto porque o `HEALTHCHECK` do container depende dele e ele só devolve estado do
processo. O `/metrics` exige token de serviço: ele expõe `uptime_seconds`, que denuncia restart e
janela de deploy. Sem `ML_SERVICE_TOKEN` configurado, `/metrics` responde `503`, nunca `200`.

## Treino do próximo procedimento

O comando treina o modelo do próximo procedimento do
[ADR 0025](docs/adr/0025-modelo-treinado-do-proximo-procedimento.md), um por clínica, e grava o
artefato que a [rota do paciente](#rotas) serve com `ML_NEXT_PROCEDURE_SERVED_MODEL=trained` e que a
[avaliação offline](#avaliação-offline-do-próximo-procedimento) mede com `--model trained`. O código
está em `app/training/`.

**O que ele lê.** Só agregados da feature store, na data de referência pedida, que é T quando o
modelo vai ser medido em T:

- a propensão geral da clínica (`age-band-propensity` sem `age_band`), de onde vem a lista dos
  procedimentos de partida;
- para cada procedimento dessa lista e cada faixa de `ML_AGE_BANDS`, as transições do
  `procedure-sequences`. Cada transição (faixa, último procedimento X → próximo Y) com
  `patients_count` maior que zero vira uma linha de treino, com peso `patients_count`. O geral da
  clínica não entra, para não contar duas vezes quem já está nas faixas.

Nenhum snapshot de paciente é lido. O agregado tem de ser da clínica, do recorte, da data e da
`feature_version` `v3` pedidos, e o de outra data recusa a clínica inteira: o treino nunca aprende de
transição posterior à data de referência. Agregado ausente (`404`) é transição nenhuma. O ajuste é
uma regressão logística multinomial com os hiperparâmetros fixos do ADR, sem padronização, sobre o
vetor de faixa, último procedimento e interação descrito no
[dicionário de features](docs/arquitetura/07-dicionario-de-features.md#o-vetor-do-modelo-treinado-do-próximo-procedimento).

**Pré-requisito.** A data de referência precisa estar materializada no backend para toda clínica
pedida (`sail artisan ml:build-features --date=2026-04-18`). Sem isso, a fonte devolve agregado de
outra data, que o treino recusa com o código `4`, ou nenhum, e a clínica sai com o código `6`.

**Comando.** `--tenant-id`, `--feature-date`, `--seed` e `--out` são obrigatórios.

| Opção | O que é |
| --- | --- |
| `--tenant-id` | clínica treinada; repete, uma por ocorrência, e a repetida é treinada uma vez só |
| `--feature-date` | a data de referência, no formato `AAAA-MM-DD`: a `feature_date` dos agregados lidos |
| `--seed` | a semente, de `0` a `4294967295`, passada como `random_state`; a do ADR é `2026` |
| `--out` | o diretório `DIR`; cada clínica ganha `DIR/<tenant_id>/`, que não pode existir antes |
| `--rate-limit-retries` | as novas tentativas de cada chamada quando a feature store responde `429`, como na avaliação (padrão `5`; `0` desliga) |

```bash
poetry run python -m app.training --feature-date 2026-04-18 --seed 2026 --out /tmp/artefatos \
  --tenant-id <tenant-id da clínica> --tenant-id <tenant-id de outra clínica>
```

As clínicas são treinadas em sequência. O comando nunca sobrescreve nem apaga artefato: com
`DIR/<tenant_id>/` já existente, a clínica sai antes de pedir dado, e retreinar exige um `--out`
limpo. O diretório criado por outro treino enquanto este lê os agregados dá a mesma saída, e fica
intocado. A gravação interrompida remove o que ela mesma escreveu.

**O que grava.** Em `DIR/<tenant_id>/`, dois arquivos:

- `model.joblib`, o estimador ajustado;
- `manifest.json`, com:
  - `tenant_id`, o da clínica, igual ao nome do diretório;
  - `model_version`, `trained-next-procedure-0.4.0+<sha8>`, com os oito primeiros caracteres do
    `model_sha256`;
  - `model_sha256`, o sha256 do `model.joblib` gravado;
  - `algorithm` (`logreg`), `hyperparameters` e `seed`;
  - `feature_date` e `feature_version`, os do agregado de treino;
  - `training_units`, a soma dos pesos, e `training_transitions`, o número de transições;
  - `training_set_sha256`, o sha256 das transições em ordem canônica;
  - `catalog`, `feature_columns` e `classes`;
  - `in_sample_metrics`: o log-loss e o hit@3 sobre as próprias transições de treino, ponderados.
    Não são validação e não decidem nada.

O mesmo dado com a mesma semente grava o mesmo `model.joblib`, byte a byte: o ajuste roda numa
thread só. O artefato fica fora do git, como todo artefato de modelo.

**Saída.** Uma linha por clínica com artefato vai para stdout:
`Clínica <tenant_id>: artefato gravado, model_version=<model_version>`. A clínica que fica sem
artefato não grava nada, não interrompe as outras e ganha uma linha no stderr:
`A clínica <tenant_id> ficou sem artefato: <motivo>.` Os logs vão para stderr, em JSON e a partir de
`INFO`, inclusive a linha `HTTP Request: GET <url> ...` do `httpx`, com o procedimento, a faixa e a
data na URL, e nenhum dado de paciente.

**Códigos de saída.** Com mais de uma clínica sem artefato, o código é o da primeira, na ordem das
opções.

| Código | Quando |
| --- | --- |
| `0` | Todas as clínicas pedidas ficaram com artefato. |
| `1` | A feature store falhou, o limite de taxa (`429`) continuou depois de `--rate-limit-retries` novas tentativas ou pediu espera acima de 300 s, ou a gravação do artefato falhou. |
| `2` | Argumento ausente ou inválido, ou `DIR/<tenant_id>/` já existe. |
| `4` | A fonte devolveu agregado que não corresponde ao pedido: outra clínica, outro procedimento, outra faixa, outra data ou `feature_version` diferente de `v3`. |
| `6` | A soma dos pesos das transições fica abaixo de 300, inclusive a clínica sem transição nenhuma. |
| `7` | O ajuste não convergiu. |
| `8` | Todas as transições têm o mesmo próximo procedimento. |

## Avaliação offline do próximo procedimento

O comando mede, numa data de corte T, o hit@3 de um ou mais modelos do próximo procedimento e do
baseline `age-band-popularity-0.1.0` em cada clínica pedida, e aplica dois critérios ao modelo
medido: o gate do p10 da razão sobre o baseline, do
[ADR 0020](docs/adr/0020-modelo-de-proximo-procedimento-por-coorte.md), e o "não perder para a
v0.3", o p10 da razão sobre a regra servida hoje, do
[ADR 0025](docs/adr/0025-modelo-treinado-do-proximo-procedimento.md), item 8. O procedimento, o
contrato da rota de unidades e as limitações estão no
[ADR 0021](docs/adr/0021-contrato-das-unidades-de-avaliacao.md), e as da contagem da v0.3 no
[ADR 0024](docs/adr/0024-transicao-para-o-dia-seguinte-de-atendimento.md). O código está em
`app/evaluation/`.

**Pré-requisitos.**

- A janela do desfecho precisa ter fechado: T + `horizon_days` ≤ hoje. Com 180 dias de horizonte, T é no
  máximo hoje − 180. Fora disso o backend responde `422`
  ([ADR 0021](docs/adr/0021-contrato-das-unidades-de-avaliacao.md) §1), e o comando para com código
  `1` e a mensagem `A fonte recusou o corte T na clínica <tenant_id>: confira se T + horizon_days ≤
  hoje e se o tenant é um UUID.`, porque o mesmo `422` vale para `tenant_id` que não é UUID.
- T precisa estar materializado no backend para toda clínica pedida:

```bash
sail artisan ml:build-features --date=2026-04-18
```

**Comando.** `--feature-date` é obrigatório, no formato `AAAA-MM-DD`. `--tenant-id` é obrigatório e se
repete, uma clínica por ocorrência; a clínica repetida é avaliada uma vez só. As clínicas são avaliadas
em sequência.

**Modelos.** `--model` escolhe os modelos e se repete:

- `rule-0.3` é a regra v0.3, `age-band-sequence-0.3.0`, e é o padrão quando a opção falta;
- `trained` é o modelo treinado de cada clínica, lido de `--model-dir DIR`, um subdiretório por
  clínica, como o [treino](#treino-do-próximo-procedimento) grava. `--model-dir` é obrigatório com
  `trained` e recusado sem ele. A clínica sem artefato em `DIR` é medida pela `rule-0.3`, como na
  rota, e a identidade dela diz `age-band-sequence-0.3.0`.

O primeiro `--model` é o **modelo medido**, o que os dois critérios julgam; os demais saem como
comparação, nas mesmas unidades. A v0.3 é servida em toda unidade mesmo quando não foi pedida,
porque é o denominador da razão modelo/v0.3. Por exemplo, para medir o treinado com a v0.3 ao lado:

```bash
OMP_NUM_THREADS=1 poetry run python -m app.evaluation --feature-date 2026-04-18 \
  --model trained --model rule-0.3 --model-dir /tmp/artefatos \
  --tenant-id <tenant-id da clínica> --tenant-id <tenant-id de outra clínica>
```

Os artefatos de `--model-dir` passam pela mesma carga e pelas mesmas conferências da subida do
serviço, e são conferidos antes de qualquer chamada à feature store. O comando **recusa**, com código
`2` e a mensagem `Artefatos recusados em --model-dir: <motivo>`:

- o artefato inconsistente, pelas mesmas regras que impedem a subida do serviço;
- o artefato de uma clínica pedida treinado com data de referência posterior a T: medir em T um
  modelo que aprendeu de transições depois de T seria medir com vazamento.

**`OMP_NUM_THREADS=1` é recomendado com `--model trained`.** O comando chama o modelo uma unidade por
vez, e sem a variável as bibliotecas numéricas abrem uma thread por núcleo a cada chamada: o tempo
de CPU se multiplica sem que a execução fique mais curta. O treino não precisa dela, porque já fixa
uma thread no ajuste.

**Limite de taxa.** O backend limita as rotas internas da feature store por minuto, por clínica e por IP,
e uma execução com várias clínicas grandes passa desse limite. Quando a feature store responde `429`, o
comando espera os segundos do cabeçalho `Retry-After` e repete a mesma chamada. Se o cabeçalho faltar ou
não for um número inteiro de segundos, espera 60 s. Cada espera gera um `WARNING` no stderr com o
`tenant_id`, os segundos e o número da nova tentativa. `--rate-limit-retries N` limita as novas tentativas
de cada chamada (padrão `5`; `0` desliga a espera). Esgotado o limite, o comando para com código `1`. A
espera tem teto de 300 s: um `Retry-After` maior que isso também para o comando com código `1`, sem
esperar menos, porque esperar menos que o pedido só traria outro `429`. As rotas `/api/ml/...` do
serviço não esperam: para elas o `429` continua sendo `502`.

Sem Poetry na máquina, o mesmo comando roda num container descartável. O container precisa alcançar a
feature store: passe a rede do compose do backend em `--network` e a URL vista de dentro dela.

```bash
docker run --rm -v "$PWD":/w -w /w -e POETRY_CACHE_DIR=/tmp/pc -e HOME=/tmp \
  --network <rede do compose do backend> \
  -e ML_FEATURE_STORE_URL=http://<host do backend>/api/internal/feature-store \
  -e ML_FEATURE_STORE_TOKEN=<token da feature store> \
  python:3.12-slim sh -c 'pip install -q poetry==2.1.1 && poetry install -q && \
    poetry run python -m app.evaluation --feature-date 2026-04-18 --tenant-id <tenant-id da clínica>'
```

O comando lê a mesma [configuração](#configuração) do serviço, então os modelos e o baseline são
medidos com os pisos e as faixas que estão valendo.

**Saída.** O relatório vai para stdout e não leva `unit_id`, `values` nem nenhum outro dado de
unidade. Nada é gravado em arquivo. O relatório traz:

- **no topo:** T; `modelo medido:`, o nome do primeiro `--model`, cujo `model_version` vai por
  clínica, na linha `identidade`; `comparações:`, os demais nomes, ou `nenhuma`; e o
  `baseline_model_version`;
- **por clínica:**
  - o `status` (`sem_unidade`, `suprimida`, `sem_avaliacao` ou `avaliavel`);
  - as unidades no denominador e as excluídas por não terem último procedimento no modelo medido;
  - o hit@3 do modelo medido e o do baseline, com acertos ÷ denominador;
  - a razão modelo/baseline, que vem como `∞ (baseline zerou)` quando o baseline não acertou nenhuma e o
    modelo acertou, e como `sem razão` quando a clínica não é avaliável;
  - uma linha por comparação: `hit@3 de <nome>`, com acertos ÷ denominador, a razão sobre a
    popularidade, quantas respostas vieram com `low_confidence` e o `model_version` dela;
  - com `trained` entre os modelos, a linha `hit@3 de trained sem o filtro do par divulgável (só
    leitura)`: a ordem do modelo antes do filtro do par, que diz quanto o filtro custa e não decide
    nada. Na clínica sem artefato, ela diz `não se aplica`;
  - a `razão modelo/v0.3`, com o mesmo tratamento do zero e da clínica não avaliável, ou `não se
    aplica` quando o modelo medido é a própria v0.3;
  - quantas respostas do modelo medido e do baseline vieram com `low_confidence`;
  - o recorte temporal: T, o `horizon_days` e a janela do desfecho `(T, T + horizon_days]`;
  - a linha `identidade`, com o `model_version` do modelo medido naquela clínica, o
    `baseline_model_version`, a `feature_version` e a `feature_date`;
  - uma linha `hit@3 na faixa <rótulo>` por faixa com unidade, na ordem de `ML_AGE_BANDS`, e depois
    `fora das faixas` e `sem idade`, com o modelo medido, cada comparação e o baseline;
- **o gate:** `aprovado`, `reprovado` ou `nao_avaliado`, com o número de clínicas avaliáveis, o p10 e
  as clínicas abaixo do corte de 1,3 e abaixo do baseline;
- **"Não perder para a v0.3":** o p10 da razão modelo/v0.3 sobre as avaliáveis, aprovado com 0,97 ou
  mais, com as clínicas abaixo do corte. Quando o modelo medido é a `rule-0.3`, sai como
  `nao_avaliado`, com a linha `não se aplica: o modelo medido é a v0.3`;
- **as limitações** dos ADRs 0021 e 0024, numa linha.

Os logs vão para stderr, em JSON. Por padrão só sai `WARNING` ou acima. Isso inclui o aviso de
feature de idade ausente, que sai uma vez por resposta servida: em cada unidade sem a feature, uma
vez por modelo servido e, na unidade avaliada, mais uma do baseline. O aviso de idade fora da faixa
possível sai uma vez por unidade pelos modelos, no primeiro servido, e mais uma do baseline e uma da
quebra por faixa na unidade avaliada: `--model trained` não acrescenta nenhum. Com `--verbose`, sai
também o `INFO` de cada resposta servida, um por modelo servido e um do baseline por unidade
avaliada, e um por modelo servido por unidade excluída por não ter último procedimento, além do de
cada clínica avaliada e dos da carga dos artefatos. O modelo que serve mais de um nome, como a v0.3
no recuo da clínica sem artefato, é servido uma vez só por unidade. Também sai a linha
`HTTP Request: GET <url> ...` do `httpx` a cada requisição à feature store, com a URL e os
parâmetros dela, que levam a data, o procedimento e a `age_band`, mas nenhum dado de paciente. O
`ML_LOG_LEVEL` não vale para o comando.

**Códigos de saída:**

| Código | Quando |
| --- | --- |
| `0` | O relatório saiu inteiro. Vale também para gate ou "não perder" reprovado ou não avaliado, porque o resultado é dado e não falha. |
| `1` | A avaliação parou e nenhum relatório saiu. O motivo vai para stderr com o `tenant_id` da clínica: T não materializado (`404`), com a instrução `rode ml:build-features --date=T`; resposta de outra clínica ou de outra data; snapshot com `feature_version` diferente da do artefato treinado; a fonte recusou o corte (`422`), com a mensagem `confira se T + horizon_days ≤ hoje e se o tenant é um UUID`; falha da feature store; ou o limite de taxa (`429`) que continuou depois de `--rate-limit-retries` novas tentativas da mesma chamada, ou que pediu para esperar mais que o teto de 300 s, com a mensagem `Não é indisponibilidade: rode de novo mais tarde`. |
| `2` | Argumento ausente ou inválido, inclusive `--model trained` sem `--model-dir` e `--model-dir` sem `--model trained`, ou artefato recusado em `--model-dir`. Nada é pedido à feature store. |

## Massa de holdout para desenvolvimento

`scripts/dev/holdout_mass.py` gera a massa sintética em que a v0.2 do próximo procedimento é medida
pelo protocolo de holdout do
[ADR 0022](docs/adr/0022-lista-da-faixa-completada-pela-coorte-geral.md) §6. **É só de
desenvolvimento.** O script escreve por SQL no Postgres local do backend, a única exceção à
fronteira do serviço, declarada no ADR 0022 §7. Ele fica fora de `app/`, nada do serviço o importa,
e ele não entra na imagem.

O script é Python puro, sem dependência, e não fala com o banco: ele imprime o SQL em stdout, e
quem roda o `psql` é o operador. O SQL cria 2 ou 3 clínicas novas, marcadas no nome como "Holdout
sintético ML" e "(não representa clínica real)", com documento `SINT-<semente>-<n>`. Cada clínica
tem assinatura premium manual, profissionais, procedimentos e pacientes com histórico de T − 380
dias até T + 195 dias. Uma parte das pacientes fica sem data de nascimento. Os e-mails ficam no
domínio `holdout-ml.test`, e o CPF fica nulo. O padrão de sucessor plantado é outro que o do seeder
do backend: outros mapas X→Y, o corte de idade em 45 anos e outra proporção de seguir o padrão.

**Guarda.** Quem barra o banco errado é o próprio SQL, e não o script, que não sabe onde o SQL vai
ser aplicado. Tudo entra numa transação só, e antes de gravar qualquer linha o SQL recusa e aborta
quando:

- o `current_user` não é `sail`, o usuário do Postgres local do Sail;
- a conexão chegou por rede a um endereço que não é loopback (`inet_server_addr()` fora de
  `127.0.0.0/8` e de `::1`). Por socket ou por loopback, a guarda passa;
- alguma clínica da semente já existe;
- o papel global `client` não existe.

Nos quatro casos nada é gravado. Por isso o `psql` roda dentro do container do Postgres, por
socket, como no roteiro abaixo. Pela rede do compose, a partir de outro container, a guarda recusa.

A mesma semente e o mesmo T geram o mesmo SQL e os mesmos `tenant_id`, qualquer que seja a data de
hoje.

**Parâmetros.**

| Opção | Padrão | O que é |
| --- | --- | --- |
| `--cutoff` | obrigatório | T, no formato `AAAA-MM-DD`. O histórico vai até T + 195 dias, que precisa ser anterior a hoje. |
| `--seed` | `20261231` | semente da massa, de 1 a 99999999 |
| `--clinics` | `3` | número de clínicas, `2` ou `3` |
| `--today` | a data de hoje | hoje, só para conferir que T + 195 dias já passou |

O resumo vai para stderr: a semente, T, a janela do desfecho e, por clínica, o `tenant_id`, as
pacientes, as sem nascimento, as unidades de avaliação em T, os atendimentos e quantas coortes
(faixa, procedimento) têm 20 pacientes ou mais. Parâmetro recusado sai com código `2`, sem SQL.

**Roteiro**, da raiz deste repositório e com o backend local de pé:

1. Gerar o SQL. Guarde os `tenant_id` que saem em stderr.

```bash
python3 -m scripts.dev.holdout_mass --cutoff 2026-04-18 > /tmp/holdout.sql
```

2. Aplicar no Postgres do backend, dentro do container dele, como `sail`. O banco é o
   `DB_DATABASE` do `.env` do backend. A última linha do SQL roda o `ANALYZE` de `users`,
   `model_has_roles`, `procedures` e `appointments` depois do `COMMIT`. Sem ele, a rota de unidades
   de avaliação fica lenta até o autovacuum passar.

```bash
docker compose -f <backend>/docker-compose.yml exec -T pgsql \
  psql -U sail -d <DB_DATABASE> < /tmp/holdout.sql
```

3. Materializar T, no backend:

```bash
sail artisan ml:build-features --date=2026-04-18
```

4. Medir, pelo comando da [avaliação offline](#avaliação-offline-do-próximo-procedimento), com um
   `--tenant-id` para cada clínica gerada.

Para gerar de novo com a mesma semente, recrie o banco do backend antes. Para outra massa, use
outra semente.

O v1 não muda: ele continua sendo a massa reproduzível da medição do ADR 0022.

### Gerador v2: padrão sorteado e oráculo

`scripts/dev/holdout_mass_v2.py` gera a massa das tentativas do
[ADR 0023](docs/adr/0023-criterio-duplo-em-massa-sorteada-e-tres-tentativas.md). No v2, o padrão
de cada clínica é sorteado pela semente, nas faixas do §2 do ADR: o catálogo, a popularidade, os
perfis etários, o sucessor por perfil e procedimento, a intensidade do sinal e o tamanho. A agenda
tem número de profissionais proporcional ao tamanho, para manter a carga do v1: um para cada 155
pacientes, e nunca menos que 4. Nas massas medidas (pior carga 155 por profissional, a do v1),
nenhuma visita foi adiada nem descartada por falta de horário. O resto é igual ao v1. A massa tem sempre oito clínicas, e a mesma semente e o mesmo T geram o mesmo
SQL e o mesmo oráculo.

A guarda, a transação única, o `ANALYZE` e a marcação sintética são os do v1. O nome das clínicas
traz "Holdout sintético ML v2" e "(não representa clínica real)", e o documento é
`SINT2-<semente>-<n>`. Os identificadores, os documentos e os e-mails não colidem com os do v1 para
a mesma semente.

| Opção | Padrão | O que é |
| --- | --- | --- |
| `--cutoff` | obrigatório | T, no formato `AAAA-MM-DD`, com T + 195 dias antes de hoje |
| `--seed` | obrigatório | semente da massa, de 1 a 99999999; as do protocolo estão no ADR 0023 §4 |
| `--oracle` | obrigatório | arquivo em que o oráculo é gravado |
| `--today` | a data de hoje | hoje, só para conferir que T + 195 dias já passou |

O que sai, e onde:

- **SQL**, em stdout, como no v1;
- **resumo**, em stderr: a semente, T, a janela do desfecho e, por `tenant_id`, as pacientes, as
  sem nascimento, as unidades em T e os atendimentos. Nenhum parâmetro sorteado, nenhuma contagem
  por procedimento ou por faixa;
- **oráculo**, só no arquivo de `--oracle`: um JSON com a semente, T e, por `tenant_id`, `units`,
  `oracle_i`, `oracle_ii` e `popularity`, como no ADR 0023 §3. O script recusa, com código `2` e
  sem SQL, o caminho `-`, um caminho que seja o stdout ou o stderr, e o que não for arquivo comum.
  Se o arquivo não puder ser gravado, ele sai com código `1`, também sem SQL.

O arquivo do oráculo de uma massa de tentativa só é aberto depois de a medição dela estar
registrada (ADR 0023 §3 e §5). Gerar, aplicar e medir seguem o roteiro do v1:

```bash
python3 -m scripts.dev.holdout_mass_v2 --cutoff 2026-04-18 --seed <semente> \
  --oracle /tmp/oraculo-<semente>.json > /tmp/holdout-v2.sql
```

### Simulação de viabilidade do critério

`scripts/dev/criteria_viability.py` refaz a simulação que fixou o tamanho e o número de clínicas
do ADR 0023 §2. Ela sorteia as clínicas pelas mesmas regras do gerador v2, sem gerar massa e sem
banco, e mede em quantas massas o modelo ideal, que serve o top-3 do oráculo (ii), passa nos dois
critérios do §1, com as unidades sorteadas como a avaliação mede.

```bash
python3 -m scripts.dev.criteria_viability --seed 9911
```

A saída vai para stdout, em duas tabelas de faixa de pacientes por número de clínicas: a chance de
passar nos dois critérios, com a de ter três ou mais elegíveis, e a chance de o oráculo (i) passar
da meta de 0,70 e do gate de 1,3, que o ADR só reporta. Sem opção, ela roda as sete faixas e as
colunas de 6, 7 e 8 clínicas do ADR, com 1000 massas por célula, o que leva perto de vinte
minutos. `--masses`, `--clinics` e `--sizes` (no formato `1200-2800`) recortam a tabela. As
sementes do protocolo (101, 102 e 201 a 203) são recusadas. A simulação é aproximada, e o ADR
registra como nas Limitações.

## Token de serviço: geração e rotação

`ML_SERVICE_TOKEN` aceita **mais de um token**, separados por vírgula, e qualquer um deles
autentica. Fora de uma rotação em andamento a variável carrega um token só. A decisão está no
[ADR 0019](docs/adr/0019-lista-de-tokens-para-rotacao-sem-janela.md).

### Gerar o segredo

```bash
openssl rand -hex 32
```

São 64 caracteres hexadecimais, com 256 bits de entropia. Use esse formato e não invente outro: um
token hexadecimal nunca contém vírgula, que é o separador da lista. Um segredo com vírgula seria
lido como dois tokens, e nenhum dos dois pedaços bateria com o que o chamador envia. Sem `openssl`
à mão, `python -c "import secrets; print(secrets.token_hex(32))"` gera o mesmo formato.

O valor vive só na configuração de cada ambiente: no `.env` local, que o `.gitignore` bloqueia, e no
gerenciador de segredos do deploy. Ele nunca entra no git, nem em `.env.example`, nem em teste,
nem em `docker-compose.yml`. Quem guardar o mesmo valor do lado do Laravel não deve confundi-lo
com o `ML_FEATURE_STORE_TOKEN`, que lá já existe e é a credencial do sentido oposto: a que este
serviço apresenta à feature store.

### Trocar o segredo sem janela de falha

O serviço lê a variável uma vez, na subida do processo (`get_settings` guarda o `Settings` em
cache), então cada etapa abaixo só vale depois de um restart ou deploy do lado que mudou. Em
produção, "publicar e reiniciar" o serviço de ML é trocar o secret `ML_ENV` do repositório e
publicar: o `ml.env` só é reescrito numa publicação, como explica
[08-pipeline-de-deploy.md](docs/arquitetura/08-pipeline-de-deploy.md#o-mlenv).

1. **Gere o token novo** com o comando acima.
2. **Publique o novo ao lado do antigo no serviço de ML:** `ML_SERVICE_TOKEN=<antigo>,<novo>`, e
   reinicie. A partir daqui os dois autenticam, e nenhuma chamada é recusada por token.
3. **Troque o token em cada chamador configurado** para o novo, e faça o deploy de cada um. Os
   chamadores são o backend Laravel, que manda o valor do `ML_SERVICE_TOKEN` do `.env` dele nas
   chamadas às rotas de `/api/ml`, e o monitoramento que lê o `/metrics`. No backend em produção, o
   `.env` vem do secret `BACKEND_ENV` do repositório dele, publicado pelo pipeline de lá. Chamador
   esquecido aqui passa a receber `401` no passo 5.
4. **Confirme que as chamadas passam com o novo.** A chamada com o token novo responde `200`:
   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer <novo>" <url-do-servico>/metrics
   ```
   O serviço não registra qual dos tokens da lista autenticou cada chamada, de propósito, para o
   log não carregar nada derivado do segredo. Por isso, a prova de que nenhum chamador ficou com o
   antigo é a configuração de cada um deles, conferida no passo 3, e não o log.
5. **Remova o antigo:** `ML_SERVICE_TOKEN=<novo>`, e reinicie. A mesma chamada com o token antigo
   passa a responder `401`. Acompanhe o log do serviço logo depois: a linha
   `Credencial de serviço inválida.` aparecendo é chamador que ficou para trás.

Se algo der errado no meio do caminho, volte ao passo 2: enquanto os dois tokens estiverem na lista,
qualquer chamador funciona com qualquer um deles.

## Contexto de requisição

Toda resposta traz o header `X-Request-Id`, inclusive a de erro. O serviço reaproveita o valor que
o cliente enviar nesse header quando ele couber em `[A-Za-z0-9._-]` com até 64 caracteres, e gera um
UUID no lugar quando não enviar ou quando o valor não couber. O mesmo id aparece em cada linha de
log daquela requisição.

## Erro não tratado

Exceção que escapa de uma rota vira `500` com corpo genérico: `detail` e o `request_id` da
requisição, que é o que liga a resposta do cliente à linha de log do servidor. O tipo e a mensagem
da exceção só entram no corpo quando `ML_ENVIRONMENT=local`; em qualquer outro ambiente ficam
apenas no log, porque contam ao chamador como o serviço é por dentro. O stack trace nunca vai para
a resposta.

## Erros e transações no Sentry

Com `ML_SENTRY_DSN` preenchido, o serviço manda erros e transações ao Sentry. Vazio, o padrão, o SDK
nem é inicializado e nada sai do processo. DSN malformado impede a subida. A inicialização leva
`send_default_pii=False`, o `environment` de `ML_ENVIRONMENT`, a `release` de `ML_RELEASE`, que
vazia deixa a detecção do próprio SDK, e o `traces_sample_rate` de `ML_TRACES_SAMPLE_RATE`.

Nenhum dado de paciente vai junto. Todo evento passa por hooks do serviço que tiram a requisição
inteira, inclusive a URL, que leva o `client_id` no path, o usuário, as variáveis locais dos frames,
o `data` dos spans e dos breadcrumbs e o nome da transação cuja origem não é `route` nem `component`,
isto é, que não veio de um template. Nas `tags` e no `extra` só ficam `request_id` e `tenant_id`.
Erro e transação do `/health` não são enviados. O detalhe está em [05-lgpd-e-logs.md](docs/arquitetura/05-lgpd-e-logs.md#a-segunda-saída-o-sentry),
e a decisão no [ADR 0027](docs/adr/0027-sentry-no-servico-de-ml.md). Em produção, o DSN entra no
`ml.env` pelo secret `ML_ENV`, como as outras variáveis.

## Configuração

Variáveis de ambiente com prefixo `ML_` (veja `.env.example`):

| Variável | Padrão | Descrição |
| --- | --- | --- |
| `ML_ENVIRONMENT` | `local` | Ambiente de execução. |
| `ML_LOG_LEVEL` | `INFO` | Nível mínimo do log: `DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL`. |
| `ML_SENTRY_DSN` | vazio | DSN do projeto do serviço no Sentry. Vazio, nenhum evento é enviado; malformado, o serviço não sobe. |
| `ML_RELEASE` | vazio | `release` dos eventos do Sentry. Vazio, vale a que o SDK detectar. |
| `ML_TRACES_SAMPLE_RATE` | `0.2` | Fração das transações enviadas ao Sentry, de `0` a `1`. Fora disso derruba o serviço no boot. |
| `ML_FEATURE_STORE_URL` | `http://localhost:8000/api/internal/feature-store` | Origem das features. |
| `ML_FEATURE_STORE_TIMEOUT_SECONDS` | `5.0` | Teto de espera, em segundos, de cada chamada à feature store. |
| `ML_FEATURE_MIN_HISTORY_DAYS` | `90` | Janela histórica mínima para o vetor ser utilizável. Abaixo dela, a resposta declara dado insuficiente. |
| `ML_FEATURE_MIN_COMPLETENESS` | `0.8` | Fração mínima das features sempre preenchidas que chegaram com valor. Abaixo dela, a completude é logada como aviso; em `0`, o aviso fica desligado. |
| `ML_FEATURE_STORE_TOKEN` | vazio | Credencial enviada à feature store. Vazia, a chamada sai sem `Authorization`. |
| `ML_SERVICE_TOKEN` | vazio | Tokens aceitos do chamador interno, separados por vírgula; qualquer um autentica. Mais de um só durante a [rotação](#trocar-o-segredo-sem-janela-de-falha). Vazio, ou só com vírgulas e espaços, `/metrics` e as rotas de `/api/ml` respondem `503`. |
| `ML_PROPENSITY_MIN_SAMPLE` | `30` | Casos mínimos na faixa para o ranking dela ser considerado sustentado. Abaixo disso, a rota do paciente recai no agregado da clínica e a de faixa etária serve a própria faixa; as duas marcam `low_confidence` verdadeiro. |
| `ML_PROPENSITY_MIN_AGE` | `18` | Idade mínima para receber recomendação. Abaixo dela a resposta vem sem nenhuma, com `below_minimum_age` verdadeiro e sem consultar agregado. Acima de `100` derruba o serviço no boot. |
| `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` | `10` | Amostra mínima para uma célula ser divulgada. Abaixo dela a resposta vem sem recomendação nenhuma, pelo [ADR 0015](docs/adr/0015-supressao-de-celula-pequena.md). |
| `ML_PROPENSITY_CLINICAL_FILTER_ENABLED` | `false` | Liga o filtro por restrição de idade de cada procedimento na rota do paciente, pelo [ADR 0017](docs/adr/0017-contrato-da-restricao-clinica-por-procedimento.md). Procedimento sem `min_age` no cadastro sai da lista, então só ligar com o catálogo inteiro declarado e com a vigência da regra clínica decidida, como o ADR exige. |
| `ML_NEXT_PROCEDURE_MIN_SUPPORT` | `20` | Pacientes distintas mínimas para uma sequência X→Y virar sugestão de próximo procedimento, e para a coorte de uma faixa ser servida em vez do geral da clínica, pelo [ADR 0020](docs/adr/0020-modelo-de-proximo-procedimento-por-coorte.md). Independente do piso de divulgação. |
| `ML_NEXT_PROCEDURE_SERVED_MODEL` | `rule` | Quem serve a rota do paciente do próximo procedimento: `rule`, a v0.3, sem ler artefato; ou `trained`, o [modelo treinado](#rotas) da clínica com artefato, e a v0.3 para a sem. Outro valor derruba o serviço no boot. |
| `ML_NEXT_PROCEDURE_MODEL_DIR` | `artifacts/next-procedure` | Diretório dos artefatos, um subdiretório por clínica, lido só com `trained`. Inexistente, ou com artefato inconsistente, o serviço não sobe. |
| `ML_AGE_BANDS` | `18-24,25-34,35-44,45-54,55-64,65+` | Faixas etárias da propensão, em ordem crescente e contíguas; só a última pode ser aberta (`65+`) e nenhum limite passa de `100`, acima do qual não há volume que sustente a recomendação. Vale para o serviço inteiro: não há override por clínica. Limite fora disso derruba o serviço no boot. |

## Fronteiras do serviço

- Não acessa o banco transacional do Laravel; consome dados pela feature store /
  API interna.
- Toda rota de negócio exige o header `X-Tenant-Id` — nenhum dado cruza a
  fronteira de uma clínica.
- Nenhum dado sensível ou PII é versionado ou registrado em log.
- Deploy independente do backend Laravel.

Os padrões do serviço, com o porquê de cada decisão, estão em
[`docs/arquitetura/`](docs/arquitetura/README.md). As decisões de arquitetura ficam em
[`docs/adr/`](docs/adr/), a começar pela
[escolha de microsserviço em repositório separado](docs/adr/0001-servico-de-ml-em-repositorio-separado.md).

## Requisitos

A especificação de requisitos do sistema é mantida no repositório do backend:
[`luxclin-backend/docs/requisitos`](https://github.com/GabrielKaring/luxclin-backend/tree/develop/docs/requisitos).
Os requisitos da análise preditiva, que este serviço atende, estão no módulo 13 dos
[requisitos funcionais](https://github.com/GabrielKaring/luxclin-backend/blob/develop/docs/requisitos/01-requisitos-funcionais.md)
e na seção do serviço de análise preditiva dos
[requisitos não funcionais](https://github.com/GabrielKaring/luxclin-backend/blob/develop/docs/requisitos/03-requisitos-nao-funcionais.md).

## Autoria e metodologia

Quem é o autor, como o assistente de IA entrou no desenvolvimento e o que ficou com o autor estão em
[`AUTORIA.md`](AUTORIA.md). As dependências de terceiros, com versão e licença, estão em
[`LICENCAS-TERCEIROS.md`](LICENCAS-TERCEIROS.md). O processo de desenvolvimento, comum aos três
repositórios, é descrito na
[metodologia](https://github.com/GabrielKaring/luxclin-backend/blob/main/docs/metodologia.md), mantida no
repositório do backend.
