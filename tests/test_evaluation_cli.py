import contextlib
import io
import json
import logging
import runpy
import sys
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from datetime import date

import pytest

from app.core.config import Settings
from app.evaluation import run
from app.gateways.feature_store import (
    EvaluationRequestRejectedError,
    FeatureStoreRateLimitedError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
)
from app.models.evaluation import EvaluationUnitsSnapshot
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot
from app.services.next_procedure_evaluation import EvaluationSource
from app.services.next_procedure_service import MODEL_VERSION
from tests.test_evaluation_rate_limit import SonoFalso
from tests.test_next_procedure_evaluation import (
    CLINICA_A,
    CLINICA_B,
    SEQ,
    FonteDeAvaliacaoFalsa,
    avaliar,
    fonte_com,
    lote,
    unidade,
    unidades_com_acertos,
)

T_ISO = "2026-04-18"
JANELA_DO_DESFECHO = "(2026-04-18, 2026-10-15]"
INFINITO = "∞ (baseline zerou)"

Fabrica = Callable[[Settings], AbstractAsyncContextManager[EvaluationSource]]


def fabrica_de(fonte: EvaluationSource) -> Fabrica:
    @contextlib.asynccontextmanager
    async def _fabrica(_settings: Settings) -> AsyncIterator[EvaluationSource]:
        yield fonte

    return _fabrica


def executar(
    fonte: EvaluationSource, *argv: str, sono: SonoFalso | None = None
) -> tuple[int, str, str]:
    saida, erro = io.StringIO(), io.StringIO()
    codigo = run(
        list(argv),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=saida,
        stderr=erro,
        sleep=sono if sono is not None else SonoFalso(),
    )
    return codigo, saida.getvalue(), erro.getvalue()


def argumentos(*tenant_ids: str) -> list[str]:
    pares = [item for tenant_id in tenant_ids for item in ("--tenant-id", tenant_id)]
    return ["--feature-date", T_ISO, *pares]


def linha_que_comeca_com(texto: str, prefixo: str) -> str:
    return next(linha.strip() for linha in texto.splitlines() if linha.strip().startswith(prefixo))


def bloco_da_clinica(relatorio: str, tenant_id: str) -> str:
    blocos = relatorio.split("\n\n")
    return next(bloco for bloco in blocos if bloco.startswith(f"Clínica {tenant_id}"))


@pytest.mark.parametrize(
    ("argv", "codigo_esperado"),
    [
        (["--tenant-id", CLINICA_A], 2),
        (["--feature-date", T_ISO], 2),
        (["--feature-date", "20260418", "--tenant-id", CLINICA_A], 2),
        (["--feature-date", "2026-W16-6", "--tenant-id", CLINICA_A], 2),
        (["--feature-date", "2026-02-30", "--tenant-id", CLINICA_A], 2),
        ([*argumentos(CLINICA_A), "--rate-limit-retries", "-1"], 2),
        ([*argumentos(CLINICA_A), "--rate-limit-retries", "abc"], 2),
        (["--help"], 0),
    ],
    ids=[
        "sem_feature_date",
        "sem_tenant_id",
        "data_compacta",
        "data_em_semana_iso",
        "data_inexistente",
        "novas_tentativas_negativas",
        "novas_tentativas_nao_numericas",
        "ajuda",
    ],
)
def test_argumento_ausente_ou_invalido_sai_com_2_e_ajuda_com_0_sem_consultar_a_fonte(
    argv: list[str], codigo_esperado: int
) -> None:
    fonte = fonte_com({CLINICA_A: lote(unidades_com_acertos(3, 6))})

    codigo, saida, _ = executar(fonte, *argv)

    assert codigo == codigo_esperado
    assert fonte.chamadas_unidades == []
    assert "Avaliação offline" not in saida


