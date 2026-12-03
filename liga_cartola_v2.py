#!/usr/bin/env python3
"""
Liga Cartola FC - apuração automática dos prêmios:
  - Campeão do 1º turno (rodadas 1-19) e do 2º turno (rodadas 20-38)
  - Maior mitada (maior pontuação numa rodada) de cada turno
  - Melhor do mês
  - Maior patrimônio: top 3 após cada rodada + campeão ao final (após a rodada 38)

Uso:
  pip install requests
  python liga_cartola_v2.py            # coleta o que falta e mostra a apuração
  python liga_cartola_v2.py --refazer  # ignora o cache
  python liga_cartola_v2.py --final    # força a leitura do patrimônio final (rodada 38 encerrada)

PATRIMÔNIO: a API só informa o valor atual. Para acompanhar rodada a rodada, rode o
script UMA VEZ por rodada, com o mercado ABERTO (valores já atualizados). Cada execução
guarda um snapshot em cache_liga_v2.json - faça backup desse arquivo.
"""

import argparse
import csv
import html
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# ----------------------------------------------------------------------
# CONFIGURAÇÃO
# ----------------------------------------------------------------------
PARTICIPANTES = [
    {"apelido": "Lucca Gustavo", "time": "Interino Efetivado FC", "id": 3600719},
    {"apelido": "israel dias", "time": "Amor Maior 1900", "id": 4778899},
    {"apelido": "Wellington SPFC", "time": "Barceelândia FC", "id": 13398153},
    {"apelido": "Anderson França", "time": "Corre e Cansa FC", "id": 48191},
    {"apelido": "Felipe Martins", "time": "União Glicose", "id": 29100410},
    {"apelido": "Binho Santos", "time": "urubu kacador 23", "id": 18466506},
    {"apelido": "Heitor Martini", "time": "ErraTodas F.C", "id": 29353280},
    {"apelido": "Anderson Fasio", "time": "REI DO TINDER FC", "id": 13982040},
    {"apelido": "Rick Basso", "time": "Red Bull São-Carlense", "id": 3135770},
    {"apelido": "Alininha", "time": "RespeitaAsMina", "id": 15411766},
    {"apelido": "Felipe Hassin", "time": "Hassin City", "id": 337183},
    {"apelido": "Felipe Sanches", "time": "PerdendoemBet", "id": 50277885},
    {"apelido": "Daniel Franco", "time": "Mult FISIO FC", "id": 518165},
    {"apelido": "Gero", "time": "Telefone Mudo FC", "id": 2769890},
    {"apelido": "Pureza", "time": "Arohanui", "id": 2345525},
    {"apelido": "Raphael Lima", "time": "Viking Brasileiro", "id": 19506390},
    {"apelido": "Ben Hur", "time": "Te Odeio Sao Paulo", "id": 28632818},
    {"apelido": "Adriano", "time": "Red Hells SC 2", "id": 23323071},
    {"apelido": "Adriano Lazaro", "time": "Red Hells SC", "id": 1250959},
    {"apelido": "Math", "time": "ASSAI SE", "id": 44617024},
    {"apelido": "Jade Macedo", "time": "Real De Ressaca FC", "id": 50987748},
    {"apelido": "Arthur de Pinho", "time": "MVPinho", "id": 29087188},
    {"apelido": "Gutierrez Gabriel", "time": "S E Litrão Gelado", "id": 50986226},
    {"apelido": "Gabriel", "time": "Shark Storm", "id": 44981591},
    {"apelido": "Elielton", "time": "Tomatitos F.C", "id": 13994188},
    {"apelido": "Matheus Gonçalves", "time": "OS PORKO É LOKO S.E.P 1914", "id": 47754453},
    {"apelido": "César", "time": "Macacos do Alambrado", "id": 25871914},
    {"apelido": "MATHEUS DIAS", "time": "NAGUELA 019", "id": 1117067},
    {"apelido": "João Batista", "time": "Tríplice Coroa A.B.", "id": 26531405},
    {"apelido": "Nathalya Oliveira", "time": "Malditão da Barra Funda SE", "id": 49264806},
    {"apelido": "Gabriel Bellini", "time": "gaabellini", "id": 393155},
    {"apelido": "Vitor Cadorin", "time": "VitorcadorinFC", "id": 25657083},
]
# nome exibido em tudo (terminal, CSV, HTML) = "Pessoa - Time"
for _p in PARTICIPANTES:
    _p["pessoa"] = _p["apelido"]
    _p["apelido"] = f'{_p["pessoa"]} - {_p["time"]}'

