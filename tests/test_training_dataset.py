import asyncio
import re
from datetime import date

from app.core.config import Settings, parse_age_bands
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition
from app.models.propensity import AgeBandPropensitySnapshot, ProcedureShare
from app.services import next_procedure_vector
from app.training.dataset import TrainingSet, build_training_set
from tests.test_next_procedure_evaluation import (
    ChavePropensao,
    ChaveSequencia,
    FonteDeAvaliacaoFalsa,
)

T = date(2026, 4, 18)
FEATURE_VERSION = "v3"
CLINICA_A = "clinica-a"
CLINICA_B = "clinica-b"
PROC_A = "1aaaaaaa-0000-4000-8000-000000000001"
PROC_B = "2bbbbbbb-0000-4000-8000-000000000002"
PROC_C = "3ccccccc-0000-4000-8000-000000000003"
PROC_D = "4ddddddd-0000-4000-8000-000000000004"

Propensoes = dict[ChavePropensao, AgeBandPropensitySnapshot]
Sequencias = dict[ChaveSequencia, ProcedureSequenceSnapshot]


def agregado_de(
    tenant_id: str,
    procedure_id: str,
    age_band: str | None,
    pacientes: dict[str, int],
    *,
    feature_date: date = T,
    feature_version: str = FEATURE_VERSION,
) -> ProcedureSequenceSnapshot:
    coorte = max([*pacientes.values(), 1])
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=procedure_id,
        procedure_name="Último procedimento",
        feature_date=feature_date,
        feature_version=feature_version,
        horizon_days=180,
        cohort_size=coorte,
        band_size=coorte,
        next_procedures=[
            ProcedureTransition(
                procedure_id=seguinte,
                procedure_name="Procedimento seguinte",
                patients_count=quantidade,
                band_count=quantidade,
                days_p25=30.0,
                days_median=60.0,
                days_p75=90.0,
            )
            for seguinte, quantidade in pacientes.items()
        ],
    )


def propensao_geral(
    tenant_id: str,
    procedimentos: list[str],
    *,
    feature_date: date = T,
    feature_version: str = FEATURE_VERSION,
) -> AgeBandPropensitySnapshot:
    return AgeBandPropensitySnapshot(
        tenant_id=tenant_id,
        age_band=None,
        feature_date=feature_date,
        feature_version=feature_version,
        sample_size=400,
        procedures=[
            ProcedureShare(procedure_id=item, procedure_name=item, share=0.1)
            for item in procedimentos
        ],
    )


def montar(
    fonte: FonteDeAvaliacaoFalsa,
    *,
    tenant_id: str = CLINICA_A,
    settings: Settings | None = None,
) -> TrainingSet:
    return asyncio.run(
        build_training_set(
            fonte,
            settings if settings is not None else Settings(_env_file=None),
            tenant_id=tenant_id,
            feature_date=T,
        )
    )


def linha(faixa: str, ultimo: str, catalogo: list[str]) -> list[float]:
    return next_procedure_vector.feature_vector(
        age_band=faixa,
        last_procedure_id=ultimo,
        catalog=catalogo,
        age_bands=Settings(_env_file=None).age_bands,
    )


def linhas_pesadas(conjunto: TrainingSet) -> list[tuple[str, float, list[float]]]:
    return sorted(
        (rotulo, float(peso), linha_de_treino)
        for linha_de_treino, rotulo, peso in zip(
            conjunto.rows, conjunto.labels, conjunto.weights, strict=True
        )
    )


