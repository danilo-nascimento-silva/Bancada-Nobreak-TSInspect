/*
 * Teste de hardware - bancada de nobreak (ESP32 DevKit V1)
 * Operacao pelo Monitor Serial USB, 115200 baud. Pela Serial1, o Raspberry
 * recebe os dados e pode configurar, iniciar e parar o ensaio e rearmar a
 * emergencia. Retomar apos a pausa so pelo Monitor Serial: ver ProtocoloUart.ino.
 *
 * Bibliotecas: PZEM004Tv30, INA226_WE, Adafruit_NeoPixel e ArduinoJson
 * Comandos: ver menu. 's' para o ensaio e desliga todos os reles.
 *
 * ATENCAO: desligar os reles NAO garante a saida desenergizada: o nobreak
 * pode continuar alimentando pela bateria. A emergencia e o botao fisico.
 */
#include <Wire.h>
#include <INA226_WE.h>
#include <PZEM004Tv30.h>
#include <Adafruit_NeoPixel.h>
#include <ArduinoJson.h>
#include <math.h>

// ---------- Pinos e enderecos ----------
#define RELE_REDE    25      // IN1
#define RELE_CARGA   26      // IN2
#define RELE_BOTAO   32      // IN3: contato NA no lugar do botao do nobreak
#define RELE_BATERIA 33      // IN4: tensao DC da bateria do nobreak
#define RELE_CARREGADOR 4    // modulo novo, IN1: fonte 13,5 V -> diodo -> bateria
#define RELE_ON      LOW     // modulo aciona em LOW
#define RELE_OFF     HIGH

// Entradas de seguranca (pull-down externo de 10k). NAO substituem a protecao fisica.
#define EMERG_PINO     23
#define EMERG_ACIONADA HIGH    // contato NA: HIGH = emergencia (fio solto NAO e detectado)
#define PORTA_PINO     13
#define PORTA_ABERTA   LOW     // HIGH = porta fechada; LOW = aberta ou fio solto
#define FILTRO_MS      20      // o sinal precisa ficar estavel por este tempo

// Botao liga/desliga do nobreak (rele IN3)
#define PULSO_BOTAO_MS     3000   // tempo pressionado para ligar/desligar
#define ATRASO_BOTAO_MS    5000   // espera apos ligar a rede (o PZEM leva ~3 s para responder)
#define ESPERA_LIGAR_MS    10000  // limite para a saida aparecer apos o pulso
#define ESPERA_CORTE_MS    2000   // espera apos abrir os reles, antes de desligar
#define ESPERA_DESLIGAR_MS 5000   // limite para a saida sumir apos o pulso
#define SAIDA_LIGADA_V     50.0   // acima disso considera o nobreak ja ligado

// Fita de LED 12 V (FW2811, compativel com WS2811). NAO e sinal de seguranca.
#define FITA_PINO        27
#define FITA_PIXELS      57       // sobra nao causa problema se houver 1 CI a cada 3 LEDs
#define FITA_ORDEM       NEO_BRG  // se as cores sairem trocadas: NEO_RGB, NEO_GRB, ...
#define FITA_BRILHO      255      // 0 a 255
#define FITA_PISCA_MS    500
#define FITA_EMERG_MS    150
#define FALHA_MIN_MS     2000     // falha de sensor precisa durar isso para virar erro
#define RETORNO_PZEM_MS  5000     // tempo para o PZEM voltar depois que o rele fecha (medido: ~3 s)

// Carregamento da bateria pela fonte (so fora de ensaio). Corrente de carga e negativa.
#define CARGA_V_CHEIA      12.8   // tensao minima para considerar carregada (fonte 13,5 V menos o diodo)
#define CARGA_I_FIM        0.15   // corrente de carga abaixo disso = bateria nao consome mais
#define CARGA_V_VARIACAO   0.05   // variacao maxima da tensao na janela
#define CARGA_ESTAVEL_MS   300000 // tensao e corrente estaveis por 5 min -> corta
#define CARGA_V_RELIGAR    12.6   // abaixo disso por 1 min, volta a carregar
#define CARGA_RELIGAR_MS   60000
#define CARGA_I_MAX        1.5    // protecao: corrente de carga maxima
#define CARGA_V_MAX        14.6   // protecao: tensao maxima
#define CARGA_V_MIN        10.0   // protecao: abaixo disso a tensao nao esta sendo medida (VBUS?)
#define CARGA_FALHA_MS     2000   // protecao precisa durar isso
#define CARGA_TEMPO_MAX_MS (8UL * 3600000UL)
#define ASSENTAR_MS        30000  // espera apos cortar o carregador, antes do ensaio

#define PZEM_RX      19
#define PZEM_TX      18
#define END_ENTRADA  0x06
#define END_SAIDA    0x07

#define INA_END      0x44
#define SDA_PIN      21
#define SCL_PIN      22

// ---------- Calibracao do INA226 (igual ao exemplo validado) ----------
const float SHUNT_OHMS = 0.00375;
const float I_MAX_A = 20.0;
const float FATOR_CORRENTE = 1.2;
const float V_LIDO_1 = 5.27,  V_REAL_1 = 5.012;
const float V_LIDO_2 = 12.54, V_REAL_2 = 11.937;
const float GANHO_V  = (V_REAL_2 - V_REAL_1) / (V_LIDO_2 - V_LIDO_1);
const float OFFSET_V = V_REAL_1 - GANHO_V * V_LIDO_1;

// ---------- Ensaio ----------
const int NUM_ETAPAS = 6;
const char* NOME_ETAPA[NUM_ETAPAS] = {
  "Estabilizacao inicial", "Rede sem carga", "Rede com carga",
  "Bateria com carga", "Rede restaurada c/ carga", "Rede sem carga final"
};
const bool REDE_ETAPA[NUM_ETAPAS]  = {true,  true,  true, false, true, true};
const bool CARGA_ETAPA[NUM_ETAPAS] = {false, false, true, true,  true, false};
const uint32_t TEMPO_PADRAO[NUM_ETAPAS] = {5000, 10000, 40000, 40000, 20000, 10000};
const uint32_t TEMPO_RAPIDO[NUM_ETAPAS] = {1000, 1000, 2000, 2000, 1000, 1000};
const uint32_t TOTAL_MAX_MS = 900000;  // 15 min (limite do buffer do CSV)

