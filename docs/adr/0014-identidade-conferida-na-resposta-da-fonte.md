# ADR 0014 — Identidade conferida na resposta da fonte

- **Status:** Aceito, emendado em 2026-11-04 (ver "Emenda: a fonte passou a honrar o corte")
- **Data:** 2026-09-15
- **Atualiza:** o mapa do ADR [0011](0011-erro-de-dominio-para-status-http.md), que ganhou uma
  sétima entrada, e estende ao eixo de identidade o princípio que o ADR
  [0012](0012-data-de-corte-como-parametro-de-saida.md) estabeleceu para a data de corte.

## Contexto

O ADR 0012 decidiu que o vetor nunca ecoa o pedido: `feature_date` e `feature_version` vêm sempre do
snapshot, porque "ecoar o pedido faria o vetor mentir sobre a própria procedência no exato campo que
existe para rastreá-la". E criou a guarda que recusa snapshot fora do corte pedido.

Esse raciocínio não foi aplicado à identidade. Até este ADR, `FeatureSnapshot` não tinha `tenant_id`
nem `client_id`, e a rota devolvia o `client_id` **do path**. A consequência é assimétrica com o
cuidado gasto na data: uma fonte que ignore o header de tenant, resolva o tenant pelo token, tenha
cache mal chaveado ou um `join` errado devolve o vetor de outra clínica ou de outra pessoa, e o
serviço o entrega rotulado com quem foi pedido. Nada quebra, e o número sai plausível — o modo de
falha que o ADR [0004](0004-validacao-temporal-sem-vazamento.md) nomeia como o mais caro.

Traduzido para quem usa: o painel mostra uma recomendação na ficha de uma paciente, calculada sobre
o histórico de outra. A recepcionista oferece o procedimento. Ninguém descobre depois.

Só o consumidor pode fazer esta conferência, porque só ele sabe o que foi pedido. A query isolada
por clínica, na origem, impede o dado de cruzar; ela não detecta a resposta trocada no caminho.

## Decisão

Estas cinco regras valem para a resposta da fonte:

1. **`FeatureSnapshot` exige `tenant_id` e `client_id`.** São campos do corpo da resposta, não
   argumentos da chamada: o gateway monta o snapshot com `model_validate` sobre o JSON da fonte, e
   é isso que dá conteúdo à conferência. Sem eles a resposta é indistinguível de uma sobre outra
   clínica.
2. **Divergência em qualquer um dos dois levanta `SnapshotIdentityMismatchError`**, na camada de
   serviço, traduzido em `502` pela rota. A comparação é de **igualdade**, e não de ordem como a da
   data: não existe snapshot legitimamente de outra clínica, como existe snapshot legitimamente
   anterior à data pedida.
3. **A identidade é conferida antes da data.** Conferir a data de um documento antes de conferir
   que o documento é da pessoa certa é a ordem invertida da pergunta. E há um agravante concreto: o
   `README` instrui a esperar `502` de corte não honrado enquanto a fonte não aceitar data, então um
   snapshot de outra clínica que venha também fora do corte sairia com a mensagem do erro que o
   operador foi ensinado a ignorar.
4. **`FeatureVector.client_id` vem do snapshot**, não do path. Garantidamente igual ao pedido, mas
   por conferência e não por cópia — a mesma distinção que o `feature_date` já fazia.
5. **A recusa escreve linha de log.** Não porque seja a única que loga — o gateway já registra
   timeout, falha de transporte, status de erro e corpo fora do contrato —, mas porque é a única que
   pode significar dado de uma clínica chegando a outra, e o operador precisa saber que aconteceu.
   Sem a linha, ela seria indistinguível do `502` de corte não honrado, que é o outro `502`
   silencioso e que o `README` manda esperar enquanto a fonte não aceitar data.

   A linha nomeia **qual** eixo divergiu, porque tenant trocado e cliente trocado são incidentes de
   gravidade diferente, e nenhum dos valores é escrito: nome de campo é esquema. Isso não afrouxa o
   item 5 do ADR [0011](0011-erro-de-dominio-para-status-http.md), que proíbe acusar campo no
   `detail`: aquele item existe porque o `detail` é texto fixo escrito na rota e serve aos dois
   identificadores de uma vez, então nomear um mandaria o chamador depurar o campo errado na metade
   dos casos. É argumento sobre pista falsa, não sobre exposição — e aqui o serviço sabe exatamente
   qual eixo divergiu, então a pista é verdadeira. Quem lê o log é o operador, que precisa dela.

   A correlação vem do `request_id`, sempre presente; o `tenant_id` entra quando passa pela
   sanitização do contexto, e a requisição com tenant fora de forma é justamente a que tem mais
   chance de não o ter no log.

