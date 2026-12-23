# 当贝无线麦 · Dangbei Remote Mic (Windows)

> 将 **当贝蓝牙语音遥控器（Realtek `HBG RC` / `VID 0x1D5A, PID 0xC081`）** 变身为 **Windows 无线麦克风 & AI 语音输入遥控器**。
>
> **零额外蓝牙接收器 · 零刷固件 · 零替换驱动 · 开箱即用单文件 `.exe`**

---

## 为什么做这个项目？

目前开源社区中面向 Windows 的电视遥控器无线麦项目（如小米遥控器 2 Pro `RC003`、谷歌 Chromecast 遥控器相关工具），几乎全部依赖 **Google ATVV 协议（私有 GATT 服务 `AB5E0001`）**。

但当贝投影仪/盒子标配的 **当贝蓝牙语音遥控器（Realtek RTL8762C / `HBG RC` 方案）** 并不使用 ATVV，而是把语音流藏在标准 HID 服务（`0x1812`）内部的 `handle 0x0033` 中，导致它在 Windows 上面临**两道系统级死锁**：
1. Windows 蓝牙驱动（`HidBthLE.sys`）独占锁定 `0x1812`，禁止任何普通程序通过 WinRT GATT 直接读取语音特征值（返回 `ACCESS_DENIED`）；
2. 遥控器 HID 描述符将语音报告声明为 `256` 字节，而实际推流每包仅 `60` 字节，Windows `HidBthLE.sys` 会将长度不对齐的 60 字节短包**静默丢弃**。

**本项目首次在 Windows 上以纯软件方式彻底打通了这一链路：**
- 直接利用 Windows 内核原生 **实时 ETW 内存流（`Microsoft-Windows-BTH-BTHPORT`）**，在 `HidBthLE.sys` 丢弃之前毫秒级截获完整 60 字节蓝牙 ACL 语音帧（无需外部抓包器、无需 `.etl` 临时文件）；
- 纯 Python 实时完成 **`DecryptionSBC2` 解密 + 标准 SBC 帧重建 + `PyAV` 流式解码**，输出清晰 16 kHz PCM 音频流；
- 自动重采样推流至 **VB-Cable 虚拟麦克风**，并内置 **7 种主流中文语音输入法预设**，实现全局“按住遥控器语音键说话、松手即上屏”。

---

## 核心功能一览

- **纯软件实时语音解码**：40 ms 主动 ETW 刷新 + 125 包/秒低延迟实时解码（8 ms/帧），默认 `+14 dB`（支持 `0 ~ +24 dB`）实时音量增益调节。
- **内置 7 种主流语音输入法一键切换**：

| 预设名称 | 默认热键 | 触发模式 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **微信输入法 (WeType)** | `左 Alt + Z` | 按住说话 (Hold) | 识别率高、零 API 费用，日常与 AI 语音输入主力 |
| **豆包输入法 (Doubao IME)** | `右 Alt` | 按住说话 (Hold) | 标点与口语整理强，适合写文章/AI 对话 |
| **搜狗输入法 (Sogou)** | `右 Ctrl` | 按住说话 (Hold) | 习惯搜狗词库的用户 |
| **讯飞输入法 (iFlyTek)** | `F6` | 切换 (Toggle) | 方言及专业术语识别 |
| **Windows 系统语音输入** | `Win + H` | 切换 (Toggle) | 无需装第三方输入法，直接用 Windows 11 原生听写 |
| **纯无线麦克风模式** | 无 | 仅推流 | 微信语音、腾讯会议、OBS、本地 Whisper 等直接选 `CABLE Output` |
| **自定义快捷键** | 自由填写 | 按住 / 切换 | 适配任意语音转文字软件或 AI 编程工具 |

