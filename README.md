# pathjump

自用的路径跳转 WebUI。按路径最后一段搜索家目录，点击结果在文件管理器中打开，点击终端图标在独立终端中打开该目录。
A self-hosted path jumper web UI. Search your home directory by the last path segment, open a result in the file manager, or open its directory in a terminal.

![pathjump screenshot](docs/screenshot.png)

## 特性 / Features

- 只匹配路径最后一段，不扫文件内容 / matches the basename only, never reads file contents
- 扫描深度 1-8，默认 3，右上角加减 / scan depth 1-8, default 3, adjust in the header
- dirs 与 files 两种模式，右上角切换 / dirs and files modes, switch in the header
- 日间与夜间跟随系统，可手动切换 / follows the system theme, toggle manually
- 黑白加一个强调色，波纹与像素方块只作点缀 / black and white plus one accent color, ripple and pixel accents kept scarce

## 目录 / Layout

```
01_tool/pathjump.py   单文件版本，下载即用 / single-file build, run as is
02_source/            源码：服务、前端、systemd 与安装脚本 / source, frontend, systemd unit, installer
```

单文件版由 `02_source/tools/build_standalone.py` 生成，源码是唯一真源。
The single-file build is generated from `02_source/tools/build_standalone.py`; the source tree is the only source of truth.

## 运行 / Run

```bash
python3 01_tool/pathjump.py            # 单文件 / standalone
cd 02_source && ./install.sh           # 安装为 systemd user 服务 / install as a systemd user service
```

打开 <http://127.0.0.1:9097/>。
Open <http://127.0.0.1:9097/>.

环境变量 / Environment: `PATHJUMP_HOST`，`PATHJUMP_PORT`。

## 依赖 / Requirements

- Linux，Python 3.10+ / Linux with Python 3.10+
- 打开动作默认调用 `cosmic-files` 与 `cosmic-term`；其他桌面改 `02_source/lib/pathjump/server.py` 里的 `launch` 调用
- openers default to `cosmic-files` and `cosmic-term`; change the `launch` calls for other desktops

## 接口 / API

```
GET  /api/search?q=&mode=dirs|files&depth=3
POST /api/open   {"path": "...", "target": "files"|"term"}
GET  /api/health
```

`/api/open` 只接受家目录内已存在的真实路径，越界返回 400。
`/api/open` only accepts existing real paths under the home directory, otherwise 400.

## 许可 / License

MIT
