/*
 * INA226 + ESP32 - Shunt externo 20 A / 75 mV (3,75 mOhm)
 * Biblioteca: INA226_WE (Wolfgang Ewald)
 *
 * Calibracao de tensao em dois pontos (multimetro x INA226):
 *   Ponto 1: real  5,012 V | lido  5,27 V
 *   Ponto 2: real 11,937 V | lido 12,54 V
 */

#include <Wire.h>
#include <INA226_WE.h>

#define I2C_ADDRESS 0x44
#define SDA_PIN 21
#define SCL_PIN 22

// ---------- Calibracao de corrente ----------
const float SHUNT_OHMS        = 0.00375;  // 75 mV / 20 A
const float I_MAX_A           = 20.0;
const float FATOR_CORRENTE    = 1.2;      // corrente_multimetro / corrente_INA226

// ---------- Calibracao de tensao (2 pontos) ----------
const float V_LIDO_1 = 5.27,  V_REAL_1 = 5.012;
const float V_LIDO_2 = 12.54, V_REAL_2 = 11.937;

const float GANHO_V  = (V_REAL_2 - V_REAL_1) / (V_LIDO_2 - V_LIDO_1);  // ~0,95255
const float OFFSET_V = V_REAL_1 - GANHO_V * V_LIDO_1;                  // ~-0,0079 V

INA226_WE ina226 = INA226_WE(I2C_ADDRESS);

float corrigeTensao(float vLido) {
  return vLido * GANHO_V + OFFSET_V;
}

void setup() {
  Serial.begin(115200);
  Wire.begin(SDA_PIN, SCL_PIN);

  if (!ina226.init()) {
    Serial.println("INA226 nao encontrado. Verifique a ligacao!");
    while (1) delay(1000);
  }

  ina226.setResistorRange(SHUNT_OHMS, I_MAX_A);
  ina226.setCorrectionFactor(FATOR_CORRENTE);

  // 16 medias x 1,1 ms por canal -> ~35 ms por leitura completa
  ina226.setAverage(INA226_AVERAGE_512);
  ina226.setConversionTime(INA226_CONV_TIME_1100);
  ina226.setMeasureMode(INA226_CONTINUOUS);

  ina226.waitUntilConversionCompleted();  // evita primeiras leituras zeradas

  Serial.printf("INA226 pronto | Ganho V: %.5f | Offset V: %.4f V\n", GANHO_V, OFFSET_V);
}

void loop() {
  ina226.readAndClearFlags();

  float shunt_mV   = ina226.getShuntVoltage_mV();
  float vBrutoV    = ina226.getBusVoltage_V();          // VBUS sem correcao
  float vCarga_V   = corrigeTensao(vBrutoV);            // VBUS corrigido (lado da carga)
  float vFonte_V   = vCarga_V + shunt_mV / 1000.0;      // lado da fonte
  float corrente_A = ina226.getCurrent_A();             // ja com fator de correcao
  float potencia_W = vCarga_V * corrente_A;             // usa a tensao corrigida

  Serial.printf("Shunt: %7.3f mV | Carga: %6.3f V | Fonte: %6.3f V | "
                "I: %7.3f A | P: %7.2f W\n",
                shunt_mV, vCarga_V, vFonte_V, corrente_A, potencia_W);

  if (ina226.overflow) {
    Serial.println("ATENCAO: overflow! Corrente acima da faixa medivel.");
  }

  delay(1000);
}
