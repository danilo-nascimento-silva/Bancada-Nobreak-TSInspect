"""Configuracao lida das variaveis de ambiente (definidas no docker-compose.yml / receitas/*.env)."""
import os


def _env(nome, padrao):
    return os.environ.get(nome, padrao)


# Gravacao
FRAME_INTERVALO_S = float(_env("FRAME_INTERVALO_S", "1.0"))  # 0 = salva todos
SAIDA = _env("SAIDA", "/ensaios")

# Camera (opcional): tamanho do pacote GigE, ex. 1400 sem jumbo frames. Vazio = padrao.
PACOTE_GEV = _env("FLIR_PACKET_SIZE", "")

# Conversao do frame bruto (TemperatureLinear10mK: 10 mK por unidade)
CONVERSAO = "celsius = raw / 100.0 - 273.15"
