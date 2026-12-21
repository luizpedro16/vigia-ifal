"""Vigia de IA de voz local para o Harvey: procura no Hugging Face e no GitHub modelos novos de voz para voz
(full-duplex), TTS com clonagem e ASR em streaming, com sinal de portugues, e avisa no Telegram.
Guarda o que ja avisou em estado_voz.json. Nao baixa modelo nenhum: so le as APIs publicas."""
import json, os, re, time, urllib.parse, urllib.request

ESTADO = "estado_voz.json"
HF = "https://huggingface.co/api/models?"
CAMPOS = "&".join("expand[]=" + c for c in ["likes", "downloads", "createdAt", "tags", "pipeline_tag", "safetensors"])
DESCARTADOS = re.compile(r"personaplex|nemotron.*voice|moshi|unmute|minicpm-o|qwen3-omni|kokoro|fish.*s2|parakeet", re.I)
PT = re.compile(r"\bpt\b|pt-br|pt_br|portugu|brazil|brasil", re.I)
PT_TEXTO = re.compile(r"portugu|pt-br|pt_br|brazil|brasil", re.I)  # para README (".pt" de arquivo nao conta)
NAO_COMERCIAL = re.compile(r"nc|research|non-commercial|noncommercial", re.I)
SO_APPLE = {"coreml", "mlx", "ios"}

# (fonte, consulta, minimo de curtidas/estrelas, rotulo)
HF_BUSCAS = [
    ("hf-s2s", "pipeline_tag=audio-to-audio&sort=createdAt&direction=-1&limit=1000", 15, "voz para voz"),
    ("hf-any", "pipeline_tag=any-to-any&sort=createdAt&direction=-1&limit=1000", 25, "omni (qualquer para qualquer)"),
    ("hf-atxt", "pipeline_tag=audio-text-to-text&sort=createdAt&direction=-1&limit=1000", 25, "áudio e texto"),
    ("hf-duplex", "search=duplex&sort=likes&direction=-1&limit=200", 10, "full-duplex"),
    ("hf-s2s-busca", "search=speech-to-speech&sort=likes&direction=-1&limit=200", 10, "voz para voz"),
    ("hf-tts-pt", "pipeline_tag=text-to-speech&language=pt&sort=createdAt&direction=-1&limit=1000", 12, "TTS com pt"),
    ("hf-tts", "pipeline_tag=text-to-speech&sort=createdAt&direction=-1&limit=1000", 40, "TTS popular"),
    ("hf-asr-pt", "pipeline_tag=automatic-speech-recognition&language=pt&sort=createdAt&direction=-1&limit=1000", 12, "ASR com pt"),
    ("hf-asr", "pipeline_tag=automatic-speech-recognition&sort=createdAt&direction=-1&limit=1000", 40, "ASR popular"),
]
GH_BUSCAS = [
    ("gh-duplex", '"full-duplex" in:name,description', 50, "full-duplex"),
    ("gh-s2s", '"speech-to-speech" in:name,description', 80, "voz para voz"),
    ("gh-voz-agente", '"voice agent" in:name,description', 150, "agente de voz"),
    ("gh-realtime", '"realtime voice" in:name,description', 80, "voz em tempo real"),
    ("gh-tts-pt", "tts portuguese in:name,description,topics", 20, "TTS pt"),
    ("gh-tts-ptbr", "pt-br tts in:name,description,topics", 10, "TTS pt-BR"),
    ("gh-asr", '"streaming asr" in:name,description', 50, "ASR em streaming"),
    ("gh-clone", '"voice cloning" in:name,description', 150, "clonagem de voz"),
]


def abrir_json(url, cabecalhos=None):
    req = urllib.request.Request(url, headers={"User-Agent": "vigia-voz", **(cabecalhos or {})})
    return json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8", "ignore"))


def gb(m):
    total = (m.get("safetensors") or {}).get("total")
    if not total:
        return "VRAM não informada"
    if total < 1e9:
        return f"{total / 1e6:.0f} M parâmetros, menos de 2 GB (estimativa)"
    return f"{total / 1e9:.1f} B parâmetros, ~{total * 2 / 1e9:.0f} GB em bf16 (estimativa)"


def hf(fonte, consulta, minimo, rotulo):
    achados = {}
    for m in abrir_json(HF + consulta + "&" + CAMPOS):
        tags = m.get("tags") or []
        likes = m.get("likes") or 0
        if likes < minimo:
            continue
        lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "não informada")
        pt = "pt: sim (tag)" if "pt" in tags or PT.search(m["id"]) else ("multilíngue (conferir pt)" if "multilingual" in tags else "pt: não indicado")
        achados[f"{fonte}|{m['id']}"] = {
            "nota": likes, "texto": f"{m['id']} ({rotulo})\n   {likes} curtidas, criado {str(m.get('createdAt'))[:10]}, {pt}, licença {lic}, {gb(m)}",
            "link": "https://huggingface.co/" + m["id"], "pt": pt.startswith("pt: sim"),
            "tipo": "hf", "id": m["id"], "tags": tags, "lic": lic, "pt_busca": "language=pt" in consulta, "fonte": fonte}
    return achados


