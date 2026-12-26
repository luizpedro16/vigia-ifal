"""Vigia de preco de ar-condicionado portatil 110V/127V. Le a pagina publica do produto na KaBuM, sem IA.
Avisa no Telegram quando o preco a vista cai 15% ou mais. Na duvida (codigo, modelo, voltagem ou preco
que nao batem) conta como "nao consegui ler", nunca como queda."""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ESTADO = "estado_ar.json"
UA = "vigia-preco/1.0 (robo simples; 1 leitura a cada 2h)"
QUEDA = 0.15      # avisa a partir daqui
ABSURDO = 0.50    # acima disso o aviso e de "confira"
REPETE = 0.05     # repete antes de 24 h so se cair mais isto
DIA = 24 * 3600
FALHAS = 3        # rodadas seguidas sem ler nada (cerca de 6 h) ate avisar e desligar
ESPERA = 15 * 60  # tempo entre o aviso e a ultima tentativa
NOVO = {"avisos": {}, "falhas": 0, "avisou": False, "parado": False}

# codigo na KaBuM, nome no aviso, trechos obrigatorios no titulo, referencia a vista (25-26/12/2026)
MODELOS = [
    (518294, "KaBuM Smart 100 12.000 BTUs", ["ksac100br127"], 2119.00),
    (518298, "KaBuM Smart 700 12.000 BTUs quente e frio", ["ksac700br127"], 2722.00),
    (995567, "Gallant 10.000 BTUs", ["gap10pcca-br127"], 1999.00),
    (1066344, "Haier 10.000 BTUs", ["hmpf-10fc1nbp"], 2019.00),
    (1066345, "Haier 12.000 BTUs", ["hmpf-12fc1nbp"], 1899.00),
    (508871, "Hisense 12.000 BTUs", ["hisense", "12000"], 2199.00),
    (1067675, "Britania Prime Air 12.000 BTUs", ["prime12f0"], 2559.90),
    (1068103, "Midea 12.000 BTUs", ["mppa-12crv1"], 2554.00),
    (641563, "EOS EAP10F 10.000 BTUs branco", ["eap10f,"], 2229.99),
    (641565, "EOS EAP10FP 10.000 BTUs preto", ["eap10fp"], 2522.00),
]


class NaoLi(Exception):
    pass


