"""
Servico da camera termica.   python3.10 -m servidor.app      (porta PORTA_WEB, padrao 8000)

/api/camera/*  gravacao comandada pelo painel da bancada. So aceita o proprio
               Raspberry (localhost): pela rede ninguem inicia nem encerra.
/  e /api/ensaios*  historico das gravacoes, visivel na rede, sem senha.

Variavel CAMERA_FALSA=1 usa a camera sintetica (teste sem hardware).
"""
import os
from urllib.parse import urlsplit

import cv2
from flask import Flask, Response, jsonify, request, send_from_directory

from ensaio.camera import Gravador, GravadorFalso
from ensaio import produtos
from ensaio.imagem import jpeg
from ensaio.sessao import CameraErro, Ocupada, SemImagem, SemSessao, Servico
from .gerente import Historico

AQUI = os.path.dirname(os.path.abspath(__file__))


def _erro(msg, codigo):
    return jsonify({"erro": msg}), codigo


def _jpg(dados):
    return Response(dados, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


def criar_app(servico, historico=None):
    app = Flask(__name__, static_folder=None)
    historico = historico or Historico()

    @app.before_request
    def so_localhost_na_camera():
        if not request.path.startswith("/api/camera/"):
            return None
        nome = urlsplit("//" + request.host).hostname
        if request.remote_addr not in ("127.0.0.1", "::1") or nome not in ("localhost", "127.0.0.1", "::1"):
            return _erro("A camera so e comandada pelo proprio Raspberry.", 403)
        # Exigir JSON impede que outro site comande pelo navegador da bancada
        if request.method == "POST" and not request.is_json:
            return _erro("Envie JSON.", 415)
        return None

    def corpo():
        d = request.get_json(silent=True)
        if not isinstance(d, dict):
            raise ValueError("pedido invalido")
        return d

    def executar(funcao):
        try:
            return jsonify(funcao(corpo()))
        except Ocupada as e:
            return _erro(str(e), 409)
        except SemSessao as e:
            return _erro(str(e), 410)
        except CameraErro as e:
            return _erro(str(e), 503)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return _erro("pedido invalido: %s" % e, 400)
        except OSError as e:
            return _erro(str(e), 500)

    @app.get("/api/camera/estado")
    def camera_estado():
        return jsonify(servico.estado())

    @app.post("/api/camera/iniciar")
    def camera_iniciar():
        return executar(lambda d: servico.iniciar(str(d.get("placa") or ""), d.get("tempos_ms"),
                                                  d.get("produto") or None))

    @app.post("/api/camera/dados")
    def camera_dados():
        return executar(lambda d: servico.dados(d.get("sessao"), d.get("eventos", []), d.get("telemetria", [])))

    @app.post("/api/camera/encerrar")
    def camera_encerrar():
        return executar(lambda d: servico.encerrar(d.get("sessao"), d.get("resultado")))

    @app.get("/api/camera/imagem")
    def camera_imagem():
        caminho = servico.imagem_atual()
        if not caminho:
            return _erro("sem imagem", 404)
        try:
            return _jpg(jpeg(cv2.imread(caminho, cv2.IMREAD_UNCHANGED)))
        except (FileNotFoundError, OSError) as e:
            return _erro(str(e), 404)

    @app.get("/api/camera/previa")
    def camera_previa():
        """Imagem ao vivo para enquadrar e desenhar regioes; abre a camera sob demanda."""
        try:
            raw = servico.previa()
            return _jpg(jpeg(raw, None, request.args.get("lo", type=float), request.args.get("hi", type=float)))
        except SemImagem as e:
            return jsonify({"erro": str(e), "abrindo": True}), 503
        except CameraErro as e:
            return _erro(str(e), 502)

    @app.get("/api/camera/produtos")
    def produtos_listar():
        return jsonify(produtos.listar())

    @app.get("/api/camera/produtos/<ident>")
    def produtos_ler(ident):
        try:
            return jsonify(produtos.ler(ident))
        except FileNotFoundError:
            return _erro("produto inexistente", 404)
        except ValueError as e:
            return _erro(str(e), 400)

    @app.post("/api/camera/produtos")
    def produtos_salvar():
        try:
            return jsonify({"id": produtos.salvar(corpo())})
        except ValueError as e:
            return _erro(str(e), 400)
        except OSError as e:
            return _erro(str(e), 500)

    @app.post("/api/camera/produtos/<ident>/apagar")
    def produtos_apagar(ident):
        try:
            produtos.apagar(ident)
            return jsonify({})
        except FileNotFoundError:
            return _erro("produto inexistente", 404)
        except ValueError as e:
            return _erro(str(e), 400)
        except OSError as e:
            return _erro(str(e), 500)

    @app.get("/")
    def index():
        return send_from_directory(os.path.join(AQUI, "static"), "index.html")

    @app.get("/api/ensaios")
    def api_ensaios():
        return jsonify(historico.listar_ensaios())

    @app.get("/api/ensaios/<nome>")
    def api_ensaio(nome):
        try:
            return jsonify(historico.detalhe(nome))
        except (ValueError, FileNotFoundError) as e:
            return _erro(str(e), 404)

    @app.get("/api/ensaios/<nome>/imagem/<int:n>")
    def api_imagem(nome, n):
        try:
            return _jpg(historico.imagem(nome, n, request.args.get("rois", "1") != "0",
                                         request.args.get("lo", type=float), request.args.get("hi", type=float)))
        except (ValueError, FileNotFoundError) as e:
            return _erro(str(e), 404)

    return app


def main():
    falsa = os.environ.get("CAMERA_FALSA") == "1"
    servico = Servico(GravadorFalso if falsa else Gravador, "falsa" if falsa else "real")
    criar_app(servico).run(host="0.0.0.0", port=int(os.environ.get("PORTA_WEB", "8000")), threaded=True)


if __name__ == "__main__":
    main()
