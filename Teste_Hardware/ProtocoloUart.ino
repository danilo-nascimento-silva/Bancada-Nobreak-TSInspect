/*
 * Comunicacao com o Raspberry Pi pela UART (Serial1): um objeto JSON por
 * linha, terminado em '\n', 115200 8N1, 3,3 V.
 *
 * Envia: EVENT (mudancas do ensaio e da porta), TELEMETRY (periodica,
 * durante o ensaio) e as respostas ACK, STATUS e ERROR.
 * Recebe: PING, GET_STATUS, CONFIG, START, STOP e REARM. Retomar apos a
 * pausa fica so no Monitor Serial.
 *
 * Num ensaio iniciado pelo Raspberry, ficar PI_TIMEOUT_MS sem mensagem dele
 * para o ensaio. Isso NAO substitui a emergencia nem a protecao fisica.
 *
 * Ver PROTOCOLO_UART.md na raiz do projeto.
 *
 * Esta aba usa os tipos e variaveis de Teste_Hardware.ino.
 */
#include <stdarg.h>
#include <driver/gpio.h>

#define PI_RX      16     // ligar ao TX do Raspberry
#define PI_TX      17     // ligar ao RX do Raspberry
#define PI_BAUD    115200
// Maior que varias mensagens: o envio nao segura o loop (emergencia e porta).
#define PI_BUFFER  2048
#define PI_BUFFER_RX   1024
#define PI_LINHA_MAX   256
#define PI_TIMEOUT_MS  3000   // o Raspberry envia PING a cada 1 s

static char msgPi[900];
static size_t nMsgPi = 0;
static uint32_t seqTelemetria = 0;
static uint32_t ultimaTelemetria = 0;
static uint32_t inicioComando = 0;   // quando o ensaio atual foi iniciado

static char linhaPi[PI_LINHA_MAX + 1];
static size_t nLinhaPi = 0;
static bool descartandoPi = false;
static uint32_t ultimaMsgPi = 0;     // ultima mensagem valida do Raspberry
static uint32_t temposPi[NUM_ETAPAS];
static bool temReceitaPi = false;    // CONFIG recebido e ainda nao usado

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
    case AGUARDANDO: return "STARTING";   // espera do carregador antes de energizar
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
  Serial1.setRxBufferSize(PI_BUFFER_RX);
  Serial1.begin(PI_BAUD, SERIAL_8N1, PI_RX, PI_TX);
  // Sem o fio, o RX fica em repouso em vez de receber ruido.
  // pinMode() aqui desligaria o pino da UART.
  gpio_pullup_en((gpio_num_t)PI_RX);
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

static void anexarRelesESeguranca() {
  anexar(",\"relays\":{\"available\":true,\"grid\":%s,\"load\":%s,\"button\":%s,\"battery\":%s,\"charger\":%s}",
         simNao(releRede), simNao(releCarga), simNao(botaoPressionado), simNao(releBateria),
         simNao(releCarregador));
  anexar(",\"safety\":{\"door_closed\":%s,\"emergency\":%s}",
         simNao(digitalRead(PORTA_PINO) != PORTA_ABERTA),
         simNao(digitalRead(EMERG_PINO) == EMERG_ACIONADA));
}

static void enviarTelemetria() {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"TELEMETRY\",\"seq\":%lu,\"data\":{", (unsigned long)++seqTelemetria);
  anexar("\"uptime_ms\":%lu,\"test_ms\":%lu,\"state\":\"%s\",\"step\":%d",
         (unsigned long)millis(), tempoEnsaio(), nomeEstado(), passoAtual());
  anexarRelesESeguranca();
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

// ---------- Respostas ----------
static void responderOk(long id, const char* comando) {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"ACK\",\"id\":%ld,\"data\":{\"command\":\"%s\"", id, comando);
  anexar(",\"status\":\"OK\",\"state\":\"%s\"}}", nomeEstado());
  enviarMensagem();
}

// "mensagem" e sempre um texto fixo do firmware, sem aspas
static void responderErro(long id, const char* mensagem) {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"ERROR\",\"id\":%ld,\"data\":{\"message\":\"%s\"}}", id, mensagem);
  enviarMensagem();
}

static void responderStatus(long id) {
  nMsgPi = 0;
  anexar("{\"v\":1,\"type\":\"STATUS\",\"id\":%ld,\"data\":{\"state\":\"%s\"", id, nomeEstado());
  anexar(",\"configured\":%s,\"remote\":%s", simNao(temReceitaPi),
         simNao(controleRemoto && ensaioAtivo()));
  anexarRelesESeguranca();
  anexar("}}");
  enviarMensagem();
}

// ---------- Comandos do Raspberry ----------
// A receita fica separada dos tempos do menu, para um nao alterar o outro
static void comandoConfig(long id, JsonVariantConst dados) {
  if (ensaioAtivo() || estado == EMERGENCIA) {
    responderErro(id, "Ensaio em andamento ou emergencia");
    return;
  }
  temReceitaPi = false;   // um CONFIG recusado nao deixa valer o anterior
  JsonArrayConst etapas = dados["steps_ms"];
  if (etapas.size() != NUM_ETAPAS) {
    responderErro(id, "steps_ms deve ter 6 tempos");
    return;
  }
  uint32_t novos[NUM_ETAPAS];
  uint32_t total = 0;
  for (int i = 0; i < NUM_ETAPAS; i++) {
    JsonVariantConst v = etapas[i];
    long ms = v.is<long>() ? v.as<long>() : 0;
    if (ms < 1000 || ms > (long)TOTAL_MAX_MS) {
      responderErro(id, "Cada tempo deve ser inteiro, de 1000 a 900000 ms");
      return;
    }
    novos[i] = ms;
    total += ms;
  }
  if (total > TOTAL_MAX_MS) {
    responderErro(id, "Soma dos tempos acima de 900000 ms");
    return;
  }
  for (int i = 0; i < NUM_ETAPAS; i++) temposPi[i] = novos[i];
  temReceitaPi = true;
  Serial.printf("[PI] Receita recebida (total %.1f s).\n", total / 1000.0);
  responderOk(id, "CONFIG");
}

