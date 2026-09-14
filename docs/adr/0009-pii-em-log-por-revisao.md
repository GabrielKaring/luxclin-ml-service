# ADR 0009 — PII fora do log por allowlist e revisão, não por mascaramento

- **Status:** Aceito
- **Data:** 2026-09-14

## Contexto

O serviço passou a ter log estruturado (`app/core/logging.py`) e tratamento de erro não previsto
(`app/core/errors.py`). Os dois escrevem no log, e a LGPD é o risco central deste repositório:
nenhum PII pode ser persistido, devolvido ou logado.

Existem dois caminhos pelos quais PII chega a uma linha de log, e eles têm naturezas diferentes:

- **o contexto do registro**, os campos passados por `extra=`;
- **o texto**, ou seja, a `message` interpolada pelo `getMessage()` e a mensagem da exceção que o
  `formatException` escreve no campo `exception`.

O primeiro é estrutural e dá para fechar com mecanismo. O segundo é texto livre escrito por quem
chama, e a tentação é resolvê-lo com um filtro de redação por expressão regular, procurando CPF,
telefone e e-mail.

## Decisão

1. **O contexto é fechado por allowlist.** `ALLOWED_CONTEXT_FIELDS` enumera os campos que podem
   aparecer (`request_id` e `tenant_id`), e o formatter descarta silenciosamente qualquer outro
   vindo por `extra=`. Allowlist e não lista de bloqueio: as duas erram, mas a lista de bloqueio erra
   deixando passar o campo que ninguém previu, e a allowlist erra engolindo um campo legítimo que
   ninguém declarou. Sob LGPD, o segundo erro é o que se quer ter. Acrescentar campo é decisão
   consciente, que passa por revisão.
2. **Os valores de contexto vindos do cliente são recusados por inteiro quando não casam** com
   `[A-Za-z0-9._-]` em até 64 caracteres, porque chegam por header e se repetem em toda linha da
   requisição. Não há limpeza nem truncamento, e o desfecho difere entre os dois campos: o
   `request_id` recusado é trocado por um gerado no serviço, já que a correlação é necessária de
   qualquer modo, e o `tenant_id` recusado apenas não aparece no log.
3. **O texto não é mascarado, e isso é a decisão.** Não há filtro de redação sobre `message` nem
   sobre o traceback. **Interpolar PII em mensagem de log ou em mensagem de exceção é proibido, e a
   proibição é sustentada por revisão de código.**
4. **O stack trace fica no log e nunca na resposta.** Quem investiga parte do `request_id` que o
   cliente recebeu e acha a linha correspondente, o que é o mesmo mecanismo de que o ADR
   [0005](0005-rastreabilidade-de-modelo.md) depende para rastrear uma inferência até o log.

   Há **uma exceção, e ela é do texto e não do traceback**: quando `ML_ENVIRONMENT=local`, o corpo
   do `500` carrega `repr(exc)`, ou seja, o tipo e a mensagem da exceção (`app/core/errors.py`).
   Isso é o mesmo vetor que o item 3 discute, agora chegando à resposta em vez do log, e é aceito
   só ali porque em `local` quem lê a resposta é a mesma pessoa que roda o serviço. Em qualquer
   outro ambiente o corpo é genérico. Se um dia alguém apontar `ML_ENVIRONMENT=local` para um
   ambiente compartilhado, esta decisão passa a estar sendo violada sem que nenhum teste falhe.

## Alternativas consideradas

- **Redação por expressão regular sobre a mensagem e o traceback.** Descartada, e é a alternativa
  que mais parecia certa. Custa processamento em todo registro; erra em qualquer formato não
  previsto (CPF sem pontuação, telefone com DDI, e-mail dentro de uma URL); e produz o pior efeito
  de todos, que é a **sensação** de que logar PII está protegido. Essa sensação relaxa exatamente a
  revisão que hoje é o controle real. Um mecanismo que falha em silêncio e ainda desarma o controle
  humano é pior que nenhum mecanismo.
- **Truncar ou omitir o traceback.** Descartada: destruiria o diagnóstico, que é a razão de o campo
  existir, e não resolveria o caso principal, que é a mensagem da exceção e não sua profundidade.
- **Avisar quando um campo é descartado pela allowlist.** Descartada por dois motivos: inundaria o
  log, e o nome do campo descartado pode ele próprio ser o vazamento, já que um `extra={"cpf": ...}`
  viraria uma linha anunciando que havia um CPF ali.

## Consequências

**Positivas:** o contexto é seguro por construção, não por disciplina; o diagnóstico permanece
íntegro; e a fronteira fica escrita, então a revisão tem onde se apoiar em vez de depender da
memória de quem revisa.

**Negativas, e uma delas é séria:**

- **O descarte silencioso confunde.** Alguém vai passar um campo por `extra=`, não vê-lo no log e
  levar um tempo até entender por quê.
- **A proibição do item 3 depende de gente.** Um `logger.info("paciente %s", nome)` passa por todos
  os gates automáticos do projeto: `ruff`, `mypy` e a suíte inteira ficam verdes. Só a revisão pega.
- **O risco cresce com a primeira rota de negócio.** Hoje as duas rotas são de processo e não tocam
  dado de paciente, e o erro de validação de payload, que seria o candidato óbvio a carregar um CPF
  no texto, é tratado como `422` numa camada abaixo do handler de erro. Isso muda quando existir
  regra de negócio: um `KeyError` com chave derivada do dado do paciente, ou uma exceção do cliente
  HTTP da feature store ecoando o corpo da requisição, cairiam no campo `exception` em texto claro.
  **A história que criar a primeira rota de negócio precisa tratar isso como critério de aceite**, e
  não como consequência a descobrir depois.
