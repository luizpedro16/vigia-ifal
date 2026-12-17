"""Olha a pagina do IFAL 2027 na COPEVE; se aparecer resultado novo, avisa no Telegram e desliga o workflow."""
import html, os, re, sys, time, urllib.request, urllib.parse, json

URL = "https://copeve.ufal.br/index.php?opcao=concurso&idConcurso=629"
# arquivos que ja existiam em 17/12/2026
BASE = {
    "Passo A Passo - Interposição De Recursos Contra Gabarito Preliminar Provas Objetivas",
    "Passo A Passo Para Impressão Do Cartão De Inscrição - Local De Prova",
    "Quantitativo De Inscritos E Concorrência",
    "Edital N 44.2026 Abertura Do Exame De Seleção Ifal 2027 - Retificado Em 10.11.2026",
    "Inscrições Homologadas - Retificada Em 20.11.2026",
    "Passo A Passo Interposição De Recurso  - Taxa De Isenção Ifal 2027",
    "Passo A Passo Envio De Requerimento Condição Especial Ifal 2027",
    "Passo A Passo - Nome Social - Ifal 2027",
    "Passo A Passo Para Inscrições - Ifal 2027",
    "Atendimento Especial Para Provas Objetivas - Resultado Final",
    "Passo A Passo - Interposição De Recurso Contra Resultado Preliminar - Solicitação De Atendimento Especial",
    "Atendimento Especial Para Provas Objetivas - Resultado Preliminar",
    "Resultado Final Dos Pedidos De Isenção Da Taxa De Inscrição",
    "Resultado Preliminar Dos Pedidos De Isenção Da Taxa De Inscrição",
    "Gabaritos Preliminares",
    "Prova - Tipo 1", "Prova - Tipo 2", "Prova - Tipo 3", "Prova - Tipo 4",
}


def avisar(texto):
    dados = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": texto}).encode()
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", dados, timeout=30)
    print("telegram", json.load(r).get("ok"))


def nomes():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    t = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")
    out = {}
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
        if "anexos" in m.group(1):
            out[html.unescape(re.sub("<[^>]+>", "", m.group(2))).strip()] = m.group(1)
    return out


def checar():
    """Devolve True se achou e avisou."""
    try:
        atual = nomes()
    except Exception as e:
        print("erro ao abrir a COPEVE:", type(e).__name__, flush=True)
        return False
    print(time.strftime("%H:%M"), len(atual), "arquivos na pagina", flush=True)
    if len(atual) < 5:
        print("pagina estranha, nada feito", flush=True)
        return False
    if os.environ.get("TESTE") == "1":
        avisar(f"🤖 Vigia IFAL (nuvem): teste ok. Estou olhando a COPEVE ({len(atual)} arquivos, resultado ainda não saiu).")
        return False
    novos = [n for n in atual if n not in BASE]
    print("novos:", novos, flush=True)
    res = [n for n in novos if re.search(r"resultado|gabarito definitivo|classifica", n, re.I)
           and not re.search(r"isen|atendimento", n, re.I)]
    if not res:
        return False
    texto = ("🤖 Vigia IFAL (nuvem): SAIU na COPEVE!\n" + "\n".join("• " + n for n in res)
             + "\n" + URL + "\nMe chama no Claude que eu calculo sua posição.")
    avisar(texto)
    open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a").write("achou=1\n")
    return True


# LOOP_MIN > 0: fica rodando e olhando a cada INTERVALO segundos (para a corrente que se reinicia sozinha)
loop_min = float(os.environ.get("LOOP_MIN") or 0)
fim = time.time() + loop_min * 60
while True:
    if checar():
        break
    if os.environ.get("TESTE") == "1" or time.time() + 60 > fim:
        break
    time.sleep(min(int(os.environ.get("INTERVALO") or 600), max(1, fim - time.time())))
