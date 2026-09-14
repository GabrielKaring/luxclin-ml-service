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
(`app/services/health_service.py`). Nenhum dado de paciente passa por ali, e a docstring da função
registra esse limite de propósito. O `/metrics` (`app/services/metrics_service.py`) tem a mesma
propriedade, pela mesma razão: identidade do serviço e tempo de vida do processo, nada por clínica.

**O `response_model`**, declarado nas duas rotas que existem, impede que um campo a mais no
retorno escape para o cliente sem alguém ter declarado que ele faz parte do contrato. A regra vale
para toda rota nova.

**O log estruturado** (`app/core/logging.py`) emite uma linha JSON por registro, com `timestamp`,
`level`, `logger` e `message`, mais os campos de contexto que estiverem definidos. Quando o
registro carrega uma exceção, entra também um campo `exception` com o traceback formatado: ele é
escrito no log do serviço, nunca devolvido ao chamador, e é a razão de o item que resta abaixo
existir. A proteção está
na forma da lista: `ALLOWED_CONTEXT_FIELDS` é uma **allowlist**, não uma lista de bloqueio. Só
`request_id` e `tenant_id` atravessam; qualquer outro campo passado por `extra` é descartado sem
aparecer no log. A diferença importa porque os dois desenhos erram de lados opostos: uma lista de
bloqueio erra por omissão, deixando passar o campo que ninguém previu, e a allowlist erra por
excesso, engolindo um campo legítimo que ninguém declarou. Num serviço sob LGPD, o segundo erro é o
que se quer ter.

Os campos de contexto não dependem de alguém lembrar de passar `extra=`: o
`RequestContextFilter` (`app/core/request_context.py`) os injeta em todo registro que passa pelo
handler, lendo o `request_id` e o `tenant_id` que o middleware publicou para aquela requisição.
Assim até a linha de acesso do uvicorn, que ninguém instrumenta, sai correlacionada.

Os dois valores chegam por header, ou seja, vêm do cliente e se repetem em toda linha de log da
requisição. Por isso passam por `sanitize_context_value` antes de entrar no contexto: o que não
couber em `[A-Za-z0-9._-]` com até 64 caracteres é descartado, e no caso do `request_id` trocado por
um id gerado aqui. Sem esse corte, um chamador escreveria conteúdo arbitrário no log, e um header de
8 KB se repetiria linha após linha. O `tenant_id` que o filtro escreve é, e só pode ser, dado de
observabilidade: quem decide acesso é `require_tenant_id`, descrito em
[02-multi-tenancy.md](02-multi-tenancy.md).

O descarte é silencioso de propósito. Avisar "campo X descartado" inundaria o log e, pior, o nome
do campo descartado pode ele próprio ser o vazamento: um `extra={"cpf": ...}` viraria uma linha
dizendo que havia um CPF ali. Adicionar campo de contexto é, portanto, decisão consciente: entra em
`ALLOWED_CONTEXT_FIELDS` e passa por revisão.

## O limite do que o mecanismo protege

A allowlist protege o **contexto** do registro, não a **mensagem**. O `message` sai do
`record.getMessage()`, que interpola os argumentos do log: escrever
`logger.info("paciente %s", nome)` coloca o nome na linha, e nenhum filtro deste desenho o impede.

Isso é deliberado. Redigir a mensagem por expressão regular, procurando CPF, telefone e e-mail,
custa processamento em todo registro, erra em qualquer formato não previsto e produz o pior efeito
de todos: a sensação de que logar PII está protegido, o que relaxa justamente a revisão que hoje é
o controle real. **Passar PII como argumento de log é proibido por revisão, não por mecanismo.**

**O erro não tratado** (`app/core/errors.py`) responde `500` com corpo genérico mais o
`request_id`. Stack trace vaza caminho de arquivo, versão de biblioteca e, com frequência, o valor
que causou a exceção, então ele fica no log do servidor e não na resposta. O tipo e a mensagem da
exceção só aparecem no corpo quando `ML_ENVIRONMENT=local`, que é onde quem lê a resposta é a mesma
pessoa que roda o serviço.

Quem investiga um erro em produção parte do `request_id` que o cliente recebeu e acha, no log, a
linha com o `exception` completo. É por isso que o corpo genérico não atrapalha o diagnóstico: ele
não esconde a informação, muda o lugar onde ela vive.

## O que ainda não existe

Autenticação dos endpoints internos por service token, prevista na RN 02 da US-INFRA-006 e ainda
sem história que a implemente. Hoje as duas rotas de processo respondem sem credencial.

## Quando houver modelo

Duas regras que não são óbvias e que pertencem a este documento tanto quanto ao de ML:

- **A explicação de uma predição também é dado.** "Recomendado porque pacientes com este histórico
  costumam aderir" é agregado; devolver o histórico que gerou a recomendação é vazamento com outro
  nome.
- **Dado de treino não volta pela resposta.** Modelo que devolve exemplo vizinho, ou o registro mais
  parecido, está devolvendo dado de outro paciente, possivelmente de outra clínica.
