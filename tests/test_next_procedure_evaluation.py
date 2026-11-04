import asyncio
import logging
import math
import uuid
from collections import Counter
from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureDateNotMaterializedError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
)
from app.models.evaluation import (
    ClinicEvaluation,
    ClinicStatus,
    EvaluationUnit,
    EvaluationUnitsSnapshot,
    GateStatus,
)
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition
from app.models.propensity import AgeBandPropensitySnapshot, ProcedureShare
from app.services.next_procedure_evaluation import (
    EvaluationIdentityMismatchError,
    evaluate_clinic,
    evaluate_gate,
)

T = date(2026, 4, 18)
FEATURE_VERSION = "v2"
FAIXA = "25-34"
CLINICA_A = "clinica-a"
CLINICA_B = "clinica-b"
PROC_X = "11111111-1111-1111-1111-111111111111"
PROC_SEM_AGREGADO = "22222222-2222-2222-2222-222222222222"
PROC_LISTA_CURTA = "33333333-3333-3333-3333-333333333333"
SEQ = ["seq-1", "seq-2", "seq-3", "seq-4"]
POP = ["pop-1", "pop-2", "pop-3", "pop-4"]
NENHUM = "procedimento-que-ninguem-sugere"

ChaveSequencia = tuple[str, str, str | None]
ChavePropensao = tuple[str, str | None]


class FonteDeAvaliacaoFalsa:
    """Dublê de `EvaluationSource`: responde por clínica, procedimento e faixa, como a fonte real.

    O `fetch_snapshot` imita a fonte real diante de um `unit_id`: ninguém com esse id existe na
    clínica, então a resposta é a mesma de cliente desconhecido.
    """

    def __init__(
        self,
        *,
        unidades: dict[str, EvaluationUnitsSnapshot] | None = None,
        sequencias: dict[ChaveSequencia, ProcedureSequenceSnapshot] | None = None,
        propensoes: dict[ChavePropensao, AgeBandPropensitySnapshot] | None = None,
        erro_unidades: Exception | None = None,
        erro_sequencias: Exception | None = None,
        erro_propensao: Exception | None = None,
    ) -> None:
        self._unidades = unidades or {}
        self._sequencias = sequencias or {}
        self._propensoes = propensoes or {}
        self._erro_unidades = erro_unidades
        self._erro_sequencias = erro_sequencias
        self._erro_propensao = erro_propensao
        self.chamadas_unidades: list[tuple[str, date]] = []
        self.chamadas_sequencias: list[tuple[str, str, str | None, date | None]] = []
        self.chamadas_propensao: list[tuple[str, str | None, date | None]] = []

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        self.chamadas_unidades.append((tenant_id, feature_date))
        if self._erro_unidades is not None:
            raise self._erro_unidades
        if tenant_id not in self._unidades:
            raise FeatureDateNotMaterializedError("Data de corte não materializada.")
        return self._unidades[tenant_id]

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        raise ClientNotFoundError("Cliente não encontrado.")

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        self.chamadas_sequencias.append((tenant_id, procedure_id, age_band, feature_date))
        if self._erro_sequencias is not None:
            raise self._erro_sequencias
        return self._sequencias.get((tenant_id, procedure_id, age_band))

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        self.chamadas_propensao.append((tenant_id, age_band, feature_date))
        if self._erro_propensao is not None:
            raise self._erro_propensao
        return self._propensoes.get((tenant_id, age_band))


def unidade(
    desfecho: list[str],
    *,
    procedimento: str | None = PROC_X,
    idade: float = 25.0,
    dias_desde: float = 20.0,
    unit_id: str | None = None,
) -> EvaluationUnit:
    values: dict[str, float | None] = {"age_band_years": idade}
    if procedimento is not None:
        values[f"procedure_{procedimento}_days_since_last"] = dias_desde
        values[f"procedure_{procedimento}_count_lifetime"] = 2.0
    return EvaluationUnit(
        unit_id=unit_id or str(uuid.uuid4()),
        history_days=400,
        values=values,
        outcome_procedure_ids=desfecho,
    )


