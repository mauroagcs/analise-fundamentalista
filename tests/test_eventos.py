import unittest

import pandas as pd

import eventos

HTML = """<table id="resultado"><thead><tr><th>Data</th><th>Valor</th><th>Tipo</th><th>Data de Pagamento</th>
<th>Por quantas ações</th></tr></thead><tbody>
<tr><td>30/11/2026</td><td>0,0182</td><td>JRS CAP PROPRIO</td><td>04/01/2027 </td><td>1</td></tr>
<tr><td>19/11/2026</td><td>0,03</td><td>DIVIDENDO</td><td>30/11/2026</td><td>1</td></tr>
<tr><td>01/01/2020</td><td>5,00</td><td>DIVIDENDO</td><td>-</td><td>100</td></tr>
</tbody></table>"""


class TestProventos(unittest.TestCase):
    def test_parse(self):
        p = eventos.parse_proventos(HTML, "ITUB3")
        self.assertEqual(len(p), 3)
        self.assertEqual(p[0], {"ticker": "ITUB3", "data_com": "2026-11-30", "valor": 0.0182, "tipo": "JCP",
                                "pagamento": "2027-01-04"})
        self.assertEqual(p[1]["tipo"], "Dividendo")
        self.assertAlmostEqual(p[2]["valor"], 0.05)   # valor por lote de 100 vira valor por ação
        self.assertIsNone(p[2]["pagamento"])

    def test_sem_tabela(self):
        self.assertEqual(eventos.parse_proventos("<html></html>", "X"), [])


class TestComunicados(unittest.TestCase):
    def test_classificar(self):
        c = eventos.classificar
        self.assertEqual(c("Fato Relevante", "", "Aquisição de controle"), eventos.FATO)
        self.assertEqual(c("Aviso aos Acionistas", "Outros avisos", "Bonificação em ações"), eventos.EVENTO)
        self.assertEqual(c("Comunicado ao Mercado", "", "Desdobramento de ações"), eventos.EVENTO)
        self.assertEqual(c("Aviso aos Acionistas", "Outros avisos", "Dividendos/JCP"), eventos.AVISO)
        self.assertIsNone(c("Aviso aos Acionistas", "Data prevista para a assembleia", "AGO"))
        self.assertEqual(c("Comunicado ao Mercado", "", "Pagamento de juros sobre capital próprio"), eventos.COMUNICADO)
        self.assertIsNone(c("Comunicado ao Mercado", "", "Apresentação 3T26"))
        self.assertIsNone(c("Assembleia", "", "Ata da AGO"))

    def test_filtrar_mantem_ultima_versao(self):
        link = "https://x/?numProtocolo=10&numSequencia=1&numVersao={}"
        d = pd.DataFrame({"Codigo_CVM": ["1", "1", "1"], "Data_Entrega": ["2026-12-01", "2026-12-02", "2025-01-01"],
                          "Categoria": ["Fato Relevante"] * 3, "Tipo": [None] * 3,
                          "Assunto": ["Venda de ativo", "Venda de ativo", "Antigo"],
                          "Link_Download": [link.format(1), link.format(2), "https://x/?numProtocolo=9"]})
        f = eventos.filtrar_ipe(d, "2026-01-01")
        self.assertEqual(len(f), 1)
        self.assertTrue(f.iloc[0]["link"].endswith("numVersao=2"))


if __name__ == "__main__":
    unittest.main()