- **原生 Windows 桌面软件界面（WebView2，非浏览器标签页）+ 系统托盘常驻 + 内置一键更新 + 桌面快捷方式**：
  - **设备页**：动态实时音频波形顶栏 + 5 步可视化引导（蓝牙配对 / 40ms ETW 连接 / 遥控按键 / VB-Cable 一键下载与声音设置 / 话筒试听）+ 通用设置（**内置 GitHub 一键检查更新与原地热升级**、**一键创建桌面启动图标（自动适配真实桌面路径）**、随 Windows 静默开机自启、启动自动运行、关闭隐藏到托盘）；
  - **按键页（1:1 交互式实体当贝遥控器）**：点击图上任意按键（含右侧凸出的**🔴 侧边红键**与**⚪ 侧边白键**）即可可视化配置动作，按下真遥控器时界面实时高亮，并支持**「按遥控器校准键码」**自动学习未知键码！
  - **内置 AI 语音助手全按键推荐布局**（可一键套用，也可自由修改）：
    - **OK 确认键** → 发送消息（`Enter`）
    - **左 / 右键** → **智能切软件**（首次按下自动呼出 Windows 任务台，之后直接用方向键左右/上下选窗口、按 OK 切入，不与主页键冲突！）
    - **上 / 下键** → 对话上下平滑滚动（模拟鼠标滚轮）
    - **主页键** → 打开 Windows 任务台（`Win+Tab`）
    - **电源键** → **息屏 / 开屏一键切换**（按一下立即息屏，再按一下唤醒开屏）
    - **返回键** → 返回 / 取消（`Esc`）；**菜单键 ☰** → 粘贴（`Ctrl+V`）
    - **🔴 侧边红键（魔法键）** → **一键循环切换语音输入法**（微信 ↔ 豆包 ↔ Win+H，也可改为截图/老板键）
    - **⚪ 侧边白键（对焦键）** → **撤销重说（`Ctrl+Z`）**（说错一句话秒撤回，也可改为新建对话 `Ctrl+N`）
  - **语音页**：7 种主流中文输入法预设一键切换、热键触发方式覆盖（按住/切换）、VB-Cable 下载入口与 `1 通道 16 位 48000 Hz` 必看提醒、增益（默认 `+14 dB`）与松手停麦缓冲调节；
  - **教程 / 支持页**：四步零坑上手教程、VB-Cable 官方下载入口、一键还原系统 ETW 注册表开关。

---

## 快速上手（免装 Python，直接用 Release `.exe`）

