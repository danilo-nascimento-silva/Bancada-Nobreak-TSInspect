#!/usr/bin/env python3
"""Servidor da pagina de resultados da bancada de nobreak.

Usa somente a biblioteca padrao do Python 3.
  python3 servidor.py                    -> acesso so no proprio Raspberry
  python3 servidor.py --host 0.0.0.0     -> acesso pela rede local (sem senha!)
"""
import argparse
import json
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PASTA = Path(__file__).resolve().parent
DADOS = PASTA / "dados"
TAMANHO_MAX = 2 * 1024 * 1024
NOME_VALIDO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.csv")
CABECALHO = (
    "tempo_ms,etapa,rede,carga,ent_V,ent_A,ent_W,ent_kWh,ent_Hz,ent_FP,"
    "sai_V,sai_A,sai_W,sai_kWh,sai_Hz,sai_FP,bat_V,bat_A,bat_W,bat_overflow"
)
CABECALHO_OK = CABECALHO + ",ent_ok,sai_ok,bat_ok"   # firmware com validade por sensor
CABECALHO_EV = CABECALHO_OK + ",evento"              # firmware com pausa e emergencia

# Leitura acima disso e impossivel nesta bancada (quadro corrompido do PZEM, por exemplo).
# Sensor: (primeira coluna, zeros gravados quando nao ha leitura, coluna _ok)
LIMITES = {"V": 300.0, "A": 100.0, "W": 30000.0, "Hz": 70.0}
SENSORES = {
    "ent": (4, ["0.0", "0.000", "0.0", "0.000", "0.0", "0.00"], 20),
    "sai": (10, ["0.0", "0.000", "0.0", "0.000", "0.0", "0.00"], 21),
    "bat": (16, ["0.000", "0.000", "0.00", "0"], 22),
}


def _impossivel(campos, cabecalho, primeira, n):
    for nome, valor in zip(cabecalho[primeira:primeira + n], campos[primeira:primeira + n]):
        limite = LIMITES.get(nome.split("_", 1)[1])
        if limite is not None and valor and abs(float(valor)) > limite:
            return True
    return False


def descartar_leituras_impossiveis(linhas):
    """Marca como sem leitura (_ok=0, zeros) o sensor com valor impossivel.

    So vale para CSV com coluna _ok; devolve as linhas e quantos sensores foram marcados.
    """
    cabecalho = linhas[0].split(",")
    if "ent_ok" not in cabecalho:
        return linhas, 0
    saida, marcados = [linhas[0]], 0
    for linha in linhas[1:]:
        campos = linha.split(",")
        for primeira, zeros, coluna_ok in SENSORES.values():
            if _impossivel(campos, cabecalho, primeira, len(zeros)):
                campos[primeira:primeira + len(zeros)] = zeros
                campos[coluna_ok] = "0"
                marcados += 1
        saida.append(",".join(campos))
    return saida, marcados


def validar_csv(texto):
    """Devolve o CSV normalizado ou levanta ValueError."""
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    if not linhas or linhas[0] not in (CABECALHO, CABECALHO_OK, CABECALHO_EV):
        raise ValueError("Cabecalho do CSV nao reconhecido.")
    if len(linhas) < 2:
        raise ValueError("O CSV nao tem amostras.")
    colunas = len(linhas[0].split(","))
    for n, linha in enumerate(linhas[1:], start=2):
        campos = linha.split(",")
        if len(campos) != colunas:
            raise ValueError(f"Linha {n}: esperadas {colunas} colunas, ha {len(campos)}.")
        for c in campos:
            if c and not re.fullmatch(r"-?\d+(\.\d+)?", c):
                raise ValueError(f"Linha {n}: valor invalido.")
        if not all(campos[:4]):
            raise ValueError(f"Linha {n}: tempo, etapa, rede ou carga vazio.")
    linhas, marcados = descartar_leituras_impossiveis(linhas)
    if marcados:
        print(f"CSV: {marcados} leitura(s) impossivel(is) marcada(s) como sem leitura.", flush=True)
    return "\n".join(linhas) + "\n"


def salvar(rotulo, texto):
    csv = validar_csv(texto)
    rotulo = re.sub(r"[^A-Za-z0-9_-]+", "-", rotulo).strip("-_")[:40]
    base = datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + (f"_{rotulo}" if rotulo else "")
    DADOS.mkdir(exist_ok=True)
    for i in range(1, 100):
        nome = f"{base}.csv" if i == 1 else f"{base}_{i}.csv"
        try:
            with open(DADOS / nome, "x", encoding="utf-8", newline="\n") as f:  # nunca sobrescreve
                f.write(csv)
            return nome
        except FileExistsError:
            continue
    raise ValueError("Nao foi possivel gerar um nome de arquivo.")


class Pagina(BaseHTTPRequestHandler):
    def responder(self, codigo, corpo, tipo):
        dados = corpo if isinstance(corpo, bytes) else corpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(dados)

    def json(self, codigo, obj):
        self.responder(codigo, json.dumps(obj), "application/json; charset=utf-8")

    def do_GET(self):
        rota = unquote(urlsplit(self.path).path)
        if rota in ("/", "/index.html"):
            self.responder(200, (PASTA / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif rota == "/api/ensaios":
            nomes = [p.name for p in DADOS.glob("*.csv") if NOME_VALIDO.fullmatch(p.name)]
            self.json(200, sorted(nomes, reverse=True))
        elif rota.startswith("/api/ensaios/"):
            nome = rota[len("/api/ensaios/"):]
            arquivo = DADOS / nome
            if NOME_VALIDO.fullmatch(nome) and arquivo.is_file():
                self.responder(200, arquivo.read_bytes(), "text/csv; charset=utf-8")
            else:
                self.json(404, {"erro": "Ensaio nao encontrado."})
        else:
            self.json(404, {"erro": "Nao encontrado."})

    def do_POST(self):
        if urlsplit(self.path).path != "/api/ensaios":
            return self.json(404, {"erro": "Nao encontrado."})
        # Exigir JSON impede que outro site envie dados pelo navegador do usuario
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.json(415, {"erro": "Envie JSON."})
        try:
            tamanho = int(self.headers.get("Content-Length", ""))
        except ValueError:
            tamanho = -1
        if not 0 < tamanho <= TAMANHO_MAX:
            self.close_connection = True
            return self.json(413, {"erro": "Tamanho invalido (maximo 2 MB)."})
        try:
            corpo = json.loads(self.rfile.read(tamanho))
            nome = salvar(str(corpo.get("rotulo", "")), str(corpo["csv"]))
        except ValueError as e:
            return self.json(400, {"erro": str(e)})
        except (KeyError, TypeError, AttributeError):
            return self.json(400, {"erro": "Pedido invalido."})
        except OSError:
            return self.json(500, {"erro": "Falha ao gravar o arquivo."})
        self.json(201, {"nome": nome})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Pagina de resultados da bancada")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 libera para a rede local")
    ap.add_argument("--porta", type=int, default=8080)
    args = ap.parse_args()
    DADOS.mkdir(exist_ok=True)
    print(f"Pagina em http://{args.host}:{args.porta} (Ctrl+C para sair)", flush=True)
    try:
        ThreadingHTTPServer((args.host, args.porta), Pagina).serve_forever()
    except KeyboardInterrupt:
        pass
