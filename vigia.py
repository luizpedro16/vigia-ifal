"""Olha a pagina do IFAL 2027 na COPEVE; se aparecer resultado novo, avisa no Telegram e desliga o workflow."""
import html, os, re, sys, urllib.request, urllib.parse, json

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


atual = nomes()
print(len(atual), "arquivos na pagina")
if os.environ.get("TESTE") == "1":
    avisar(f"🤖 Vigia IFAL (nuvem): teste ok. Estou olhando a COPEVE a cada 15 min ({len(atual)} arquivos, resultado ainda não saiu).")
    sys.exit(0)
if len(atual) < 5:
    print("pagina estranha, nada feito"); sys.exit(0)
novos = [n for n in atual if n not in BASE]
print("novos:", novos)
res = [n for n in novos if re.search(r"resultado|gabarito definitivo|classifica", n, re.I)
       and not re.search(r"isen|atendimento", n, re.I)]
if not res:
    sys.exit(0)
texto = ("🤖 Vigia IFAL (nuvem): SAIU na COPEVE!\n" + "\n".join("• " + n for n in res)
         + "\n" + URL + "\nMe chama no Claude que eu calculo sua posição.")
avisar(texto)
open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a").write("achou=1\n")
