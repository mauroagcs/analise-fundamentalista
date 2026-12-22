"""Atualiza o banco local sem interface (para agendar no cron ou no GitHub Actions).

Uso:  python atualizar.py            # só baixa o que está desatualizado
      python atualizar.py --forcar   # baixa tudo de novo
Depois, gere a prévia mobile com:  python gerar_mobile.py [--site PASTA]
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime, timedelta

import consistencia
import cvm
import db
import eventos
import fundamentus
import gerar_resumos

DIAS_DETALHES = 15   # setor, dívida e EBIT mudam a cada trimestre
DIAS_HISTORICO = 35  # balanços anuais da CVM: basta conferir de vez em quando
MIN_ACOES = 200      # abaixo disso o site mudou ou nos bloqueou: melhor falhar do que publicar lixo
MAX_FALHAS = 0.10    # fração tolerada de detalhes que não baixaram


def historico_velho() -> bool:
    em = db.meta_get("historico_em")
    return em is None or datetime.now() - datetime.fromisoformat(em) > timedelta(days=DIAS_HISTORICO)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--forcar", action="store_true", help="ignora a idade dos dados e baixa tudo")
    args = ap.parse_args()

    print("Baixando indicadores (resultado.php)…")
    df = fundamentus.baixar_resultado()
    if len(df) < MIN_ACOES:
        raise SystemExit(f"Só {len(df)} ações no resultado.php (esperado ≥ {MIN_ACOES}): site mudou ou bloqueou.")
    db.salvar_indicadores(df)
    tickers = df["ticker"].tolist()

    pendentes = tickers if args.forcar else db.detalhes_desatualizados(tickers, DIAS_DETALHES)
    if pendentes:
        print(f"Baixando setor e dívida de {len(pendentes)} ações…")
        registros, falhas = fundamentus.baixar_detalhes_em_lote(pendentes)
        if falhas:  # site lento ou limitando acessos: espera e tenta de novo, devagar
            time.sleep(30)
            mais, falhas = fundamentus.baixar_detalhes_em_lote(falhas, workers=2)
            registros += mais
        db.salvar_detalhes(registros)
        if len(falhas) > MAX_FALHAS * len(pendentes):
            # Não aborta: os detalhes antigos continuam no banco e os que faltaram são tentados amanhã.
            print(f"AVISO: {len(falhas)} de {len(pendentes)} detalhes falharam (ex.: {', '.join(falhas[:5])}); "
                  "ficam os dados anteriores.")

    if args.forcar or historico_velho():
        print("Baixando balanços anuais da CVM…")
        db.salvar_historico(cvm.baixar_historico())
    n = consistencia.completar_codigos_cvm(tickers)

    # Novidades: sempre baixa (proventos e comunicados mudam todo dia). Falha aqui não bloqueia o resto.
    print("Baixando proventos e comunicados à CVM…")
    try:
        prov, falhas = eventos.baixar_proventos_em_lote(tickers)
        db.salvar_proventos(prov, [t for t in tickers if t not in falhas])
        db.salvar_comunicados(eventos.baixar_comunicados())
        if falhas:
            print(f"  proventos: {len(falhas)} ações falharam (ex.: {', '.join(falhas[:5])}).")
    except Exception as e:  # noqa: BLE001 - novidades são extra; o resto dos dados já foi salvo
        print(f"  ⚠️ novidades não atualizadas: {e}")
    print(f"Pronto: {len(tickers)} ações; {n} códigos CVM novos.")
    if msg := gerar_resumos.aviso():  # só avisa: não bloqueia a atualização
        print(msg)


if __name__ == "__main__":
    main()
