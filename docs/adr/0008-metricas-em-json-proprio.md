# ADR 0008 — Métricas em JSON próprio, e o que fazer com o path `/metrics`

- **Status:** Aceito. A seção "Exposição" foi superada pelo ADR
  [0010](0010-credencial-de-servico-no-metrics.md), que fechou o `/metrics` com credencial de
  serviço: o endpoint não responde mais sem token, e a pendência da RN 02 que o último parágrafo
  daquela seção registra como aberta foi paga.
- **Data:** 2026-09-14
- **Atualizado por:** o ADR [0027](0027-sentry-no-servico-de-ml.md), no item 1 da decisão: o Sentry
  entra como coletor de erros e transações. O que este ADR decide sobre métricas não muda.

## Contexto

A US-INFRA-006 pede endpoint de métricas "pronto para o padrão de monitoramento da US-INFRA-003".
Esse padrão ainda não existe: a US-INFRA-003 não foi implementada, e o projeto **não usa Prometheus
hoje**.

O endpoint foi entregue como `GET /metrics` (`app/api/routes/metrics.py`), devolvendo JSON com a
identidade do serviço e o `uptime_seconds` do processo.

Duas coisas ficaram decididas por omissão e precisam ficar decididas por escrito, porque a segunda
cobra um preço lá na frente:

1. o formato é JSON do serviço, e não o exposition format do Prometheus;
2. o path `/metrics` é o nome canônico do Prometheus, e está ocupado por um payload que não é o
   dele.

## Decisão

1. **O formato é JSON**, servido pela mesma pilha das outras rotas, com `response_model`. Nenhuma
   dependência de instrumentação entra enquanto não houver um coletor que a consuma.
2. **O conteúdo é só o que é verdadeiro por processo.** Identidade (`service`, `version`,
   `environment`) e `uptime_seconds`. **Não há contador de requisições**, e a ausência é
   deliberada: num deploy com várias réplicas, um contador por processo é um número que ninguém
   consegue somar sem coletor, e quem lê tira conclusão errada. Métrica que engana é pior que
   métrica ausente.
3. **Quando a US-INFRA-003 definir o coletor, o path `/metrics` é reavaliado explicitamente**, com
   duas saídas possíveis: servir o exposition format em `/metrics` e mover este payload para outro
   endereço, ou manter os dois em paths distintos. O que não vale é acrescentar formato ao mesmo
   path por acumulação.
4. **Enquanto não houver coletor, o valor deste endpoint é operacional e restrito**, e é bom que
   fique dito qual é: `uptime_seconds` por réplica denuncia restart loop, e `version` por réplica
   denuncia deploy parcial. As duas são justamente as informações que um coletor agregado esconde.

## Alternativas consideradas

- **Adotar `prometheus-fastapi-instrumentator` agora.** Descartada: traria dependência, formato e
  convenção de nomes para servir um coletor que não existe, e a chance de a decisão da US-INFRA-003
  ser outra é real. Dependência é fácil de acrescentar e cara de remover.
- **Servir o payload em `/internal/metrics` e deixar `/metrics` livre.** Descartada por ora: evitaria
  o conflito de path, ao custo de um endereço não convencional para o caso mais provável, que é este
  payload ser o único por um bom tempo. O item 3 registra a dívida em vez de pagá-la adiantado.
- **Não entregar endpoint algum até a US-INFRA-003.** Descartada: o CA pede o endpoint, e
  `uptime_seconds` e `version` por réplica já têm uso hoje.

## Consequências

**Positivas:** nenhuma dependência nova; o endpoint segue as mesmas camadas e o mesmo
`response_model` do resto do serviço; o conteúdo não engana quem o lê.

**Negativas:** o path canônico do Prometheus está ocupado, então a chegada do coletor vai custar uma
decisão e possivelmente uma quebra de contrato para quem já consumir este JSON; e o endpoint é
pobre, o que pode dar a impressão de observabilidade resolvida quando o que existe é o mínimo. Quem
precisar de métrica de verdade antes da US-INFRA-003 não vai encontrá-la aqui, e é melhor descobrir
isso lendo este ADR do que lendo o endpoint.

**Exposição:** `/metrics` responde sem credencial, como o `/health`, e **amplia** o que se vê sem
credencial. Três dos quatro campos o `/health` já devolvia; `uptime_seconds` é novo, e é justamente
o que tem significado para quem não deveria estar olhando: ele denuncia restart e a janela de um
deploy. Nenhum dado de clínica passa por ali, então não é vazamento de PII, mas é informação
operacional do serviço aberta à internet.

A RN 02 da US-INFRA-006 prevê autenticação por service token para endpoint interno, e isso **não foi
implementado por nenhuma história até aqui**: a pendência está registrada em
[`../arquitetura/05-lgpd-e-logs.md`](../arquitetura/05-lgpd-e-logs.md). Enquanto ela não for paga, o
que protege estes dois endpoints é o gateway na frente do serviço, e não o serviço.