def test_clinicas_sao_avaliadas_em_sequencia_sem_repetir_e_o_relatorio_se_reproduz() -> None:
    def nova_fonte() -> FonteDeAvaliacaoFalsa:
        return fonte_com(
            {
                CLINICA_A: lote(unidades_com_acertos(3, 6)),
                CLINICA_B: lote(unidades_com_acertos(3, 6), tenant_id=CLINICA_B),
            }
        )

    primeira, segunda = nova_fonte(), nova_fonte()
    argv = argumentos(CLINICA_B, CLINICA_A, CLINICA_B)

    _, relatorio, _ = executar(primeira, *argv)
    _, repeticao, _ = executar(segunda, *argv)

    assert [tenant for tenant, _ in primeira.chamadas_unidades] == [CLINICA_B, CLINICA_A]
    assert relatorio.count(f"Clínica {CLINICA_B}") == 1
    assert relatorio.index(f"Clínica {CLINICA_B}") < relatorio.index(f"Clínica {CLINICA_A}")
    assert linha_que_comeca_com(relatorio, "clínicas avaliáveis").endswith("2")
    assert repeticao == relatorio


def test_relatorio_traz_por_clinica_contagens_taxas_recorte_e_identidade_e_fecha_com_gate() -> None:
    excluidas = [unidade([SEQ[0]], procedimento=None) for _ in range(2)]
    fonte = fonte_com(
        {
            CLINICA_A: lote(unidades_com_acertos(3, 6) + excluidas),
            CLINICA_B: lote(unidades_com_acertos(3, 6, total=10), tenant_id=CLINICA_B),
        }
    )
    esperado = avaliar(fonte_com({CLINICA_A: lote(unidades_com_acertos(3, 6) + excluidas)}))

    codigo, relatorio, _ = executar(fonte, *argumentos(CLINICA_A, CLINICA_B))

    assert codigo == 0
    bloco_a = bloco_da_clinica(relatorio, CLINICA_A)
    assert "status: avaliavel" in bloco_a
    assert linha_que_comeca_com(bloco_a, "unidades no denominador").endswith(": 30")
    assert linha_que_comeca_com(bloco_a, "excluídas").endswith(": 2")
    assert "3/30" in linha_que_comeca_com(bloco_a, "hit@3 do modelo")
    assert "6/30" in linha_que_comeca_com(bloco_a, "hit@3 do baseline")
    assert "0.5" in linha_que_comeca_com(bloco_a, "razão")
    assert linha_que_comeca_com(bloco_a, "low_confidence") == (
        f"low_confidence: modelo {esperado.model_low_confidence}, "
        f"baseline {esperado.baseline_low_confidence}"
    )
    recorte = linha_que_comeca_com(bloco_a, "recorte")
    assert T_ISO in recorte
    assert "horizon_days 180" in recorte
    assert JANELA_DO_DESFECHO in recorte
    identidade = linha_que_comeca_com(bloco_a, "identidade")
    for eixo in (
        f"model_version={MODEL_VERSION}",
        "baseline_model_version=age-band-popularity-0.1.0",
        "feature_version=v3",
        f"feature_date={T_ISO}",
    ):
        assert eixo in identidade
    assert "status: sem_avaliacao" in bloco_da_clinica(relatorio, CLINICA_B)
    assert linha_que_comeca_com(relatorio, "Gate").endswith("reprovado")
    assert "0.5" in linha_que_comeca_com(relatorio, "p10")
    assert linha_que_comeca_com(relatorio, "abaixo do corte").endswith(f": {CLINICA_A}")
    assert linha_que_comeca_com(relatorio, "abaixo do baseline").endswith(f": {CLINICA_A}")
    limitacoes = relatorio.rstrip("\n").splitlines()[-1]
    assert limitacoes.startswith("Limitações:")
    assert "primeira X" not in limitacoes
    assert "voltou até T" in limitacoes
    assert "a partir de X, e não de T" in limitacoes
    assert "docs/adr/0024-transicao-para-o-dia-seguinte-de-atendimento.md" in limitacoes


