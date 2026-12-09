"""Gera dados/app_mobile.html: uma prévia do app para celular, num único arquivo HTML (sem servidor, sem rede).

Uso:  python gerar_mobile.py            -> dados/app_mobile.html (arquivo único)
      python gerar_mobile.py --site docs  -> site instalável (PWA) para publicar no GitHub Pages
É um retrato dos dados do banco no momento da geração: atualize os dados no app e gere de novo.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import consistencia
import cvm
import db
import gerar_resumos
import holder
import regras
import resumo

AQUI = Path(__file__).parent
SAIDA = AQUI / "dados" / "app_mobile.html"
MODELO = AQUI / "mobile" / "template.html"


def num(v, casas: int = 2):
    """float -> número JSON (NaN/None -> null)."""
    if v is None:
        return None
    try:
        if math.isnan(v) or math.isinf(v):
            return None
    except TypeError:
        return None
    return round(float(v), casas)


def historico(ticker: str):
    cd = db.cd_cvm_do_ticker(ticker)
    h = db.ler_historico(cd) if cd else None
    return cvm.indicadores_anuais(h) if h is not None and not h.empty else None


def empacotar_historico(h) -> dict:
    lucro = h["lucro_ctrl"].fillna(h["lucro"])
    return {
        "a": [int(a) for a in h["ano"]],
        "r": [num(v / 1e9) for v in h["receita"]],        # R$ bi
        "l": [num(v / 1e9) for v in lucro],                # R$ bi
        "roe": [num(v, 1) for v in h["roe"]],
        "ml": [num(v, 1) for v in h["mrg_liq"]],
        "dl": [num(v) for v in h["div_liq_pl"]],
        "eb": [num(v / 1e9) if v == v else None for v in h["ebitda"]],        # EBITDA, R$ bi
        "de": [num(v) for v in h["div_liq_ebitda"]],
        "fc": [num(v / 1e9) if v == v else None for v in h["fco"]],           # caixa das operações
        "fl": [num(v / 1e9) if v == v else None for v in h["fcl"]],           # caixa livre
        "dv": [num(v / 1e9) if v == v else None for v in h["dividendos"]],    # dividendos+JCP pagos
        "po": [num(v, 0) for v in h["payout"]],
        "rf": [num(v, 1) for v in h["rf_ebitda"]],        # juros / EBITDA (%)
        "cf": [num(v, 0) for v in h["capex_fco"]],        # CAPEX / caixa operacional (%)
        "me": [num(v, 1) for v in h["mrg_ebit"]],
        "ri": [num(v, 1) for v in h["roic"]],
    }


DIAS_PROVENTOS = 400  # um ano de proventos (para somar o último ano) + os anunciados


def montar_novidades(tickers: list[str]) -> dict[str, dict]:
    """{ticker: {"pv": [[data_com, valor, tipo, pagamento]], "ev": [[data, cat, assunto, protocolo, seq, versao]]}}."""
    out: dict[str, dict] = {t: {} for t in tickers}
    desde = (date.today() - timedelta(days=DIAS_PROVENTOS)).isoformat()
    for t, g in db.ler_proventos(desde).groupby("ticker"):
        if t in out:
            out[t]["pv"] = [[c, round(float(v), 6), tp, p] for c, v, tp, p in
                            zip(g["data_com"], g["valor"], g["tipo"], g["pagamento"])][::-1]
    com = db.ler_comunicados()
    por_cd: dict[int, list[str]] = {}
    for t, cd in db.mapa_tickers().items():
        if t in out and cd:
            por_cd.setdefault(int(cd), []).append(t)
    for cd, g in com.groupby("cd_cvm"):
        lst = []
        for d, cat, a, link in zip(g["data"], g["cat"], g["assunto"], g["link"]):
            m = re.search(r"numProtocolo=(\d+)&numSequencia=(\d+)&numVersao=(\d+)", link or "")
            lst.append([d, cat, a] + ([int(x) for x in m.groups()] if m else []))
        for t in por_cd.get(int(cd), []):
            out[t]["ev"] = lst[::-1]
    return out


def montar_dados() -> dict:
    df = regras.preparar(db.ler_tudo())
    if df.empty:
        raise SystemExit("Banco vazio: abra o app e clique em 'Atualizar dados' primeiro.")
    if db.meta_get("historico_em") is None:
        print("Histórico CVM não baixado: baixando agora…")
        db.salvar_historico(cvm.baixar_historico())
    consistencia.completar_codigos_cvm(df["ticker"].tolist())
    n = gerar_resumos.sincronizar()
    if n:
        print(f"{n} resumos de resumos.json copiados para o banco.")
    df = regras.anexar_qualidade(holder.anexar(consistencia.anexar(df)))

    novidades = montar_novidades(df["ticker"].tolist())
    chaves = list(regras.INDICADORES)
    criterios = regras.criterios_socio(df)
    crit_h = holder.criterios(df)
    limites = regras.limite_divida(df)
    acoes = []
    for i, r in df.iterrows():
        h = historico(r["ticker"])
        fortes, fracos = resumo.pontos_dados(df, r, h)
        selo = consistencia.avaliar(h, bool(r["financeira"])) if h is not None else None
        perfil = db.ler_perfil(r["ticker"])
        hd = holder.avaliar(h, bool(r["financeira"])) if h is not None else None
        setor = r["setor"] if isinstance(r["setor"], str) else None
        acoes.append({
            "t": r["ticker"],
            "n": r["empresa"] if isinstance(r["empresa"], str) else r["ticker"],
            "s": setor,
            "ss": r["subsetor"] if isinstance(r["subsetor"], str) else None,
            "tp": r["tipo"] if isinstance(r["tipo"], str) else "",
            "f": bool(r["financeira"]),
            "c": num(r["cotacao"]),
            "vm": num(r["valor_mercado"], 0),
            "lu": num(r["lucro_12m"], 0),
            "re": num(r["receita_12m"], 0),
            "pa": num(r["patrimonio"], 0),
            "ub": r["ult_balanco"] if isinstance(r["ult_balanco"], str) else None,
            "i": {k: num(r[k]) for k in chaves},
            "cs": [bool(x) for x in criterios.loc[i]],
            "fo": fortes,
            "fr": fracos,
            "pc": {k: num(regras.percentil_no_setor(df, setor, k, r[k]), 0) for k in chaves
                   if k != "liq_2m"} if setor else {},
            "h": empacotar_historico(h) if h is not None else None,
            "sl": {"ok": selo["selo_ok"], "n": selo["selo_n"], "al": selo["anos_lucro"], "t": [[n, o, d] for n, o, d in selo["testes"]]}
                  if selo else None,
            "hc": [bool(x) for x in crit_h.loc[i]],
            "lim": num(limites.loc[i], 1),
            "ps": int(r["pos_setor"]) if r["pos_setor"] == r["pos_setor"] else None,       # posição de qualidade no setor
            "ns": int(r["n_setor"]) if r["n_setor"] == r["n_setor"] else None,
            "nq": int(r["nota_setor"]) if r["nota_setor"] == r["nota_setor"] else None,
            "pp": round(float(r["part_setor"]), 1) if r["part_setor"] == r["part_setor"] else None,  # % do lucro do setor
            "tr": int(r["h_tier"]) if r["h_tier"] == r["h_tier"] else None,                  # Tier Holder (estimado)
            "rk": int(r["h_risco"]) if r["h_risco"] == r["h_risco"] else None,
            "tg": bool(r["h_sem_tag"]) if r["h_tier"] == r["h_tier"] else False,             # PN sem tag along
            "tp4": [[n, round(float(v)), d] for n, v, d in holder.partes_tier(r)],
            "pr": r["protecao"] if isinstance(r["protecao"], str) else None,
            "ct": r["controle"] if isinstance(r["controle"], str) else None,
            "te": r["tipo_emp"] if isinstance(r["tipo_emp"], str) else None,
            "al": holder.alertas(r),
            "q": holder.quarentena(r),
            "hl": {"ok": hd["selo_ok"], "n": hd["selo_n"], "t": [[n, o, d] for n, o, d in hd["testes"]],
                   "rf": num(hd["rf_ebitda_5a"], 1), "cr": num(hd["cagr_rec5"], 1), "ce": num(hd["cagr_ebitda5"], 1),
                   "fe": num(hd["fco_ebitda5"], 0), "po": num(hd["payout5"], 0), "cf": num(hd["capex_fco5"], 0),
                   "cx": hd["capex_frase"]} if hd else None,
            "ia": resumo.normalizar(perfil) | {"em": perfil["_gerado_em"][:10]} if perfil else None,
            **novidades.get(r["ticker"], {}),
        })

    setores = sorted(df["setor"].dropna().unique())
    return {
        "gerado_em": db.meta_get("indicadores_em"),
        "novidades_em": db.meta_get("comunicados_em"),
        "ind": [{"k": k, "r": i.rotulo, "g": i.grupo, "t": i.tipo, "m": i.melhor, "p": i.so_positivo, "a": i.ajuda}
                for k, i in regras.INDICADORES.items()],
        "criterios": list(criterios.columns),
        "criterios_hist": [{"n": n, "d": d} for n, d in consistencia.CRITERIOS],
        "criterios_holder": list(crit_h.columns),
        "criterios_holder_hist": [{"n": n, "d": d} for n, d in holder.CRITERIOS],
        "tipos": holder.TIPOS,
        "tier_cortes": list(holder.TIER_CORTES),
        "controles": holder.CONTROLES,
        "med": {s: {k: num(regras.mediana_setor(df, s, k)) for k in chaves} for s in setores},
        "acoes": acoes,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--site", metavar="PASTA", help="gera um site instalável (PWA): index.html + manifest + service worker + ícones")
    args = ap.parse_args()

    dados = montar_dados()
    # "</" dentro de <script> fecharia a tag antes da hora
    js = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = MODELO.read_text(encoding="utf-8").replace("/*__DADOS__*/null", js)
    if args.site:
        pasta = Path(args.site)
        pasta.mkdir(parents=True, exist_ok=True)
        for f in (AQUI / "mobile" / "pwa").iterdir():
            shutil.copy(f, pasta / f.name)
        saida = pasta / "index.html"
    else:
        SAIDA.parent.mkdir(exist_ok=True)
        saida = SAIDA
    saida.write_text(html, encoding="utf-8")
    print(f"{len(dados['acoes'])} ações -> {saida} ({saida.stat().st_size / 1024:.0f} KB)")
    if msg := gerar_resumos.aviso():
        print(msg)


if __name__ == "__main__":
    main()