// ---------- Estruturas ----------
struct LeituraAC {
  bool ok;
  float v, a, w, kwh, hz, fp;
};
struct LeituraBat {
  bool ok, overflow;
  float v, a, w;      // a > 0: descarga (consumo); a < 0: carga
};
struct Amostra {
  uint32_t ms;
  uint8_t etapa;      // 1..6
  uint8_t evento;     // ver EV_*
  bool rede, carga;
  LeituraAC ent, sai;
  LeituraBat bat;
};
struct Estat {
  int n;
  float soma, mn, mx;
};
enum FimFita { FIM_NENHUM, FIM_OK, FIM_ERRO };
enum Estado { MENU, TEMPOS, CONFIRMA, AGUARDANDO, LIGANDO, RODANDO, DESLIGANDO, MANUAL, PAUSADO, EMERGENCIA };
enum Evento { EV_NORMAL, EV_PAUSA, EV_RETOMADA, EV_EMERGENCIA };
enum Carregador { CR_PENDENTE, CR_CARREGANDO, CR_CHEIA, CR_FALHA };

// ---------- Variaveis ----------
PZEM004Tv30 pzemEnt, pzemSai;
INA226_WE ina226 = INA226_WE(INA_END);
bool inaConfigurado = false;
Adafruit_NeoPixel fita(FITA_PIXELS, FITA_PINO, FITA_ORDEM + NEO_KHZ800);
FimFita fimFita = FIM_NENHUM;
bool erroEnsaio = false;       // futuro: ligar tambem quando a placa for reprovada
bool falhando = false;
uint32_t inicioFalha = 0;
int testeFita = 0;             // modo manual: 0 = branco normal, 1 a 3 = R, G, B
uint32_t corFita = 0xFFFFFFFF, ultimaFita = 0;
LeituraAC ent, sai;
LeituraBat bat;

const int MAX_AMOSTRAS = 950;
Amostra amostras[MAX_AMOSTRAS];
int nAmostras = 0;

Estado estado = MENU;
uint32_t tempos[NUM_ETAPAS];
uint32_t intervaloLog = 1000;
int etapa = 0;
uint32_t inicioTeste = 0, inicioEtapa = 0, ultimoLog = 0;
bool releRede = false, releCarga = false, releBateria = false;
bool etapasIniciadas = false;
bool houveEmergencia = false;
int nPausas = 0;
bool portaAbertaAntes = false;
uint32_t inicioRede = 0, inicioCarga = 0;   // quando cada rele fechou
bool botaoPressionado = false;
bool controleRemoto = false;   // ensaio iniciado pelo Raspberry: exige mensagens dele
uint32_t inicioBotao = 0, fimBotao = 0;
uint32_t inicioFase = 0;       // fases LIGANDO e DESLIGANDO
bool pulsou = false;
bool ensaioCompleto = false;
uint32_t duracaoTeste = 0;
bool leituraContinua = false;
uint32_t ultimaContinua = 0;
uint32_t ultimoSensor = 0;
int vezSensor = 0;
Carregador estadoCarregador = CR_PENDENTE;   // carrega ao ligar o ESP32
bool releCarregador = false, cortouCarregador = false;
uint32_t inicioCarregador = 0, fimCarregador = 0;
bool janelaEstavel = false, problemaCarga = false, tensaoBaixa = false;
uint32_t inicioEstavel = 0, inicioProblema = 0, inicioBaixa = 0;
float vMinJanela = 0, vMaxJanela = 0;
char linha[100];
int nLinha = 0;
uint32_t ultimoChar = 0;

// ---------- Reles ----------
void iniciarRele(int pino) {
  // Prepara o nivel OFF antes de virar saida, para nao pulsar no boot
  pinMode(pino, INPUT_PULLUP);
  digitalWrite(pino, RELE_OFF);
  pinMode(pino, OUTPUT);
  digitalWrite(pino, RELE_OFF);
}

void setRede(bool on) {
  if (on && !releRede) inicioRede = millis();
  releRede = on;
  digitalWrite(RELE_REDE, on ? RELE_ON : RELE_OFF);
}

void setCarga(bool on) {
  if (on && !releCarga) inicioCarga = millis();
  releCarga = on;
  digitalWrite(RELE_CARGA, on ? RELE_ON : RELE_OFF);
}

void setBateria(bool on) {
  releBateria = on;
  digitalWrite(RELE_BATERIA, on ? RELE_ON : RELE_OFF);
}

void setCarregador(bool on) {
  if (on && !releCarregador) {
    inicioCarregador = millis();
    janelaEstavel = false;
    problemaCarga = false;
  }
  if (!on && releCarregador) {
    fimCarregador = millis();
    cortouCarregador = true;
  }
  releCarregador = on;
  digitalWrite(RELE_CARREGADOR, on ? RELE_ON : RELE_OFF);
}

// Confirma o nivel por FILTRO_MS, para ignorar ruido dos reles
bool nivelEstavel(int pino, int nivel) {
  for (int i = 0; i <= FILTRO_MS; i++) {
    if (digitalRead(pino) != nivel) return false;
    delay(1);
  }
  return true;
}

bool emergenciaAcionada() { return nivelEstavel(EMERG_PINO, EMERG_ACIONADA); }
// So considera fechada com sinal estavel; na duvida, aberta
bool portaFechada() { return nivelEstavel(PORTA_PINO, !PORTA_ABERTA); }

// ---------- Botao do nobreak ----------
void soltarBotao() {
  digitalWrite(RELE_BOTAO, RELE_OFF);
  botaoPressionado = false;
  fimBotao = millis();
}

void pulsarBotao() {
  if (botaoPressionado) return;
  digitalWrite(RELE_BOTAO, RELE_ON);
  botaoPressionado = true;
  inicioBotao = millis();
  Serial.printf("[INFO] Botao do nobreak pressionado (%d ms).\n", PULSO_BOTAO_MS);
}

void atualizarBotao() {
  if (botaoPressionado && millis() - inicioBotao >= PULSO_BOTAO_MS) {
    soltarBotao();
    Serial.println("[INFO] Botao do nobreak solto.");
  }
}

bool saidaLigada() {
  return sai.ok && sai.v > SAIDA_LIGADA_V;
}

