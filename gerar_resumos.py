"""Resumos de negócio escritos pelo Claude Code (sem API key): lista o que falta e grava o que foi escrito.

Uso:  python gerar_resumos.py --pendentes [--limite N]   # JSON com as ações que precisam de resumo e os dados para escrevê-lo
      python gerar_resumos.py --salvar lote.json        # valida e grava no banco (perfil_ia) e em resumos.json
      python gerar_resumos.py --aviso                   # só imprime o aviso de pendentes/vencidos (não falha)

Fluxo: rode --pendentes, escreva os perfis no formato de resumo.SCHEMA em lotes, salve cada lote com --salvar e,
no fim, rode `python gerar_mobile.py --site docs`. --pendentes só lista o que falta, então dá para retomar.
O banco (dados/) não é versionado: resumos.json é a fonte que persiste entre sessões.

Formato de lote.json:  {"BBDC3": {"o_que_faz": "...", "onde_atua": "...", ...}, "WEGE3": {...}}
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import consistencia
import db
import regras
import resumo

# Ações que quero acompanhar mesmo fora dos filtros (podem estar favoritadas só no celular).
TICKERS_EXTRAS = ["BBDC3"]
DIAS_VALIDADE_RESUMO = 90  # ciclo trimestral de balanços
SELO_MIN = 4               # selo de consistência mínimo para entrar no público-alvo
MODELO = "claude-opus-5-5"
ARQUIVO = Path(__file__).parent / "resumos.json"


# ------------------------------------------------------------------ resumos.json <-> banco
def ler_json(arquivo: Path = ARQUIVO) -> dict:
    return json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}


def gravar_json(dados: dict, arquivo: Path = ARQUIVO) -> None:
    arquivo.write_text(json.dumps(dict(sorted(dados.items())), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def importar_json(arquivo: Path = ARQUIVO) -> int:
    """Carrega resumos.json no banco, quando o do arquivo for mais novo (ou o banco não tiver). Devolve quantos."""
    dados = ler_json(arquivo)
    if not dados:
        return 0
    no_banco = db.ler_perfis()
    n = 0
    for t, item in dados.items():
        atual = no_banco.get(t)
        if atual is None or (atual["_gerado_em"] or "") < item["gerado_em"]:
            db.salvar_perfil(t, item["perfil"], item.get("modelo") or MODELO, item["gerado_em"])
            n += 1
    return n


# ------------------------------------------------------------------ quem precisa de resumo
def carregar_df() -> pd.DataFrame:
    df = regras.preparar(db.ler_tudo())
    return consistencia.anexar(df) if not df.empty else df


def publico_alvo(df: pd.DataFrame, favoritas: list[str] | None = None) -> list[str]:
    """Filtro Sócio (padrão) ∪ selo >= 4 ∪ favoritas ∪ TICKERS_EXTRAS, sem repetir, nessa ordem."""
    socio = df.loc[regras.passa_filtro_socio(df), "ticker"].tolist()
    selo = df.loc[df["selo_ok"] >= SELO_MIN, "ticker"].tolist() if "selo_ok" in df else []
    if favoritas is None:
        favoritas = db.ler_favoritas()["ticker"].tolist()
    existentes = set(df["ticker"])
    extras = [t for t in favoritas + TICKERS_EXTRAS if t in existentes]
    return list(dict.fromkeys(socio + selo + extras))


def vencido(perfil: dict | None, hoje: datetime | None = None) -> bool:
    """Sem perfil, sem os campos novos ou mais velho que DIAS_VALIDADE_RESUMO."""
    if not resumo.perfil_completo(perfil):
        return True
    hoje = hoje or datetime.now()
    try:
        return hoje - datetime.fromisoformat(perfil["_gerado_em"]) > timedelta(days=DIAS_VALIDADE_RESUMO)
    except (KeyError, TypeError, ValueError):
        return True


def pendentes(df: pd.DataFrame, favoritas: list[str] | None = None) -> list[str]:
    perfis = db.ler_perfis()
    return [t for t in publico_alvo(df, favoritas) if vencido(perfis.get(t))]


def dados_para_resumo(df: pd.DataFrame, t: str) -> dict:
    r = df.loc[df["ticker"] == t].iloc[0]
    txt = lambda v: v if isinstance(v, str) else None  # noqa: E731
    selo = r.get("selo_ok")
    return {
        "ticker": t,
        "empresa": txt(r.get("empresa")),
        "tipo": txt(r.get("tipo")),
        "setor": txt(r.get("setor")),
        "subsetor": txt(r.get("subsetor")),
        "financeira": bool(r["financeira"]),
        "selo_consistencia": None if selo is None or pd.isna(selo) else f"{int(selo)} de {int(r['selo_n'])}",
        "anos_com_lucro": None if pd.isna(r.get("anos_lucro")) else f"{int(r['anos_lucro'])} de {int(r['anos_hist'])}",
        "indicadores": resumo.contexto_setor(df, r),
    }


def contar_pendentes() -> int:
    """Importa resumos.json e conta os pendentes/vencidos. Banco vazio = 0."""
    importar_json()
    df = carregar_df()
    return 0 if df.empty else len(pendentes(df))


def aviso() -> None:
    try:
        n = contar_pendentes()
    except Exception as e:  # noqa: BLE001 — aviso nunca bloqueia a atualização/publicação
        print(f"(não foi possível contar os resumos pendentes: {e})")
        return
    if n:
        print(f"⚠ {n} resumos pendentes ou vencidos. Peça ao Claude Code para gerar os resumos.")


# ------------------------------------------------------------------ salvar lote
def salvar(lote: dict, arquivo: Path = ARQUIVO) -> list[str]:
    """Valida (resumo.normalizar), grava no banco e em resumos.json. Devolve os tickers salvos."""
    if not isinstance(lote, dict) or not lote:
        raise ValueError("O lote deve ser um objeto JSON {ticker: perfil}.")
    erros, ok = [], {}
    for t, bruto in lote.items():
        if not isinstance(bruto, dict):
            erros.append(f"{t}: perfil não é um objeto")
            continue
        faltam = [k for k in resumo.CAMPOS if k not in bruto]
        if faltam:
            erros.append(f"{t}: faltam campos {faltam}")
            continue
        p = resumo.normalizar(bruto)
        if not p["o_que_faz"]:
            erros.append(f"{t}: 'o_que_faz' vazio")
            continue
        ok[t.strip().upper()] = p
    if erros:
        raise ValueError("Lote inválido, nada foi salvo:\n  " + "\n  ".join(erros))
    dados = ler_json(arquivo)
    for t, p in ok.items():
        em = db.agora()
        db.salvar_perfil(t, p, MODELO, em)
        dados[t] = {"perfil": p, "gerado_em": em, "modelo": MODELO}
    gravar_json(dados, arquivo)
    return list(ok)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--pendentes", action="store_true", help="lista em JSON as ações que precisam de resumo")
    g.add_argument("--salvar", metavar="ARQUIVO", help="grava um lote {ticker: perfil}")
    g.add_argument("--aviso", action="store_true", help="imprime o aviso de pendentes (para atualizar/publicar)")
    ap.add_argument("--limite", type=int, help="com --pendentes: mostra só os N primeiros (lotes)")
    args = ap.parse_args()

    if args.aviso:
        aviso()
        return
    if args.salvar:
        try:
            salvos = salvar(json.loads(Path(args.salvar).read_text(encoding="utf-8")))
        except (ValueError, json.JSONDecodeError) as e:
            raise SystemExit(str(e))
        print(f"{len(salvos)} resumos salvos: {', '.join(salvos)}")
        return

    importar_json()
    df = carregar_df()
    if df.empty:
        raise SystemExit("Banco vazio: rode `python atualizar.py` primeiro.")
    lista = pendentes(df)
    sel = lista[:args.limite] if args.limite else lista
    print(json.dumps({"total_pendentes": len(lista), "acoes": [dados_para_resumo(df, t) for t in sel]},
                     ensure_ascii=False, indent=1))
    print(f"{len(lista)} pendentes; mostrando {len(sel)}.", file=sys.stderr)


if __name__ == "__main__":
    main()
