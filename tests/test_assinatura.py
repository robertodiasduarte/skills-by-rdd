"""Assinatura das Releases (F54 do SDD Open; a receita é a da F51): atestado antes da Release, notas e texto do aluno.

Uma classe por AT de sdd/features/DEFINE_ASSINATURA_SKILLS_BY_RDD.md, no repositório sdd-open. Roda no CI e antes de cada
Release, sem rede, só com a biblioteca padrão: python3 -B -m unittest discover -s tests
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
WORKFLOW = RAIZ / ".github/workflows/release.yml"
NOTAS = RAIZ / "scripts/notas-assinatura.py"
README = RAIZ / "README.md"
REPO = "robertodiasduarte/skills-by-rdd"
TITULO = "🔏 Conferir a assinatura de uma skill"
ATTEST = "actions/attest-build-provenance@4d101475d8b20a2381f78447822ac1eab6504dd8"
PUBLICA = "softprops/action-gh-release@"


def passos(texto: str) -> list[str]:
    """Os passos do único job, em ordem, sem comentários."""
    linhas = [re.sub(r"\s+#.*$", "", l) for l in texto.splitlines() if not l.lstrip().startswith("#")]
    corpo = "\n".join(linhas).split("    steps:\n", 1)
    return re.split(r"^(?=      - )", corpo[1], flags=re.M)[1:] if len(corpo) == 2 else []


def erros(texto: str) -> list[str]:
    """As violações das regras do AT-001 e do AT-002 (vazia = passa)."""
    err = []
    cabeca = re.sub(r"\s+#.*$", "", texto.split("    steps:\n", 1)[0], flags=re.M)
    for p in ("contents: write", "id-token: write", "attestations: write"):
        if not re.search(r"^      %s$" % p, cabeca, re.M):
            err.append("permissão ausente no job: " + p)
    if "continue-on-error" in cabeca:
        err.append("continue-on-error no job")
    ps = passos(texto)
    i_sums = next((i for i, p in enumerate(ps) if "> SHA256SUMS.txt" in p), None)
    i_att = next((i for i, p in enumerate(ps) if ATTEST in p), None)
    i_pub = next((i for i, p in enumerate(ps) if PUBLICA in p), None)
    if None in (i_sums, i_att, i_pub):
        return err + ["falta o passo do hash, do atestado ou da Release"]
    if not i_sums < i_att < i_pub:
        err.append("ordem diferente de hash, atestado, Release")
    if not re.search(r"^\s*subject-checksums: dist/SHA256SUMS\.txt$", ps[i_att], re.M):
        err.append("o atestado não é sobre o dist/SHA256SUMS.txt")
    meio = "".join(ps[i_att + 1:i_pub])
    if not ("steps.attest.outputs.bundle-path" in meio and 'cp "$BUNDLE" dist/atestado.sigstore.json' in meio
            and re.search(r"^\s*id: attest$", ps[i_att], re.M)):
        err.append("o atestado não é copiado para dist/ antes da Release")
    for arq in ("dist/*.zip", "dist/SHA256SUMS.txt", "dist/atestado.sigstore.json"):
        if not re.search(r"^\s*%s$" % re.escape(arq), ps[i_pub], re.M):
            err.append("a Release não publica " + arq)
    for p in ps[i_att:]:
        if re.search(r"^\s*(- )?(continue-on-error:|if:.*(always|failure|cancelled)\(\))", p, re.M):
            err.append("passo que deixa a Release sair com o atestado falhando")
    return err


class AT001_AtestadoAntesDaRelease(unittest.TestCase):
    def test_workflow(self):
        self.assertEqual(erros(WORKFLOW.read_text(encoding="utf-8")), [])


class AT002_FalhaNoAtestadoNaoPublica(unittest.TestCase):
    """Cada defeito plantado no workflow precisa reprovar: prova que a regra acima avalia alguma coisa."""

    def test_mutantes(self):
        t = WORKFLOW.read_text(encoding="utf-8")
        self.assertEqual(erros(t), [])
        sujeito = "          subject-checksums: dist/SHA256SUMS.txt\n"
        att = re.search(r"^      - name: [^\n]*\n        id: attest\n.*?(?=^      - )", t, re.M | re.S).group(0)
        publica = re.search(r"^        uses: softprops[^\n]*\n", t, re.M).group(0)
        mutantes = {
            "atestado depois da Release": t.replace(att, "") + "\n" + att,
            "sem id-token": t.replace("id-token: write", "id-token: read"),
            "sem attestations": t.replace("attestations: write", "attestations: read"),
            "continue-on-error no atestado": t.replace(sujeito, sujeito + "        continue-on-error: true\n"),
            "if always na Release": t.replace(publica, "        if: always()\n" + publica),
            "Release sem o atestado": t.replace("            dist/atestado.sigstore.json\n", ""),
            "outro sujeito": t.replace(sujeito, "          subject-path: dist/*.txt\n"),
        }
        for nome, m in mutantes.items():
            with self.subTest(nome):
                self.assertNotEqual(m, t, "o mutante não mudou nada")
                self.assertNotEqual(erros(m), [])


class AT003_Notas(unittest.TestCase):
    def roda(self, sums: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "SHA256SUMS.txt"
            arq.write_text(sums, encoding="utf-8")
            r = subprocess.run([sys.executable, str(NOTAS), "--repo", REPO, "--readme", "https://x/#a", str(arq)],
                               capture_output=True, encoding="utf-8", timeout=30)
            return r.returncode, r.stdout

    def test_um_comando_por_skill(self):
        nomes = sorted(p.name + ".zip" for p in (RAIZ / "skills").iterdir() if p.is_dir())
        rc, out = self.roda("".join("%064x  %s\n" % (i, n) for i, n in enumerate(nomes)))
        self.assertEqual(rc, 0)
        self.assertEqual(re.findall(r"^gh attestation verify (\S+) --repo %s --bundle atestado\.sigstore\.json$" % REPO,
                                    out, re.M), nomes)
        for p in ("✓ Verification succeeded!", "Qualquer outra: não use", "virou uma pasta", "recompactado",
                  "Source code", "https://x/#a"):
            self.assertIn(p, out)

    def test_lista_vazia_ou_estranha_reprova(self):
        self.assertEqual(self.roda("")[0], 1)
        self.assertEqual(self.roda("isto não é um hash\n")[0], 1)

    def test_workflow_publica_as_notas_com_o_link_da_secao(self):
        ps = passos(WORKFLOW.read_text(encoding="utf-8"))
        gera = next((p for p in ps if "notas-assinatura.py" in p), "")
        self.assertIn("--repo " + REPO, gera)
        self.assertIn("dist/SHA256SUMS.txt > dist/NOTAS.md", gera)
        # a âncora que o GitHub dá ao título: minúsculas, sem o emoji, espaço vira hífen
        ancora = re.sub(r"[^\w\- ]", "", TITULO.lower()).replace(" ", "-")
        self.assertIn('--readme "https://github.com/%s#%s"' % (REPO, ancora), gera)
        publica = next(p for p in ps if PUBLICA in p)
        self.assertRegex(publica, r"body_path: dist/NOTAS\.md")
        self.assertRegex(publica, r"generate_release_notes: true")


class AT004_TextoDoAluno(unittest.TestCase):
    def secao(self) -> str:
        m = re.search(r"^## %s$.*?(?=^## |\Z)" % re.escape(TITULO), README.read_text(encoding="utf-8"), re.M | re.S)
        self.assertTrue(m, "seção ausente no README")
        return m.group(0)

    def test_pecas_em_ordem(self):
        s = self.secao()
        pecas = ("**O que é.**", "**Por que importa.**", "**Como conferir.**", "brew install gh",
                 "winget install --id GitHub.cli -e", "cd ~/Downloads", "cd $HOME\\Downloads",
                 "✓ Verification succeeded!", "qualquer outra resposta", "Safari", "compactou de novo", "Source code",
                 "shasum -a 256 -c SHA256SUMS.txt", "Não prova quem publicou", "não prova que a skill é segura")
        pos = [s.find(p) for p in pecas]
        self.assertNotIn(-1, pos, [p for p, i in zip(pecas, pos) if i < 0])
        self.assertEqual(pos, sorted(pos))

    def test_comando_usa_uma_skill_que_existe(self):
        m = re.search(r"^\s*gh attestation verify (\S+)\.zip --repo %s --bundle atestado\.sigstore\.json$" % REPO,
                      self.secao(), re.M)
        self.assertTrue(m, "comando ausente")
        self.assertTrue((RAIZ / "skills" / m.group(1) / "SKILL.md").is_file())

    def test_nao_promete_seguranca(self):
        for frase in re.split(r"(?<=[.!?])\s+", self.secao()):
            if re.search(r"\bsegur[ao]s?\b|garant", frase, re.I):
                self.assertRegex(frase, r"\bnão\b", frase)

    def test_secao_antiga_saiu(self):
        self.assertNotIn("Verificar o download", README.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