// ---------- Fita de LED ----------
void mostrarFita(uint32_t cor) {
  // So reenvia se mudou, ou a cada 1 s caso a fita seja ligada depois
  if (cor == corFita && millis() - ultimaFita < 1000) return;
  corFita = cor;
  ultimaFita = millis();
  fita.fill(cor);
  fita.show();
}

void verificarErros() {
  // Com o rele aberto o PZEM fica sem tensao e nao responde: isso nao e erro.
  // Ele so e cobrado com o rele fechado e depois do tempo de retorno.
  bool cobrarEnt = releRede && millis() - inicioRede >= RETORNO_PZEM_MS;
  bool cobrarSai = estado == RODANDO && releCarga && millis() - inicioCarga >= RETORNO_PZEM_MS;
  bool f = (cobrarEnt && !ent.ok) || (cobrarSai && !sai.ok) || !bat.ok || bat.overflow;
  if (f && !falhando) inicioFalha = millis();
  falhando = f;
  if (falhando && millis() - inicioFalha >= FALHA_MIN_MS) erroEnsaio = true;
}

void atualizarFita() {
  const uint32_t APAGADO = 0;
  const uint32_t BRANCO = fita.Color(255, 255, 255);
  const uint32_t VERMELHO = fita.Color(255, 0, 0);
  const uint32_t VERDE = fita.Color(0, 255, 0);
  const uint32_t AZUL = fita.Color(0, 0, 255);
  const uint32_t AMARELO = fita.Color(255, 160, 0);
  bool aceso = (millis() / FITA_PISCA_MS) % 2 == 0;

  if (estado == EMERGENCIA) mostrarFita((millis() / FITA_EMERG_MS) % 2 == 0 ? VERMELHO : APAGADO);
  else if (estado == PAUSADO) mostrarFita(aceso ? AMARELO : APAGADO);
  else if (estado == AGUARDANDO || estado == LIGANDO || estado == RODANDO || estado == DESLIGANDO) {
    verificarErros();
    if (erroEnsaio) mostrarFita(aceso ? VERMELHO : APAGADO);
    else mostrarFita(AZUL);
  }
  else if (estado == MANUAL && testeFita == 1) mostrarFita(VERMELHO);
  else if (estado == MANUAL && testeFita == 2) mostrarFita(VERDE);
  else if (estado == MANUAL && testeFita == 3) mostrarFita(AZUL);
  else if (fimFita == FIM_ERRO) mostrarFita(aceso ? VERMELHO : APAGADO);
  else if (fimFita == FIM_OK) mostrarFita(aceso ? VERDE : APAGADO);
  else mostrarFita(BRANCO);
}

void desligarTudo() {
  soltarBotao();
  setCarga(false);
  setRede(false);
  setBateria(false);
}

// ---------- Sensores ----------
void avisarMudanca(const char* nome, bool antes, bool agora, bool energizado) {
  if (antes == agora) return;
  if (agora) Serial.printf("[INFO] %s respondendo.\n", nome);
  else if (!energizado) Serial.printf("[INFO] %s sem tensao (rele aberto): valor considerado 0.\n", nome);
  else Serial.printf("[AVISO] %s PAROU de responder (falha ou sem alimentacao). O teste continua.\n", nome);
}

void lerPzem(PZEM004Tv30 &p, LeituraAC &d, const char* nome, bool energizado) {
  bool antes = d.ok;
  // Se a primeira leitura falhar, desiste: evita acumular timeouts.
  // As demais usam o cache da biblioteca.
  d.v = p.voltage();
  d.ok = !isnan(d.v);
  if (d.ok) {
    d.a = p.current();
    d.w = p.power();
    d.kwh = p.energy();
    d.hz = p.frequency();
    d.fp = p.pf();
    d.ok = !(isnan(d.a) || isnan(d.w) || isnan(d.kwh) || isnan(d.hz) || isnan(d.fp));
  }
  avisarMudanca(nome, antes, d.ok, energizado);
}

bool iniciarINA() {
  Wire.beginTransmission(INA_END);
  if (Wire.endTransmission() != 0) return false;
  if (!ina226.init()) return false;
  ina226.setResistorRange(SHUNT_OHMS, I_MAX_A);
  ina226.setCorrectionFactor(FATOR_CORRENTE);
  ina226.setAverage(INA226_AVERAGE_64);             // 64 x 1,1 ms x 2 = ~141 ms
  ina226.setConversionTime(INA226_CONV_TIME_1100);
  ina226.setMeasureMode(INA226_CONTINUOUS);
  return true;
}

void lerINA() {
  bool antes = bat.ok;
  Wire.beginTransmission(INA_END);
  if (Wire.endTransmission() != 0) {
    inaConfigurado = false;
    bat.ok = false;
  } else if (!inaConfigurado) {
    inaConfigurado = iniciarINA();   // reconfigura; leitura so no proximo ciclo
    bat.ok = false;
  } else {
    ina226.readAndClearFlags();
    float shunt_mV = ina226.getShuntVoltage_mV();
    float vPlaca = ina226.getBusVoltage_V() * GANHO_V + OFFSET_V;
    bat.v = vPlaca + shunt_mV / 1000.0;   // lado da bateria (fonte), como no exemplo
    bat.a = ina226.getCurrent_A();
    bat.w = bat.v * bat.a;
    bat.overflow = ina226.overflow;
    bat.ok = true;
  }
  avisarMudanca("INA226 bateria", antes, bat.ok, true);
}

// Um sensor a cada 170 ms (~510 ms por volta completa)
void atualizarSensores() {
  if (millis() - ultimoSensor < 170) return;
  ultimoSensor = millis();
  if (vezSensor == 0) lerPzem(pzemEnt, ent, "PZEM entrada (0x06)", releRede);
  else if (vezSensor == 1) lerPzem(pzemSai, sai, "PZEM saida (0x07)", releCarga);
  else lerINA();
  vezSensor = (vezSensor + 1) % 3;
}

// ---------- Impressao ----------
const char* sentido(float a) {
  if (a > 0.05) return "descarga";
  if (a < -0.05) return "carga";
  return "repouso";
}

void imprimirAC(const char* nome, const LeituraAC &d) {
  if (d.ok) Serial.printf(" | %s %.1fV %.3fA %.1fW %.1fHz FP%.2f", nome, d.v, d.a, d.w, d.hz, d.fp);
  else Serial.printf(" | %s SEM RESPOSTA", nome);
}

