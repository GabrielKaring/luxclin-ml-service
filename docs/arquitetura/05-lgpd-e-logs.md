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
registra esse limite de propósito.

**O `response_model`**, declarado hoje na única rota que existe, impede que um campo a mais no
retorno escape para o cliente sem alguém ter declarado que ele faz parte do contrato. A regra vale
para toda rota nova.

## O que ainda não existe

Não há configuração de logging no serviço. Não existe log estruturado, não existe filtro de
redação, e a variável `environment` do `Settings` ainda não é consumida para ajustar verbosidade.
Isso significa que, hoje, o que impede PII em log é convenção e revisão, não mecanismo.

Três coisas precisam nascer junto com o primeiro log de verdade, e é justo cobrá-las na história
que o introduzir:

1. **Formato estruturado** (JSON) com campos fixos: `timestamp`, `level`, `request_id`,
   `tenant_id`, e nada de PII.
2. **Erro sem stack trace para o chamador** fora do ambiente local. Stack trace vaza caminho de
   arquivo, versão de biblioteca e, com frequência, o valor que causou a exceção.
3. **Redação no ponto de saída**, não na confiança de quem chama. Filtro que remove chave conhecida
   protege o `logger.info` distraído; combinado com revisão, protege o resto.

## Quando houver modelo

Duas regras que não são óbvias e que pertencem a este documento tanto quanto ao de ML:

- **A explicação de uma predição também é dado.** "Recomendado porque pacientes com este histórico
  costumam aderir" é agregado; devolver o histórico que gerou a recomendação é vazamento com outro
  nome.
- **Dado de treino não volta pela resposta.** Modelo que devolve exemplo vizinho, ou o registro mais
  parecido, está devolvendo dado de outro paciente, possivelmente de outra clínica.