def lote(
    unidades: list[EvaluationUnit],
    *,
    tenant_id: str = CLINICA_A,
    feature_date: date = T,
    suprimido: bool = False,
) -> EvaluationUnitsSnapshot:
    return EvaluationUnitsSnapshot(
        tenant_id=tenant_id,
        feature_date=feature_date,
        feature_version=FEATURE_VERSION,
        horizon_days=180,
        suppressed=suprimido,
        units=unidades,
    )


def sequencia(
    tenant_id: str, procedure_id: str, age_band: str | None, sucessores: list[str]
) -> ProcedureSequenceSnapshot:
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=procedure_id,
        procedure_name="Peeling",
        feature_date=T,
        feature_version=FEATURE_VERSION,
        horizon_days=180,
        cohort_size=50,
        band_size=200,
        next_procedures=[
            ProcedureTransition(
                procedure_id=sucessor,
                procedure_name=sucessor,
                patients_count=45 - 5 * posicao,
                band_count=100,
                days_p25=30.0,
                days_median=60.0,
                days_p75=90.0,
            )
            for posicao, sucessor in enumerate(sucessores)
        ],
    )


def propensao(
    tenant_id: str, age_band: str | None, procedimentos: list[str]
) -> AgeBandPropensitySnapshot:
    return AgeBandPropensitySnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        feature_date=T,
        feature_version=FEATURE_VERSION,
        sample_size=40,
        procedures=[
            ProcedureShare(procedure_id=item, procedure_name=item, share=0.4 - 0.1 * posicao)
            for posicao, item in enumerate(procedimentos)
        ],
    )


def fonte_com(
    unidades: dict[str, EvaluationUnitsSnapshot],
    *,
    erro_unidades: Exception | None = None,
    erro_sequencias: Exception | None = None,
    erro_propensao: Exception | None = None,
) -> FonteDeAvaliacaoFalsa:
    return FonteDeAvaliacaoFalsa(
        unidades=unidades,
        sequencias={
            (CLINICA_A, PROC_X, FAIXA): sequencia(CLINICA_A, PROC_X, FAIXA, SEQ),
            (CLINICA_A, PROC_LISTA_CURTA, FAIXA): sequencia(
                CLINICA_A, PROC_LISTA_CURTA, FAIXA, SEQ[:1]
            ),
            (CLINICA_B, PROC_X, FAIXA): sequencia(
                CLINICA_B, PROC_X, FAIXA, ["b-1", "b-2", "b-3", SEQ[0]]
            ),
        },
        propensoes={
            (CLINICA_A, FAIXA): propensao(CLINICA_A, FAIXA, POP),
            (CLINICA_B, FAIXA): propensao(CLINICA_B, FAIXA, POP),
        },
        erro_unidades=erro_unidades,
        erro_sequencias=erro_sequencias,
        erro_propensao=erro_propensao,
    )


def avaliar(
    fonte: FonteDeAvaliacaoFalsa, tenant_id: str = CLINICA_A, feature_date: date = T
) -> ClinicEvaluation:
    return asyncio.run(evaluate_clinic(fonte, Settings(), tenant_id, feature_date))


def unidades_com_acertos(modelo: int, baseline: int, total: int = 30) -> list[EvaluationUnit]:
    return (
        [unidade([SEQ[0]]) for _ in range(modelo)]
        + [unidade([POP[0]]) for _ in range(baseline)]
        + [unidade([NENHUM]) for _ in range(total - modelo - baseline)]
    )


def clinica_avaliavel(tenant_id: str, razao: float) -> ClinicEvaluation:
    return ClinicEvaluation(
        tenant_id=tenant_id,
        feature_date=T,
        feature_version=FEATURE_VERSION,
        horizon_days=180,
        model_version="m",
        baseline_model_version="b",
        status="avaliavel",
        evaluated_units=30,
        excluded_without_last_procedure=0,
        model_hits=0,
        baseline_hits=0,
        model_hit_rate=0.0,
        baseline_hit_rate=0.0,
        model_low_confidence=0,
        baseline_low_confidence=0,
        ratio=razao,
    )


