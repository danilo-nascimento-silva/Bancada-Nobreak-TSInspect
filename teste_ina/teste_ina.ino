#include <Wire.h>

uint16_t ler(uint8_t e, uint8_t reg) {
  Wire.beginTransmission(e);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return 0;
  if (Wire.requestFrom(e, (uint8_t)2) != 2) return 0;
  uint16_t msb = Wire.read();
  return (msb << 8) | Wire.read();
}

void setup() {
  Serial.begin(115200);
  Wire.begin(21, 22);
  Wire.setClock(50000);
}

void loop() {
  Serial.println("Varrendo...");
  for (uint8_t e = 0x08; e < 0x78; e++) {
    Wire.beginTransmission(e);
    if (Wire.endTransmission() != 0) continue;
    Serial.printf("0x%02X", e);
    if (e >= 0x40 && e <= 0x4F)
      Serial.printf("  fabricante=%04X chip=%04X", ler(e, 0xFE), ler(e, 0xFF));
    Serial.println();
  }
  delay(3000);
}
