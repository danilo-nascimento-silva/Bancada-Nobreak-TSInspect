"""
Gerente de testes (web). Executar:   python3.10 -m servidor.app      (porta PORTA_WEB, padrao 8000)

Sem autenticacao: use apenas em rede de laboratorio confiavel.
"""
import os

from flask import Flask, Response, jsonify, request, send_from_directory

from ensaio import receita as rc
from .gerente import Gerente, Ocupado

AQUI = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, static_folder=None)
gerente = Gerente()


def _erro(msg, codigo):
    return jsonify({"erro": msg}), codigo


@app.get("/")
def index():
    return send_from_directory(os.path.join(AQUI, "static"), "index.html")


@app.get("/api/receitas")
def api_receitas():
    return jsonify(rc.listar())


@app.get("/api/receitas/<nome>")
def api_receita(nome):
    try:
        return jsonify(rc.carregar(nome))
    except (ValueError, OSError) as e:
        return _erro(str(e), 404)


@app.get("/api/estado")
def api_estado():
    return jsonify(gerente.snapshot())


@app.post("/api/iniciar")
def api_iniciar():
    d = request.get_json(silent=True) or {}
    try:
        test_id = gerente.iniciar(d.get("receita", ""), d.get("placa"), d.get("esp32", "simulado"),
                                  d.get("camera", "real"))
        return jsonify({"ok": True, "test_id": test_id}), 202
    except Ocupado as e:
        return _erro(str(e), 409)
    except (ValueError, OSError) as e:
        return _erro(str(e), 400)


@app.post("/api/cancelar")
def api_cancelar():
    return jsonify({"ok": gerente.pedir_cancelamento()})


@app.get("/api/ensaios")
def api_ensaios():
    return jsonify(gerente.listar_ensaios())


@app.get("/api/ensaios/<nome>")
def api_ensaio(nome):
    try:
        return jsonify(gerente.detalhe(nome))
    except (ValueError, FileNotFoundError) as e:
        return _erro(str(e), 404)


@app.get("/api/ensaios/<nome>/imagem/<int:n>")
def api_imagem(nome, n):
    try:
        lo = request.args.get("lo", type=float)
        hi = request.args.get("hi", type=float)
        jpg = gerente.imagem(nome, n, request.args.get("rois", "1") != "0", lo, hi)
        return Response(jpg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
    except (ValueError, FileNotFoundError) as e:
        return _erro(str(e), 404)


def main():
    app.run(host="0.0.0.0", port=int(os.environ.get("PORTA_WEB", "8000")), threaded=True)


if __name__ == "__main__":
    main()
