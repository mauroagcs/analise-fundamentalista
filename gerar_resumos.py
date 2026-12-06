"""Resumos de negócio feitos pelo Claude Code (sem API paga): lista o que falta e grava o que foi escrito.

Fluxo (a cada trimestre, depois dos resultados: meados de maio, agosto, novembro e fim de fev/março):
  1. python gerar_resumos.py --pendentes > pendentes.json   # ações que precisam de resumo, com os indicadores
  2. O Claude Code lê pendentes.json e escreve os resumos num JSON {ticker: perfil}, no formato de resumo.SCHEMA
  3. python gerar_resumos.py --salvar novos.json              # valida, grava no banco e em resumos.json
  4. ./publicar_site.sh                                       # leva os resumos para o app do celular

resumos.json fica no git: assim os resumos sobrevivem a um banco novo e a outro computador.
Um resumo por empresa (ON, PN e unit usam o mesmo). Quem precisa de resumo: passa no Filtro Sócio, passa no Filtro Holder com selo Holder ≥ 4, selo de consistência ≥ 4, favoritas do
app do computador e TICKERS_EXTRAS. Fica pendente se não tem resumo, se ele tem mais de DIAS_VALIDADE_RESUMO
dias ou se é do formato antigo (sem os campos novos).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import consistencia
import cvm
import db
import holder
import regras
import resumo

AQUI = Path(__file__).parent
RESUMOS_JSON = AQUI / "resumos.json"
DIAS_VALIDADE_RESUMO = 90
TICKERS_EXTRAS = ["BBDC3"]   # favoritas do celular que não passam em nenhum filtro
MODELO = "claude-opus-5-5"   # quem escreve os resumos (Claude Code)


# ------------------------------------------------------------------ resumos.json <-> banco
def ler_json() -> dict:
    if not RESUMOS_JSON.exists():
        return {}
    return json.loads(RESUMOS_JSON.read_text(encoding="utf-8"))


def gravar_json(dados: dict) -> None:
    RESUMOS_JSON.write_text(json.dumps(dict(sorted(dados.items())), ensure_ascii=False, indent=1) + "\n",
                            encoding="utf-8")


def sincronizar() -> int:
    """Copia para o banco os resumos de resumos.json mais novos que os do banco. Devolve quantos copiou."""
    n = 0
    banco = db.ler_perfis()
    for t, item in ler_json().items():
        atual = banco.get(t)
        if atual is None or (atual.get("_gerado_em") or "") < item["data"]:
            db.salvar_perfil(t, resumo.normalizar(item["perfil"]), item.get("modelo", MODELO), item["data"])
            n += 1
    return n


# ------------------------------------------------------------------ quem precisa de resumo
def tabela() -> pd.DataFrame:
    df = regras.preparar(db.ler_tudo())
    if df.empty:
        raise SystemExit("Banco vazio: rode python atualizar.py primeiro.")
    return holder.anexar(consistencia.anexar(df))


def alvos(df: pd.DataFrame) -> pd.DataFrame:
    socio = regras.passa_filtro_socio(df)
    hold = holder.passa(df) & (df["h_selo_ok"] >= 4)
    cons = df["selo_ok"] >= consistencia.SELO_MINIMO
    fav = df["ticker"].isin(db.ler_favoritas()["ticker"]) if not db.ler_favoritas().empty else False
    extra = df["ticker"].isin(TICKERS_EXTRAS)
    return df[socio | hold | cons | fav | extra]


def motivo_pendente(perfil: dict | None) -> str | None:
    if not perfil:
        return "sem resumo"
    if not resumo.completo(perfil):
        return "formato antigo"
    em = perfil.get("_gerado_em")
    if not em or datetime.now() - datetime.fromisoformat(em) > timedelta(days=DIAS_VALIDADE_RESUMO):
        return f"mais de {DIAS_VALIDADE_RESUMO} dias"
    return None


def pendentes(df: pd.DataFrame | None = None) -> list[dict]:
    df = tabela() if df is None else df
    perfis = db.ler_perfis()
    out, vistas = [], set()
    # um resumo por empresa: ON, PN e unit usam o mesmo (o mais líquido aparece primeiro)
    for _, r in alvos(df).sort_values("liq_2m", ascending=False).iterrows():
        if r["ticker"][:4] in vistas:
            continue
        vistas.add(r["ticker"][:4])
        m = motivo_pendente(holder.perfil_da_empresa(r["ticker"], perfis))
        if m:
            out.append((r, m))
    return [ficha(df, r, m) for r, m in out]


def ficha(df: pd.DataFrame, r: pd.Series, motivo: str) -> dict:
    """Tudo o que o Claude Code precisa para escrever o resumo de uma ação."""
    cd = db.cd_cvm_do_ticker(r["ticker"])
    h = db.ler_historico(cd) if cd else pd.DataFrame()
    hist = {}
    if not h.empty:
        h = cvm.indicadores_anuais(h).tail(5)
        for c in ("receita", "ebitda", "lucro", "fco", "resultado_fin"):
            hist[c + "_bi"] = [None if pd.isna(v) else round(v / 1e9, 2) for v in h[c]]
        hist["anos"] = [int(a) for a in h["ano"]]
        hist["rf_ebitda_pct"] = [None if pd.isna(v) else round(v, 1) for v in h["rf_ebitda"]]
    num = lambda v: None if v is None or pd.isna(v) else (round(float(v), 2) if not isinstance(v, str) else v)  # noqa: E731
    return {
        "ticker": r["ticker"], "motivo": motivo, "empresa": r["empresa"], "tipo": r["tipo"],
        "setor": r["setor"], "subsetor": r["subsetor"], "financeira": bool(r["financeira"]),
        "controle_conhecido": r["controle"] if isinstance(r["controle"], str) else None,
        "tipo_empresa": holder.TIPOS.get(r["tipo_emp"]) if isinstance(r["tipo_emp"], str) else None,
        "selo_consistencia": num(r["selo_ok"]),
        "selo_holder": num(r["h_selo_ok"]) if r["h_selo_n"] else None,   # bancos/seguradoras: não se aplica
        "indicadores_vs_setor": resumo.contexto_setor(df, r).split("\n"),
        "historico_5a": hist,
    }


def status() -> tuple[int, int]:
    """(pendentes, total de alvos), sem imprimir nada."""
    df = tabela()
    return len(pendentes(df)), len(alvos(df))


# ------------------------------------------------------------------ gravação
def salvar(caminho: Path) -> list[str]:
    novos = json.loads(Path(caminho).read_text(encoding="utf-8"))
    if isinstance(novos, list):  # aceita também [{"ticker": ..., ...perfil}]
        novos = {x.pop("ticker"): x for x in novos}
    dados, gravados = ler_json(), []
    agora = db.agora()
    for t, bruto in novos.items():
        p = resumo.normalizar(bruto)
        if not p["o_que_faz"]:
            print(f"  {t}: sem 'o_que_faz', ignorado", file=sys.stderr)
            continue
        if not resumo.completo(p):
            print(f"  {t}: aviso — faltam campos novos", file=sys.stderr)
        db.salvar_perfil(t, p, MODELO, agora)
        dados[t] = {"data": agora, "modelo": MODELO, "perfil": p}
        gravados.append(t)
    gravar_json(dados)
    return gravados


def aviso() -> str | None:
    """Frase para atualizar.py e publicar_site.sh (não bloqueia nada)."""
    try:
        sincronizar()
        n, total = status()
    except SystemExit:
        return None
    if not n:
        return None
    return (f"⚠️  {n} de {total} ações-alvo estão sem resumo de negócio ou com resumo vencido "
            f"(> {DIAS_VALIDADE_RESUMO} dias). Peça ao Claude Code: \"rode python gerar_resumos.py --pendentes "
            f"e escreva os resumos\".")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--pendentes", action="store_true", help="lista em JSON as ações que precisam de resumo")
    g.add_argument("--salvar", metavar="ARQUIVO", help="grava os resumos de um JSON {ticker: perfil}")
    g.add_argument("--status", action="store_true", help="só mostra quantos faltam")
    ap.add_argument("--limite", type=int, default=0, help="com --pendentes: no máximo N ações")
    args = ap.parse_args()

    n = sincronizar()
    if n:
        print(f"{n} resumos de resumos.json copiados para o banco.", file=sys.stderr)
    if args.pendentes:
        lista = pendentes()
        if args.limite:
            lista = lista[:args.limite]
        json.dump(lista, sys.stdout, ensure_ascii=False, indent=1)
        print(f"\n{len(lista)} ações pendentes.", file=sys.stderr)
    elif args.salvar:
        g = salvar(Path(args.salvar))
        print(f"{len(g)} resumos gravados: {', '.join(g)}")
    else:
        print(aviso() or "Todos os resumos estão em dia.")


if __name__ == "__main__":
    main()
