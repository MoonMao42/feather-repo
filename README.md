# MoonMao Feather Source

自动追踪 GitHub Releases 的个人 Feather / AltStore 自签 iOS 软件源。

## 添加到 Feather

复制以下源地址，在 Feather 的 **软件源 / Sources** → 右上角 **+** 中粘贴添加：

```text
https://raw.githubusercontent.com/MoonMao42/feather-repo/main/source.json
```

## 当前收录应用

<!-- APPS_TABLE_START -->
| 应用 | 版本 | Bundle ID | 大小 | 更新时间 (UTC) |
| --- | --- | --- | --- | --- |
| **NS Connect** | 1.12.2 (`20261230162124`) | `com.mistj.nodeseek` | 17.0 MB | 2026-12-30 |
| **Reza** | 13.5 (`34676`) | `app.swiftgram.ios` | 127.3 MB | 2026-12-30 |
| **YouTube Plus** | 21.50.4 | `com.google.ios.youtube` | 156.1 MB | 2026-12-21 |
<!-- APPS_TABLE_END -->

## 新增应用

编辑 [`apps.json`](apps.json) 增加一条 GitHub 仓库配置并推送到 `main`（或手动触发 Actions `Update Feather Source`），GitHub Actions 会自动抓取最新 Release 的 `.ipa`、校验 `Info.plist` 元数据并更新 `source.json`。每 6 小时也会自动巡检一次上游更新。