void imprimirMedidas() {
  Serial.printf("rede=%s carga=%s bateria=%s carregador=%s", releRede ? "ON" : "OFF", releCarga ? "ON" : "OFF",
                releBateria ? "ON" : "OFF", releCarregador ? "ON" : "OFF");
  imprimirAC("ENT", ent);
  imprimirAC("SAI", sai);
  if (bat.ok) Serial.printf(" | BAT %.3fV %.3fA %.1fW (%s)%s", bat.v, bat.a, bat.w,
                            sentido(bat.a), bat.overflow ? " OVERFLOW!" : "");
  else Serial.print(" | BAT SEM RESPOSTA");
  Serial.println();
}

void menu() {
  estado = MENU;
  Serial.println("\n===== TESTE DE HARDWARE - BANCADA NOBREAK =====");
  Serial.println("1 - Ensaio padrao (125 s)");
  Serial.println("2 - Ensaio rapido (8 s)");
  Serial.println("3 - Ensaio com tempos personalizados");
  Serial.println("4 - Modo manual");
  Serial.println("5 - Imprimir CSV do ultimo ensaio");
  Serial.println("6 - Procurar enderecos dos PZEM");
  const char* nomeCarga[] = {"aguardando", "carregando", "carregada", "FALHA (ver aviso)"};
  Serial.printf("Carga da bateria: %s\n", nomeCarga[estadoCarregador]);
  Serial.println("Escolha:");
}

void menuManual() {
  Serial.println("\n--- MODO MANUAL ---");
  Serial.println("r - liga/desliga REDE     c - liga/desliga CARGA");
  Serial.println("d - liga/desliga BATERIA (DC)  g - liga/desliga CARREGADOR");
  Serial.println("b - pulsa o botao do nobreak  f - testa as cores da fita");
  Serial.println("l - ler sensores          t - leitura continua (1 s)");
  Serial.println("s - desliga os reles      m - desliga e volta ao menu");
}

// ---------- Relatorio ----------
void acumular(Estat &e, float x) {
  if (e.n == 0) { e.mn = x; e.mx = x; }
  if (x < e.mn) e.mn = x;
  if (x > e.mx) e.mx = x;
  e.soma += x;
  e.n++;
}

void imprimirEstat(const char* nome, const Estat &e, int total) {
  if (e.n == 0) Serial.printf("  %-18s sem leitura valida\n", nome);
  else Serial.printf("  %-18s media %8.3f  min %8.3f  max %8.3f  (%d/%d)\n",
                     nome, e.soma / e.n, e.mn, e.mx, e.n, total);
}

void relatorio(bool completo) {
  Serial.println("\n================ RELATORIO DO ENSAIO ================");
  Serial.printf("Situacao: %s | Duracao: %.1f s | Amostras: %d\n",
                houveEmergencia ? "PARADA DE EMERGENCIA" : completo ? "concluido" : "INTERROMPIDO",
                duracaoTeste / 1000.0, nAmostras);
  if (nPausas) Serial.printf("Pausas por porta aberta: %d (duracao inclui as pausas)\n", nPausas);
  Serial.println("Bateria: corrente positiva = descarga, negativa = carga");
  for (int e = 1; e <= NUM_ETAPAS; e++) {
    Estat s[8] = {};
    int total = 0;
    // Se a etapa foi recomecada, conta so a partir da ultima pausa
    int inicio = 0;
    for (int i = 0; i < nAmostras; i++)
      if (amostras[i].etapa == e && amostras[i].evento == EV_PAUSA) inicio = i + 1;
    for (int i = inicio; i < nAmostras; i++) {
      Amostra &m = amostras[i];
      if (m.etapa != e || m.evento != EV_NORMAL) continue;
      total++;
      if (m.ent.ok) { acumular(s[0], m.ent.v); acumular(s[1], m.ent.a); acumular(s[2], m.ent.w); }
      if (m.sai.ok) { acumular(s[3], m.sai.v); acumular(s[4], m.sai.a); acumular(s[5], m.sai.w); }
      if (m.bat.ok) { acumular(s[6], m.bat.v); acumular(s[7], m.bat.a); }
    }
    if (total == 0) continue;
    Serial.printf("\nEtapa %d - %s (rede %s, carga %s, %.1f s previstos)\n", e, NOME_ETAPA[e - 1],
                  REDE_ETAPA[e - 1] ? "ON" : "OFF", CARGA_ETAPA[e - 1] ? "ON" : "OFF",
                  tempos[e - 1] / 1000.0);
    imprimirEstat("Entrada tensao V", s[0], total);
    imprimirEstat("Entrada corrente A", s[1], total);
    imprimirEstat("Entrada potencia W", s[2], total);
    imprimirEstat("Saida tensao V", s[3], total);
    imprimirEstat("Saida corrente A", s[4], total);
    imprimirEstat("Saida potencia W", s[5], total);
    imprimirEstat("Bateria tensao V", s[6], total);
    imprimirEstat("Bateria corrente A", s[7], total);
  }
  Serial.println("=====================================================");
  Serial.println("Opcao 5 do menu imprime o CSV (some ao reiniciar o ESP32).");
}

void csvAC(const LeituraAC &d) {
  if (d.ok) Serial.printf(",%.1f,%.3f,%.1f,%.3f,%.1f,%.2f", d.v, d.a, d.w, d.kwh, d.hz, d.fp);
  else Serial.print(",0.0,0.000,0.0,0.000,0.0,0.00");   // sem leitura: ver coluna _ok
}

