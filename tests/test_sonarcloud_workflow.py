import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

RAIZ = Path(__file__).resolve().parent.parent
CI = RAIZ / ".github" / "workflows" / "ci.yml"
PROPRIEDADES_DO_SONAR = RAIZ / "sonar-project.properties"
TOKEN_DO_SONAR = "${{ secrets.SONAR_TOKEN }}"  # noqa: S105
GATILHO_DO_BACKEND = (
    "github.event_name == 'pull_request' && github.event.pull_request.draft != true"
    ' && contains(fromJSON(\'["main", "develop"]\'), github.base_ref)'
)


def _propriedades() -> dict[str, str]:
    linhas = PROPRIEDADES_DO_SONAR.read_text(encoding="utf-8").splitlines()
    pares = [linha.split("=", 1) for linha in linhas if "=" in linha and not linha.startswith("#")]
    return {chave.strip(): valor.strip() for chave, valor in pares}


@pytest.fixture(scope="module")
def jobs() -> dict[str, Any]:
    workflow: dict[str, Any] = yaml.safe_load(CI.read_text(encoding="utf-8"))
    todos: dict[str, Any] = workflow["jobs"]
    return todos


def _sonarcloud(jobs: dict[str, Any]) -> dict[str, Any]:
    assert "sonarcloud" in jobs, sorted(jobs)
    job: dict[str, Any] = jobs["sonarcloud"]
    return job


def _passo_que_usa(passos: list[dict[str, Any]], acao: str) -> dict[str, Any]:
    encontrados = [p for p in passos if p.get("uses", "").startswith(acao)]
    assert len(encontrados) == 1, acao
    return encontrados[0]


def test_sonar_project_properties_aponta_o_projeto_do_ml_com_cobertura_python_e_espera_o_quality_gate() -> (  # noqa: E501
    None
):
    assert PROPRIEDADES_DO_SONAR.is_file()
    propriedades = _propriedades()

    assert propriedades["sonar.organization"] == "gabhenkar"
    assert propriedades["sonar.projectKey"] == "GabrielKaring_luxclin-ml-service"
    assert propriedades["sonar.sources"] == "app"
    assert propriedades["sonar.tests"] == "tests"
    assert propriedades["sonar.python.coverage.reportPaths"] == "coverage.xml"
    assert propriedades["sonar.qualitygate.wait"] == "true"
    assert [c for c in propriedades if c in {"sonar.token", "sonar.login", "sonar.password"}] == []


def test_job_de_qualidade_gera_o_coverage_xml_sem_afrouxar_o_piso_de_85_e_o_publica_como_artifact(
    jobs: dict[str, Any],
) -> None:
    passos: list[dict[str, Any]] = jobs["qualidade"]["steps"]
    testes = [p for p in passos if "pytest" in p.get("run", "")]
    assert len(testes) == 1
    comando = testes[0]["run"]
    relatorio_xml = re.search(r"--cov-report[= ]xml(?::(\S+))?", comando)
    piso = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["coverage"]

    assert "--cov" in comando.split()
    assert relatorio_xml is not None, comando
    assert relatorio_xml.group(1) in {None, "coverage.xml"}
    assert "--cov-fail-under" not in comando
    assert piso["report"]["fail_under"] == 85
    upload = _passo_que_usa(passos, "actions/upload-artifact")
    download = _passo_que_usa(_sonarcloud(jobs)["steps"], "actions/download-artifact")
    assert passos.index(upload) > passos.index(testes[0])
    assert upload["with"]["path"] == "coverage.xml"
    assert download["with"]["name"] == upload["with"]["name"]
    assert download["with"].get("path", ".") in {".", "./"}


def test_job_sonarcloud_roda_depois_da_qualidade_com_historico_completo_e_baixa_a_cobertura_antes_do_scan(  # noqa: E501
    jobs: dict[str, Any],
) -> None:
    sonarcloud = _sonarcloud(jobs)
    passos: list[dict[str, Any]] = sonarcloud["steps"]
    checkout = _passo_que_usa(passos, "actions/checkout")
    download = _passo_que_usa(passos, "actions/download-artifact")
    scan = _passo_que_usa(passos, "SonarSource/sonarqube-scan-action")
    needs = sonarcloud["needs"]

    assert (needs if isinstance(needs, list) else [needs]) == ["qualidade"]
    assert checkout["with"]["fetch-depth"] == 0
    assert passos.index(checkout) < passos.index(download) < passos.index(scan)


def test_scan_usa_a_action_do_sonar_com_o_sonar_token_so_vindo_de_secrets(
    jobs: dict[str, Any],
) -> None:
    scan = _passo_que_usa(_sonarcloud(jobs)["steps"], "SonarSource/sonarqube-scan-action")
    texto_do_ci = CI.read_text(encoding="utf-8")

    assert scan["uses"].split("@")[0] == "SonarSource/sonarqube-scan-action"
    assert scan["env"]["SONAR_TOKEN"] == TOKEN_DO_SONAR
    assert re.findall(r"SONAR_TOKEN:\s*(.+)", texto_do_ci) == [TOKEN_DO_SONAR]


def test_sonarcloud_roda_so_em_pr_que_nao_e_draft_contra_main_ou_develop_como_no_backend(
    jobs: dict[str, Any],
) -> None:
    assert _sonarcloud(jobs)["if"] == GATILHO_DO_BACKEND