ANO = 2026  # MUDE a cada temporada (junto com a lista PARTICIPANTES)
TOTAL_RODADAS = 38
FIM_1_TURNO = 19  # 1º turno: 1..19 | 2º turno: 20..38

# Mês de cada rodada. Por padrão usa o mês da data de INÍCIO da rodada (vinda de
# /rodadas). Se a regra da sua liga for diferente, force aqui. Ex.: {7: "2026-05"}
MES_MANUAL = {}

# Meses SEM premiação de "melhor do mês" (número do mês). 12 = dezembro.
MESES_SEM_PREMIO = {1, 6, 7, 12}

BASE = "https://api.cartolafc.globo.com"
SITE = Path("docs")  # pasta publicada pelo GitHub Pages
CACHE = Path(f"cache_liga_{ANO}.json")
SAIDA_CSV = Path(f"ranking_liga_{ANO}.csv")
PAUSA = 0.7
TENTATIVAS = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (liga-cartola-script)"}
# ----------------------------------------------------------------------


def agora():
    """Horário de Brasília (UTC-3) em qualquer máquina, inclusive no GitHub Actions."""
    return datetime.now(timezone(timedelta(hours=-3)))


def mes_premiado(m):
    """False para os meses listados em MESES_SEM_PREMIO (m no formato 'AAAA-MM')."""
    return not (m[5:7].isdigit() and int(m[5:7]) in MESES_SEM_PREMIO)


def get_json(url):
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            if tentativa == TENTATIVAS:
                print(f"  ! falha em {url}: {e}", file=sys.stderr)
                return None
            time.sleep(2 * tentativa)
    return None


def chave(p):
    return str(p.get("id") or p["slug"])


def url_time(p, rodada=None):
    base = f"{BASE}/time/id/{p['id']}" if p.get("id") else f"{BASE}/time/slug/{p['slug']}"
    return f"{base}/{rodada}" if rodada else base


def carregar_cache():
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {"rodadas": {}, "patrimonio": {}}


def salvar_cache(c):
    CACHE.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")


def calendario_meses():
    """rodada -> 'AAAA-MM', pela data de início de cada rodada."""
    meses = {}
    d = get_json(f"{BASE}/rodadas")
    if d:
        for r in d:
            ini = r.get("inicio")
            if ini:
                try:
                    meses[int(r["rodada_id"])] = datetime.strptime(ini[:10], "%Y-%m-%d").strftime("%Y-%m")
                except ValueError:
                    pass
    meses.update(MES_MANUAL)
    return meses


CSS = """:root{--bg:#f6f7f9;--fg:#1c2330;--mut:#667085;--card:#fff;--bd:#e3e6ec;--ac:#1a7f4b}
@media(prefers-color-scheme:dark){:root{--bg:#10141b;--fg:#e8ebf1;--mut:#98a1b3;--card:#181e28;--bd:#2a3342;--ac:#3ecf8e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1000px;margin:auto;padding:16px}a{color:var(--ac)}summary{cursor:pointer;margin-top:10px}h1{font-size:1.5rem;margin:.2em 0}h2{font-size:1.05rem;margin:22px 0 8px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin-top:12px}
.card{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:12px}
.card .t,.up,td small,.v{color:var(--mut);font-size:.8rem}.card .n{font-weight:700;margin-top:4px}.card .p{color:var(--ac);font-weight:700;margin-top:4px}
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:24px 0 4px}
.tabs button,select{font:inherit;padding:8px 16px;border-radius:999px;border:1px solid var(--bd);background:var(--card);color:var(--fg);cursor:pointer}
.tabs button.on{background:var(--ac);border-color:var(--ac);color:#fff;font-weight:600}
.pane{display:none}.pane.on{display:block}
.sc{overflow-x:auto;background:var(--card);border:1px solid var(--bd);border-radius:10px}
table{border-collapse:collapse;width:100%}th,td{padding:7px 10px;text-align:left;border-bottom:1px solid var(--bd);white-space:nowrap}
th{font-size:.78rem;color:var(--mut)}td b,td small{display:block}
.g td:first-child,.g th:first-child{position:sticky;left:0;background:var(--card)}
svg text{fill:var(--fg);font-size:10px}.ln{fill:none;stroke-width:1.6;opacity:.3;cursor:pointer}.tm text{opacity:.45}
.tm.hl .ln{opacity:1;stroke-width:3.5}.tm.hl text{opacity:1;font-weight:700}"""

