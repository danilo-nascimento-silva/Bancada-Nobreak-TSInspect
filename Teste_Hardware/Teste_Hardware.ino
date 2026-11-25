/*
 * Teste de hardware - bancada de nobreak (ESP32 DevKit V1)
 * Sem Raspberry. Operacao pelo Monitor Serial USB, 115200 baud.
 *
 * Bibliotecas: PZEM004Tv30 e INA226_WE
 * Comandos: ver menu. 's' para o ensaio e desliga todos os reles.
 *
 * ATENCAO: desligar os reles NAO garante a saida desenergizada: o nobreak
 * pode continuar alimentando pela bateria. A emergencia e o botao fisico.
 */
#include <Wire.h>
#include <INA226_WE.h>
#include <PZEM004Tv30.h>
#include <math.h>

// ---------- Pinos e enderecos ----------
#define RELE_REDE    25      // IN1
#define RELE_CARGA   26      // IN2
#define RELE_BOTAO   32      // IN3: contato NA no lugar do botao do nobreak
#define RELE_RES4    33      // IN4 (reserva, sempre OFF)
#define RELE_ON      LOW     // modulo aciona em LOW
#define RELE_OFF     HIGH

// Botao liga/desliga do nobreak (rele IN3)
#define PULSO_BOTAO_MS     3000   // tempo pressionado para ligar/desligar
#define ATRASO_BOTAO_MS    1000   // espera apos ligar a rede
#define ESPERA_LIGAR_MS    10000  // limite para a saida aparecer apos o pulso
#define ESPERA_CORTE_MS    2000   // espera apos abrir os reles, antes de desligar
#define ESPERA_DESLIGAR_MS 5000   // limite para a saida sumir apos o pulso
#define SAIDA_LIGADA_V     50.0   // acima disso considera o nobreak ja ligado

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
  bool rede, carga;
  LeituraAC ent, sai;
  LeituraBat bat;
};
struct Estat {
  int n;
  float soma, mn, mx;
};
enum Estado { MENU, TEMPOS, CONFIRMA, LIGANDO, RODANDO, DESLIGANDO, MANUAL };

// ---------- Variaveis ----------
PZEM004Tv30 pzemEnt, pzemSai;
INA226_WE ina226 = INA226_WE(INA_END);
bool inaConfigurado = false;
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
bool releRede = false, releCarga = false;
bool botaoPressionado = false;
uint32_t inicioBotao = 0, fimBotao = 0;
uint32_t inicioFase = 0;       // fases LIGANDO e DESLIGANDO
bool pulsou = false;
bool ensaioCompleto = false;
uint32_t duracaoTeste = 0;
bool leituraContinua = false;
uint32_t ultimaContinua = 0;
uint32_t ultimoSensor = 0;
int vezSensor = 0;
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
  releRede = on;
  digitalWrite(RELE_REDE, on ? RELE_ON : RELE_OFF);
}

void setCarga(bool on) {
  releCarga = on;
  digitalWrite(RELE_CARGA, on ? RELE_ON : RELE_OFF);
}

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

void desligarTudo() {
  soltarBotao();
  setCarga(false);
  setRede(false);
  digitalWrite(RELE_RES4, RELE_OFF);
}

// ---------- Sensores ----------
void avisarMudanca(const char* nome, bool antes, bool agora) {
  if (antes == agora) return;
  if (agora) Serial.printf("[INFO] %s respondendo.\n", nome);
  else Serial.printf("[AVISO] %s PAROU de responder (falha ou sem alimentacao). O teste continua.\n", nome);
}

void lerPzem(PZEM004Tv30 &p, LeituraAC &d, const char* nome) {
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
  avisarMudanca(nome, antes, d.ok);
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
  avisarMudanca("INA226 bateria", antes, bat.ok);
}