void imprimirCSV() {
  if (nAmostras == 0) { Serial.println("Nenhum ensaio na memoria."); return; }
  Serial.println("----- INICIO CSV -----");
  Serial.println("tempo_ms,etapa,rede,carga,ent_V,ent_A,ent_W,ent_kWh,ent_Hz,ent_FP,"
                 "sai_V,sai_A,sai_W,sai_kWh,sai_Hz,sai_FP,bat_V,bat_A,bat_W,bat_overflow,ent_ok,sai_ok,bat_ok,evento");
  for (int i = 0; i < nAmostras; i++) {
    Amostra &m = amostras[i];
    Serial.printf("%lu,%d,%d,%d", (unsigned long)m.ms, m.etapa, m.rede, m.carga);
    csvAC(m.ent);
    csvAC(m.sai);
    if (m.bat.ok) Serial.printf(",%.3f,%.3f,%.2f,%d", m.bat.v, m.bat.a, m.bat.w, m.bat.overflow);
    else Serial.print(",0.000,0.000,0.00,0");
    // 1 = leitura valida; 0 = sem leitura (os zeros acima nao sao medicao)
    // evento: 0 normal, 1 pausa (porta), 2 retomada, 3 emergencia
    Serial.printf(",%d,%d,%d,%d\n", m.ent.ok, m.sai.ok, m.bat.ok, m.evento);
  }
  Serial.println("----- FIM CSV -----");
}

// ---------- Ensaio ----------
void aplicarEtapa() {
  setRede(REDE_ETAPA[etapa]);
  setCarga(CARGA_ETAPA[etapa]);
  Serial.printf("\n>>> ETAPA %d/6 - %s (%.1f s) rede=%s carga=%s\n", etapa + 1, NOME_ETAPA[etapa],
                tempos[etapa] / 1000.0, releRede ? "ON" : "OFF", releCarga ? "ON" : "OFF");
  enviarEvento("STEP_STARTED");
}

// Reserva espaco no fim do buffer para os eventos; a emergencia tem a ultima vaga
void registrar(Evento ev) {
  int limite = ev == EV_EMERGENCIA ? MAX_AMOSTRAS : ev == EV_NORMAL ? MAX_AMOSTRAS - 30 : MAX_AMOSTRAS - 1;
  if (nAmostras >= limite) {
    static uint32_t ultimoAviso = 0;
    if (millis() - ultimoAviso > 10000) {
      ultimoAviso = millis();
      Serial.println("[AVISO] Memoria do CSV cheia: amostras nao estao sendo gravadas.");
    }
    return;
  }
  Amostra &m = amostras[nAmostras++];
  m.ms = etapasIniciadas ? millis() - inicioTeste : 0;
  m.etapa = etapa + 1;
  m.evento = ev;
  m.rede = releRede;
  m.carga = releCarga;
  m.ent = ent;
  m.sai = sai;
  m.bat = bat;
}

void ligarNobreak() {
  pulsou = false;
  falhando = false;
  inicioFase = millis();
  estado = LIGANDO;
  setBateria(true);
  setRede(true);
  Serial.println("Bateria e rede ON. Ligando o nobreak... Digite 's' para parar.");
}

// ---------- Carregamento da bateria ----------
void falhaCarregador(const char* motivo) {
  setCarregador(false);
  estadoCarregador = CR_FALHA;
  Serial.printf("[CARGA] FALHA: %s. Carregador desligado; tenta de novo apos o proximo ensaio ('g' no manual).\n", motivo);
}

void atualizarCarregador() {
  uint32_t agora = millis();

  // Protecoes: valem no automatico e no manual
  if (releCarregador) {
    const char* motivo = NULL;
    if (!bat.ok) motivo = "INA226 sem resposta";
    else if (bat.overflow) motivo = "overflow na corrente da bateria";
    else if (-bat.a > CARGA_I_MAX) motivo = "corrente de carga acima do limite";
    else if (bat.v > CARGA_V_MAX) motivo = "tensao acima do limite";
    else if (bat.v < CARGA_V_MIN) motivo = "tensao muito baixa (bateria ou VBUS desligados?)";
    if (!motivo) problemaCarga = false;
    else if (!problemaCarga) { problemaCarga = true; inicioProblema = agora; }
    else if (agora - inicioProblema >= CARGA_FALHA_MS) { falhaCarregador(motivo); return; }
    if (agora - inicioCarregador >= CARGA_TEMPO_MAX_MS) { falhaCarregador("mais de 8 h sem estabilizar"); return; }
  }

  if (estado == MANUAL) return;   // no manual so o comando 'g' liga
  bool livre = estado == MENU || estado == TEMPOS || estado == CONFIRMA;
  if (!livre) {
    if (releCarregador) setCarregador(false);
    if (estadoCarregador == CR_CARREGANDO) estadoCarregador = CR_PENDENTE;
    return;
  }

  if (estadoCarregador == CR_PENDENTE) {
    if (!bat.ok || bat.overflow) return;
    setCarregador(true);
    estadoCarregador = CR_CARREGANDO;
    Serial.printf("[CARGA] Carregando a bateria (%.2f V).\n", bat.v);
  }
  else if (estadoCarregador == CR_CARREGANDO) {
    // Carregada: tensao alta e estavel, sem a bateria consumir, por 5 min
    if (bat.ok && -bat.a < CARGA_I_FIM && bat.v >= CARGA_V_CHEIA) {
      if (!janelaEstavel) {
        janelaEstavel = true;
        inicioEstavel = agora;
        vMinJanela = vMaxJanela = bat.v;
      } else {
        vMinJanela = min(vMinJanela, bat.v);
        vMaxJanela = max(vMaxJanela, bat.v);
        if (vMaxJanela - vMinJanela > CARGA_V_VARIACAO) {
          inicioEstavel = agora;   // ainda variando: recomeca a contar
          vMinJanela = vMaxJanela = bat.v;
        } else if (agora - inicioEstavel >= CARGA_ESTAVEL_MS) {
          setCarregador(false);
          estadoCarregador = CR_CHEIA;
          tensaoBaixa = false;
          Serial.printf("[CARGA] Bateria carregada (%.2f V, %.3f A). Carregador desligado.\n", bat.v, bat.a);
        }
      }
    } else janelaEstavel = false;
  }
  else if (estadoCarregador == CR_CHEIA) {
    if (bat.ok && bat.v < CARGA_V_RELIGAR) {
      if (!tensaoBaixa) { tensaoBaixa = true; inicioBaixa = agora; }
      else if (agora - inicioBaixa >= CARGA_RELIGAR_MS) {
        estadoCarregador = CR_PENDENTE;
        Serial.printf("[CARGA] Tensao abaixo de %.1f V: vai recarregar.\n", CARGA_V_RELIGAR);
      }
    } else tensaoBaixa = false;
  }
}

