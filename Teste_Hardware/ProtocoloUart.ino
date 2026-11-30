/*
 * Envio dos dados ao Raspberry Pi pela UART (Serial1): um objeto JSON por
 * linha, terminado em '\n', 115200 8N1, 3,3 V.
 *
 * SOMENTE ENVIO: nada que chegue pela UART e lido, e o Raspberry nao
 * comanda a bancada. A operacao continua pelo Monitor Serial.
 *
 * Mensagens: EVENT (mudancas do ensaio e da porta) e TELEMETRY (periodica,
 * durante o ensaio). Ver PROTOCOLO_UART.md na raiz do projeto.
 *
 * Esta aba usa os tipos e variaveis de Teste_Hardware.ino.
 */
#include <stdarg.h>

#define PI_RX      16     // reservado: nada e recebido
#define PI_TX      17     // ligar ao RX do Raspberry
#define PI_BAUD    115200
// Maior que varias mensagens: o envio nao segura o loop (emergencia e porta).
#define PI_BUFFER  2048

static char msgPi[900];
static size_t nMsgPi = 0;
static uint32_t seqTelemetria = 0;
static uint32_t ultimaTelemetria = 0;
static uint32_t inicioComando = 0;   // quando o ensaio atual foi iniciado

static void anexar(const char* fmt, ...) {
  if (nMsgPi >= sizeof(msgPi)) return;
  va_list args;
  va_start(args, fmt);
  int n = vsnprintf(msgPi + nMsgPi, sizeof(msgPi) - nMsgPi, fmt, args);
  va_end(args);
  if (n > 0) nMsgPi += n;
}

static void enviarMensagem() {
  // Uma mensagem cortada nao e enviada: seria um JSON invalido.
  if (nMsgPi < sizeof(msgPi)) Serial1.println(msgPi);
  else Serial.println("[AVISO] Mensagem para o Raspberry grande demais: descartada.");
}

static const char* simNao(bool v) { return v ? "true" : "false"; }

const char* nomeEstado() {
  switch (estado) {
    case CONFIRMA:   return "CONFIGURED";
    case LIGANDO:    return "STARTING";
    case RODANDO:    return "RUNNING";
    case DESLIGANDO: return "STOPPING";
    case PAUSADO:    return "PAUSED";
    case EMERGENCIA: return "EMERGENCY";
    case MANUAL:     return "MANUAL";
    default:         return "IDLE";
  }
}

// Ao terminar a ultima etapa o sketch deixa "etapa" uma posicao alem dela
static int passoAtual() {
  return etapa < NUM_ETAPAS ? etapa : NUM_ETAPAS - 1;
}

// Mesmo relogio da coluna tempo_ms do CSV (0 antes das etapas)
static unsigned long tempoEnsaio() {
  return etapasIniciadas ? (unsigned long)(millis() - inicioTeste) : 0UL;
}

void iniciarProtocolo() {
  Serial1.setTxBufferSize(PI_BUFFER);   // tem que vir antes do begin()
  Serial1.begin(PI_BAUD, SERIAL_8N1, PI_RX, PI_TX);
}

// Chamar ao iniciar um ensaio novo
void reiniciarTelemetria() {
  seqTelemetria = 0;
  inicioComando = ultimaTelemetria = millis();
}

// estadoFinal: para TEST_FINISHED/TEST_ABORTED, que o sketch nao guarda em "estado"
void enviarEvento(const char* evento, const char* estadoFinal) {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"EVENT\",\"data\":{\"event\":\"%s\",\"state\":\"%s\"",
         evento, estadoFinal ? estadoFinal : nomeEstado());
  anexar(",\"step\":%d,\"elapsed_ms\":%lu,\"test_ms\":%lu}}",
         passoAtual(), (unsigned long)(millis() - inicioComando), tempoEnsaio());
  enviarMensagem();
}

void enviarEvento(const char* evento) {
  enviarEvento(evento, nullptr);
}

// Sem leitura valida os valores sao omitidos
static void anexarAC(const char* nome, const LeituraAC &d) {
  anexar(",\"%s\":{\"valid\":%s,\"simulated\":false", nome, simNao(d.ok));
  if (d.ok) {
    anexar(",\"voltage_v\":%.1f,\"current_a\":%.3f,\"power_w\":%.1f", d.v, d.a, d.w);
    anexar(",\"energy_wh\":%.0f,\"frequency_hz\":%.1f,\"power_factor\":%.2f",
           d.kwh * 1000.0, d.hz, d.fp);
  }
  anexar("}");
}

static void enviarTelemetria() {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"TELEMETRY\",\"seq\":%lu,\"data\":{", (unsigned long)++seqTelemetria);
  anexar("\"uptime_ms\":%lu,\"test_ms\":%lu,\"state\":\"%s\",\"step\":%d",
         (unsigned long)millis(), tempoEnsaio(), nomeEstado(), passoAtual());
  anexar(",\"relays\":{\"available\":true,\"grid\":%s,\"load\":%s,\"button\":%s,\"battery\":%s}",
         simNao(releRede), simNao(releCarga), simNao(botaoPressionado), simNao(releBateria));
  anexar(",\"safety\":{\"door_closed\":%s,\"emergency\":%s}",
         simNao(digitalRead(PORTA_PINO) != PORTA_ABERTA),
         simNao(digitalRead(EMERG_PINO) == EMERG_ACIONADA));
  anexarAC("input_ac", ent);
  anexarAC("output_ac", sai);
  anexar(",\"battery\":{\"valid\":%s,\"simulated\":false", simNao(bat.ok));
  if (bat.ok) {
    // corrente > 0: descarga; < 0: carga
    anexar(",\"voltage_v\":%.3f,\"current_a\":%.3f,\"power_w\":%.2f,\"overflow\":%s",
           bat.v, bat.a, bat.w, simNao(bat.overflow));
  }
  anexar("}}}");
  enviarMensagem();
}

// Chamar a cada volta do loop; usa o mesmo intervalo do CSV
void atualizarTelemetria() {
  if (!ensaioAtivo()) return;
  if (millis() - ultimaTelemetria < intervaloLog) return;
  ultimaTelemetria = millis();
  enviarTelemetria();
}
