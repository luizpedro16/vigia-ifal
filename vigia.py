"""Vigia do IFAL 2027: avisa no Telegram tudo o que aparecer de novo sobre o resultado final, as chamadas
e o exame novo por notas (2027.1.20). Guarda o que ja viu em estado.json (commitado pelo workflow)."""
import html, json, os, re, time, unicodedata, urllib.parse, urllib.request

ESTADO = "estado.json"
COPEVE = "https://copeve.ufal.br/index.php?opcao=concurso&idConcurso=629"
API = "https://exame-api.ifal.edu.br/api/selecoes/{sel}/documentos"
BAIXAR = "https://exame-api.ifal.edu.br/api/selecoes/{sel}/documentos/{doc}/download"
SELECOES = {"5642782": "Exame 2027.1.1 (o seu, Eletrônica)", "5738414": "Exame novo 2027.1.20 (por notas)"}
NOTICIAS = {"Ifal Maceió": "https://www2.ifal.edu.br/campus/maceio/noticias",
            "Ifal": "https://www2.ifal.edu.br/noticias"}
# so avisa noticia que fale disso
ASSUNTO = re.compile(r"chamada|convoca|matricula|exame de selecao|suplente|integrad|vagas remanescentes")
FORA = re.compile(r"auxilio|bolsa|estagi|docente|servidor|pos-graduacao|especializacao|mestrado|eja|subsequente|superior|sisu")
# arquivos da COPEVE que ja existiam antes do resultado final (se a pagina so voltar depois, o resto vira aviso)
COPEVE_ANTIGOS = re.compile(r"passo a passo|quantitativo|edital|homologad|atendimento|isencao|gabarito|prova - tipo|"
                            r"resultado das provas objetivas|antes do procedimento")


def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


def abrir(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")


def fontes():
    """Devolve {chave: (texto do aviso, link)} de tudo que esta publicado agora; fonte que falhar fica de fora."""
    itens, falhas = {}, []
    try:
        t = abrir(COPEVE)
        achados = {}
        for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', t, re.S):
            if "anexos" in m.group(1):
                nome = html.unescape(re.sub("<[^>]+>", "", m.group(2))).strip()
                achados["copeve|" + nome] = ("COPEVE: " + nome, COPEVE)
        if len(achados) < 5:  # site em manutencao ou pagina quebrada
            falhas.append("copeve fora do ar")
        else:
            itens.update(achados)
    except Exception as e:
        falhas.append("copeve " + type(e).__name__)
    for sel, rotulo in SELECOES.items():
        try:
            for d in json.loads(abrir(API.format(sel=sel))):
                if d.get("visivel") is False:
                    continue
                nome = re.sub(r"\s+", " ", d.get("nome") or "").strip()
                itens[f"api {sel}|{d['id']}"] = (f"{rotulo}: {nome}", BAIXAR.format(sel=sel, doc=d["id"]))
        except Exception as e:
            falhas.append(f"api {sel} " + type(e).__name__)
    for rotulo, url in NOTICIAS.items():
        try:
            t = abrir(url)
            for m in re.finditer(r'<a[^>]+href="(https://www2\.ifal\.edu\.br/[^"#?]*noticias/[^"#?]+)"[^>]*>(.*?)</a>', t, re.S):
                titulo = html.unescape(re.sub("<[^>]+>", "", m.group(2))).strip()
                tt = sem_acento(titulo)
                if len(titulo) > 15 and ASSUNTO.search(tt) and not FORA.search(tt):
                    itens[f"noticias {rotulo}|" + m.group(1)] = (f"Notícia {rotulo}: {titulo}", m.group(1))
        except Exception as e:
            falhas.append("noticias " + type(e).__name__)
    return itens, falhas


def avisar(texto):
    dados = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": texto,
                                    "disable_web_page_preview": "true"}).encode()
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", dados, timeout=30)
    print("telegram", json.load(r).get("ok"), flush=True)


def ler_estado():
    try:
        return set(json.load(open(ESTADO, encoding="utf-8"))["vistos"])
    except FileNotFoundError:
        return set()


def gravar_estado(vistos):
    json.dump({"vistos": sorted(vistos)}, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False, indent=0)


def fonte(chave):
    return chave.split("|", 1)[0]


def checar(vistos):
    itens, falhas = fontes()
    print(time.strftime("%d/%m %H:%M"), len(itens), "itens", "falhas:", falhas or "nenhuma", flush=True)
    if os.environ.get("TESTE") == "1":
        avisar(f"🤖 Vigia IFAL (nuvem): teste ok. Olhando COPEVE, chamadas do 2027.1.1, exame 2027.1.20 "
               f"e notícias do Ifal ({len(itens)} itens).")
        return vistos, False
    conhecidas = {fonte(k) for k in vistos}
    novas_fontes = {fonte(k) for k in itens} - conhecidas
    if novas_fontes:  # fonte vista pela primeira vez: so registra o que ja existe (sem avisar)
        print("primeira vez vendo:", novas_fontes, flush=True)
    novos, silenciosos = [], []
    for k in itens:
        if k in vistos:
            continue
        # noticia nunca e silenciosa (hoje nenhuma bate com o filtro); COPEVE so silencia o que ja existia
        if fonte(k) in novas_fontes and not fonte(k).startswith("noticias") and \
                not (fonte(k) == "copeve" and not COPEVE_ANTIGOS.search(sem_acento(k))):
            silenciosos.append(k)
        else:
            novos.append(k)
    vistos = vistos | set(silenciosos)
    if not novos:
        return vistos, bool(silenciosos)
    # o mais importante primeiro: o que fala de Maceio
    novos.sort(key=lambda k: "macei" not in sem_acento(itens[k][0]))
    linhas = []
    for k in novos[:15]:
        texto, link = itens[k]
        marca = "⭐ " if "macei" in sem_acento(texto) else "• "
        linhas.append(f"{marca}{texto}\n{link}")
    extra = f"\n(+{len(novos) - 15} outros)" if len(novos) > 15 else ""
    avisar("🤖 Vigia IFAL: saiu coisa nova!\n\n" + "\n\n".join(linhas) + extra
           + "\n\nMe chama no Claude que eu confiro sua posição.")
    return vistos | set(novos), True


# LOOP_MIN > 0: fica olhando a cada INTERVALO segundos ate dar o tempo
loop_min = float(os.environ.get("LOOP_MIN") or 0)
fim = time.time() + loop_min * 60
vistos = ler_estado()
while True:
    vistos, mudou = checar(vistos)
    if mudou:
        gravar_estado(vistos)
        if os.environ.get("GITHUB_ACTIONS"):
            os.system('git add estado.json && git commit -q -m "Vigia: itens novos" '
                      '&& (git push -q || (git pull -q --rebase && git push -q))')
    if os.environ.get("TESTE") == "1" or time.time() + 60 > fim:
        break
    time.sleep(min(int(os.environ.get("INTERVALO") or 600), max(1, fim - time.time())))