### 第 1 步：配对遥控器与安装虚拟声卡
1. 打开 Windows **设置 → 蓝牙和其他设备**，将你的 **当贝蓝牙语音遥控器（`Dangbei`）** 配对连接至电脑（按方向键或音量键确认有反应）。
2. （如需对接输入法或会议软件）下载安装免费虚拟声卡 **[VB-Cable](https://vb-audio.com/Cable/)**，安装后在 Windows **设置 → 系统 → 声音** 中：
   - 将默认输入设备设为 **`CABLE Output (VB-Audio Virtual Cable)`**（注意不要把默认扬声器改成 `CABLE Input`）；
   - **重要**：点进 **`CABLE Output` 属性 → 格式**，改为 **`1 通道，16 位，48000 Hz`**（VB-Cable 45 版默认是 16 通道 192kHz，会导致微信输入法提示「麦克风音量较低」或不出字）。

### 第 2 步：运行程序并开启 ETW 完整包开关（仅首次需要）
1. 前往本仓库 **[Releases](../../releases)** 下载最新的单文件可执行程序 **`DangbeiRemoteMic.exe`**。
2. 双击运行 **`DangbeiRemoteMic.exe`**（程序会自动请求管理员权限以订阅蓝牙内核 ETW 流，随后自动打开原生桌面窗口并在右下角托盘常驻）。
3. **首次使用**：如果面板中「蓝牙完整包开关」显示“未开启”，点击右侧 **「一键开启」** 按钮（写入 `HKLM\SYSTEM\CurrentControlSet\Services\BthPort\Parameters\EtwLogSensitiveData = 1`），然后**重启一次 Windows** 使系统蓝牙驱动生效。

### 第 3 步：创建桌面图标并开始语音输入
1. 重启后再次运行 `DangbeiRemoteMic.exe`，在「设备 → 通用设置」中点一下 **「创建桌面图标」** 即可在桌面生成带图标的「当贝无线麦」快捷方式；
2. 先点第 5 步 **「开始测试」**，按住当贝遥控器语音键说 3 秒话松手，试听确认声音清晰；
3. 在「语音」页点选你常用的输入法（如微信输入法），在「按键」页点「一键套用 AI 助手推荐布局」，之后在任意输入框中**按住当贝语音键说话、松手即上屏，OK 键直接发送**！

---

## 常见问题避坑指南（必看）

1. **微信输入法一直提示「麦克风音量较低」或录完没字？**
   - 99% 是因为 VB-Cable 安装后默认将 `CABLE Output` 设为 **`16 通道，24 位，192000 Hz`**。
   - 解决：打开 Windows **设置 → 系统 → 声音 → CABLE Output → 属性 → 格式**，改为 **`1 通道，16 位，48000 Hz`**，再在软件里点一次「停止服务 → 启动连接」即可瞬间正常出字！
2. **下载运行后桌面没有启动图标？**
   - 本程序为绿色免安装单文件 `.exe`，首次运行后在「设备 → 通用设置 → 桌面启动图标」点 **「创建桌面图标」** 即可自动在桌面生成快捷方式。
3. **电源键或侧边红/白键按了没反应？**
   - 不同批次当贝遥控器的侧边键/电源键 HID 键码可能略有差异：打开软件「按键」页，在遥控器图上点选对应按键，点 **「按遥控器校准键码」**，再按一下手里遥控器的实体按键即可 1 秒自动学习并永久保存。

---

## 底层协议与架构说明

```text
当贝遥控器 (Realtek HBG RC, 1D5A:C081)
   │  BLE HID Notify (handle 0x0033, 60B @ 125 pkt/s)
   ▼
Windows BthPort.sys (EtwLogSensitiveData = 1)
   │  实时内存 ETW 流 (Microsoft-Windows-BTH-BTHPORT)
   ▼
src/etw_hci.py        ──► 实时提取 60B 语音载荷 & 8B 按键事件 (F5=0x3E)
   ▼
src/hbg_decoder.py    ──► 3×20B 置换解密 (key=0x32) → 补 4B SBC 头 (9C 31 1C CRC8) → PyAV 解码 16kHz PCM
   ▼
src/audio_sink.py     ──► 自动重采样至声卡原生采样率 → WASAPI 低延迟推流 VB-Cable
   +
src/ime_profiles.py   ──► SendInput 自动触发/释放微信、豆包、搜狗、讯飞、Win+H 等语音热键
```

### 音频帧技术参数
- **每包大小**：60 字节加密帧（3 段 × 20 字节置换加密，`key = 0x32`）
- **明文编码**：无头 SBC（`16 kHz` / 单声道 / `8` 子带 / `16` 块 / `Loudness` / `bitpool = 28`）
- **单帧输出**：128 采样点 × 16-bit = 256 字节 PCM（`8.0 ms`）

---

## 从源码运行与自行打包

### 从源码运行
```powershell
git clone https://github.com/228983641/dangbei-remote-mic.git
cd dangbei-remote-mic
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
# 双击 start.bat 或在管理员终端运行：
.venv\Scripts\python main.py
```

### 打包单文件 `.exe`
```powershell
.venv\Scripts\pip install pyinstaller
powershell -ExecutionPolicy Bypass -File build_exe.ps1
# 生成成品位于 dist\DangbeiRemoteMic.exe
```

---

## 常见问题 (FAQ)

1. **为什么需要管理员权限？**
   Windows 规定订阅系统级蓝牙内核 ETW 事件流（`StartTraceW`）必须拥有管理员权限。程序全程仅在本地 `127.0.0.1` 运行，不联网、不上传任何数据。
2. **如何还原系统注册表开关？**
   在管理员 PowerShell 中执行以下一行命令并重启即可彻底还原：
   ```powershell
   Remove-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\BthPort\Parameters" -Name "EtwLogSensitiveData" -ErrorAction SilentlyContinue
   ```
3. **支持哪些遥控器？**
   目前已实测验证 **当贝蓝牙语音遥控器（Realtek `HBG RC` / `VID 0x1D5A, PID 0xC081`）**。其他采用同款 Realtek HBG 60 字节 SBC 语音方案的投影仪/机顶盒遥控器理论上同样兼容。

---

## ❤️ 赞赏与支持

如果 **当贝无线麦** 帮你省下了一个麦克风的钱、提升了 AI 语音输入效率，欢迎请作者喝杯咖啡 ☕（也可在软件内「✨ 支持」页直接扫码）：

<table>
  <tr>
    <td align="center">
      <b>微信赞赏 / 收款码</b><br/><br/>
      <img src="assets/donate_wechat.png" alt="微信收款码" width="220" />
    </td>
    <td align="center">
      <b>支付宝收款码</b><br/><br/>
      <img src="assets/donate_alipay.jpg" alt="支付宝收款码" width="220" />
    </td>
  </tr>
</table>

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源，欢迎提 Issue 或 PR 扩展更多遥控器型号与本地 ASR（如 `faster-whisper`）支持！
