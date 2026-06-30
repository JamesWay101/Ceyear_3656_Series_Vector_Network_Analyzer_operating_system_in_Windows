# 3656 矢量网络分析仪控制软件

这是一个用于 3656 系列矢量网络分析仪的 Windows 本地控制程序。

## 快速开始

1. 将电脑和矢量网络分析仪连接到同一局域网。
2. 在仪器菜单中设置 IP 地址：功能 > 系统 > 配置 > IP 地址。
3. 在仪器上启用 LAN/SOCKET 远程控制。用户手册中列出的默认 Socket 端口为 `1024`。
4. 运行程序：

```powershell
python -m vna_controller
```

5. 选择 `Socket`，输入仪器 IP 和端口 `1024`，点击“连接”。

没有连接仪器时可以选择 `Mock` 模式，用于测试界面、曲线显示、CSV 导出、Touchstone 导出和图片导出。

## 生成 EXE

在 PowerShell 中运行：

```powershell
.\build_exe.ps1
```

输出文件为：

```text
dist\3656VNAController_V5.exe
```

该 EXE 是单文件程序。`Socket` 模式是优先推荐的免安装使用方式。`VISA Socket` 和 `VISA VXI-11` 模式仍需要目标电脑已安装可用的 VISA 运行环境，例如 Keysight IO Libraries 或 NI-VISA。

## 已实现功能

- 支持 Socket、VISA Socket、VISA VXI-11 和 Mock 通信方式。
- 支持识别仪器、复位、清状态、查询错误。
- 支持线性扫频设置：起始频率、终止频率、扫描点数、功率、中频带宽和 S 参数。
- 支持单次扫描和 `SDATA` 读取。
- 支持 dB 幅度曲线显示。
- 支持 CSV 导出。
- 支持 S2P 导出。
- 支持 JPG 曲线图片导出。
- 支持 PPM 曲线图片导出。
- 支持导出命名输入框，例如名称 1 输入 `A`、名称 2 输入 `2`，导出 CSV 时默认文件名为 `A_2.csv`，导出 S2P 时默认文件名为 `A_2.s2p`。

## 实机注意事项

当前项目中的用户手册提供了 LAN 访问方式和部分 SCPI 示例命令，但不是完整程控手册。部分命令或返回格式可能需要根据真实仪器固件测试结果微调。
