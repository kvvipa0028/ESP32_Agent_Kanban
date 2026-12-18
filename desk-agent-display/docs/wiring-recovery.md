# 接线与恢复

这块说明给以后插上 LILYGO T-Display-S3 AMOLED 1.91 寸时用。当前没有做实板操作。

- 用一根能传数据的 USB-C，接到正在跑收集器的那台 Mac。不要靠充电线。
- 固件按官方 `T-Display-AMOLED-191-ArduinoGFX` 环境编译，屏驱动是 RM67162 QSPI。引脚与官方 HelloWorld 相同：CS 6、SCK 47、D0 18、D1 7、D2 48、D3 5、RST 17，IO38 拉高给触摸版供电。旋转值是 1，驱动里的逻辑分辨率是 536×240。这些都还没在这块板上核对。
- 状态键不是 BOOT。BOOT 是 GPIO0，只用于下载模式。固件里的 `kStatusButtonGpio` 现在是 -1，不会去读任何按键。点亮屏幕并确认存在一颗非 BOOT 按键之后，再改这个常量。
- 触摸不是这条链路的依赖。

恢复：上游 [Factory 镜像说明](https://github.com/Xinyuan-LilyGO/LilyGo-AMOLED-Series/blob/1f2f3fb67c646e1f8c5184a1640a4f1acc27d6f4/firmware/README.MD) 里的合并镜像从地址 `0x0` 写入，用来回到厂商测试程序。它不是板上现有内容的备份。还没备份、也还不能确认可以恢复时，不要覆盖现有固件。

本仓库的编译脚本只运行 `pio run`。不要加烧录端口，也不要执行 upload。
