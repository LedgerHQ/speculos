#pragma once

#include <stdbool.h>
#include <stdint.h>

// ============================================================================

#define STAX_FONTS_ARRAY_ADDR 0x00805000
#define STAX_NB_FONTS         6

#define FLEX_FONTS_ARRAY_ADDR 0x00805000
#define FLEX_NB_FONTS         6

#define APEX_P_FONTS_ARRAY_ADDR 0x00805000
#define APEX_P_NB_FONTS         3

#define NANOSP_FONTS_ARRAY_ADDR 0x00805000
#define NANOX_FONTS_ARRAY_ADDR  0x00205000
#define NANO_NB_FONTS           3

#define MAX_NB_FONTS STAX_NB_FONTS

// ============================================================================
// BAGL font related structures
// (They are defined in the SDK, in lib_bagl/include/bagl.h
// ============================================================================

typedef struct {
  uint32_t encoding : 2;
  uint32_t bitmap_offset : 12;
  uint32_t width : 5;
  uint32_t x_min_offset : 4;
  uint32_t y_min_offset : 5;
  uint32_t x_max_offset : 4;
} bagl_font_character_t;

typedef struct {
  uint16_t bitmap_len;
  uint8_t font_id;
  uint8_t bpp;
  uint8_t height;
  uint8_t baseline;
  uint8_t first_char;
  uint8_t last_char;
  bagl_font_character_t *characters;
  uint8_t *bitmap;
} bagl_font_t;

// ============================================================================
// NBGL font related structures
// (They are defined in the SDK, in lib_nbgl/include/nbgl_fonts.h
// ============================================================================

typedef struct {
  uint32_t bitmap_offset;
  uint32_t encoding : 1;
  uint32_t width : 6;
  uint32_t x_min_offset : 4;
  uint32_t y_min_offset : 6;
  uint32_t x_max_offset : 4;
  uint32_t y_max_offset : 6;
} nbgl_font_character_t;

typedef struct {
  uint32_t bitmap_len;
  uint8_t font_id;
  uint8_t bpp;
  uint8_t height;
  uint8_t line_height;
  uint8_t char_kerning;
  uint8_t crop;
  uint8_t y_min;
  uint8_t first_char;
  uint8_t last_char;
  nbgl_font_character_t *characters;
  uint8_t *bitmap;
} nbgl_font_t;

// ============================================================================

void parse_fonts(void *code, unsigned long text_load_addr,
                 unsigned long fonts_addr, unsigned long fonts_size,
                 bool use_nbgl);

uint32_t get_character_from_bitmap(const uint8_t *bitmap);
