#include <PZEM004Tv30.h>

#define PZEM_RX_PIN 16
#define PZEM_TX_PIN 17

#define PZEM_SERIAL Serial2

#define NUM_PZEMS 2

PZEM004Tv30 pzems[NUM_PZEMS];

void setup() {
    Serial.begin(115200);

    // For each PZEM, initialize it
    for(int i = 0; i < NUM_PZEMS; i++)
    {
        // Initialize the PZEMs with Hardware Serial2 on RX/TX pins 16 and 17
        pzems[i] = PZEM004Tv30(PZEM_SERIAL, PZEM_RX_PIN, PZEM_TX_PIN, 0x05 + i);
    }
}

void loop() {
    // Imprime os valores medidos pelo módulo PZEM
    for (int i = 0; i < NUM_PZEMS; i++) {

        // Exibe o endereço do PZEM
        Serial.print("PZEM ");
        Serial.print(i);
        Serial.print(" - Endereco: ");
        Serial.println(pzems[i].getAddress(), HEX);
        Serial.println("===================");

        // Realiza a leitura dos dados do sensor
        float voltage = pzems[i].voltage();
        float current = pzems[i].current();
        float power = pzems[i].power();
        float energy = pzems[i].energy();
        float frequency = pzems[i].frequency();
        float pf = pzems[i].pf();


        // Verifica se os dados são válidos
        if (isnan(voltage)) {
            Serial.println("Erro na leitura da tensao");

        } else if (isnan(current)) {
            Serial.println("Erro na leitura da corrente");

        } else if (isnan(power)) {
            Serial.println("Erro na leitura da potencia");

        } else if (isnan(energy)) {
            Serial.println("Erro na leitura da energia");

        } else if (isnan(frequency)) {
            Serial.println("Erro na leitura da frequencia");

        } else if (isnan(pf)) {
            Serial.println("Erro na leitura do fator de potencia");

        } else {

            // Exibe os valores no Monitor Serial
            Serial.print("Tensao: ");
            Serial.print(voltage);
            Serial.println(" V");

            Serial.print("Corrente: ");
            Serial.print(current);
            Serial.println(" A");

            Serial.print("Potencia: ");
            Serial.print(power);
            Serial.println(" W");

            Serial.print("Energia: ");
            Serial.print(energy, 3);
            Serial.println(" kWh");

            Serial.print("Frequencia: ");
            Serial.print(frequency, 1);
            Serial.println(" Hz");

            Serial.print("Fator de potencia: ");
            Serial.println(pf);
        }

        Serial.println("-------------------");
        Serial.println();
    }

    Serial.println();
    delay(2000);
}