@pytest.mark.parametrize(
    ("desfecho", "acertos_modelo", "acertos_baseline"),
    [
        ([SEQ[2]], 1, 0),
        ([SEQ[3]], 0, 0),
        ([SEQ[3], SEQ[1]], 1, 0),
        ([POP[2]], 0, 1),
        ([POP[3]], 0, 0),
    ],
    ids=[
        "terceira_sugestao_do_modelo",
        "so_a_quarta_sugestao_do_modelo",
        "dois_procedimentos_no_mesmo_dia_um_no_top3",
        "terceira_do_baseline",
        "so_a_quarta_do_baseline",
    ],
)
def test_acerto_e_algum_procedimento_do_primeiro_dia_entre_os_tres_primeiros_servidos(
    desfecho: list[str], acertos_modelo: int, acertos_baseline: int
) -> None:
    fonte = fonte_com({CLINICA_A: lote([unidade(desfecho)])})

    resultado = avaliar(fonte)

    assert resultado.evaluated_units == 1
    assert resultado.model_hits == acertos_modelo
    assert resultado.baseline_hits == acertos_baseline


def test_denominador_tira_so_quem_nao_tem_ultimo_procedimento_e_mantem_os_servidos_sem_lista() -> (
    None
):
    unidades = [
        unidade([SEQ[0]]),
        unidade([SEQ[0], POP[0]], procedimento=None),
        unidade([SEQ[0], POP[0]], idade=0.0),
        unidade([SEQ[0]], procedimento=PROC_SEM_AGREGADO),
        unidade([SEQ[0]], procedimento=PROC_LISTA_CURTA),
    ]
    fonte = fonte_com({CLINICA_A: lote(unidades)})

    resultado = avaliar(fonte)

    assert resultado.excluded_without_last_procedure == 1
    assert resultado.evaluated_units == 4
    assert resultado.model_hits == 2
    assert resultado.baseline_hits == 0
    assert resultado.model_hit_rate == pytest.approx(2 / 4)


@pytest.mark.parametrize(
    ("validas", "excluidas", "suprimido", "status"),
    [
        (0, 0, False, "sem_unidade"),
        (0, 0, True, "suprimida"),
        (29, 0, False, "sem_avaliacao"),
        (29, 5, False, "sem_avaliacao"),
        (30, 0, False, "avaliavel"),
    ],
    ids=[
        "sem_unidade_nao_suprimida",
        "suprimida",
        "29_no_denominador",
        "29_no_denominador_mais_excluidas",
        "30_no_denominador",
    ],
)
def test_status_da_clinica_segue_o_denominador_e_a_supressao(
    validas: int, excluidas: int, suprimido: bool, status: ClinicStatus
) -> None:
    unidades = [unidade([SEQ[0]]) for _ in range(validas)] + [
        unidade([SEQ[0]], procedimento=None) for _ in range(excluidas)
    ]
    fonte = fonte_com({CLINICA_A: lote(unidades, suprimido=suprimido)})

    resultado = avaliar(fonte)

    assert resultado.status == status
    assert (resultado.ratio is not None) is (status == "avaliavel")


@pytest.mark.parametrize(
    ("acertos_modelo", "acertos_baseline", "razao", "gate", "abaixo_do_baseline"),
    [
        (12, 6, 2.0, "aprovado", False),
        (3, 6, 0.5, "reprovado", True),
        (3, 0, math.inf, "aprovado", False),
        (0, 0, 0.0, "reprovado", True),
    ],
    ids=["modelo_dobra_o_baseline", "modelo_abaixo", "baseline_zerado", "os_dois_zerados"],
)
def test_razao_da_clinica_avaliavel_e_o_lugar_dela_no_gate(
    acertos_modelo: int,
    acertos_baseline: int,
    razao: float,
    gate: GateStatus,
    abaixo_do_baseline: bool,
) -> None:
    fonte = fonte_com({CLINICA_A: lote(unidades_com_acertos(acertos_modelo, acertos_baseline))})

    clinica = avaliar(fonte)
    resultado = evaluate_gate([clinica])

    assert clinica.ratio == razao
    assert resultado.status == gate
    assert (CLINICA_A in resultado.below_threshold) is (gate == "reprovado")
    assert (CLINICA_A in resultado.below_baseline) is abaixo_do_baseline