@pytest.mark.parametrize(
    ("acertos_modelo", "acertos_baseline", "total", "razao", "p10", "gate"),
    [
        (5, 0, 30, INFINITO, INFINITO, "aprovado"),
        (0, 0, 30, "0.0000", "0.0000", "reprovado"),
        (3, 6, 10, "sem razão", "sem valor", "nao_avaliado"),
        (0, 0, 0, "sem razão", "sem valor", "nao_avaliado"),
    ],
    ids=["baseline_zerou", "os_dois_zerados", "clinica_nao_avaliavel", "clinica_sem_unidade"],
)
def test_razao_infinita_zerada_ou_ausente_tem_texto_proprio_e_o_codigo_segue_0(
    acertos_modelo: int, acertos_baseline: int, total: int, razao: str, p10: str, gate: str
) -> None:
    fonte = fonte_com(
        {CLINICA_A: lote(unidades_com_acertos(acertos_modelo, acertos_baseline, total))}
    )

    codigo, relatorio, _ = executar(fonte, *argumentos(CLINICA_A))

    assert codigo == 0
    linha_da_razao = linha_que_comeca_com(relatorio, "razão")
    assert linha_da_razao.split(": ", 1)[1].startswith(razao)
    assert linha_que_comeca_com(relatorio, "p10").split(": ", 1)[1].startswith(p10)
    assert linha_que_comeca_com(relatorio, "Gate").endswith(gate)


@pytest.mark.parametrize(
    ("unidades", "erro", "clinica_que_parou", "mensagem"),
    [
        (
            {CLINICA_A: lote(unidades_com_acertos(3, 6))},
            None,
            CLINICA_B,
            f"rode ml:build-features --date={T_ISO}",
        ),
        (
            {
                CLINICA_A: lote(unidades_com_acertos(3, 6)),
                CLINICA_B: lote(unidades_com_acertos(3, 6), tenant_id=CLINICA_A),
            },
            None,
            CLINICA_B,
            "",
        ),
        ({}, FeatureStoreUnavailableError("Feature store indisponível."), CLINICA_A, ""),
        ({}, FeatureStoreTimeoutError("Feature store não respondeu."), CLINICA_A, ""),
        (
            {},
            EvaluationRequestRejectedError("Feature store recusou o pedido."),
            CLINICA_A,
            f"recusou o corte {T_ISO}",
        ),
    ],
    ids=[
        "data_nao_materializada",
        "unidades_de_outra_clinica",
        "fonte_indisponivel",
        "timeout",
        "pedido_recusado",
    ],
)
def test_avaliacao_que_para_sai_com_1_sem_relatorio_parcial_e_com_a_clinica_no_stderr(
    unidades: dict[str, EvaluationUnitsSnapshot],
    erro: Exception | None,
    clinica_que_parou: str,
    mensagem: str,
) -> None:
    fonte = fonte_com(unidades, erro_unidades=erro)

    codigo, saida, erro_padrao = executar(fonte, *argumentos(CLINICA_A, CLINICA_B))

    assert codigo == 1
    assert saida == ""
    assert "Traceback" not in erro_padrao
    ultima = erro_padrao.rstrip("\n").splitlines()[-1]
    assert clinica_que_parou in ultima
    assert mensagem in ultima


def test_sem_fonte_injetada_a_feature_store_inalcancavel_sai_com_1_sem_relatorio() -> None:
    saida, erro = io.StringIO(), io.StringIO()
    inalcancavel = Settings(_env_file=None, feature_store_url="http://127.0.0.1:9/feature-store")

    codigo = run(argumentos(CLINICA_A), settings=inalcancavel, stdout=saida, stderr=erro)

    assert codigo == 1
    assert saida.getvalue() == ""
    assert CLINICA_A in erro.getvalue().rstrip("\n").splitlines()[-1]


