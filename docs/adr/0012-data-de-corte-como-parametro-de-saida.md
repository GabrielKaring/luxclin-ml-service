# ADR 0012 — Data de corte como parâmetro de saída, antes de a fonte aceitá-lo

- **Status:** Aceito
- **Data:** 2026-09-14
- **Atualiza:** o mapa do ADR [0011](0011-erro-de-dominio-para-status-http.md), que ganhou duas
  entradas de erro levantadas pela camada de serviço.

## Contexto

A rota de features nasceu devolvendo sempre o snapshot mais recente. Isso basta para inferência
online, e não basta para o resto: reconstituir uma predição passada, comparar duas versões de
feature, ou treinar sobre um corte fixo exigem pedir uma data específica. Sem isso, "a inferência
usa a versão vigente na data solicitada" é uma frase sem código atrás.

O problema é que a data de corte não é decisão só deste serviço. Quem materializa o snapshot é o
Laravel, e a API interna que ele expõe **não aceita data nenhuma** hoje. Pedir por data exige
escolher um nome de parâmetro numa API que não é nossa, antes de o outro lado existir.

Três caminhos estavam abertos: esperar o Laravel definir o contrato e não entregar nada agora;
escolher o contrato deste lado e assumir o risco; ou entregar a data só até a camada de serviço,
sem chegar à chamada de saída, o que é a mesma coisa que não entregar.

## Decisão

A rota aceita `feature_date` como **query param opcional**, e o gateway o repassa à feature store
como `?feature_date=<iso>`. Omitido, a chamada sai exatamente como saía antes, sem query nenhuma.

O nome e a forma foram escolha deste lado, unilateral. O contrato correspondente virou critério de
aceite da história de materialização no Laravel, e enquanto ele não existir o parâmetro não funciona
ponta a ponta.

**A recusa é o que torna isso seguro.** A camada de serviço confere a data que voltou contra a data
pedida e levanta `FeatureDateNotHonoredError` quando o snapshot é **posterior** ao corte, traduzido
em `502` pela rota. A comparação é `>` e não `!=`, porque o vigente numa data pode legitimamente ser
anterior a ela: nem todo dia gera materialização. Uma fonte que ignore o parâmetro devolve o
snapshot mais recente, cai nessa guarda e vira erro visível.

Decorre daí:

1. **O caminho novo falha alto enquanto o outro lado não existir.** É o ponto, não o efeito
   colateral. A alternativa — servir o mais recente como se fosse do corte pedido — é vazamento
   temporal silencioso, e o ADR [0004](0004-validacao-temporal-sem-vazamento.md) o nomeia como o modo
   de falha mais caro justamente porque o número sai plausível.
2. **Data futura é recusada antes da chamada**, com `400`, pela mesma razão: uma resposta para data
   futura só poderia existir com informação posterior ao corte.
3. **A regra mora na camada de serviço**, não na rota. Não usar informação posterior ao corte é regra
   de domínio, e treino e processamento em lote precisam dela sem passar por HTTP. À rota cabe o que
   sempre coube: traduzir o erro em status.
4. **O `feature_date` devolvido é sempre o que a fonte informou**, nunca o que foi pedido. Ecoar o
   pedido faria o vetor mentir sobre a própria procedência no exato campo que existe para
   rastreá-la.

## Alternativas consideradas

- **Esperar o contrato do Laravel.** Honesto, e deixa a lacuna aberta por tempo indeterminado numa
  história que outras duas bloqueiam. Descartada porque a guarda de recusa torna a antecipação
  segura: o pior caso é `502`, não resultado errado.
- **Segmento no path** (`/features/{client_id}/{feature_date}`). Contrato mais explícito no OpenAPI,
  ao custo de duas operações para a mesma pergunta e de obrigar o chamador a escolher entre dois
  endpoints. Descartada por isso.
- **Aceitar o parâmetro e servir o mais recente quando a fonte o ignorar.** É o comportamento que a
  ausência da guarda produziria. Descartada pelo item 1.

## Consequências

**Positivas:** a lacuna deixa de ser silenciosa; o contrato fica escrito num lugar que o outro lado
pode ler e contestar; e o caminho sem data continua idêntico ao que já estava entregue e testado.

**Negativas:** o parâmetro é inútil na prática até a materialização aceitá-lo, e um chamador que o
use antes disso recebe `502` sempre que o snapshot vigente do cliente for posterior ao corte pedido,
sem que haja nada quebrado neste serviço. Pedir um corte que o vigente já respeita responde `200`,
mas isso é coincidência do calendário daquele cliente, não o parâmetro funcionando. É custo
assumido, e o `README.md` diz isso com todas as letras em vez de anunciar uma funcionalidade que não
funciona.

**O que obrigaria a revisitar:** o Laravel expor a data com outro nome ou outra forma — por exemplo
um `as_of` ou um cabeçalho —, caso em que o ajuste é no `_params` do gateway e este ADR é
substituído pelo que registrar o contrato acordado.
