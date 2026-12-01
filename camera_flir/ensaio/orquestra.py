"""Roteiro do ensaio: configura o ESP32, grava a camera sincronizada, registra tudo e analisa."""
from datetime import datetime

from . import analise, config
from .esp32 import EVENTOS_FINAIS, Esp32Erro
from .registro import Registro


def executar_ensaio(gravador, esp, origem_esp32, receita, test_id, placa=None, origem_camera="real",
                    relatar=None, cancelar=None):
    """
    Roda um ensaio completo e retorna a pasta gravada.

    receita   : dict de receita.carregar()/da_config()
    relatar   : callback opcional relatar(fase, **info) para acompanhar o andamento.
                fases: "configurando", "pre_roll", "rodando", "pos_roll", "analisando", "concluido"
                       e, durante o ensaio, "evento" (evento=, etapa=) e "telemetria" (dados=).
    cancelar  : threading.Event; ligado, o ensaio e interrompido (STOP no ESP32) e gravado como CANCELADO.
    """
    def rel(fase, **info):
        if relatar:
            relatar(fase, **info)

    cam = receita["camera"]
    tempos = receita["etapas_ms"]
    gravador.intervalo_s = cam["intervalo_s"]
    esp.cancelar = cancelar

    rel("configurando")
    esp.ping()
    esp.configurar(tempos, receita["telemetria_ms"])
    st = esp.status()
    if not (st.get("state") == "CONFIGURED" and st.get("steps_ms") == tempos):
        raise Esp32Erro("receita nao confere: %s" % st)

    pasta, inicio = gravador.comecar_gravacao(test_id)
    reg = Registro(gravador, pasta)

    def ao_evento(nome, d):
        reg.evento(nome, d)
        rel("evento", evento=nome, etapa=d.get("step"), elapsed_ms=d.get("elapsed_ms"))

    def ao_telemetria(d):
        reg.telemetria(d)
        rel("telemetria", dados=d)

    esp.on_evento, esp.on_telemetria = ao_evento, ao_telemetria

    meta = {
        "test_id": test_id, "placa": placa, "inicio": inicio.isoformat(timespec="seconds"),
        "esp32": origem_esp32, "camera": origem_camera,
        "receita": receita, "conversao": config.CONVERSAO,
        "emissividade": cam.get("emissividade"), "distancia_m": cam.get("distancia_m"),
        "resultado": None, "veredito": None,
    }
    reg.metadados(meta)

    resultado = None
    try:
        print("Pre-roll de %.0f s (placa fria)..." % cam["pre_roll_s"])
        rel("pre_roll")
        esp.escutar(cam["pre_roll_s"])

        if cancelar is not None and cancelar.is_set():
            resultado = "CANCELADO"
        else:
            reg.evento("START_ENVIADO")
            rel("rodando")
            esp.iniciar(test_id)
            resultado = esp.monitorar(sum(tempos) / 1000.0 + 12)
            print("Resultado:", resultado)
            if cancelar is not None and cancelar.is_set() and resultado == "TEST_ABORTED":
                resultado = "CANCELADO"

            print("Pos-roll de %.0f s..." % cam["pos_roll_s"])
            rel("pos_roll")
            esp.escutar(cam["pos_roll_s"])
    except KeyboardInterrupt:
        print("Interrompido pelo usuario.")
        resultado = "INTERROMPIDO"
    finally:
        # Seguranca: se o ensaio nao chegou ao fim, manda STOP (desliga os reles da bancada).
        if resultado not in EVENTOS_FINAIS and resultado != "CANCELADO":
            try:
                esp.parar()
                esp.escutar(1.0)
            except Exception as e:
                print("Aviso: nao foi possivel enviar STOP:", e)
        gravador.parar_gravacao()
        reg.fechar()
        meta["fim"] = datetime.now().isoformat(timespec="seconds")
        meta["resultado"] = resultado
        meta["frames_salvos"] = gravador.n
        meta["frames_incompletos"] = gravador.incompletos

    if resultado == "TEST_FINISHED":
        rel("analisando")
        try:
            res = analise.analisar_ensaio(pasta, receita)
            meta["veredito"] = res["veredito"]
            print("Veredito:", res["veredito"])
        except analise.SemDados as e:
            meta["veredito"] = "sem_dados"
            print("Analise nao realizada:", e)
        except Exception as e:  # a gravacao nao pode se perder por falha na analise
            meta["veredito"] = "erro_analise"
            print("Erro na analise:", e)
    else:
        meta["veredito"] = "nao_concluido"

    Registro.escrever_metadados_em(pasta, meta)
    rel("concluido", pasta=pasta, resultado=resultado, veredito=meta["veredito"])
    print("Ensaio gravado em", pasta)
    return pasta