def gh(fonte, consulta, minimo, rotulo):
    q = f"{consulta} stars:>={minimo} created:>=2025-06-01"
    cab = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GH_TOKEN"):
        cab["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    d = abrir_json("https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "sort": "stars", "order": "desc", "per_page": 50}), cab)
    achados = {}
    for r in d.get("items", []):
        desc = (r.get("description") or "")[:140]
        lic = (r.get("license") or {}).get("spdx_id") or "não informada"
        pt = "pt: citado" if PT.search(desc + " " + " ".join(r.get("topics") or [])) else "pt: não indicado"
        achados[f"{fonte}|{r['full_name']}"] = {
            "nota": r["stargazers_count"],
            "texto": f"{r['full_name']} ({rotulo})\n   {r['stargazers_count']} estrelas, criado {r['created_at'][:10]}, {pt}, licença {lic}\n   {desc}",
            "link": r["html_url"], "pt": pt == "pt: citado",
            "tipo": "gh", "id": r["full_name"], "desc": desc + " " + " ".join(r.get("topics") or []), "fonte": fonte}
    time.sleep(7)  # busca do GitHub: no maximo ~10 por minuto
    return achados


def leia_me(v):
    try:
        if v["tipo"] == "hf":
            url = f"https://huggingface.co/{v['id']}/raw/main/README.md"
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "vigia-voz"}),
                                          timeout=60).read().decode("utf-8", "ignore")[:40000]
        cab = {"Accept": "application/vnd.github.raw+json"}
        if os.environ.get("GH_TOKEN"):
            cab["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
        req = urllib.request.Request(f"https://api.github.com/repos/{v['id']}/readme", headers={"User-Agent": "vigia-voz", **cab})
        return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")[:40000]
    except Exception:
        return ""


def passa(v):
    """Filtro rigido: so avisa o que cita portugues, ou full-duplex multilingue sem portugues negado.
    Devolve (True/False, motivo)."""
    duplex = v["fonte"] in ("hf-s2s", "hf-any", "hf-duplex", "hf-s2s-busca", "gh-duplex", "gh-s2s", "gh-realtime")
    if v["tipo"] == "hf":
        tags = set(v["tags"])
        if NAO_COMERCIAL.search(v["lic"]):
            return False, "licença não comercial"
        if tags & SO_APPLE:
            return False, "formato só para Apple"
        idiomas = {t for t in tags if len(t) == 2 and t.isalpha() and t.islower()}
        if "pt" in idiomas:  # a busca language=pt do Hugging Face traz modelo sem pt; vale so a tag do modelo
            return True, "português na lista de idiomas"
        if idiomas and "multilingual" not in tags:
            return False, "idiomas declarados sem português: " + ",".join(sorted(idiomas))
    else:
        if PT_TEXTO.search(v["desc"]):
            return True, "cita português na descrição"
    texto = leia_me(v)
    if re.search(r"non-?commercial|research[- ](only|license)", texto[:4000], re.I):
        return False, "licença não comercial (no texto)"
    if PT_TEXTO.search(texto):
        return True, "cita português no texto"
    if duplex and re.search(r"multilingual|multi-lingual|\b\d{2,3} languages", texto, re.I) and \
            not re.search(r"english only|apple silicon only|macos only", texto, re.I):
        return True, "full-duplex multilíngue (conferir português)"
    return False, "não cita português"


def avisar(texto):
    dados = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": texto,
                                    "disable_web_page_preview": "true"}).encode()
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", dados, timeout=30)
    print("telegram", json.load(r).get("ok"), flush=True)


def main():
    try:
        vistos = set(json.load(open(ESTADO, encoding="utf-8"))["vistos"])
    except FileNotFoundError:
        vistos = set()
    fontes_conhecidas = {k.split("|", 1)[0] for k in vistos} | {k for k in vistos if "|" not in k}
    novos, falhas = {}, []
    for busca, funcao in [(b, hf) for b in HF_BUSCAS] + [(b, gh) for b in GH_BUSCAS]:
        try:
            achados = funcao(*busca)
        except Exception as e:
            falhas.append(f"{busca[0]} {type(e).__name__}")
            continue
        if busca[0] not in fontes_conhecidas:  # primeira vez: registra o que ja existe sem avisar
            vistos |= set(achados) | {busca[0]}
            print("base gravada:", busca[0], len(achados), flush=True)
            continue
        for k, v in achados.items():
            nome = k.split("|", 1)[1]
            if k not in vistos and not any(nome == n.split("|", 1)[1] for n in novos):
                novos[k] = v
            vistos.add(k)
    print(time.strftime("%d/%m %H:%M"), len(novos), "novos antes do filtro; falhas:", falhas or "nenhuma", flush=True)
    filtrados = {}
    for k, v in novos.items():
        ok, motivo = passa(v)
        print(("PASSA " if ok else "fora  ") + v["id"] + " | " + motivo, flush=True)
        if ok:
            v["motivo"] = motivo
            filtrados[k] = v
    novos = filtrados
    if novos:
        lista = sorted(novos.values(), key=lambda v: (not v["pt"], -v["nota"]))
        linhas = []
        for v in lista[:12]:
            marca = "⭐ " if v["pt"] else "• "
            aviso = "\n   (família já descartada antes, ver se a versão nova resolve)" if DESCARTADOS.search(v["texto"]) else ""
            linhas.append(f"{marca}{v['texto']}\n   Por que passou: {v['motivo']}{aviso}\n   {v['link']}")
        extra = f"\n(+{len(lista) - 12} outros)" if len(lista) > 12 else ""
        avisar("🎙️ Vigia de voz do Harvey: achei coisa nova\n⭐ = cita português\n\n" + "\n\n".join(linhas) + extra
               + "\n\nNão confirmado: latência e qualidade em pt-BR. Pede ao Claude para conferir antes de baixar.")
    json.dump({"vistos": sorted(vistos)}, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if os.environ.get("TESTE") == "1" and not novos:
        avisar("🎙️ Vigia de voz do Harvey (nuvem): teste ok. Olhando Hugging Face e GitHub a cada 6 horas.")


main()
