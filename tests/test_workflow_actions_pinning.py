import re
from pathlib import Path
from typing import Any

import pytest
import yaml  # type: ignore[import-untyped]

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
LINHA_DE_USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)(?P<resto>.*)$")
REF_FIXADA_POR_SHA = re.compile(r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
COMENTARIO_DE_VERSAO = re.compile(r"^\s+#\s*v(?P<maior>\d+)(?:\.\d+\.\d+)?\s*$")

VERSOES_MAIORES_POR_WORKFLOW = {
    "ci.yml": {
        ("actions/checkout", "4"),
        ("actions/setup-python", "5"),
        ("actions/upload-artifact", "4"),
        ("actions/download-artifact", "4"),
        ("SonarSource/sonarqube-scan-action", "8"),
    },
    "deploy.yml": {
        ("actions/checkout", "4"),
        ("docker/setup-buildx-action", "3"),
        ("docker/login-action", "3"),
        ("docker/build-push-action", "6"),
    },
}


def _uses_do_yaml(no: Any) -> list[str]:
    if isinstance(no, dict):
        proprios = [no["uses"]] if isinstance(no.get("uses"), str) else []
        return proprios + [u for valor in no.values() for u in _uses_do_yaml(valor)]
    if isinstance(no, list):
        return [u for item in no for u in _uses_do_yaml(item)]
    return []


def _linhas_de_uses(workflow: str) -> list[re.Match[str]]:
    texto = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    achados = [LINHA_DE_USES.match(linha) for linha in texto.splitlines()]
    linhas = [a for a in achados if a is not None]
    assert sorted(a["ref"] for a in linhas) == sorted(_uses_do_yaml(yaml.safe_load(texto)))
    return linhas


@pytest.mark.parametrize("workflow", sorted(VERSOES_MAIORES_POR_WORKFLOW))
def test_toda_action_aponta_para_o_sha_completo_do_commit_com_a_tag_em_comentario_na_mesma_linha(
    workflow: str,
) -> None:
    linhas = _linhas_de_uses(workflow)

    assert [a["ref"] for a in linhas if not REF_FIXADA_POR_SHA.match(a["ref"])] == []
    assert [a[0] for a in linhas if not COMENTARIO_DE_VERSAO.match(a["resto"])] == []


@pytest.mark.parametrize("workflow", sorted(VERSOES_MAIORES_POR_WORKFLOW))
def test_o_sha_fixado_de_cada_action_e_da_mesma_versao_maior_de_antes(workflow: str) -> None:
    versoes = set()
    for linha in _linhas_de_uses(workflow):
        comentario = COMENTARIO_DE_VERSAO.match(linha["resto"])
        versoes.add((linha["ref"].split("@")[0], comentario["maior"] if comentario else None))

    assert versoes == VERSOES_MAIORES_POR_WORKFLOW[workflow]