@pytest.mark.parametrize(
    ("verbose", "niveis_esperados"),
    [(False, {"WARNING"}), (True, {"WARNING", "INFO"})],
    ids=["padrao", "verbose"],
)
def test_logs_vao_para_o_stderr_no_nivel_pedido_e_o_logger_raiz_e_restaurado(
    verbose: bool, niveis_esperados: set[str]
) -> None:
    raiz = logging.getLogger()
    handlers_antes, nivel_antes = list(raiz.handlers), raiz.level
    fonte = fonte_com({CLINICA_A: lote(unidades_com_acertos(3, 6))})
    extra = ["--verbose"] if verbose else []

    codigo, saida, erro_padrao = executar(fonte, *argumentos(CLINICA_A), *extra)

    assert codigo == 0
    niveis = {json.loads(linha)["level"] for linha in erro_padrao.splitlines()}
    assert niveis == niveis_esperados
    assert '"level"' not in saida
    assert saida.startswith("Avaliação offline do hit@3")
    assert raiz.handlers == handlers_antes
    assert raiz.level == nivel_antes


@pytest.mark.parametrize("fonte_cai", [False, True], ids=["relatorio_completo", "avaliacao_parou"])
def test_nem_unit_id_nem_values_saem_no_stdout_ou_no_stderr_mesmo_com_verbose(
    fonte_cai: bool,
) -> None:
    unit_ids = [f"unidade-rastreavel-{posicao}" for posicao in range(30)]
    unidades = [unidade([SEQ[0]], unit_id=unit_id, dias_desde=17.25) for unit_id in unit_ids]
    erro = FeatureStoreUnavailableError("Feature store indisponível.") if fonte_cai else None
    fonte = fonte_com({CLINICA_A: lote(unidades)}, erro_sequencias=erro)

    codigo, saida, erro_padrao = executar(fonte, *argumentos(CLINICA_A), "--verbose")

    assert codigo == (1 if fonte_cai else 0)
    for proibido in [*unit_ids, "17.25", "days_since_last", "count_lifetime"]:
        assert proibido not in saida
        assert proibido not in erro_padrao


def test_execucao_como_modulo_com_argumento_invalido_sai_com_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["app.evaluation", "--feature-date", "20260418"])

    with pytest.raises(SystemExit) as saida:
        runpy.run_module("app.evaluation", run_name="__main__")

    assert saida.value.code == 2
    assert "--tenant-id" in capsys.readouterr().err


class FonteQueLimitaASequenciaUmaVez:
    """Repassa tudo à fonte falsa, mas a primeira busca de sequências responde 429."""

    def __init__(self, fonte: FonteDeAvaliacaoFalsa, retry_after_seconds: int) -> None:
        self._fonte = fonte
        self._retry_after_seconds = retry_after_seconds
        self.limitou = False

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        return await self._fonte.fetch_evaluation_units(
            tenant_id=tenant_id, feature_date=feature_date
        )

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        return await self._fonte.fetch_snapshot(
            tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
        )

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        return await self._fonte.fetch_age_band_propensity(
            tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
        )

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        if not self.limitou:
            self.limitou = True
            raise FeatureStoreRateLimitedError(retry_after_seconds=self._retry_after_seconds)
        return await self._fonte.fetch_procedure_sequences(
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )


def test_429_no_meio_da_execucao_espera_avisa_sem_pii_e_gera_o_mesmo_relatorio() -> None:
    unit_ids = [f"unidade-rastreavel-{posicao}" for posicao in range(30)]

    def nova_fonte() -> FonteDeAvaliacaoFalsa:
        unidades = [unidade([SEQ[0]], unit_id=unit_id, dias_desde=17.25) for unit_id in unit_ids]
        return fonte_com(
            {
                CLINICA_A: lote(unidades),
                CLINICA_B: lote(unidades_com_acertos(3, 6), tenant_id=CLINICA_B),
            }
        )

    argv = argumentos(CLINICA_A, CLINICA_B)
    limitada = FonteQueLimitaASequenciaUmaVez(nova_fonte(), retry_after_seconds=11)
    sono = SonoFalso()

    _, esperado, _ = executar(nova_fonte(), *argv)
    codigo, relatorio, erro_padrao = executar(limitada, *argv, sono=sono)

    assert codigo == 0
    assert limitada.limitou
    assert relatorio == esperado
    assert sono.esperas == [11]
    avisos = [json.loads(linha) for linha in erro_padrao.splitlines()]
    aviso = next(registro for registro in avisos if "1 de 5" in registro["message"])
    assert aviso["level"] == "WARNING"
    assert aviso["tenant_id"] == CLINICA_A
    for proibido in [*unit_ids, "17.25", "days_since_last", "count_lifetime"]:
        assert proibido not in erro_padrao


