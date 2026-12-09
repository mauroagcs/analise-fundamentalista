"""Novidades das empresas: proventos (Fundamentus) e comunicados à CVM (fatos relevantes, avisos aos acionistas).

- Proventos: fundamentus.com.br/proventos.php (dividendos e JCP com data-com, valor e data de pagamento).
- Comunicados: arquivo aberto IPE da CVM (dados.cvm.gov.br), com link para o documento no site da CVM.
  Bonificação, desdobramento e grupamento são reconhecidos pelo assunto dos avisos e fatos relevantes.
"""
from __future__ import annotations

import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

import pandas as pd
import requests
from bs4 import BeautifulSoup

import fundamentus

URL_IPE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/IPE/DADOS/ipe_cia_aberta_{ano}.zip"
DIAS_COMUNICADOS = 120

# Códigos de categoria usados no app
FATO, AVISO, COMUNICADO, EVENTO = "fr", "av", "cm", "ev"  # EVENTO = bonificação, desdobramento, grupamento

RE_EVENTO = re.compile(r"bonifica|desdobr|grupament|split", re.I)
RE_PROVENTO = re.compile(r"dividend|juros sobre (o )?capital|\bjcp\b|\bjscp\b|provento|rendimento", re.I)
RE_RELEVANTE = re.compile(r"recompra|aquisi[çc]|fus[ãa]o|incorpora|ofert|cis[ãa]o|alienaç|venda d|guidance|"
                          r"rating|privatiz|controle|reestrutura|recupera[çc][ãa]o judicial", re.I)
# Avisos rotineiros que não interessam ao acionista de longo prazo
TIPOS_AVISO_IGNORADOS = {"Data prevista para a assembleia", "Adoção do processo de voto múltiplo",
                         "Solicitação de acionista para o Boletim de Voto", "Adoção do voto a distância",
                         "Comunicado art.133 da Lei nº6.404/76"}

TIPO_PROVENTO = {"DIVIDENDO": "Dividendo", "JRS CAP PROPRIO": "JCP", "JUROS": "Juros", "RENDIMENTO": "Rendimento"}


# ------------------------------------------------------------------ proventos
def _data(txt: str) -> str | None:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", txt or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def parse_proventos(html: str, ticker: str) -> list[dict]:
    """Tabela 'Data | Valor | Tipo | Data de Pagamento | Por quantas ações' de proventos.php."""
    soup = BeautifulSoup(html, "html.parser")
    tab = soup.find("table", id="resultado")
    if tab is None:
        return []
    out = []
    for tr in tab.select("tbody tr"):
        td = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
        if len(td) < 4:
            continue
        com, valor = _data(td[0]), fundamentus._numero(td[1])
        if not com or valor is None:
            continue
        try:
            por = int(float(td[4].replace(".", "").replace(",", "."))) if len(td) > 4 and td[4] else 1
        except ValueError:
            por = 1
        out.append({"ticker": ticker, "data_com": com, "valor": valor / max(por, 1),
                    "tipo": TIPO_PROVENTO.get(td[2].upper().strip(), td[2].title()), "pagamento": _data(td[3])})
    return out


def baixar_proventos(ticker: str) -> list[dict]:
    return parse_proventos(fundamentus._get(f"{fundamentus.BASE}/proventos.php", {"papel": ticker, "tipo": 2}), ticker)


def baixar_proventos_em_lote(tickers: list[str], workers: int = 6) -> tuple[list[dict], list[str]]:
    registros, falhas = [], []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futuros = {pool.submit(baixar_proventos, t): t for t in tickers}
        for f in as_completed(futuros):
            try:
                registros += f.result()
            except fundamentus.ErroFundamentus:
                falhas.append(futuros[f])
    return registros, falhas


# ------------------------------------------------------------------ comunicados à CVM
def _ler_ipe(ano: int) -> pd.DataFrame:
    r = requests.get(URL_IPE.format(ano=ano), timeout=180)
    if r.status_code == 404:
        return pd.DataFrame()
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        return pd.read_csv(zf.open(zf.namelist()[0]), sep=";", encoding="latin-1", dtype=str)


def classificar(categoria: str, tipo: str, assunto: str) -> str | None:
    """Código da categoria no app, ou None para descartar."""
    assunto = assunto or ""
    if RE_EVENTO.search(assunto) and categoria in ("Fato Relevante", "Aviso aos Acionistas", "Comunicado ao Mercado"):
        return EVENTO
    if categoria == "Fato Relevante":
        return FATO
    if categoria == "Aviso aos Acionistas":
        return None if tipo in TIPOS_AVISO_IGNORADOS else AVISO
    if categoria == "Comunicado ao Mercado" and (RE_PROVENTO.search(assunto) or RE_RELEVANTE.search(assunto)):
        return COMUNICADO
    return None


def filtrar_ipe(d: pd.DataFrame, desde: str) -> pd.DataFrame:
    if d.empty:
        return pd.DataFrame(columns=["cd_cvm", "data", "cat", "assunto", "link"])
    d = d[d["Data_Entrega"] >= desde].copy()
    d["cat"] = [classificar(c, t if isinstance(t, str) else "", a if isinstance(a, str) else "")
                for c, t, a in zip(d["Categoria"], d["Tipo"], d["Assunto"])]
    d = d[d["cat"].notna()]
    assunto = d["Assunto"].where(d["Assunto"].notna(), d["Tipo"]).fillna(d["Categoria"])
    out = pd.DataFrame({"cd_cvm": d["Codigo_CVM"].astype(int), "data": d["Data_Entrega"].str[:10], "cat": d["cat"],
                        "assunto": assunto.str.replace(r"\s+", " ", regex=True).str.strip().str[:160],
                        "link": d["Link_Download"]})
    # uma linha por documento: reapresentações (nova versão) mantêm só a última
    out = out.assign(_k=out["link"].str.extract(r"numProtocolo=(\d+)", expand=False))
    return out.sort_values("data").drop_duplicates("_k", keep="last").drop(columns="_k")


def baixar_comunicados(dias: int = DIAS_COMUNICADOS) -> pd.DataFrame:
    hoje = date.today()
    desde = (hoje - timedelta(days=dias)).isoformat()
    anos = sorted({hoje.year, (hoje - timedelta(days=dias)).year})
    return pd.concat([filtrar_ipe(_ler_ipe(a), desde) for a in anos], ignore_index=True)
