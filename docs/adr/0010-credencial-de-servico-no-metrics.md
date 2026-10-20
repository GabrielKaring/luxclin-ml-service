# ADR 0010 — Credencial de serviço no `/metrics`, e o `/health` aberto

- **Status:** Aceito. A consequência negativa "Token único e sem rotação" foi superada pelo ADR
  [0019](0019-lista-de-tokens-para-rotacao-sem-janela.md), que aceita uma lista de tokens para a
  troca do segredo em duas etapas e registra o comando de geração que a distribuição não tinha.
- **Data:** 2026-09-14
- **Atualiza:** a seção "Exposição" do ADR [0008](0008-metricas-em-json-proprio.md), que descrevia o
  `/metrics` como aberto.

## Contexto

A RN 02 da US-INFRA-006 pede endpoints internos autenticados por service token. A história foi
fechada com essa regra **declarada em aberto**: nenhuma parte dela tinha sido implementada, e as
duas rotas de processo respondiam sem credencial.

O ADR 0008 registrou o efeito disso com precisão: o `/metrics` amplia o que se vê sem credencial,
porque `uptime_seconds` denuncia restart e janela de deploy. Não é PII, é informação operacional
aberta à internet.

Ao mesmo tempo, o serviço não tem nenhum endpoint "interno" no sentido que a RN imagina: não existe
rota de negócio, e o consumidor Laravel ainda não existe. Aplicar a regra ao pé da letra hoje
significaria escolher o que proteger entre as duas rotas que existem.

## Decisão

1. **O `/metrics` exige `Authorization: Bearer <ML_SERVICE_TOKEN>`**, pela dependência
   `require_service_token` (`app/core/security.py`). É rota consumida por outro serviço, não por
   pessoa, e o que devolve não interessa a quem está fora.
2. **O `/health` permanece aberto.** O `HEALTHCHECK` do `Dockerfile` bate nele sem credencial;
   protegê-lo faria o container ficar *unhealthy* a cada deploy, ou obrigaria a embutir o segredo no
   healthcheck. Ele devolve apenas estado do processo, que é o mínimo que um orquestrador precisa
   poder perguntar.
3. **Sem `ML_SERVICE_TOKEN` configurado, a rota protegida responde `503`, não `200`.** O
   comportamento é *fail-closed* por decisão: liberar quando o token falta transformaria um
   esquecimento de configuração em endpoint aberto silencioso, que é o acidente exato que a RN 02
   existe para impedir. O erro de configuração precisa doer no lugar certo.
4. **A comparação usa `hmac.compare_digest`**, nunca `==`. Comparação que para no primeiro byte
   diferente devolve, pelo tempo de resposta, o tamanho do prefixo correto.
5. **Credencial não é tenant, e as duas guardas coexistem.** `require_tenant_id` responde "de qual
   clínica é este dado"; `require_service_token` responde "quem está perguntando". A primeira rota
   de negócio precisa das duas.

## Alternativas consideradas

- **Proteger as duas rotas e mandar o token no `HEALTHCHECK`.** Descartada: acopla o healthcheck do
  container a um segredo, e um erro de configuração passaria a derrubar o container inteiro em vez
  de fechar um endpoint. Healthcheck que depende de credencial confunde indisponibilidade com
  desautorização, justamente quando se está tentando descobrir se o serviço está de pé.
- **Criar a dependência sem aplicá-la a rota nenhuma**, esperando a primeira rota interna.
  Descartada porque é o defeito que a LUX-125 já tinha deixado: `require_tenant_id` existe, é
  testado, e não guarda porta nenhuma. Garantia estrutural que nunca guarda nada é documentação
  disfarçada de código.
- **Liberar quando o token não está configurado**, para não atrapalhar o desenvolvimento local.
  Descartada pelo item 3. O custo aceito é que quem sobe o serviço sem `.env` recebe `503` no
  `/metrics`.
- **Autenticação mais forte (mTLS, JWT assinado).** Fora de escopo e cara demais para o problema de
  hoje. Um token compartilhado entre dois serviços internos atrás de gateway é proporcional; se a
  superfície crescer, este ADR é substituído.

## Consequências

**Positivas:** a RN 02 deixa de ser promessa; o mecanismo nasce guardando uma porta real, e não como
peça esperando uso; e o modo de falha da configuração é o seguro.

**Negativas:**

- **O segredo precisa existir em algum lugar.** Ele passa a ser pré-requisito de deploy, e a
  distribuição dele entre Laravel e este serviço não está resolvida por este ADR.
- **`/metrics` fechado atrapalha diagnóstico manual.** Quem antes abria a URL no navegador agora
  precisa do token à mão.
- **Token único e sem rotação.** Não há versionamento nem expiração: trocar o segredo exige
  coordenar os dois lados ao mesmo tempo. Aceitável com um consumidor, ruim com três.
- **O `/health` continua aberto**, então a informação que ele expõe (`version`, `environment`)
  segue disponível sem credencial. Esta decisão fecha o `uptime_seconds`, não a superfície inteira.