JS = """const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
$$('.tabs button').forEach(b=>b.onclick=()=>{$$('.tabs button').forEach(x=>x.classList.toggle('on',x===b));$$('.pane').forEach(p=>p.classList.toggle('on',p.id===b.dataset.t))});
$('#mes').onchange=e=>$$('.mes').forEach(m=>m.hidden=m.dataset.m!==e.target.value);
const dst=i=>{$$('.tm').forEach(g=>g.classList.toggle('hl',g.dataset.i===i));$('#dst').value=i};
$('#dst').onchange=e=>dst(e.target.value);
$$('.tm').forEach(g=>g.onclick=()=>dst(g.classList.contains('hl')?'':g.dataset.i));"""


def gerar_html(pontos, info, ultima, meses, series, final):
    e = html.escape
    nomes = list(pontos)
    fmt = lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    quem = lambda a: f"<b>{e(info[a][0])}</b><small>{e(info[a][1])}</small>"
    abrev = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

    def nome_mes(m):
        try:
            return f"{abrev[int(m[5:7]) - 1]}/{m[:4]}"
        except (ValueError, IndexError):
            return m

    def tab(cab, linhas, cls=""):
        th = "".join(f"<th>{c}</th>" for c in cab)
        tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in l) + "</tr>" for l in linhas)
        return f'<div class="sc"><table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'

    soma = lambda a, ri, rf: sum(pontos[a].get(r, 0) for r in range(ri, min(rf, ultima) + 1))
    turnos = [("1º turno", 1, FIM_1_TURNO), ("2º turno", FIM_1_TURNO + 1, TOTAL_RODADAS)]

    # ---- prêmios (cards do topo)
    cards = []
    for nome, ri, rf in turnos:
        if ultima < ri:
            continue
        a = max(nomes, key=lambda x: soma(x, ri, rf))
        cards.append((f"Líder do {nome}" + ("" if ultima >= rf else " (parcial)"), a, fmt(soma(a, ri, rf)) + " pts"))
        m = max((pontos[x].get(r, 0), x, r) for x in nomes for r in range(ri, min(rf, ultima) + 1))
        cards.append((f"Maior mitada do {nome}", m[1], f"{fmt(m[0])} pts · R{m[2]}"))

    # ---- aba Mensal
    por_mes = {}
    for r in range(1, ultima + 1):
        m_r = meses.get(r, "s/ data")
        if mes_premiado(m_r):
            por_mes.setdefault(m_r, []).append(r)
    ordem_meses = sorted(por_mes, reverse=True)
    resumo_mes, detalhes, mes_json = [], [], []
    for k, mes in enumerate(ordem_meses):
        rs = por_mes[mes]
        tot = {a: sum(pontos[a].get(r, 0) for r in rs) for a in nomes}
        ordem = sorted(nomes, key=lambda a: tot[a], reverse=True)
        resumo_mes.append([nome_mes(mes), f"R{rs[0]}-{rs[-1]}", quem(ordem[0]), fmt(tot[ordem[0]])])
        mes_json.append({"mes": nome_mes(mes), "pessoa": info[ordem[0]][0], "time": info[ordem[0]][1], "pontos": fmt(tot[ordem[0]])})
        linhas = [[i, quem(a), fmt(tot[a])] for i, a in enumerate(ordem, 1)]
        detalhes.append(f'<div class="mes" data-m="{mes}"{"" if k == 0 else " hidden"}>{tab(["#", "Participante", "Pontos"], linhas)}</div>')
    opts = "".join(f'<option value="{m}">{nome_mes(m)}</option>' for m in ordem_meses)

    # ---- aba Patrimônio
    pat_l = []
    ult_pat = max((max(sr) for sr in series.values() if sr), default=None)
    for r in sorted({r for sr in series.values() for r in sr}, reverse=True):
        top = sorted(((sr[r], a) for a, sr in series.items() if r in sr), reverse=True)[:3]
        if r == ult_pat:
            cards.append((f"Maior patrimônio (após R{r})" + ("" if final else " - parcial"), top[0][1], f"C$ {fmt(top[0][0])}"))
        pat_l.append([f"R{r}"] + [f"{quem(a)}<span class=v>C$ {fmt(v)}</span>" for v, a in top] + [""] * (3 - len(top)))

    # ---- aba Geral
    rank = sorted(nomes, key=lambda a: soma(a, 1, ultima), reverse=True)
    rank_l = [[i, quem(a), fmt(soma(a, 1, FIM_1_TURNO)), fmt(soma(a, FIM_1_TURNO + 1, TOTAL_RODADAS)),
               f"<b>{fmt(soma(a, 1, ultima))}</b>"] for i, a in enumerate(rank, 1)]
    grid_l = [[quem(a)] + [fmt(pontos[a].get(r, 0)) for r in range(1, ultima + 1)] + [fmt(soma(a, 1, ultima))] for a in rank]

    # ---- aba Evolução (posição acumulada rodada a rodada, SVG)
    acum, pos = {a: 0 for a in nomes}, {a: [] for a in nomes}
    for r in range(1, ultima + 1):
        for a in nomes:
            acum[a] += pontos[a].get(r, 0)
        for i, a in enumerate(sorted(nomes, key=lambda x: -acum[x]), 1):
            pos[a].append(i)
    n, dx, dy = len(nomes), 32, 18
    X = lambda r: 24 + dx * (r - 1)
    Y = lambda q: 24 + dy * (q - 1)
    W, H = X(ultima) + 190, Y(n) + 16
    svg = [f'<svg viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Evolução da posição por rodada">']
    svg += [f'<text x="{X(r)}" y="12" text-anchor="middle">R{r}</text>' for r in range(1, ultima + 1)]
    for i, a in enumerate(nomes):
        cor = f"hsl({i * 360 // n} 70% 50%)"
        pts = " ".join(f"{X(r)},{Y(q)}" for r, q in enumerate(pos[a], 1))
        svg.append(f'<g class="tm" data-i="{i}"><polyline class="ln" points="{pts}" stroke="{cor}"><title>{e(a)}</title></polyline>'
                   f'<text x="{X(ultima) + 8}" y="{Y(pos[a][-1]) + 3}">{pos[a][-1]}º {e(info[a][0])}</text></g>')
    svg.append("</svg>")
    sel = "".join(f'<option value="{i}">{e(info[a][0])} - {e(info[a][1])}</option>' for i, a in enumerate(nomes))
    evol = (f'<p class="up">Posição acumulada após cada rodada (1º no topo). Clique numa linha ou escolha um time para destacar.</p>'
            f'<select id="dst"><option value="">Destacar time…</option>{sel}</select>'
            f'<div class="sc" style="margin-top:10px;padding:8px">{"".join(svg)}</div>')

    # ---- montagem
    box = "".join(f'<div class="card"><div class="t">{e(t)}</div><div class="n">{e(info[a][0])}</div>'
                  f'<div class="t">{e(info[a][1])}</div><div class="p">{e(v)}</div></div>' for t, a, v in cards)
    abas = [("geral", "Geral"), ("mensal", "Mensal"), ("pat", "Patrimônio"), ("evol", "Evolução")]
    botoes = "".join(f'<button data-t="{k}"{" class=on" if k == "geral" else ""}>{v}</button>' for k, v in abas)
    geral = (f'{tab(["#", "Participante", "1º turno", "2º turno", "Total"], rank_l)}'
             f'<h2>Pontos por rodada</h2>{tab(["Participante"] + [f"R{r}" for r in range(1, ultima + 1)] + ["Total"], grid_l, "g")}')
    mensal = (f'<select id="mes">{opts}</select><div style="margin-top:10px">{"".join(detalhes)}</div>'
              f'<h2>Vencedor de cada mês</h2>{tab(["Mês", "Rodadas", "Vencedor", "Pontos"], resumo_mes)}')
    patr = (tab(["Após", "1º", "2º", "3º"], pat_l) if pat_l else
            '<p class="up">Ainda sem registros de patrimônio. Rode o script com o mercado aberto.</p>')
    painel = lambda k, c: f'<section class="pane{" on" if k == "geral" else ""}" id="{k}">{c}</section>'
    pagina = (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
              f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>Liga Cartola FC {ANO}</title>'
              f'<style>{CSS}</style></head><body><main><a href="../">← Todas as temporadas</a><h1>Liga Cartola FC {ANO}</h1>'
              f'<div class="up">Rodadas 1 a {ultima} · atualizado em {agora():%d/%m/%Y %H:%M}</div>'
              f'<div class="cards">{box}</div><nav class="tabs">{botoes}</nav>'
              + painel("geral", geral) + painel("mensal", mensal) + painel("pat", patr) + painel("evol", evol)
              + f'</main><script>{JS}</script></body></html>')
    pasta = SITE / str(ANO)
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "index.html").write_text(pagina, encoding="utf-8")
    dados = {"ano": ANO, "rodada": ultima, "encerrada": bool(final or ultima >= TOTAL_RODADAS),
             "premios": [{"titulo": t, "pessoa": info[a][0], "time": info[a][1], "valor": v} for t, a, v in cards],
             "meses": mes_json[::-1]}
    (pasta / "premios.json").write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


