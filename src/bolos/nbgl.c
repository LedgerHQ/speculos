#include <err.h>
#include <stdio.h>
#include <string.h>

#include "emulate.h"
#include "fonts.h"
#include "nbgl.h"
#include "nbgl_rle.h"

#define SEPROXYHAL_TAG_NBGL_DRAW_HORIZONTAL_LINE 0xF9
#define SEPROXYHAL_TAG_NBGL_DRAW_RECT            0xFA
#define SEPROXYHAL_TAG_NBGL_REFRESH              0xFB
#define SEPROXYHAL_TAG_NBGL_DRAW_LINE            0xFC
#define SEPROXYHAL_TAG_NBGL_DRAW_IMAGE           0xFD
#define SEPROXYHAL_TAG_NBGL_DRAW_IMAGE_FILE      0xFE
#define SEPROXYHAL_TAG_NBGL_DRAW_IMAGE_RLE       0xFF

unsigned long sys_nbgl_front_draw_rect(nbgl_area_t *area)
{
  uint8_t header[3];
  size_t len = sizeof(nbgl_area_t);

  header[0] = SEPROXYHAL_TAG_NBGL_DRAW_RECT;
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, len);

  return 0;
}

unsigned long sys_nbgl_front_draw_horizontal_line(nbgl_area_t *area,
                                                  uint8_t mask,
                                                  color_t lineColor)
{
  uint8_t header[3];
  size_t len = sizeof(nbgl_area_t) + 2;

  // up to API LEVEL 24 (before Apex), use
  // SEPROXYHAL_TAG_NBGL_DRAW_HORIZONTAL_LINE, but after use
  // SEPROXYHAL_TAG_NBGL_DRAW_LINE
  if (g_api_level <= 24) {
    header[0] = SEPROXYHAL_TAG_NBGL_DRAW_HORIZONTAL_LINE;
  } else {
    header[0] = SEPROXYHAL_TAG_NBGL_DRAW_LINE;
  }
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, sizeof(nbgl_area_t));
  sys_io_seph_send((const uint8_t *)&mask, 1);
  sys_io_seph_send((const uint8_t *)&lineColor, 1);

  return 0;
}

static unsigned long
nbgl_front_draw_img_character(nbgl_area_t *area, uint8_t *buffer,
                              nbgl_transformation_t transformation,
                              nbgl_color_map_t colorMap, uint32_t character)
{
  uint8_t header[3];
  uint8_t bpp = 1 << area->bpp;
  uint32_t nb_pixs = (area->width * area->height * bpp);
  uint32_t buffer_len = (nb_pixs / 8) + ((nb_pixs % 8) > 0);
  size_t len = sizeof(nbgl_area_t) + buffer_len + 1 + 1 + 4;

  header[0] = SEPROXYHAL_TAG_NBGL_DRAW_IMAGE;
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, sizeof(nbgl_area_t));
  sys_io_seph_send(buffer, buffer_len);
  sys_io_seph_send((const uint8_t *)&transformation, 1);
  sys_io_seph_send((const uint8_t *)&colorMap, 1);
  sys_io_seph_send((const uint8_t *)&character, 4);

  return 0;
}

unsigned long sys_nbgl_front_draw_img(nbgl_area_t *area, uint8_t *buffer,
                                      nbgl_transformation_t transformation,
                                      nbgl_color_map_t colorMap)
{
  // Try to find the character corresponding to provided bitmap
  uint32_t character = get_character_from_bitmap(buffer);
  return nbgl_front_draw_img_character(area, buffer, transformation, colorMap,
                                       character);
}

unsigned long sys_nbgl_front_refresh_area(nbgl_area_t *area,
                                          nbgl_post_refresh_t post_refresh)
{
  (void)post_refresh;
  uint8_t header[3];
  size_t len = sizeof(nbgl_area_t);

  header[0] = SEPROXYHAL_TAG_NBGL_REFRESH;
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, sizeof(nbgl_area_t));

  return 0;
}

unsigned long sys_nbgl_front_draw_img_file(nbgl_area_t *area, uint8_t *buffer,
                                           nbgl_color_map_t colorMap,
                                           uint8_t *optional_uzlib_work_buffer)
{
  uint8_t header[3];

  uint8_t compressed = buffer[4] & 0xF;
  if (compressed == 1 && optional_uzlib_work_buffer == NULL) {
    fprintf(stderr, "no uzlib work buffer provided, failing");
    return 0;
  }
  size_t len = sizeof(nbgl_area_t) + 1;
  size_t buffer_len = 0;

  // force area bpp with the value from "file" to avoid some issues
  area->bpp = (buffer[4] >> 4) & 0xF;

  switch (compressed) {
  case 0: // no compression
    // Send the whole image file to the MCU: 8-byte header + raw bitmap.
    // The bitmap is (width * height * bpp) bits, rounded up to a whole number
    // of bytes. The previous formula used floor division and omitted the
    // 8-byte header, which truncated the data for non-byte-aligned bitmaps
    // (e.g. a 14x14 1bpp icon = 196 bits = 25 bytes, not 24) and made the MCU
    // read past the buffer. The "+ 8" mirrors the gzip branch below.
    buffer_len = 8 + (area->width * area->height * (area->bpp + 1) + 7) / 8;
    break;
  case 1: // gzlib compression
    buffer_len = (buffer[5] | (buffer[5 + 1] << 8) | (buffer[5 + 2] << 16)) + 8;
    break;
  case 2: // rle compression
    buffer_len = (buffer[5] | (buffer[5 + 1] << 8) | (buffer[5 + 2] << 16));
    buffer += 8;
    return sys_nbgl_front_draw_img_rle(area, buffer, buffer_len,
                                       ((colorMap >> (0 * 2)) & 0x3), 0);
  }

  len += buffer_len;

  header[0] = SEPROXYHAL_TAG_NBGL_DRAW_IMAGE_FILE;
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, sizeof(nbgl_area_t));
  sys_io_seph_send(buffer, buffer_len);
  sys_io_seph_send(&colorMap, 1);

  return 0;
}

unsigned long sys_nbgl_screen_reinit(void)
{
  return 0;
}

unsigned long sys_nbgl_front_draw_img_rle(nbgl_area_t *area, uint8_t *buffer,
                                          uint32_t buffer_len,
                                          color_t fore_color,
                                          uint8_t nb_skipped_bytes)
{
  // Try to find the character corresponding to provided bitmap
  uint32_t character = get_character_from_bitmap(buffer);
  // We need to keep data compressed to be able to compare with fonts bitmaps
  uint8_t header[3];
  size_t len = sizeof(nbgl_area_t) + buffer_len + 1 + 1 + 4;

  header[0] = SEPROXYHAL_TAG_NBGL_DRAW_IMAGE_RLE;
  header[1] = (len >> 8) & 0xff;
  header[2] = len & 0xff;

  sys_io_seph_send(header, sizeof(header));
  sys_io_seph_send((const uint8_t *)area, sizeof(nbgl_area_t));
  sys_io_seph_send(buffer, buffer_len);
  sys_io_seph_send((const uint8_t *)&fore_color, 1);
  sys_io_seph_send((const uint8_t *)&nb_skipped_bytes, 1);
  sys_io_seph_send((const uint8_t *)&character, 4);

  return 0;
}
