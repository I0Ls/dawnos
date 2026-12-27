# DawnOS 任务管理器 1.1.0

由 `D:\backup\破晓OS\taskmanager.py`（2026-05-15 旧版，保留未改）重新设计。

## 界面布局

- **左侧导航**：主页 / 进程 / 设置，品牌区与版本号固定在侧栏；顶部为页面标题、实时状态、刷新和设置按钮。
- **主页**（联想 Vantage 风格卡片）：
  - 设备卡：主机名、系统、内核、处理器、已运行时间；
  - 内存环形仪表卡；
  - CPU、磁盘、交换分区三张 90 秒趋势图（KDE 系统监视器风格）；
  - “占用最高的进程”前 5 项列表。
- **进程页**（KDE 系统监视器风格）：全宽进程表、搜索框、结果计数、结束任务按钮与底栏状态；
  点击表头按名称 / PID / CPU / 内存 / 状态 / 用户排序，内存按数值而不是字符串排序。
- **设置页**：深色（黑）/ 浅色（白）两套主题，二进制（IEC，KiB/MiB/GiB）与十进制（SI，KB/MB/GB）单位。
  修改立即应用到所有页面、进程表和详情窗口；设置自动保存到
  `${XDG_CONFIG_HOME:-~/.config}/dawnos-taskmanager/settings.json`，默认深色 + 二进制单位，配置文件损坏时回退默认值。
- **字体与图标**：保留 Noto Sans CJK SC / JetBrains Mono；导航、设置、搜索图标为代码自绘，不依赖额外图标包。

## 保留与改进的功能

- **持久后台采样**：一个 `MonitorWorker` QThread + `threading.Event`，不再每次刷新新建线程。
- **真实 CPU 数据**：长期持有的 psutil Process 对象计算差值；跳过 Windows PID 0 空闲伪进程。
- **快捷操作**：`F5` 刷新、`Ctrl+F` 跳到进程页并聚焦搜索、`Esc` 清空搜索、`Ctrl+,` 打开设置、`Delete` 结束选中任务。
- **进程详情**：双击或右键查看可执行文件、命令行、工作目录、启动时间、线程、Nice、CPU 时间、常驻/虚拟内存；对 `AccessDenied` 降级。
- **安全结束任务**：确认框、禁止结束 PID 1 和自己、PID/名称复核、`SIGTERM`/`terminate()`、权限不足明确提示。
- **主题**：会话内即时切换，不重启应用；应用级 QSS + Fusion `QPalette` 双重适配，表头、菜单、对话框和消息框也跟随主题。

## 本地文件

- `taskmanager.py`：完整应用源码（`APP_VERSION = "1.1.0"`）。
- `assets/dawnos-taskmanager.svg`：应用/桌面图标。
- `tests/test_taskmanager.py`：21 项无头测试（格式化、设置读写、模型、真实 psutil 采样、窗口主题/单位切换）。
- 打包安装位置：`/opt/dawnos/taskmanager/taskmanager.py`，入口 `/usr/bin/dawnos-taskmanager`，菜单项 `dawnos-taskmanager.desktop`。

## 运行

```bash
dawnos-taskmanager
```

Linux 依赖：`python3-pyqt6`、`python3-psutil`；字体建议 `fonts-noto-cjk`。

## 测试

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

预览截图位于 `E:\server\dawnos\vm\shots\taskmanager-v2-*.png`（浅色/深色主页、进程页、设置页及
1080×720 紧凑布局）。趋势图中的历史曲线为界面预览用示例数据，标题数值与进程来自真实 psutil 采样。
