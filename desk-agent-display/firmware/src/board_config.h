#pragma once

#include <stdint.h>

/* T-Display-S3 AMOLED 1.91（RM67162，QSPI）。引脚与官方 Arduino_GFX_HelloWorld 一致。
 * 横屏 rotation 1 在驱动里是 536x240，实板方向尚未核对。
 * 状态键不用 BOOT（GPIO0）。点屏确认独立按键之前保持关闭。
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
constexpr int8_t kStatusButtonGpio = -1;

static_assert(kStatusButtonGpio != 0, "status button must not be BOOT / GPIO0");
static_assert(kPanelRotation == 1, "landscape rotation");