@pytest.mark.parametrize(
    ("clinicas", "p10"),
    [(10, 1.0), (11, 1.1), (20, 1.1)],
    ids=["n10_e_a_menor", "n11_e_a_segunda_menor", "n20_e_a_segunda_menor"],
)
def test_p10_e_o_nearest_rank_sem_interpolacao(clinicas: int, p10: float) -> None:
    crescentes = [round(1.0 + posicao / 10, 1) for posicao in range(clinicas)]
    razoes = crescentes[1::2] + crescentes[0::2][::-1]

    resultado = evaluate_gate(
        [clinica_avaliavel(f"clinica-{posicao}", razao) for posicao, razao in enumerate(razoes)]
    )

    assert resultado.evaluable_clinics == clinicas
    assert resultado.p10 == p10


@pytest.mark.parametrize(
    ("menor_razao", "status"),
    [(1.3, "aprovado"), (1.2999, "reprovado")],
    ids=["igual_ao_corte", "logo_abaixo_do_corte"],
)
def test_gate_aprova_com_p10_maior_ou_igual_a_1_3(menor_razao: float, status: GateStatus) -> None:
    clinicas = [clinica_avaliavel("clinica-pior", menor_razao)] + [
        clinica_avaliavel(f"clinica-{posicao}", 2.0) for posicao in range(9)
    ]

    resultado = evaluate_gate(clinicas)

    assert resultado.p10 == menor_razao
    assert resultado.status == status
    assert resultado.below_threshold == (["clinica-pior"] if status == "reprovado" else [])
    assert resultado.below_baseline == []


@pytest.mark.parametrize(
    ("com_avaliavel", "status", "p10", "avaliaveis"),
    [(True, "aprovado", 2.0, 1), (False, "nao_avaliado", None, 0)],
    ids=["uma_avaliavel_entre_as_outras", "nenhuma_avaliavel"],
)
def test_gate_ignora_clinicas_sem_avaliacao_suprimidas_e_sem_unidade(
    com_avaliavel: bool, status: GateStatus, p10: float | None, avaliaveis: int
) -> None:
    fonte = fonte_com(
        {
            CLINICA_A: lote(unidades_com_acertos(0, 29, total=29)),
            "clinica-suprimida": lote([], tenant_id="clinica-suprimida", suprimido=True),
            "clinica-vazia": lote([], tenant_id="clinica-vazia"),
        }
    )
    clinicas = [
        avaliar(fonte, tenant) for tenant in (CLINICA_A, "clinica-suprimida", "clinica-vazia")
    ]
    if com_avaliavel:
        clinicas.append(clinica_avaliavel("clinica-boa", 2.0))

    resultado = evaluate_gate(clinicas)

    assert resultado.status == status
    assert resultado.p10 == p10
    assert resultado.evaluable_clinics == avaliaveis
    assert resultado.below_threshold == []
    assert resultado.below_baseline == []


def test_toda_chamada_a_fonte_sai_com_a_data_de_corte() -> None:
    unidades = [
        unidade([SEQ[0]]),
        unidade([SEQ[0]], procedimento=PROC_SEM_AGREGADO),
        unidade([SEQ[0]], idade=70.0),
    ]
    fonte = fonte_com({CLINICA_A: lote(unidades)})

    avaliar(fonte)

    datas = (
        [data for _, data in fonte.chamadas_unidades]
        + [data for *_, data in fonte.chamadas_sequencias]
        + [data for *_, data in fonte.chamadas_propensao]
    )
    assert fonte.chamadas_unidades
    assert fonte.chamadas_sequencias
    assert fonte.chamadas_propensao
    assert set(datas) == {T}


def test_agregado_e_buscado_uma_vez_por_clinica_inclusive_quando_nao_existe() -> None:
    unidades = [unidade([SEQ[0]]) for _ in range(3)] + [
        unidade([SEQ[0]], procedimento=PROC_SEM_AGREGADO) for _ in range(2)
    ]
    fonte = fonte_com({CLINICA_A: lote(unidades)})

    resultado = avaliar(fonte)

    assert Counter(fonte.chamadas_sequencias) == {
        (CLINICA_A, PROC_X, FAIXA, T): 1,
        (CLINICA_A, PROC_SEM_AGREGADO, FAIXA, T): 1,
        (CLINICA_A, PROC_SEM_AGREGADO, None, T): 1,
    }
    assert Counter(fonte.chamadas_propensao) == {(CLINICA_A, FAIXA, T): 1}
    assert resultado.model_hits == 3


