# ADR 0019 — Lista de tokens de serviço para rotação sem janela

- **Status:** Aceito
- **Data:** 2026-09-22
- **Atualiza:** o ADR [0010](0010-credencial-de-servico-no-metrics.md), cuja consequência negativa
  "Token único e sem rotação" deixa de valer.

## Contexto

O ADR 0010 fechou o `/metrics`, e depois o prefixo `/api/ml`, com um token de serviço
compartilhado. Ele registrou o preço disso como dívida: o token é único, então trocar o segredo
exige mudar o serviço e todos os chamadores **no mesmo instante**. Entre o deploy de um lado e o do
outro, toda chamada legítima recebe `401`. Com um consumidor isso é incômodo. Com o Laravel, o
monitoramento do `/metrics` e o que vier depois, a troca vira janela de indisponibilidade
coordenada, e na prática um segredo que ninguém troca.

O ADR 0010 também deixou em aberto a distribuição: não existia comando escrito para gerar o valor.
Sem ele, cada pessoa inventa um formato, e o formato importa, como o item 3 abaixo mostra.

## Decisão

1. **`ML_SERVICE_TOKEN` é uma lista separada por vírgula, e qualquer valor dela autentica.**
   `Settings.service_token` passou a ser `list[str]`, com `NoDecode` para desligar o parse de JSON
   que o pydantic-settings aplicaria a um campo de lista, e um validador que separa a linha
   (`app/core/config.py`). Mais de um valor é o estado **transitório** da rotação: o token novo
   entra ao lado do antigo, os chamadores migram, e o antigo sai. O procedimento está no
   [`README.md`](../../README.md#token-de-serviço-geração-e-rotação).

2. **A comparação percorre a lista inteira, sem sair no primeiro acerto.**
   `_matches_any_token` (`app/core/security.py`) aplica `hmac.compare_digest` a cada token e
   acumula o resultado. Parar no acerto faria o tempo de resposta contar qual posição da lista bateu
   e quantos tokens existem. O item 4 do ADR 0010 continua valendo, agora para cada elemento.

3. **O segredo é gerado com `openssl rand -hex 32`.** O hexadecimal nunca contém vírgula, então o
   separador não precisa de escape nem de regra de exceção. Um segredo com vírgula seria lido como
   dois tokens, e nenhum dos pedaços autenticaria. A restrição é do formato, não do código: o
   serviço não valida o alfabeto do token, e quem gerar fora do comando assume o risco.

4. **Lista vazia, ou só com vírgulas e espaços, é token não configurado.** Entrada em branco é
   descartada na leitura, então `ML_SERVICE_TOKEN=" , "` produz a mesma lista vazia de uma variável
   ausente, e a rota responde `503`. O modo de falha fechado do item 3 do ADR 0010 não ganha
   exceção: um erro de digitação na rotação nunca abre a rota.

## Alternativas consideradas

- **Duas variáveis, `ML_SERVICE_TOKEN` e `ML_SERVICE_TOKEN_PREVIOUS`.** Descartada: fixa a
  rotação em exatamente dois valores e dá nome a uma ordem que a comparação não tem. Também obriga
  a lembrar de esvaziar a segunda, e uma variável "anterior" esquecida é token velho aceito para
  sempre. A lista deixa o estado inteiro numa linha só, visível de uma vez.
- **Separador que não seja vírgula** (`;`, espaço). Descartada: a vírgula é o separador que o
  serviço já usa em `ML_AGE_BANDS`, e o formato do item 3 torna a colisão impossível. Trocar de
  separador protegeria só quem ignora o comando documentado.
- **Token com expiração ou versionado** (JWT, `kid`). Fora do escopo da LUX-244, que excluiu
  expiração automática. Exigiria assinatura e relógio sincronizado entre os serviços para resolver
  um problema que a troca em duas etapas já resolve.
- **Cofre de segredos ou mTLS.** Continua sendo a evolução prevista no ADR 0010 se a superfície
  crescer, e merece decisão própria.

## Consequências

**Positivas:** a troca do segredo deixa de exigir janela; o procedimento está escrito com comando
concreto; e o modo de falha continua fechado em todos os estados intermediários da rotação.

**Negativas:**

- **Nada impede a lista de crescer.** Um token antigo que ninguém remove continua autenticando
  indefinidamente. O passo final da rotação é disciplina de operação, não garantia do código.
- **O serviço não diz qual token autenticou.** Registrar isso seria pôr no log algo derivado do
  segredo, contra a RN 02 da LUX-244. O custo é que o log não mostra se algum chamador ainda usa o
  token antigo, e a confirmação depende de conferir a configuração de cada chamador.
- **O valor só é lido na subida.** `get_settings` guarda o `Settings` em cache, então cada etapa da
  rotação exige restart ou deploy do serviço.
- **O lado Laravel ainda não está preparado.** A entrada `ml_service` em `config/services.php` e as
  variáveis no `.env.example` do `luxclin-backend` (CA 05 da LUX-244) ficaram para depois. Até lá, o
  procedimento vale para quem chama hoje, que é o monitoramento do `/metrics`.

**O que obrigaria a revisitar:** um terceiro consumidor com ciclo de deploy próprio, ou a exigência
de revogar um chamador sem trocar o segredo dos outros. Os dois pedem uma credencial por chamador,
e não um segredo compartilhado.
