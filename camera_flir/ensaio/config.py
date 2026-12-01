"""Configuracao lida das variaveis de ambiente (definidas no docker-compose.yml / receitas/*.env)."""
import json
import os


def _env(nome, padrao):
    return os.environ.get(nome, padrao)


# UART do ESP32
PORTA_UART = _env("PORTA_UART", "/dev/serial0")
BAUD = int(_env("BAUD", "115200"))

# Ensaio
TEST_ID = _env("TEST_ID", "TEST_001")
TEMPOS_MS = json.loads(_env("TEMPOS_MS", "[5000,10000,40000,40000,20000,10000]"))  # 6 etapas
TELEMETRIA_MS = int(_env("TELEMETRIA_MS", "1000"))

# Gravacao
FRAME_INTERVALO_S = float(_env("FRAME_INTERVALO_S", "1.0"))  # 0 = salva todos
PRE_ROLL_S = float(_env("PRE_ROLL_S", "5"))    # grava antes do START (placa fria)
POS_ROLL_S = float(_env("POS_ROLL_S", "10"))   # continua gravando apos o fim
SAIDA = _env("SAIDA", "/ensaios")

# Camera (opcional): tamanho do pacote GigE, ex. 1400 sem jumbo frames. Vazio = padrao.
PACOTE_GEV = _env("FLIR_PACKET_SIZE", "")

# Conversao do frame bruto (TemperatureLinear10mK: 10 mK por unidade)
CONVERSAO = "celsius = raw / 100.0 - 273.15"
