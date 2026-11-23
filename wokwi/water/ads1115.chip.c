// ADS1115 (ADC 16 bit, 4 kenh, I2C 0x48) cho mo phong Wokwi - Wokwi khong co san linh kien nay.
// Mo phong dung giao thuc thanh ghi cua chip that, du cho thu vien Adafruit_ADS1X15:
//   ghi [ptr]            -> chon thanh ghi (0 = ket qua, 1 = cau hinh)
//   ghi [1, hi, lo]      -> cau hinh; bit OS = 1 thi do ngay kenh MUX voi thang PGA
//   doc 2 byte           -> gia tri thanh ghi dang chon (big-endian)
#include "wokwi-api.h"
#include <stdint.h>
#include <stdlib.h>

typedef struct {
  pin_t ain[4];
  uint8_t ptr;
  uint8_t widx, ridx;
  uint8_t hi;
  uint16_t config;
  int16_t conv;
} chip_state_t;

static const float FS[8] = {6.144f, 4.096f, 2.048f, 1.024f, 0.512f, 0.256f, 0.256f, 0.256f};

static void convert(chip_state_t *c) {
  int mux = (c->config >> 12) & 7;
  int pga = (c->config >> 9) & 7;
  float v;
  if (mux >= 4) v = pin_adc_read(c->ain[mux - 4]);            // don cuc AINx - GND
  else if (mux == 0) v = pin_adc_read(c->ain[0]) - pin_adc_read(c->ain[1]);
  else if (mux == 3) v = pin_adc_read(c->ain[2]) - pin_adc_read(c->ain[3]);
  else v = pin_adc_read(c->ain[mux == 1 ? 0 : 1]) - pin_adc_read(c->ain[3]);
  float raw = v / FS[pga] * 32768.0f;
  if (raw > 32767.0f) raw = 32767.0f;
  if (raw < -32768.0f) raw = -32768.0f;
  c->conv = (int16_t)raw;
  c->config |= 0x8000;                                         // OS = 1: da do xong
}

static bool on_connect(void *ud, uint32_t address, bool read) {
  chip_state_t *c = ud;
  c->widx = 0;
  c->ridx = 0;
  return true;
}

static uint8_t on_read(void *ud) {
  chip_state_t *c = ud;
  uint16_t reg = c->ptr == 0 ? (uint16_t)c->conv : c->ptr == 1 ? c->config : 0;
  uint8_t b = c->ridx == 0 ? (reg >> 8) : (reg & 0xff);
  c->ridx++;
  return b;
}

static bool on_write(void *ud, uint8_t data) {
  chip_state_t *c = ud;
  if (c->widx == 0) c->ptr = data & 3;
  else if (c->widx == 1) c->hi = data;
  else if (c->widx == 2 && c->ptr == 1) {
    c->config = ((uint16_t)c->hi << 8) | data;
    if (c->config & 0x8000) convert(c);
  }
  c->widx++;
  return true;
}

static void on_disconnect(void *ud) {}

void chip_init(void) {
  chip_state_t *c = malloc(sizeof(chip_state_t));
  const char *names[4] = {"A0", "A1", "A2", "A3"};
  for (int i = 0; i < 4; i++) c->ain[i] = pin_init(names[i], ANALOG);
  c->ptr = 0; c->widx = 0; c->ridx = 0; c->hi = 0;
  c->config = 0x8583;                                          // gia tri mac dinh khi bat nguon
  c->conv = 0;
  const i2c_config_t cfg = {
    .user_data = c,
    .address = 0x48,
    .scl = pin_init("SCL", INPUT),
    .sda = pin_init("SDA", INPUT),
    .connect = on_connect,
    .read = on_read,
    .write = on_write,
    .disconnect = on_disconnect,
  };
  i2c_init(&cfg);
}