def gerar_hub():
    """docs/index.html: lista todas as temporadas (lê docs/*/premios.json)."""
    e = html.escape
    temps = sorted((json.loads(f.read_text(encoding="utf-8")) for f in SITE.glob("*/premios.json")),
                   key=lambda d: d["ano"], reverse=True)
    blocos = []
    for d in temps:
        status = "encerrada" if d["encerrada"] else f"em andamento · rodada {d['rodada']}"
        cards = "".join(f'<div class="card"><div class="t">{e(x["titulo"])}</div><div class="n">{e(x["pessoa"])}</div>'
                        f'<div class="t">{e(x["time"])}</div><div class="p">{e(x["valor"])}</div></div>' for x in d["premios"])
        linhas = "".join(f'<tr><td>{e(m["mes"])}</td><td><b>{e(m["pessoa"])}</b><small>{e(m["time"])}</small></td>'
                         f'<td>{e(m["pontos"])}</td></tr>' for m in d["meses"])
        blocos.append(f'<h2>Temporada {d["ano"]} <span class="up">· {status} · <a href="{d["ano"]}/">página completa</a></span></h2>'
                      f'<div class="cards">{cards}</div><details><summary>Melhor de cada mês</summary><div class="sc"><table>'
                      f'<thead><tr><th>Mês</th><th>Vencedor</th><th>Pontos</th></tr></thead><tbody>{linhas}</tbody></table></div></details>')
    pagina = ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Liga Cartola FC</title>'
              f'<style>{CSS}</style></head><body><main><h1>Liga Cartola FC</h1><div class="up">Histórico de premiações · atualizado em {agora():%d/%m/%Y %H:%M}</div>'
              + "".join(blocos) + '</main></body></html>')
    (SITE / "index.html").write_text(pagina, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refazer", action="store_true")
    ap.add_argument("--final", action="store_true",
                    help="considera a rodada 38 encerrada e registra o patrimônio final")
    ap.add_argument("--auto", action="store_true",
                    help="modo agendado: só atualiza se o mercado estiver aberto e houver novidade")
    args = ap.parse_args()

    st = get_json(f"{BASE}/mercado/status")
    if not st:
        sys.exit("Não consegui consultar /mercado/status.")
    rodada_atual, status = st["rodada_atual"], st["status_mercado"]
    # status_mercado: 1 = aberto, 2 = fechado (rodada em andamento).
    # Outro valor na rodada 38 = temporada encerrada (ou use --final).
    final = args.final or (rodada_atual == TOTAL_RODADAS and status not in (1, 2))
    ultima = TOTAL_RODADAS if final else rodada_atual - 1  # só rodadas finalizadas
    print(f"Rodada atual: {rodada_atual} | status do mercado: {status}"
          f" | rodadas finalizadas: {ultima}" + (" | TEMPORADA ENCERRADA" if final else ""))
    if ultima < 1:
        print("Ainda não há rodadas finalizadas.")
        sys.exit(0)

    cache = carregar_cache()
    if args.refazer:
        # zera só as pontuações; os snapshots de patrimônio não dá para recuperar depois
        cache["rodadas"] = {}
    # --- trava de segurança: a API parece estar em OUTRA temporada? (ex.: 2027 começou)
    maior = max((int(r) for v in cache["rodadas"].values() for r in v), default=0)
    if maior > ultima:
        print(f"A API está na rodada {rodada_atual}, mas o cache já tem a rodada {maior}. "
              "Parece outra temporada: nada foi alterado.")
        sys.exit(0)

    # --- modo automático: não faz nada com mercado fechado ou sem novidade
    if args.auto:
        if status != 1 and not final:
            print("Mercado fechado (rodada em andamento). Nada a fazer.")
            sys.exit(0)
        em_dia = all(
            all(str(r) in cache["rodadas"].get(chave(p), {}) for r in range(1, ultima + 1))
            and f"apos_r{ultima}" in cache["patrimonio"].get(chave(p), {})
            for p in PARTICIPANTES)
        if em_dia:
            print(f"Nada novo desde a rodada {ultima}. Nada a fazer.")
            sys.exit(0)

    meses = calendario_meses()

    pontos = defaultdict(dict)  # apelido -> {rodada: pts}

    for p in PARTICIPANTES:
        k = chave(p)
        rod = cache["rodadas"].setdefault(k, {})
        pat = cache["patrimonio"].setdefault(k, {})  # rodada -> patrimônio registrado
        print(f"\n{p['apelido']}")

        for r in range(1, ultima + 1):
            if str(r) in rod:
                pontos[p["apelido"]][r] = rod[str(r)]["pontos"]
                continue
            d = get_json(url_time(p, r))
            time.sleep(PAUSA)
            if d is None:
                print(f"  rodada {r}: sem dados (assumindo 0)")
                pontos[p["apelido"]][r] = 0.0
                continue
            pts = round(float(d.get("pontos") or 0.0), 2)
            pontos[p["apelido"]][r] = pts
            rod[str(r)] = {"pontos": pts}
            # se o endpoint da rodada trouxer patrimônio, guarda como "histórico possível".
            # Só será usado se os valores variarem entre rodadas (ver serie_patrimonio).
            if d.get("patrimonio") is not None:
                pat.setdefault(f"hist_r{r}", round(float(d["patrimonio"]), 2))
            print(f"  rodada {r}: {pts:.2f}")

        # Snapshot do patrimônio: com mercado aberto (ou temporada encerrada) o valor atual
        # já reflete a última rodada finalizada.
        if (final or status == 1) and f"apos_r{ultima}" not in pat:
            atual = get_json(url_time(p))
            time.sleep(PAUSA)
            if atual and atual.get("patrimonio") is not None:
                pat[f"apos_r{ultima}"] = round(float(atual["patrimonio"]), 2)
        salvar_cache(cache)

    # ------------------------------------------------------------------
    # APURAÇÃO
    # ------------------------------------------------------------------
    def soma(apelido, r_ini, r_fim):
        return round(sum(pontos[apelido].get(r, 0) for r in range(r_ini, r_fim + 1)), 2)

    def titulo(t):
        print("\n" + "=" * 56 + f"\n{t}\n" + "=" * 56)

    def status_turno(r_ini, r_fim):
        feitas = max(0, min(ultima, r_fim) - r_ini + 1)
        total = r_fim - r_ini + 1
        return "FINAL" if feitas >= total else f"PARCIAL ({feitas}/{total} rodadas)"

    turnos = {"1º TURNO": (1, FIM_1_TURNO), "2º TURNO": (FIM_1_TURNO + 1, TOTAL_RODADAS)}
    nomes = [p["apelido"] for p in PARTICIPANTES]
    resumo = []

    for nome, (ri, rf) in turnos.items():
        if ultima < ri:
            continue
        titulo(f"{nome} - {status_turno(ri, rf)}")
        tabela = sorted(((soma(a, ri, rf), a) for a in nomes), reverse=True)
        for pos, (tot, a) in enumerate(tabela, 1):
            print(f"{pos:>2}º  {a:<46} {tot:>9.2f}")
        resumo.append([f"Líder/Campeão {nome}", tabela[0][1], tabela[0][0], status_turno(ri, rf)])

        # maior mitada do turno
        melhor = max(((pontos[a].get(r, 0), a, r)
                      for a in nomes for r in range(ri, min(rf, ultima) + 1)), default=None)
        if melhor:
            print(f"\n  Maior mitada do {nome}: {melhor[1]} - {melhor[0]:.2f} pts (rodada {melhor[2]})")
            resumo.append([f"Maior mitada {nome}", melhor[1], melhor[0], f"rodada {melhor[2]}"])

    # melhor do mês
    titulo("MELHOR DO MÊS")
    por_mes = defaultdict(list)
    for r in range(1, ultima + 1):
        m_r = meses.get(r, "sem-data")
        if mes_premiado(m_r):
            por_mes[m_r].append(r)
    for mes in sorted(por_mes):
        rs = por_mes[mes]
        tab = sorted(((sum(pontos[a].get(r, 0) for r in rs), a) for a in nomes), reverse=True)
        lider = tab[0]
        print(f"{mes}  (rodadas {rs[0]}-{rs[-1]})  ->  {lider[1]} com {lider[0]:.2f} pts")
        resumo.append([f"Melhor do mês {mes}", lider[1], round(lider[0], 2), f"rodadas {rs[0]}-{rs[-1]}"])
    print("\n  Obs.: o mês de cada rodada segue a data de início. Ajuste MES_MANUAL se sua liga usar outra regra.")

    # patrimônio
    def serie_patrimonio(p):
        regs = cache["patrimonio"].get(chave(p), {})
        hist = {int(k[6:]): v for k, v in regs.items() if k.startswith("hist_r")}
        hist_ok = len(set(hist.values())) > 1  # se for tudo igual, é o valor atual repetido: descarta
        out = {}
        for r in range(1, ultima + 1):
            if f"apos_r{r}" in regs:
                out[r] = regs[f"apos_r{r}"]
            elif hist_ok and r in hist:
                out[r] = hist[r]
        return out

    titulo("PATRIMÔNIO - TOP 3 APÓS CADA RODADA")
    series = {p["apelido"]: serie_patrimonio(p) for p in PARTICIPANTES}
    rodadas_pat = sorted({r for sr in series.values() for r in sr})
    if not rodadas_pat:
        print("Nenhum patrimônio registrado ainda. Rode com o mercado aberto.")
    else:
        for r in rodadas_pat:
            tab = sorted(((sr[r], a) for a, sr in series.items() if r in sr), reverse=True)[:3]
            print(f"Após R{r:<2} " + "  |  ".join(f"{i}º {a} C${v:.2f}" for i, (v, a) in enumerate(tab, 1)))
        faltando = [r for r in range(1, ultima + 1) if r not in rodadas_pat]
        if faltando:
            print(f"\n  Sem registro de patrimônio nas rodadas: {faltando} (não dá para recuperar depois).")

        with open("patrimonio_por_rodada.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Participante"] + [f"R{r}" for r in rodadas_pat])
            for a, sr in series.items():
                w.writerow([a] + [str(sr.get(r, "")).replace(".", ",") for r in rodadas_pat])

    if final and TOTAL_RODADAS in rodadas_pat:
        tab = sorted(((sr[TOTAL_RODADAS], a) for a, sr in series.items() if TOTAL_RODADAS in sr), reverse=True)
        titulo("MAIOR PATRIMÔNIO AO FINAL DA LIGA (após a rodada 38)")
        for pos, (v, a) in enumerate(tab, 1):
            print(f"{pos:>2}º  {a:<46} C$ {v:>8.2f}")
        resumo.append(["Maior patrimônio final", tab[0][1], tab[0][0], "após rodada 38"])

    gerar_html(pontos, {p["apelido"]: (p["pessoa"], p["time"]) for p in PARTICIPANTES},
               ultima, meses, series, final)
    gerar_hub()
    print(f"Páginas salvas em {SITE}/ (temporada {ANO} + histórico)")

    # CSV
    with SAIDA_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Pos", "Participante"] + [f"R{r}" for r in range(1, ultima + 1)] + ["Total"])
        linhas = sorted(((sum(pontos[a].values()), a) for a in nomes), reverse=True)
        for pos, (tot, a) in enumerate(linhas, 1):
            w.writerow([pos, a] + [str(pontos[a].get(r, 0)).replace(".", ",") for r in range(1, ultima + 1)]
                       + [str(round(tot, 2)).replace(".", ",")])
    with open(f"premios_liga_{ANO}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Prêmio", "Participante", "Valor", "Detalhe"])
        w.writerows(resumo)
    print(f"\nSalvos: {SAIDA_CSV} (pontos por rodada) e premios_liga_{ANO}.csv (resumo dos prêmios)")


if __name__ == "__main__":
    main()