void iniciarEnsaio() {
  if (!portaFechada()) {
    Serial.println("[BLOQUEADO] Feche a porta para iniciar.");
    menu();
    return;
  }
  // Liga a rede e o nobreak antes de comecar a contar as etapas
  nAmostras = 0;
  etapa = 0;
  duracaoTeste = 0;
  erroEnsaio = false;
  falhando = false;
  fimFita = FIM_NENHUM;
  etapasIniciadas = false;
  houveEmergencia = false;
  nPausas = 0;
  controleRemoto = false;
  reiniciarTelemetria();
  setCarregador(false);
  if (estadoCarregador == CR_CARREGANDO) estadoCarregador = CR_PENDENTE;
  if (cortouCarregador && millis() - fimCarregador < ASSENTAR_MS) {
    estado = AGUARDANDO;
    Serial.printf("Carregador desligado. Aguardando ate %d s para a tensao da bateria assentar ('s' cancela)...\n",
                  ASSENTAR_MS / 1000);
  } else ligarNobreak();
  enviarEvento("TEST_STARTED");
}

// Cancela o ensaio ainda na espera do carregador (nada foi energizado)
void cancelarAguardando(const char* motivo) {
  Serial.printf("Ensaio cancelado: %s.\n", motivo);
  enviarEvento("TEST_ABORTED", "ABORTED");
  menu();
}

void atualizarAguardando() {
  if (estado != AGUARDANDO || millis() - fimCarregador < ASSENTAR_MS) return;
  if (!portaFechada()) {
    cancelarAguardando("porta aberta");
    return;
  }
  ligarNobreak();
}

void comecarEtapas() {
  inicioEtapa = ultimoLog = millis();
  if (!etapasIniciadas) inicioTeste = inicioEtapa;   // na retomada o tempo continua correndo
  etapasIniciadas = true;
  estado = RODANDO;
  Serial.println("Ensaio em andamento. Digite 's' para parar.");
  aplicarEtapa();
}

void atualizarLigando() {
  if (estado != LIGANDO || botaoPressionado) return;
  if (!pulsou) {
    if (millis() - inicioFase < ATRASO_BOTAO_MS) return;
    // Um pulso com o nobreak ja ligado o desligaria
    if (saidaLigada()) {
      Serial.println("[INFO] Saida ja presente: botao nao acionado.");
      comecarEtapas();
    } else {
      pulsou = true;
      pulsarBotao();
    }
  } else if (saidaLigada()) {
    Serial.println("[INFO] Nobreak ligado: saida presente.");
    comecarEtapas();
  } else if (millis() - fimBotao >= ESPERA_LIGAR_MS) {
    Serial.println("[AVISO] Saida nao detectada apos o pulso. O teste continua.");
    enviarEvento("OUTPUT_NOT_DETECTED");
    comecarEtapas();
  }
}

void finalizar(bool cancelado) {
  desligarTudo();   // corta tambem a bateria
  estadoCarregador = CR_PENDENTE;   // recarrega depois de todo ensaio
  if (ensaioCompleto) enviarEvento("TEST_FINISHED", "FINISHED");
  else enviarEvento("TEST_ABORTED", "ABORTED");
  if (erroEnsaio) fimFita = FIM_ERRO;
  else if (ensaioCompleto && !cancelado) fimFita = FIM_OK;
  else fimFita = FIM_NENHUM;
  relatorio(ensaioCompleto);
  menu();
}

void encerrarEnsaio(bool completo) {
  duracaoTeste = etapasIniciadas ? millis() - inicioTeste : 0;
  ensaioCompleto = completo;
  // Mantem a bateria para o nobreak poder ser desligado pelo botao
  soltarBotao();
  setCarga(false);
  setRede(false);
  Serial.println(completo ? "\nEnsaio concluido. Rede e carga OFF." : "\nENSAIO INTERROMPIDO. Rede e carga OFF.");
  Serial.println("Desligando o nobreak... ('s' cancela o desligamento)");
  pulsou = false;
  inicioFase = millis();
  estado = DESLIGANDO;
  enviarEvento("TEST_STOPPING");
}

void atualizarDesligando() {
  if (estado != DESLIGANDO || botaoPressionado) return;
  if (!pulsou) {
    if (millis() - inicioFase < ESPERA_CORTE_MS) return;
    // Sem saida detectada nao pulsa: o pulso poderia LIGAR o nobreak
    if (!saidaLigada()) {
      Serial.println("[AVISO] Saida nao detectada (desligada ou PZEM sem resposta): botao nao acionado.");
      enviarEvento("SHUTDOWN_PULSE_SKIPPED");
      finalizar(false);
    } else {
      pulsou = true;
      pulsarBotao();
    }
  } else if (!saidaLigada()) {
    Serial.println("[INFO] Tensao de saida nao detectada apos o pulso. Confirme com multimetro.");
    finalizar(false);
  } else if (millis() - fimBotao >= ESPERA_DESLIGAR_MS) {
    Serial.println("[ATENCAO] A saida do nobreak continuou energizada apos o pulso. Cortando a bateria; confirme com multimetro.");
    erroEnsaio = true;
    enviarEvento("OUTPUT_STILL_ON");
    finalizar(false);
  }
}

void atualizarEnsaio() {
  if (estado != RODANDO) return;
  uint32_t agora = millis();

  if (agora - inicioEtapa >= tempos[etapa]) {
    inicioEtapa += tempos[etapa];
    etapa++;
    if (etapa >= NUM_ETAPAS) { encerrarEnsaio(true); return; }
    aplicarEtapa();
  }

  if (agora - ultimoLog >= intervaloLog) {
    ultimoLog += intervaloLog;
    registrar(EV_NORMAL);
    Serial.printf("[%6.1fs E%d] ", (agora - inicioTeste) / 1000.0, etapa + 1);
    imprimirMedidas();
  }
}

// ---------- Emergencia e porta ----------
bool ensaioAtivo() {
  return estado == AGUARDANDO || estado == LIGANDO || estado == RODANDO || estado == DESLIGANDO || estado == PAUSADO;
}