def test_cada_transicao_com_pacientes_vira_uma_linha_pesada_por_patients_count() -> None:
    fonte = FonteDeAvaliacaoFalsa(
        propensoes={(CLINICA_A, None): propensao_geral(CLINICA_A, [PROC_A, PROC_B, PROC_C])},
        sequencias={
            (CLINICA_A, PROC_A, "25-34"): agregado_de(
                CLINICA_A, PROC_A, "25-34", {PROC_B: 12, PROC_C: 0, PROC_A: 3}
            ),
            (CLINICA_A, PROC_A, "35-44"): agregado_de(CLINICA_A, PROC_A, "35-44", {PROC_B: 7}),
            (CLINICA_A, PROC_B, "25-34"): agregado_de(CLINICA_A, PROC_B, "25-34", {PROC_D: 5}),
        },
    )

    conjunto = montar(fonte)

    catalogo = [PROC_A, PROC_B, PROC_D]
    assert conjunto.catalog == catalogo
    assert linhas_pesadas(conjunto) == sorted(
        [
            (PROC_B, 12.0, linha("25-34", PROC_A, catalogo)),
            (PROC_A, 3.0, linha("25-34", PROC_A, catalogo)),
            (PROC_B, 7.0, linha("35-44", PROC_A, catalogo)),
            (PROC_D, 5.0, linha("25-34", PROC_B, catalogo)),
        ]
    )
    assert conjunto.feature_date == T
    assert conjunto.feature_version == FEATURE_VERSION


def test_le_os_procedimentos_da_propensao_geral_e_as_sequencias_so_das_faixas_configuradas() -> (
    None
):
    fonte = FonteDeAvaliacaoFalsa(
        propensoes={
            (CLINICA_A, None): propensao_geral(CLINICA_A, [PROC_A, PROC_B]),
            (CLINICA_B, None): propensao_geral(CLINICA_B, [PROC_C]),
        },
        sequencias={
            (CLINICA_A, PROC_A, "18-34"): agregado_de(CLINICA_A, PROC_A, "18-34", {PROC_B: 9}),
            (CLINICA_A, PROC_A, None): agregado_de(CLINICA_A, PROC_A, None, {PROC_C: 90}),
            (CLINICA_B, PROC_C, "18-34"): agregado_de(CLINICA_B, PROC_C, "18-34", {PROC_D: 40}),
        },
    )

    conjunto = montar(
        fonte, settings=Settings(_env_file=None, age_bands=parse_age_bands("18-34,35+"))
    )

    assert fonte.chamadas_propensao == [(CLINICA_A, None, T)]
    assert sorted(fonte.chamadas_sequencias) == sorted(
        (CLINICA_A, procedimento, faixa, T)
        for procedimento in (PROC_A, PROC_B)
        for faixa in ("18-34", "35+")
    )
    assert conjunto.catalog == [PROC_A, PROC_B]
    assert conjunto.labels == [PROC_B]
    assert conjunto.weights == [9]


def test_sha256_canonico_independe_da_ordem_de_leitura_e_muda_quando_uma_contagem_muda() -> None:
    def fonte_de(pacientes_de_a_para_b: int, *, invertida: bool) -> FonteDeAvaliacaoFalsa:
        def ordem(itens: list[str]) -> list[str]:
            return list(reversed(itens)) if invertida else itens

        transicoes = {
            (PROC_A, "25-34"): {PROC_B: pacientes_de_a_para_b, PROC_C: 4, PROC_A: 2},
            (PROC_C, "45-54"): {PROC_A: 6, PROC_B: 1},
        }
        return FonteDeAvaliacaoFalsa(
            propensoes={(CLINICA_A, None): propensao_geral(CLINICA_A, ordem([PROC_A, PROC_C]))},
            sequencias={
                (CLINICA_A, x, faixa): agregado_de(
                    CLINICA_A, x, faixa, {y: pacientes[y] for y in ordem(list(pacientes))}
                )
                for (x, faixa), pacientes in transicoes.items()
            },
        )

    original = montar(fonte_de(12, invertida=False))
    invertido = montar(fonte_de(12, invertida=True))
    com_contagem_trocada = montar(fonte_de(13, invertida=False))

    assert re.fullmatch(r"[0-9a-f]{64}", original.sha256)
    assert invertido.sha256 == original.sha256
    assert linhas_pesadas(invertido) == linhas_pesadas(original)
    assert com_contagem_trocada.sha256 != original.sha256