def test_clinicas_avaliadas_na_mesma_execucao_nao_compartilham_agregado() -> None:
    fonte = fonte_com(
        {
            CLINICA_A: lote([unidade([SEQ[0]])]),
            CLINICA_B: lote([unidade([SEQ[0]])], tenant_id=CLINICA_B),
        }
    )

    clinica_a = avaliar(fonte, CLINICA_A)
    clinica_b = avaliar(fonte, CLINICA_B)

    assert clinica_a.model_hits == 1
    assert clinica_b.model_hits == 0
    assert (CLINICA_B, PROC_X, FAIXA, T) in fonte.chamadas_sequencias
    assert (CLINICA_B, FAIXA, T) in fonte.chamadas_propensao


@pytest.mark.parametrize(
    ("resposta", "valor_recebido"),
    [
        (lote([unidade([SEQ[0]])], tenant_id="clinica-intrusa-9f3c"), "clinica-intrusa-9f3c"),
        (lote([unidade([SEQ[0]])], feature_date=T - timedelta(days=1)), "2026-04-17"),
    ],
    ids=["tenant_divergente", "feature_date_divergente"],
)
def test_unidades_de_outra_clinica_ou_de_outro_corte_abortam_sem_expor_o_valor_recebido(
    resposta: EvaluationUnitsSnapshot,
    valor_recebido: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fonte = fonte_com({CLINICA_A: resposta})

    with pytest.raises(EvaluationIdentityMismatchError) as erro:
        avaliar(fonte)

    assert valor_recebido not in str(erro.value)
    assert valor_recebido not in caplog.text


@pytest.mark.parametrize(
    ("onde", "erro"),
    [
        ("unidades", FeatureDateNotMaterializedError("Data de corte não materializada.")),
        ("sequencias", FeatureStoreUnavailableError("Fonte indisponível.")),
        ("propensao", FeatureStoreTimeoutError("Fonte não respondeu.")),
    ],
    ids=["data_nao_materializada", "fonte_indisponivel_nas_sequencias", "timeout_na_propensao"],
)
def test_erro_da_fonte_sobe_sem_ser_capturado(onde: str, erro: Exception) -> None:
    fonte = fonte_com({CLINICA_A: lote([unidade([SEQ[0]])])}, **{f"erro_{onde}": erro})

    with pytest.raises(type(erro)) as capturado:
        avaliar(fonte)

    assert capturado.value is erro


def test_resultado_e_log_nao_carregam_unit_id_nem_values_da_unidade(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    unit_ids = [f"unidade-rastreavel-{posicao}" for posicao in range(30)]
    unidades = [unidade([SEQ[0]], unit_id=unit_id, dias_desde=17.25) for unit_id in unit_ids]
    fonte = fonte_com({CLINICA_A: lote(unidades)})

    clinica = avaliar(fonte)
    gate = evaluate_gate([clinica])

    saidas = [clinica.model_dump_json(), gate.model_dump_json(), caplog.text]
    proibidos = [*unit_ids, "17.25", "days_since_last", "count_lifetime", "age_band_years"]
    vazados = [termo for termo in proibidos for saida in saidas if termo in saida]
    assert clinica.status == "avaliavel"
    assert vazados == []


def test_ordem_das_unidades_nao_muda_o_resultado() -> None:
    unidades = (
        unidades_com_acertos(10, 7, total=34)
        + [unidade([SEQ[0]], procedimento=None) for _ in range(3)]
        + [unidade([SEQ[1]], procedimento=PROC_SEM_AGREGADO) for _ in range(4)]
    )
    embaralhadas = unidades[1::2] + unidades[0::2][::-1]

    na_ordem = avaliar(fonte_com({CLINICA_A: lote(unidades)}))
    fora_de_ordem = avaliar(fonte_com({CLINICA_A: lote(embaralhadas)}))

    assert na_ordem == fora_de_ordem
    assert evaluate_gate([na_ordem]) == evaluate_gate([fora_de_ordem])
