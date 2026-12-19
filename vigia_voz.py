"""Vigia de IA de voz local para o Harvey: procura no Hugging Face e no GitHub modelos novos de voz para voz
(full-duplex), TTS com clonagem e ASR em streaming, com sinal de portugues, e avisa no Telegram.
Guarda o que ja avisou em estado_voz.json. Nao baixa modelo nenhum: so le as APIs publicas."""
import json, os, re, time, urllib.parse, urllib.request

ESTADO = "estado_voz.json"
HF = "https://huggingface.co/api/models?"
CAMPOS = "&".join("expand[]=" + c for c in ["likes", "downloads", "createdAt", "tags", "pipeline_tag", "safetensors"])
DESCARTADOS = re.compile(r"personaplex|nemotron.*voice|moshi|unmute|minicpm-o|qwen3-omni|kokoro|fish.*s2|parakeet", re.I)
PT = re.compile(r"\bpt\b|pt-br|pt_br|portugu|brazil|brasil", re.I)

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
    return f"{total / 1e9:.1f} B parâmetros, ~{total * 2 / 1e9:.0f} GB em bf16 (estimativa)"


def hf(fonte, consulta, minimo, rotulo):
    achados = {}
    for m in abrir_json(HF + consulta + "&" + CAMPOS):
        tags = m.get("tags") or []
        likes = m.get("likes") or 0
        if likes < minimo:
            continue
        lic = next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), "não informada")
        pt = "pt: sim (tag)" if "language=pt" in consulta or "pt" in tags or PT.search(m["id"]) else ("multilíngue (conferir pt)" if "multilingual" in tags else "pt: não indicado")
        achados[f"{fonte}|{m['id']}"] = {
            "nota": likes, "texto": f"{m['id']} ({rotulo})\n   {likes} curtidas, criado {str(m.get('createdAt'))[:10]}, {pt}, licença {lic}, {gb(m)}",
            "link": "https://huggingface.co/" + m["id"], "pt": pt.startswith("pt: sim")}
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
            "link": r["html_url"], "pt": pt == "pt: citado"}
    time.sleep(7)  # busca do GitHub: no maximo ~10 por minuto
    return achados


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
    print(time.strftime("%d/%m %H:%M"), len(novos), "novos; falhas:", falhas or "nenhuma", flush=True)
    if novos:
        lista = sorted(novos.values(), key=lambda v: (not v["pt"], -v["nota"]))
        linhas = []
        for v in lista[:12]:
            marca = "⭐ " if v["pt"] else "• "
            aviso = "\n   (família já descartada antes, ver se a versão nova resolve)" if DESCARTADOS.search(v["texto"]) else ""
            linhas.append(f"{marca}{v['texto']}{aviso}\n   {v['link']}")
        extra = f"\n(+{len(lista) - 12} outros)" if len(lista) > 12 else ""
        avisar("🎙️ Vigia de voz do Harvey: achei coisa nova\n⭐ = cita português\n\n" + "\n\n".join(linhas) + extra
               + "\n\nNão confirmado: latência e qualidade em pt-BR. Pede ao Claude para conferir antes de baixar.")
    json.dump({"vistos": sorted(vistos)}, open(ESTADO, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    if os.environ.get("TESTE") == "1" and not novos:
        avisar("🎙️ Vigia de voz do Harvey (nuvem): teste ok. Olhando Hugging Face e GitHub a cada 6 horas.")


main()