void entrarEmergencia() {
  desligarTudo();
  setCarregador(false);
  bool ativo = ensaioAtivo();
  if (ativo || estadoCarregador == CR_CARREGANDO) estadoCarregador = CR_PENDENTE;
  if (ativo) {
    houveEmergencia = true;
    ensaioCompleto = false;
    duracaoTeste = etapasIniciadas ? millis() - inicioTeste : 0;
    registrar(EV_EMERGENCIA);
  }
  estado = EMERGENCIA;
  fimFita = FIM_NENHUM;
  atualizarFita();
  enviarEvento("EMERGENCY");
  if (ativo) enviarEvento("TEST_ABORTED");   // estado EMERGENCY: nao passa por finalizar()
  Serial.println("\n!!! PARADA DE EMERGENCIA: todos os reles abertos !!!");
  if (ativo) relatorio(false);
  Serial.println("Solte o botao de emergencia e digite 'r' para rearmar, ou use o painel ('5' imprime o CSV).");
}

void entrarPausa() {
  desligarTudo();
  nPausas++;
  registrar(EV_PAUSA);
  estado = PAUSADO;
  atualizarFita();
  enviarEvento("TEST_PAUSED");
  Serial.printf("\n[PAUSA] Porta aberta na etapa %d: todos os reles abertos.\n", etapa + 1);
  Serial.println("Feche a porta e digite 'c' para recomecar a etapa, ou 's' para encerrar.");
}

void verificarSeguranca() {
  if (estado == EMERGENCIA) return;
  if (digitalRead(EMERG_PINO) == EMERG_ACIONADA && emergenciaAcionada()) {
    entrarEmergencia();
    return;
  }
  bool aberta = digitalRead(PORTA_PINO) == PORTA_ABERTA && nivelEstavel(PORTA_PINO, PORTA_ABERTA);
  if (aberta) {
    if (estado == LIGANDO || estado == RODANDO) entrarPausa();
    // Cancela na hora: fechar a porta antes do fim da espera nao pode energizar a bancada
    else if (estado == AGUARDANDO) cancelarAguardando("porta aberta");
    else if (estado == DESLIGANDO) {
      desligarTudo();
      registrar(EV_PAUSA);
      Serial.println("[PORTA] Aberta durante o desligamento: todos os reles abertos.");
      finalizar(false);
    }
    else if (releRede || releCarga || releBateria || botaoPressionado) desligarTudo();
  }
  if (aberta != portaAbertaAntes) {
    portaAbertaAntes = aberta;
    Serial.println(aberta ? "[PORTA] Aberta." : "[PORTA] Fechada.");
    enviarEvento(aberta ? "DOOR_OPENED" : "DOOR_CLOSED");
  }
}

// Comando 'r' e REARM do Raspberry. Volta ao menu, sem retomar o ensaio.
bool rearmar() {
  if (digitalRead(EMERG_PINO) == EMERG_ACIONADA || !nivelEstavel(EMERG_PINO, !EMERG_ACIONADA)) {
    Serial.println("[BLOQUEADO] O botao de emergencia ainda esta acionado.");
    return false;
  }
  Serial.println("Emergencia rearmada.");
  menu();
  enviarEvento("EMERGENCY_REARMED");
  return true;
}

void continuarEnsaio() {
  if (!portaFechada()) {
    Serial.println("[BLOQUEADO] A porta ainda esta aberta.");
    return;
  }
  registrar(EV_RETOMADA);
  Serial.printf("Retomando: a etapa %d vai recomecar.\n", etapa + 1);
  ligarNobreak();
  enviarEvento("TEST_RESUMED");
}

// ---------- Comandos ----------
// Para o que estiver em andamento: comando 's' e STOP do Raspberry
void parar() {
  if (estado == RODANDO || estado == LIGANDO) encerrarEnsaio(false);
  else if (estado == AGUARDANDO) cancelarAguardando("parado antes de energizar");
  else if (estado == DESLIGANDO) {
    Serial.println("[ATENCAO] Desligamento pelo botao cancelado: cortando a bateria.");
    finalizar(true);
  }
  else if (estado == PAUSADO) {
    duracaoTeste = etapasIniciadas ? millis() - inicioTeste : 0;
    ensaioCompleto = false;
    Serial.println("ENSAIO INTERROMPIDO durante a pausa.");
    finalizar(true);
  }
  else if (estado == EMERGENCIA) desligarTudo();
  else {
    fimFita = FIM_NENHUM;
    desligarTudo();
    if (estado == MANUAL) setCarregador(false);
    Serial.println("Reles OFF.");
    if (estado != MANUAL) menu();
  }
}

void pedirConfirmacao() {
  uint32_t total = 0;
  Serial.print("Tempos (s):");
  for (int i = 0; i < NUM_ETAPAS; i++) {
    total += tempos[i];
    Serial.printf(" %.1f", tempos[i] / 1000.0);
  }
  Serial.printf(" | total %.1f s\n", total / 1000.0);
  Serial.println("Digite 'i' para INICIAR (energiza a rede) ou outra tecla para cancelar:");
  estado = CONFIRMA;
}

void usarTempos(const uint32_t* t, uint32_t intervalo) {
  for (int i = 0; i < NUM_ETAPAS; i++) tempos[i] = t[i];
  intervaloLog = intervalo;
  pedirConfirmacao();
}

void procurarPzem() {
  Serial.println("Procurando PZEM de 0x01 a 0x10...");
  int achados = 0;
  for (int e = 0x01; e <= 0x10; e++) {
    PZEM004Tv30 p(Serial2, PZEM_RX, PZEM_TX, e);
    float v = p.voltage();
    if (!isnan(v)) {
      Serial.printf("  0x%02X respondeu: %.1f V\n", e, v);
      achados++;
    }
  }
  if (achados == 0) Serial.println("  Nenhum (o PZEM so responde com AC presente nele).");
}

void lerTemposPersonalizados(const char* txt) {
  unsigned int s[NUM_ETAPAS];
  int n = sscanf(txt, "%u %u %u %u %u %u", &s[0], &s[1], &s[2], &s[3], &s[4], &s[5]);
  bool valido = (n == NUM_ETAPAS) && strchr(txt, '-') == NULL;
  uint32_t total = 0;
  for (int i = 0; valido && i < NUM_ETAPAS; i++) {
    if (s[i] < 1 || s[i] > TOTAL_MAX_MS / 1000) valido = false;
    else total += s[i] * 1000UL;
  }
  if (!valido || total > TOTAL_MAX_MS) {
    Serial.println("Invalido: 6 inteiros >= 1, soma maxima de 900 s.");
    menu();
    return;
  }
  for (int i = 0; i < NUM_ETAPAS; i++) tempos[i] = s[i] * 1000UL;
  intervaloLog = 1000;
  pedirConfirmacao();
}