@pytest.mark.parametrize(
    ("argv_extra", "retry_after", "novas_tentativas", "redacao"),
    [
        ([], None, 5, "depois de 5 novas tentativas da mesma chamada"),
        (["--rate-limit-retries", "0"], 301, 0, "desligadas por --rate-limit-retries 0"),
        (["--rate-limit-retries", "1"], None, 1, "depois de 1 nova tentativa da mesma chamada"),
        (["--rate-limit-retries", "2"], None, 2, "depois de 2 novas tentativas da mesma chamada"),
    ],
    ids=["padrao", "desligado_com_retry_after_acima_do_teto", "uma", "duas"],
)
def test_429_persistente_sai_com_1_sem_relatorio_e_com_mensagem_de_limite_de_taxa(
    argv_extra: list[str], retry_after: int | None, novas_tentativas: int, redacao: str
) -> None:
    fonte = fonte_com(
        {}, erro_unidades=FeatureStoreRateLimitedError(retry_after_seconds=retry_after)
    )
    sono = SonoFalso()

    codigo, saida, erro_padrao = executar(fonte, *argumentos(CLINICA_A), *argv_extra, sono=sono)

    assert codigo == 1
    assert saida == ""
    assert "Traceback" not in erro_padrao
    assert len(fonte.chamadas_unidades) == 1 + novas_tentativas
    assert sono.esperas == [60] * novas_tentativas
    ultima = erro_padrao.rstrip("\n").splitlines()[-1]
    assert CLINICA_A in ultima
    assert "429" in ultima
    assert "limite" in ultima
    assert redacao in ultima


def test_retry_after_acima_do_teto_sai_com_1_sem_esperar_e_com_a_mensagem_do_teto() -> None:
    fonte = fonte_com({}, erro_unidades=FeatureStoreRateLimitedError(retry_after_seconds=301))
    sono = SonoFalso()

    codigo, saida, erro_padrao = executar(fonte, *argumentos(CLINICA_A), sono=sono)

    assert codigo == 1
    assert saida == ""
    assert "Traceback" not in erro_padrao
    assert sono.esperas == []
    assert len(fonte.chamadas_unidades) == 1
    ultima = erro_padrao.rstrip("\n").splitlines()[-1]
    assert CLINICA_A in ultima
    assert "teto de 300 s" in ultima


def test_ajuda_imprime_o_uso_so_na_saida_padrao() -> None:
    fonte = fonte_com({CLINICA_A: lote(unidades_com_acertos(3, 6))})

    codigo, saida, erro = executar(fonte, "--help")

    assert codigo == 0
    assert saida.startswith("usage: python -m app.evaluation")
    assert "--feature-date AAAA-MM-DD" in saida
    assert erro == ""


def test_argumento_invalido_traz_a_mensagem_do_argparse_so_no_erro() -> None:
    fonte = fonte_com({CLINICA_A: lote(unidades_com_acertos(3, 6))})

    codigo, saida, erro = executar(fonte, "--feature-date", "20260418", "--tenant-id", CLINICA_A)

    assert codigo == 2
    assert saida == ""
    assert erro.startswith("usage: python -m app.evaluation")
    assert (
        "python -m app.evaluation: error: argument --feature-date: "
        "data fora do formato AAAA-MM-DD: '20260418'"
    ) in erro