def baixar(codigo):
    req = urllib.request.Request(f"https://www.kabum.com.br/produto/{codigo}", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def ler(html, codigo, trechos):
    """Devolve o preco a vista, ou None se estiver sem estoque. Levanta NaoLi se algo nao bater."""
    produto = None
    for bloco in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", html, re.S):
        try:
            d = json.loads(bloco)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "Product":
            produto = d
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not produto or not m:
        raise NaoLi("pagina sem os dados do produto")
    if str(produto.get("sku")) != str(codigo):
        raise NaoLi("outro produto na pagina")
    nome = produto.get("name", "").lower()
    if "ar condicionado port" not in nome or not all(t in nome for t in trechos):
        raise NaoLi("modelo nao bate")
    if not re.search(r"(?<!\d)(110|127)\s*v|br127", nome) or re.search(r"220\s*v", nome):
        raise NaoLi("voltagem nao bate")
    try:
        oferta = produto["offers"]
        if not oferta["availability"].endswith("InStock"):
            return None
        preco = float(oferta["price"])
        outro = float(json.loads(m[1])["props"]["pageProps"]["product"]["prices"]["priceWithDiscount"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise NaoLi("preco nao encontrado")
    if preco <= 0 or abs(preco - outro) > 0.01:
        raise NaoLi("os dois precos da pagina nao batem")
    return preco


def reais(v):
    return "R$ " + f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def avisar(texto):
    dados = urllib.parse.urlencode({"chat_id": os.environ["TG_CHAT"], "text": texto,
                                    "disable_web_page_preview": "true"}).encode()
    r = urllib.request.urlopen(f"https://api.telegram.org/bot{os.environ['TG_TOKEN']}/sendMessage", dados, timeout=30)
    if not json.load(r).get("ok"):
        raise RuntimeError("telegram recusou")
    print("telegram ok", flush=True)


def olhar(estado, agora, baixar, avisar, pausa, salvar):
    """Le todos os modelos e avisa as quedas. Devolve quantos foram lidos."""
    lidos = 0
    for codigo, nome, trechos, ref in MODELOS:
        try:
            preco = ler(baixar(codigo), codigo, trechos)
        except Exception as e:
            print(f"NAO LI   {nome}: {type(e).__name__} {e}", flush=True)
            continue
        finally:
            time.sleep(pausa)
        lidos += 1
        if preco is None:
            print(f"SEM ESTOQUE {nome}", flush=True)
            continue
        queda = 1 - preco / ref
        print(f"LIDO     {nome}: {reais(preco)} (referencia {reais(ref)}, {-queda * 100:+.1f}%)", flush=True)
        if queda < QUEDA:
            continue
        ultimo = estado["avisos"].get(str(codigo))
        if ultimo and agora - ultimo["quando"] < DIA and preco > ultimo["preco"] * (1 - REPETE):
            continue
        if queda > ABSURDO:
            titulo = "CONFIRA: preço estranho no ar portátil, pode ser erro da loja"
        else:
            titulo = "Ar portátil caiu de preço"
        avisar(f"{titulo}\n{nome}, 110V/127V\n{reais(preco)} à vista, {queda * 100:.0f}% abaixo da referência "
               f"({reais(ref)})\nhttps://www.kabum.com.br/produto/{codigo}\nConfira vendedor e frete antes.")
        estado["avisos"][str(codigo)] = {"preco": preco, "quando": agora}
        salvar(estado)
    return lidos


def rodar(estado, agora, baixar=baixar, avisar=avisar, pausa=2, salvar=lambda e: None, dormir=time.sleep):
    """Uma rodada. Se nada for lido por FALHAS rodadas seguidas, avisa, espera, tenta de novo e, se nao der, para."""
    def tentar(quando):
        lidos = olhar(estado, quando, baixar, avisar, pausa, salvar)
        if lidos:
            if estado["avisou"]:
                avisar("Vigia do ar: voltei a ler os preços, continuo ligado.")
            estado.update(falhas=0, avisou=False, parado=False)
        return lidos

    lidos = tentar(agora)
    if not lidos and not estado["parado"]:
        estado["falhas"] += 1
        salvar(estado)
        if estado["falhas"] >= FALHAS:
            if not estado["avisou"]:
                avisar("Vigia do ar: a loja bloqueou a leitura ou saiu do ar. Em 15 minutos eu paro de funcionar.")
                estado["avisou"] = True
                salvar(estado)
                dormir(ESPERA)
                lidos = tentar(agora + ESPERA)
            if not lidos:
                avisar("Vigia do ar: tentei de novo e não consegui ler. Parei agora.")
                estado["parado"] = True
    salvar(estado)
    return lidos


def gravar(estado):
    with open(ESTADO, "w", encoding="utf-8", newline="\n") as f:
        json.dump(estado, f, indent=1, sort_keys=True)
        f.write("\n")


def main():
    try:
        with open(ESTADO, encoding="utf-8") as f:
            estado = {**NOVO, **json.load(f)}
    except FileNotFoundError:
        estado = dict(NOVO)
    lidos = rodar(estado, int(time.time()), salvar=gravar)
    print(f"lidos {lidos} de {len(MODELOS)}", flush=True)
    if os.environ.get("TESTE") == "1":
        if not lidos:
            sys.exit("nenhum preco lido, teste nao enviado")
        avisar("Vigia do ar ligado. Aviso quando cair 15% ou mais.")


if __name__ == "__main__":
    main()
