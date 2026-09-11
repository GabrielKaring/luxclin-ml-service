# ADR 0002 — Acesso a dado externo isolado em gateway

- **Status:** Aceito
- **Data:** 2026-09-11

## Contexto

O ADR [0001](0001-servico-de-ml-em-repositorio-separado.md) fixou de **onde** o dado vem: da feature
store / API interna, nunca do banco transacional do Laravel. O que ele não decidiu é **onde no
código** essa chamada pode morar, e essa lacuna estava apontada em
[`../arquitetura/01-camadas.md`](../arquitetura/01-camadas.md).

A lacuna importa porque o caminho de menor esforço é escrever o `httpx.get` dentro da própria função
que calcula a predição. Funciona no primeiro dia e cobra caro depois: a regra passa a só rodar com
rede disponível, o teste precisa de servidor ou de monkeypatch em biblioteca de terceiro, e
qualquer mudança no contrato da feature store espalha edição por todo arquivo que consome dado.

Em serviço de ML o custo é maior do que em CRUD, por um motivo específico: a mesma regra de
cálculo precisa rodar em dois contextos diferentes, a inferência online (dado vindo da rede) e o
treino ou a avaliação em lote (dado vindo de arquivo ou de um extrato). Regra acoplada a cliente
HTTP não roda no segundo contexto, e a saída de sempre é duplicar o cálculo, que é como treino e
inferência passam a divergir sem ninguém perceber.

## Decisão

Todo acesso a dado externo fica isolado em uma camada de **gateway**, em `app/gateways/`, e a
camada de serviço nunca faz I/O.

`app/gateways/` passa a ser a quinta camada do serviço, ao lado de `app/api/routes/`,
`app/services/`, `app/models/` e `app/core/`. A pasta ainda não existe: ela nasce com a primeira
história que precisar de dado, e é nesse momento que
[`../arquitetura/01-camadas.md`](../arquitetura/01-camadas.md) passa a descrevê-la.

1. O contrato é declarado como `typing.Protocol`, não como classe base, e vive junto do serviço que
   o consome, não junto da implementação: quem define o que precisa é quem usa. O serviço depende do
   protocolo, recebido no construtor ou como parâmetro; ele não conhece implementação.
2. A implementação HTTP, em `app/gateways/`, é a única coisa no repositório autorizada a instanciar
   cliente HTTP e a conhecer rota, cabeçalho e formato de resposta da feature store.
3. Ela traduz a resposta externa em schema Pydantic do próprio serviço. Dicionário cru vindo da rede
   não atravessa para dentro: campo renomeado do outro lado deve quebrar em um arquivo só.
4. Toda chamada externa tem timeout explícito, e a falha de rede vira erro de domínio do gateway,
   não exceção de biblioteca vazando para a regra.
5. O `tenant_id` é parâmetro obrigatório de toda operação do gateway. Isolamento entre clínicas não
   depende de quem chama lembrar de filtrar.

A consequência direta é que o serviço fica testável sem rede: o teste passa um duplo do protocolo, e
o duplo diverge onde a coisa real diverge.

## Alternativas consideradas

- **Chamada HTTP direta dentro do serviço.** Descartada pelos motivos do contexto: regra que não roda
  sem rede, teste que depende de monkeypatch em biblioteca de terceiro, e o caminho aberto para
  treino e inferência divergirem.
- **Repositório com classe base abstrata (ABC).** Equivalente em efeito, mas `Protocol` não exige que
  a implementação herde de nada, o que mantém o duplo de teste trivial e evita hierarquia por
  hierarquia. O projeto usa `Protocol`.
- **Cache ou persistência local das features.** Fora de escopo desta decisão. Se um dia entrar, entra
  atrás do mesmo protocolo, que é justamente o ganho de ter o protocolo.

## Consequências

**Positivas:** serviço testável sem rede e sem servidor; mudança de contrato da feature store
contida em um arquivo; a mesma regra de cálculo serve inferência online e processamento em lote;
`tenant_id` obrigatório na assinatura, o que torna o vazamento visível na leitura.

**Negativas:** uma indireção a mais para quem só quer buscar um campo; risco de o protocolo crescer
até virar espelho da API externa, o que é sinal de que o serviço está pedindo dado demais e deveria
ser revisto; e um duplo mal escrito dá falsa sensação de cobertura, então ele precisa divergir onde
o real diverge.