**O que isto exige da fonte, e ela ainda não faz.** A API interna passa a ser obrigada a devolver
`tenant_id` e `client_id` do snapshot que de fato leu, **idênticos byte a byte** aos recebidos — sem
canonizar caixa, sem aparar espaço, sem traduzir para alias. É exigência unilateral deste lado, da
mesma natureza do nome `feature_date`, e virou critério de aceite da história de materialização. Se
a fonte canonizar o identificador, a guarda recusa resposta válida e o `502` fica permanente; a
saída nesse caso é a fonte ecoar o recebido, e não esta guarda afrouxar.

## Alternativas consideradas

- **Campos opcionais, conferidos quando presentes.** Não quebra nada enquanto a fonte não os
  devolver, e é justamente o defeito: dá proteção silenciosamente nula, com a aparência de proteção.
  A fonte que omite é indistinguível da fonte correta. Descartada.
- **Conferir só o `tenant_id`.** Cobre o vazamento entre clínicas e deixa passar o mais provável,
  que é a paciente errada dentro da mesma clínica — um `join` errado não troca de tenant.
  Descartada.
- **Confiar na origem e testar o isolamento só lá.** É necessário e não é suficiente: a query
  isolada não detecta a resposta trocada depois dela, e o consumidor é a única camada que sabe o que
  pediu. Descartada.
- **Recusar com `409`.** Sugere conflito que o chamador pode resolver, e não há o que ele resolva. O
  defeito é da fonte, que é o que `502` diz.

## Consequências

**Positivas:** a resposta passa a ser conferida em três campos — clínica, cliente e data — e não só
na data. O `feature_version` fica de fora porque não há o que comparar: a rota não aceita versão
como entrada, então ele é propagado como procedência, nunca conferido. A resposta **servida**
continua com os mesmos três campos de identidade de antes (`client_id`, `feature_date`,
`feature_version`): o `tenant_id` entrou no snapshot como entrada a
conferir, não como campo a devolver, porque quem pergunta já sabe de qual clínica perguntou;
o único modo de falha de segurança do serviço deixa de ser silencioso; e a exigência sobre a fonte
fica escrita no repositório que o outro lado pode ler, em vez de viver só num card.

**Negativas:** a resposta da fonte ganhou dois campos obrigatórios antes de a fonte existir, então
qualquer implementação que os omita falha inteira, não só na parte nova — é mais estrito que a
guarda de data, que só falha quando a data é pedida. O custo é assumido porque não há fonte em
produção hoje, e porque campo opcional aqui não protege.

**O que obrigaria a revisitar:** a fonte canonizar identificador por decisão própria, caso em que a
comparação byte a byte precisa de um contrato de normalização escrito dos dois lados, e não de ser
afrouxada de um lado só.

## Emenda: a fonte passou a honrar o corte

**Data:** 2026-11-04

Os itens 3 e 5 se apoiam num `README` que mandava esperar o `502` de corte não honrado enquanto a
fonte não aceitasse data. Essa premissa venceu: o `luxclin-backend` honra o `feature_date` desde
2026-09-16 (commit `425c97c`, a rota interna; o cálculo e a persistência por data vêm de `c3b9871`
e `8cdb40d`, de 2026-09-15), devolvendo o snapshot vigente na data pedida, o mais recente com
`feature_date` até ela, e o `README` deixou de mandar esperar esse `502`.

O que muda e o que não muda em relação ao texto original:

- **O `502` de corte não honrado deixa de ser esperado.** Ele continua como guarda:
  `require_honored_date`, em `app/services/feature_service.py`, recusa o snapshot com `feature_date`
  posterior ao corte pedido. O snapshot anterior ao corte é resposta válida, porque nem todo dia gera
  materialização. Quando o `502` de corte aparece, o defeito é da fonte, e não há mais leitura em que
  ele seja rotina.
- **O item 3 não muda.** A ordem das guardas se sustenta no primeiro argumento, o de que conferir a
  data antes da identidade inverte a pergunta. O agravante perdeu força, porque o operador não é mais
  ensinado a ignorar o erro de corte, mas um snapshot de outra clínica que viesse também fora do
  corte ainda sairia com a mensagem do erro errado.
- **O item 5 não muda.** O `502` de corte continua sem linha de log própria, então a recusa de
  identidade continua precisando da dela para não se confundir com ele.
- **A fonte está em produção.** A consequência negativa justifica o custo dos dois campos
  obrigatórios com "não há fonte em produção hoje". Isso deixou de valer: o backend está em produção
  desde 2026-10-19 (`docs/deploy.md` do backend), e a rota interna do snapshot devolve `tenant_id` e
  `client_id` (`FeatureSnapshotResource`). A exigência continua a mesma; o que mudou é que agora ela
  vale para uma fonte que já está no ar.