// Um sensor a cada 170 ms (~510 ms por volta completa)
void atualizarSensores() {
  if (millis() - ultimoSensor < 170) return;
  ultimoSensor = millis();
  if (vezSensor == 0) lerPzem(pzemEnt, ent, "PZEM entrada (0x06)");
  else if (vezSensor == 1) lerPzem(pzemSai, sai, "PZEM saida (0x07)");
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
  Serial.printf("rede=%s carga=%s", releRede ? "ON" : "OFF", releCarga ? "ON" : "OFF");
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
  Serial.println("Escolha:");
}

void menuManual() {
  Serial.println("\n--- MODO MANUAL ---");
  Serial.println("r - liga/desliga REDE     c - liga/desliga CARGA");
  Serial.println("b - pulsa o botao do nobreak");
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
                completo ? "concluido" : "INTERROMPIDO",
                duracaoTeste / 1000.0, nAmostras);
  Serial.println("Bateria: corrente positiva = descarga, negativa = carga");
  for (int e = 1; e <= NUM_ETAPAS; e++) {
    Estat s[8] = {};
    int total = 0;
    for (int i = 0; i < nAmostras; i++) {
      Amostra &m = amostras[i];
      if (m.etapa != e) continue;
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
                 "sai_V,sai_A,sai_W,sai_kWh,sai_Hz,sai_FP,bat_V,bat_A,bat_W,bat_overflow,ent_ok,sai_ok,bat_ok");
  for (int i = 0; i < nAmostras; i++) {
    Amostra &m = amostras[i];
    Serial.printf("%lu,%d,%d,%d", (unsigned long)m.ms, m.etapa, m.rede, m.carga);
    csvAC(m.ent);
    csvAC(m.sai);
    if (m.bat.ok) Serial.printf(",%.3f,%.3f,%.2f,%d", m.bat.v, m.bat.a, m.bat.w, m.bat.overflow);
    else Serial.print(",0.000,0.000,0.00,0");
    // 1 = leitura valida; 0 = sem leitura (os zeros acima nao sao medicao)
    Serial.printf(",%d,%d,%d\n", m.ent.ok, m.sai.ok, m.bat.ok);
  }
  Serial.println("----- FIM CSV -----");
}

// ---------- Ensaio ----------
void aplicarEtapa() {
  setRede(REDE_ETAPA[etapa]);
  setCarga(CARGA_ETAPA[etapa]);
  Serial.printf("\n>>> ETAPA %d/6 - %s (%.1f s) rede=%s carga=%s\n", etapa + 1, NOME_ETAPA[etapa],
                tempos[etapa] / 1000.0, releRede ? "ON" : "OFF", releCarga ? "ON" : "OFF");
}

void iniciarEnsaio() {
  // Liga a rede e o nobreak antes de comecar a contar as etapas
  nAmostras = 0;
  etapa = 0;
  duracaoTeste = 0;
  pulsou = false;
  inicioFase = millis();
  estado = LIGANDO;
  setRede(true);
  Serial.println("Rede ON. Ligando o nobreak... Digite 's' para parar.");
}

void comecarEtapas() {
  inicioTeste = inicioEtapa = ultimoLog = millis();
  estado = RODANDO;
  Serial.println("Ensaio iniciado. Digite 's' para parar.");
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
    comecarEtapas();
  }
}

void finalizar() {
  soltarBotao();
  relatorio(ensaioCompleto);
  menu();
}

void encerrarEnsaio(bool completo) {
  duracaoTeste = (estado == RODANDO) ? millis() - inicioTeste : 0;
  ensaioCompleto = completo;
  desligarTudo();
  Serial.println(completo ? "\nEnsaio concluido. Reles OFF." : "\nENSAIO INTERROMPIDO. Reles OFF.");
  Serial.println("Desligando o nobreak... ('s' cancela o desligamento)");
  pulsou = false;
  inicioFase = millis();
  estado = DESLIGANDO;
}