// ENERGIZA a bancada
static void comandoStart(long id) {
  if (!temReceitaPi) responderErro(id, "Envie CONFIG antes do START");
  // So com o Monitor Serial parado no menu: nao atropela quem opera no local
  else if (estado != MENU) responderErro(id, "Bancada ocupada: o Monitor Serial precisa estar no menu");
  else if (emergenciaAcionada()) responderErro(id, "Emergencia acionada");
  else if (!portaFechada()) responderErro(id, "Porta aberta");
  else {
    uint32_t total = 0;
    for (int i = 0; i < NUM_ETAPAS; i++) {
      tempos[i] = temposPi[i];
      total += temposPi[i];
    }
    // Mesmos intervalos do menu; o buffer do CSV comporta 900 s a cada 1 s
    intervaloLog = total <= 60000 ? 500 : 1000;
    temReceitaPi = false;   // cada ensaio exige um CONFIG novo
    Serial.println("\n[PI] Ensaio iniciado pelo Raspberry.");
    iniciarEnsaio();
    if (!ensaioAtivo()) {   // a porta abriu entre as duas verificacoes
      responderErro(id, "Porta aberta");
      return;
    }
    controleRemoto = true;
    responderOk(id, "START");
  }
}

// Aceito para qualquer ensaio, inclusive o iniciado no Monitor Serial
static void comandoStop(long id) {
  // Repetir o STOP durante o desligamento nao pode cortar a bateria no meio do pulso
  if (estado != DESLIGANDO) {
    Serial.println("[PI] STOP recebido.");
    parar();
  }
  responderOk(id, "STOP");
}

// So com o botao fisico solto. Nao retoma o ensaio, mas o carregador pode religar.
static void comandoRearm(long id) {
  if (estado != EMERGENCIA) {
    responderErro(id, "Nao ha emergencia para rearmar");
    return;
  }
  Serial.println("[PI] Pedido de rearme recebido.");
  if (rearmar()) responderOk(id, "REARM");
  else responderErro(id, "O botao de emergencia ainda esta acionado");
}

static void processarMensagemPi(const char* txt) {
  JsonDocument doc;
  if (deserializeJson(doc, txt)) {
    responderErro(0, "JSON invalido");
    return;
  }
  const char* tipo = doc["type"];
  if (!doc["v"].is<int>() || !doc["id"].is<long>() || tipo == nullptr) {
    responderErro(0, "Cabecalho invalido");
    return;
  }
  long id = doc["id"];
  if (doc["v"].as<int>() != 1) {
    responderErro(id, "Versao nao suportada");
    return;
  }
  ultimaMsgPi = millis();

  if (strcmp(tipo, "PING") == 0) responderOk(id, "PING");
  else if (strcmp(tipo, "GET_STATUS") == 0) responderStatus(id);
  else if (strcmp(tipo, "CONFIG") == 0) comandoConfig(id, doc["data"]);
  else if (strcmp(tipo, "START") == 0) comandoStart(id);
  else if (strcmp(tipo, "STOP") == 0) comandoStop(id);
  else if (strcmp(tipo, "REARM") == 0) comandoRearm(id);
  else responderErro(id, "Comando desconhecido");
}

// Trata no maximo uma mensagem e um numero limitado de bytes por volta:
// um fluxo continuo na UART nao pode atrasar a emergencia e a porta.
void receberPi() {
  for (int lidos = 0; lidos < PI_LINHA_MAX && Serial1.available(); lidos++) {
    char c = Serial1.read();
    if (c == '\n') {
      bool completa = !descartandoPi && nLinhaPi > 0;
      linhaPi[nLinhaPi] = '\0';
      nLinhaPi = 0;
      descartandoPi = false;
      if (completa) {
        processarMensagemPi(linhaPi);
        return;
      }
    } else if (c != '\r' && !descartandoPi) {
      if (nLinhaPi < PI_LINHA_MAX) linhaPi[nLinhaPi++] = c;
      else {
        nLinhaPi = 0;
        descartandoPi = true;   // ignora ate o fim da linha
        responderErro(0, "Mensagem muito grande");
      }
    }
  }
}

// Heartbeat: so vale para ensaio iniciado pelo Raspberry, mesmo depois de
// retomado no Monitor Serial
void verificarEnlacePi() {
  if (!ensaioAtivo()) {
    controleRemoto = false;
    return;
  }
  if (!controleRemoto || millis() - ultimaMsgPi <= PI_TIMEOUT_MS) return;
  controleRemoto = false;   // age uma vez so
  Serial.println("\n[PI] Sem mensagem do Raspberry: parando o ensaio.");
  enviarEvento("LINK_LOST");
  // Se ja esta desligando, deixa terminar: parar() cortaria a bateria no meio
  if (estado != DESLIGANDO) parar();
}