void processarLinha(const char* txt) {
  fimFita = FIM_NENHUM;   // qualquer comando encerra o verde/vermelho final
  char c = tolower(txt[0]);

  if (estado == MENU) {
    if (c == '1') usarTempos(TEMPO_PADRAO, 1000);
    else if (c == '2') usarTempos(TEMPO_RAPIDO, 500);
    else if (c == '3') {
      estado = TEMPOS;
      Serial.println("Envie os 6 tempos em segundos, separados por espaco (ex.: 5 10 40 40 20 10):");
    }
    else if (c == '4') {
      estado = MANUAL;
      setCarregador(false);
      if (estadoCarregador == CR_CARREGANDO) estadoCarregador = CR_PENDENTE;
      leituraContinua = false;
      testeFita = 0;
      menuManual();
    }
    else if (c == '5') { imprimirCSV(); menu(); }
    else if (c == '6') { procurarPzem(); menu(); }
    else menu();
  }
  else if (estado == TEMPOS) lerTemposPersonalizados(txt);
  else if (estado == CONFIRMA) {
    if (c == 'i') iniciarEnsaio();
    else { Serial.println("Cancelado."); menu(); }
  }
  else if (estado == EMERGENCIA) {
    if (c == 'r') rearmar();
    else if (c == '5') imprimirCSV();
    else Serial.println("Em emergencia: solte o botao e digite 'r' para rearmar.");
  }
  else if (estado == AGUARDANDO) Serial.println("Aguardando a bateria assentar: 's' cancela.");
  else if (estado == PAUSADO) {
    if (c == 'c') continuarEnsaio();
    else Serial.println("Pausado: feche a porta e digite 'c', ou 's' para encerrar.");
  }
  else if (estado == MANUAL) {
    if (strchr("rcdb", c) && !portaFechada()) Serial.println("[BLOQUEADO] Porta aberta.");
    else if (c == 'd') { setBateria(!releBateria); Serial.printf("BATERIA %s\n", releBateria ? "ON" : "OFF"); }
    else if (c == 'r') { setRede(!releRede); Serial.printf("REDE %s\n", releRede ? "ON" : "OFF"); }
    else if (c == 'c') { setCarga(!releCarga); Serial.printf("CARGA %s\n", releCarga ? "ON" : "OFF"); }
    else if (c == 'b') pulsarBotao();
    else if (c == 'g') {
      if (!releCarregador && estadoCarregador == CR_FALHA) estadoCarregador = CR_PENDENTE;
      setCarregador(!releCarregador);
      Serial.printf("CARREGADOR %s\n", releCarregador ? "ON" : "OFF");
    }
    else if (c == 'f') {
      const char* nome[] = {"BRANCO", "VERMELHO", "VERDE", "AZUL"};
      testeFita = (testeFita + 1) % 4;
      Serial.printf("Fita: deve estar %s\n", nome[testeFita]);
    }
    else if (c == 'l') imprimirMedidas();
    else if (c == 't') { leituraContinua = !leituraContinua; Serial.printf("Leitura continua %s\n", leituraContinua ? "ON" : "OFF"); }
    else if (c == 'm') { desligarTudo(); setCarregador(false); Serial.println("Reles OFF."); menu(); }
    else menuManual();
  }
}

void receberSerial() {
  while (Serial.available()) {
    char c = Serial.read();
    ultimoChar = millis();
    // 's' age na hora, sem esperar o fim da linha
    if (c == 's' || c == 'S') {
      nLinha = 0;
      parar();
      continue;
    }
    if (c == '\n' || c == '\r') {
      if (nLinha > 0) {
        linha[nLinha] = '\0';
        nLinha = 0;
        processarLinha(linha);
      }
    } else if (nLinha < (int)sizeof(linha) - 1) {
      linha[nLinha++] = c;
    }
  }
  // Monitor configurado sem final de linha: processa apos 300 ms de silencio.
  // Nos tempos personalizados espera mais, para quem digita em terminal.
  uint32_t espera = (estado == TEMPOS) ? 5000 : 300;
  if (nLinha > 0 && millis() - ultimoChar > espera) {
    linha[nLinha] = '\0';
    nLinha = 0;
    processarLinha(linha);
  }
}

// ---------- Arduino ----------
void setup() {
  iniciarRele(RELE_REDE);
  iniciarRele(RELE_CARGA);
  iniciarRele(RELE_BOTAO);
  iniciarRele(RELE_BATERIA);
  iniciarRele(RELE_CARREGADOR);
  pinMode(EMERG_PINO, INPUT_PULLDOWN);
  pinMode(PORTA_PINO, INPUT_PULLDOWN);
  desligarTudo();

  fita.begin();
  fita.setBrightness(FITA_BRILHO);
  atualizarFita();

  Serial.begin(115200);
  iniciarProtocolo();
  delay(300);

  pzemEnt = PZEM004Tv30(Serial2, PZEM_RX, PZEM_TX, END_ENTRADA);
  pzemSai = PZEM004Tv30(Serial2, PZEM_RX, PZEM_TX, END_SAIDA);

  Wire.begin(SDA_PIN, SCL_PIN);
  inaConfigurado = iniciarINA();
  delay(400);

  lerPzem(pzemEnt, ent, "PZEM entrada (0x06)", releRede);
  lerPzem(pzemSai, sai, "PZEM saida (0x07)", releCarga);
  lerINA();
  Serial.println("\nLeitura inicial dos sensores:");
  imprimirMedidas();
  menu();
}

void loop() {
  verificarSeguranca();
  receberSerial();
  receberPi();
  verificarEnlacePi();   // depois de ler o que ja chegou
  atualizarBotao();
  atualizarAguardando();
  atualizarLigando();
  atualizarEnsaio();
  atualizarDesligando();
  atualizarSensores();
  atualizarCarregador();
  atualizarFita();
  atualizarTelemetria();

  if (estado == MANUAL && leituraContinua && millis() - ultimaContinua >= 1000) {
    ultimaContinua = millis();
    imprimirMedidas();
  }
}