void atualizarDesligando() {
  if (estado != DESLIGANDO || botaoPressionado) return;
  if (!pulsou) {
    if (millis() - inicioFase < ESPERA_CORTE_MS) return;
    // Sem saida detectada nao pulsa: o pulso poderia LIGAR o nobreak
    if (!saidaLigada()) {
      Serial.println("[AVISO] Saida nao detectada (desligada ou PZEM sem resposta): botao nao acionado.");
      finalizar();
    } else {
      pulsou = true;
      pulsarBotao();
    }
  } else if (!saidaLigada()) {
    Serial.println("[INFO] Tensao de saida nao detectada apos o pulso. Confirme com multimetro.");
    finalizar();
  } else if (millis() - fimBotao >= ESPERA_DESLIGAR_MS) {
    Serial.println("[ATENCAO] A saida do nobreak CONTINUA ENERGIZADA.");
    finalizar();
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
    if (nAmostras < MAX_AMOSTRAS) {
      Amostra &m = amostras[nAmostras++];
      m.ms = agora - inicioTeste;
      m.etapa = etapa + 1;
      m.rede = releRede;
      m.carga = releCarga;
      m.ent = ent;
      m.sai = sai;
      m.bat = bat;
    }
    Serial.printf("[%6.1fs E%d] ", (agora - inicioTeste) / 1000.0, etapa + 1);
    imprimirMedidas();
  }
}

// ---------- Comandos ----------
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
  char c = tolower(txt[0]);

  if (estado == MENU) {
    if (c == '1') usarTempos(TEMPO_PADRAO, 1000);
    else if (c == '2') usarTempos(TEMPO_RAPIDO, 500);
    else if (c == '3') {
      estado = TEMPOS;
      Serial.println("Envie os 6 tempos em segundos, separados por espaco (ex.: 5 10 40 40 20 10):");
    }
    else if (c == '4') { estado = MANUAL; leituraContinua = false; menuManual(); }
    else if (c == '5') { imprimirCSV(); menu(); }
    else if (c == '6') { procurarPzem(); menu(); }
    else menu();
  }
  else if (estado == TEMPOS) lerTemposPersonalizados(txt);
  else if (estado == CONFIRMA) {
    if (c == 'i') iniciarEnsaio();
    else { Serial.println("Cancelado."); menu(); }
  }
  else if (estado == MANUAL) {
    if (c == 'r') { setRede(!releRede); Serial.printf("REDE %s\n", releRede ? "ON" : "OFF"); }
    else if (c == 'c') { setCarga(!releCarga); Serial.printf("CARGA %s\n", releCarga ? "ON" : "OFF"); }
    else if (c == 'b') pulsarBotao();
    else if (c == 'l') imprimirMedidas();
    else if (c == 't') { leituraContinua = !leituraContinua; Serial.printf("Leitura continua %s\n", leituraContinua ? "ON" : "OFF"); }
    else if (c == 'm') { desligarTudo(); Serial.println("Reles OFF."); menu(); }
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
      if (estado == RODANDO || estado == LIGANDO) encerrarEnsaio(false);
      else if (estado == DESLIGANDO) {
        Serial.println("[ATENCAO] Desligamento cancelado: o nobreak pode continuar ligado.");
        finalizar();
      }
      else {
        desligarTudo();
        Serial.println("Reles OFF.");
        if (estado != MANUAL) menu();
      }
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
  iniciarRele(RELE_RES4);
  desligarTudo();

  Serial.begin(115200);
  delay(300);

  pzemEnt = PZEM004Tv30(Serial2, PZEM_RX, PZEM_TX, END_ENTRADA);
  pzemSai = PZEM004Tv30(Serial2, PZEM_RX, PZEM_TX, END_SAIDA);

  Wire.begin(SDA_PIN, SCL_PIN);
  inaConfigurado = iniciarINA();
  delay(400);

  lerPzem(pzemEnt, ent, "PZEM entrada (0x06)");
  lerPzem(pzemSai, sai, "PZEM saida (0x07)");
  lerINA();
  Serial.println("\nLeitura inicial dos sensores:");
  imprimirMedidas();
  menu();
}

void loop() {
  receberSerial();
  atualizarBotao();
  atualizarLigando();
  atualizarEnsaio();
  atualizarDesligando();
  atualizarSensores();

  if (estado == MANUAL && leituraContinua && millis() - ultimaContinua >= 1000) {
    ultimaContinua = millis();
    imprimirMedidas();
  }
}
