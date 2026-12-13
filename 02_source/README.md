# pathjump 源码 / source

服务端与前端源码。安装后由 systemd user unit 常驻，监听 `127.0.0.1:9097`。
Server and frontend source. Installed as a systemd user unit on `127.0.0.1:9097`.

## 结构 / Layout

```
bin/pathjump              入口 / entry point
lib/pathjump/server.py    扫描、静态托管、打开动作 / scan, static hosting, openers
web/                      index.html / style.css / app.js，无构建 / no build step
systemd/pathjump.service  user unit
install.sh                幂等安装 / idempotent installer
tools/build_standalone.py 生成 01_tool/pathjump.py / build the single-file version
```

## 安装 / Install

```bash
./install.sh
systemctl --user status pathjump
journalctl --user -u pathjump -f
```

`install.sh` 会 enable 服务并开启 linger，开机即起，不依赖登录。
`install.sh` enables the unit and turns on linger, so it starts at boot without a login.

## 打包单文件 / Build the single file

```bash
python3 tools/build_standalone.py
```

## 说明 / Notes

- 扫描根固定 `$HOME`，跳过隐藏目录与 `node_modules`、`venv`、`target`、`build` 等噪声目录。
  The scan root is `$HOME`; hidden dirs and noisy dirs such as `node_modules`, `venv`, `target` and `build` are skipped.
- 打开动作默认调用 `cosmic-files` 与 `cosmic-term`，改 `server.py` 的 `launch` 调用即可换桌面。
  Openers default to `cosmic-files` and `cosmic-term`; change the `launch` calls for other desktops.
- 服务不继承登录会话变量，`graphical_env()` 从 `/run/user/<uid>/wayland-*` 与 `DBUS_SESSION_BUS_ADDRESS` 补齐。
  The service does not inherit the login session, so `graphical_env()` fills `WAYLAND_DISPLAY` and the session bus from `/run/user/<uid>`.
