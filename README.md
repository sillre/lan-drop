# 局域网快传

[![Python](https://img.shields.io/badge/Python-3.8+-blue.svg)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/Dependencies-Zero-brightgreen.svg)]()
[![OpenWrt](https://img.shields.io/badge/OpenWrt-procd-00B5E2.svg)](https://openwrt.org/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

零第三方依赖的**局域网实时剪贴板与文件快传工具**（默认端口 `:8283`）。手机、电脑、平板打开同一个局域网网页，无需登录，即可实时互传文本、截图、图片、短视频和任意文件。

---

## ✨ 功能亮点

- **⚡ 全设备实时同步**：基于 SSE（Server-Sent Events）实时推送，任意设备发送后，所有打开页面的设备瞬间同步显示，顶部实时显示在线设备数。
- **📋 发文本一键复制**：支持 `Ctrl + Enter` 快速发送，每条文本带一键复制按钮（兼容纯 HTTP 局域网环境回退，手机电脑均可用）。
- **🖼️ 截图秒传 & 预览**：电脑截完图直接在页面按 **`Ctrl + V`** 秒传；支持图片大图预览、短视频与常见文件上传下载。
- **🌓 日间 / 夜间主题**：自适应手机与桌面端，支持自定义本机设备昵称。
- **📦 零第三方依赖**：纯 Python 标准库实现，内存占用极低，适合跑在 OpenWrt 软路由、NAS、树莓派或任意 PC 上。

---

## 🚀 快速部署

### 1. 直接启动

```bash
python3 server.py
```

同一局域网下的任意设备打开浏览器访问：`http://<你的设备IP>:8283`

### 2. OpenWrt `procd` 开机自启

将仓库部署至 `/opt/lan_drop`（或自定义目录），参考 [`init.d/lan_drop`](./init.d/lan_drop) 复制到 `/etc/init.d/lan_drop`：

```sh
cp init.d/lan_drop /etc/init.d/lan_drop
chmod +x /etc/init.d/lan_drop
/etc/init.d/lan_drop enable
/etc/init.d/lan_drop start
```

---

## ⚙️ 环境变量

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `LAN_DROP_HOST` | `0.0.0.0` | 监听地址 |
| `LAN_DROP_PORT` | `8283` | 监听端口 |
| `LAN_DROP_DATA_DIR` | `./data` | 消息记录 (`messages.json`) 与上传文件 (`uploads/`) 目录 |
| `LAN_DROP_MAX_UPLOAD_BYTES` | `524288000` (500 MB) | 单文件上传大小上限（字节） |

---

## 🔒 安全提醒

本工具为方便家庭局域网使用设计为免登录模式，**仅限受信任的局域网内使用，请勿直接暴露至公网**。所有历史消息与上传文件均保存在本地 `data/` 目录，已被 `.gitignore` 严格排除。

---

## ⭐ Star History

<a href="https://www.star-history.com/#sillre/lan-drop&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=sillre/lan-drop&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=sillre/lan-drop&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=sillre/lan-drop&type=Date" />
 </picture>
</a>

---

## 📄 License

[MIT License](./LICENSE)
