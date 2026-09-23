# 3. Configuração e ambiente

## A regra

Toda configuração entra por uma única porta: a classe `Settings` em `app/core/config.py`, lida de
variáveis de ambiente com o prefixo `ML_`.

```python
# app/core/config.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="ML_", extra="ignore")

    app_name: str = "luxclin-ml-service"
    version: str = "0.1.0"
    environment: str = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    feature_store_url: str = "http://localhost:8000/api/internal/feature-store"
    feature_store_timeout_seconds: float = Field(default=5.0, gt=0)
    feature_min_history_days: int = Field(default=90, gt=0)
    feature_min_completeness: float = Field(default=0.8, ge=0, le=1)
    feature_store_token: str = ""
    service_token: Annotated[list[str], NoDecode] = Field(default_factory=list)
    propensity_min_sample: int = Field(default=30, gt=0)
    propensity_min_age: int = Field(default=18, ge=0, le=MAX_CONFIGURABLE_AGE)
    propensity_min_disclosure_sample: int = Field(default=10, gt=0)
    propensity_clinical_filter_enabled: bool = False
    next_procedure_min_support: int = Field(default=20, gt=0)
    age_bands: Annotated[list[AgeBand], NoDecode] = Field(
        default_factory=lambda: parse_age_bands(DEFAULT_AGE_BANDS), min_length=1
    )
```

Oito campos usam `Field` com restrição, e não só tipo: `gt=0` no teto de espera, na janela de
histórico, na amostra mínima da propensão, no piso de divulgação e no piso de suporte do próximo
procedimento, `ge=0, le=1` na fração de completude, `ge=0, le=MAX_CONFIGURABLE_AGE` na idade mínima
para recomendar e `min_length=1` nas faixas etárias. O tipo sozinho aceitaria
`ML_FEATURE_STORE_TIMEOUT_SECONDS=0`, que é um `float` legítimo e uma chamada que nunca espera, ou
`ML_AGE_BANDS=` vazio, que deixaria a propensão sem faixa nenhuma para casar. A restrição move o
erro para a subida do processo.

Dois campos não chegam prontos da variável de ambiente, e os dois pelo mesmo mecanismo: são listas
escritas como uma linha separada por vírgula. O `NoDecode` desliga o parse de JSON que o
pydantic-settings aplicaria por serem campos de lista, e um `field_validator(mode="before")` separa
a linha.

`ML_AGE_BANDS` vem como uma linha de rótulos (`18-24,25-34,35+`) e vira `list[AgeBand]`. Um
validador de modelo recusa faixa com buraco, sobreposição, ou aberta que não seja a última —
configuração que deixaria idade sem faixa e passaria despercebida até a primeira inferência.

`ML_SERVICE_TOKEN` vira `list[str]`, com a entrada em branco descartada: `" , , "` produz a mesma
lista vazia de uma variável ausente. O descarte mora num segundo validador, `mode="after"`, e não
no que separa a linha, para valer também para a lista passada direto ao construtor. A seção dos
tokens, abaixo, diz por que ele é lista.

`os.environ` e `os.getenv` não aparecem em nenhum lugar de `app/`, e não devem passar. O motivo é
prático: com `Settings`, a configuração tem tipo, tem valor padrão declarado e falha na subida do
processo quando está errada. Com `os.environ` espalhado, ela falha no meio de uma requisição, em
produção, quando alguém encosta no caminho que lê aquela variável.

## Como o valor chega ao código

Por injeção, nunca por import de um objeto global:

```python
# app/api/routes/health.py
async def health(settings: Settings = Depends(get_settings)) -> HealthStatus:
```

`get_settings` é decorada com `@lru_cache`, então o objeto é construído uma vez por processo. O
efeito colateral útil é o teste: quem precisa de outra configuração troca a dependência ou limpa o
cache, em vez de mexer em variável de ambiente do processo inteiro e contaminar os testes vizinhos.

## Os dois tokens, que não são a mesma coisa

`service_token` e `feature_store_token` são os dois campos sem padrão utilizável, e isso é
proposital: um token com valor default vira token de produção no dia em que alguém esquecer de
configurá-lo. Eles apontam para direções opostas, e confundi-los é erro de segurança, não de nome.

`ML_SERVICE_TOKEN` é a credencial de **entrada**: quem chama este serviço apresenta. Vazio, ele não
autentica ninguém, e as rotas que dependem dele — o `/metrics` e todo o prefixo `/api/ml` —
respondem `503` em vez de abrir. A decisão está no ADR
[`0010`](../adr/0010-credencial-de-servico-no-metrics.md).

Ele aceita mais de um valor, e qualquer um autentica: é o que permite trocar o segredo em duas
etapas, com o token novo publicado ao lado do antigo antes de o antigo sair. Por isso o segredo não
pode conter vírgula, que é o separador. O comando de geração, que produz hexadecimal e nunca tem
vírgula, e o procedimento de rotação estão no
[`README.md`](../../README.md#token-de-serviço-geração-e-rotação); a decisão, no ADR
[`0019`](../adr/0019-lista-de-tokens-para-rotacao-sem-janela.md).

`ML_FEATURE_STORE_TOKEN` é a credencial de **saída**: este serviço apresenta à feature store. Vazio,
a chamada sai sem `Authorization`, e `log_feature_store_token_status`
(`app/gateways/feature_store.py`) avisa na subida. O aviso mora na subida, e não na chamada, porque
a condição é do processo: dentro da requisição, uma clínica ativa viraria uma linha igual a cada
consulta.

## Nível de log e caixa

`log_level` é um `Literal` com os cinco níveis do `logging`, e não uma `str` livre: um valor
inválido reprova na subida do processo, com erro de validação do Pydantic, em vez de estourar lá
dentro do `setLevel` ou passar despercebido.

O `Literal` sozinho traria um efeito indesejado: `ML_LOG_LEVEL=info`, em minúscula, seria recusado.
Por isso um `field_validator(mode="before")` normaliza a caixa antes da validação. `info`, `Info` e
`INFO` são o mesmo nível; `verbose` continua sendo erro. O modo `before` é o que permite isso, já
que um validador `after` só receberia o valor depois de o `Literal` já o ter reprovado.

## Variável nova

Três passos, todos no mesmo commit:

1. campo tipado em `Settings`, com valor padrão quando existir um padrão honesto para
   desenvolvimento local;
2. entrada em `.env.example`, que é a documentação executável do que o serviço espera;
3. linha na tabela de variáveis do `README.md`.

O `.env.example` não carrega segredo real, e o próprio arquivo abre dizendo isso. `.env` está no
`.gitignore`.

## O que `ML_FEATURE_STORE_URL` significa

É a única porta de dados declarada do serviço, e está lá por decisão de arquitetura: este serviço
não acessa o banco transacional do Laravel. O valor padrão aponta para o ambiente local; o endereço
real é configuração de deploy. O ADR
[`0001`](../adr/0001-servico-de-ml-em-repositorio-separado.md) registra o porquê dessa fronteira.

Consequência prática que vale antecipar: nenhum driver de banco transacional (`psycopg`,
`SQLAlchemy`, `PyMySQL`) deve aparecer no `pyproject.toml`. A presença de um é sinal de que a
fronteira foi atravessada, e é mais fácil de ver na revisão de dependência do que no meio do código.
