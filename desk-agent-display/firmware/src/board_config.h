#pragma once

#include <stdint.h>

/* T-Display-S3 AMOLED 1.91（RM67162，QSPI）。引脚与官方 Arduino_GFX_HelloWorld 一致。
 * 横屏 rotation 1 在驱动里是 536x240。
 * 翻页键是 IO21，低电平有效。BOOT（GPIO0）只用于下载，不读取。
 */

constexpr int8_t kPanelCs = 6;
constexpr int8_t kPanelSck = 47;
constexpr int8_t kPanelD0 = 18;
constexpr int8_t kPanelD1 = 7;
constexpr int8_t kPanelD2 = 48;
constexpr int8_t kPanelD3 = 5;
constexpr int8_t kPanelRst = 17;
constexpr int8_t kPanelPowerPin = 38;
constexpr uint8_t kPanelRotation = 1;
constexpr int8_t kStatusButtonGpio = 21;

static_assert(kStatusButtonGpio != 0, "status button must not be BOOT / GPIO0");
static_assert(kPanelRotation == 1, "landscape rotation");
