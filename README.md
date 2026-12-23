# 鲸坞 WhaleDock

一个本地优先的 **Wallhaven 壁纸管家**：按自己的规则从 Wallhaven 抓图、收进本地图库、轮播桌面壁纸、收藏喜欢的图；另带一个可选的 **DeepSeek Harness（DSH）桌面客户端背景插件**，让 DSH 的窗口底色跟着当前壁纸走。

当前版本：**1.7.5**。仅支持 Windows 10 / 11。

> 非官方项目，与 Wallhaven、DeepSeek 都没有隶属关系。Wallhaven 上的图片版权归原作者所有，下载的图片只适合本机个人壁纸使用，不要再分发或商用。

## 功能

- **Wallhaven API**：按分类、内容尺度、分辨率、比例、颜色、排序等条件抓图；按标签做精确匹配 / 任一 / 全部匹配 / 排除；「发现」页可以先看候选，不自动入库。
- **本地图库**：缩略图网格、搜索筛选、详情与标签、收藏（不占普通库容量、不参与自动清理）、删除、已见历史（避免反复抓回同一张）。
- **本地图片**：直接把本地图片 / 只含图片的文件夹拖进窗口，或从壁纸库添加。原文件不动，副本放进鲸坞仓库；不占普通库上限，不会被自动清理。
- **轮播**：追新、仓库随机、仓库顺序、按分类、收藏夹随机 / 顺序。抓取与轮播可各自设定间隔、自动开关和间隔锁定；关窗口后缩到托盘继续跑。
- **外观**：6 套主题强调色、3 种玻璃底色、可采样当前背景的毛玻璃面板、预设 / 图库壁纸 / 跟随轮播的界面背景；桌面壁纸显示方式（自动 / 适应 / 居中 / 平铺）。
- **桌面气泡**：一个会被普通窗口盖住的桌面小胶囊，点一下可以收藏、换一张，或者「不喜欢」——删除当前这张并直接按轮播规则换下一张。可拖动，位置会记住；托盘菜单可隐藏 / 重新显示。
- **DSH 背景插件（可选）**：见下文。

## DSH 背景插件

`dsh-whaledock-background/` 是给安装了 **DeepSeek Harness 桌面客户端** 的人用的可选插件。鲸坞会把当前壁纸与图库索引写到本机的 `%LOCALAPPDATA%\WhaleDock\harness-bridge\`；插件只读这些本地清单，用同一个本机路由把图片铺到 DSH 窗口底层。**不联网、不上传图片、不新开端口**。

- 跟随当前壁纸；竖屏自动跳过并保留上一张横图。也可从鲸坞图库固定一张横图。
- 暗化 0–85%、模糊 0–40 px、主题匹配度 0–100%。**暗化 0% + 匹配度 0% = 无任何色罩的原图**；匹配度越高，越向当前 DSH 浅/深主题的底色靠拢。
- 默认跟随 DSH 的浅 / 深外观，不改 DSH 排版、字号或聊天内容；设置弹层保持不透明，按住暗化 / 模糊 / 主题匹配度滑杆拖动时只让出设置弹层，原位预览当前对话和壁纸。
- 只在 `engines.dsh` 为 `^0.3.0-rc.4` 的 DSH 桌面客户端上测试过。DSH 升级后若内部 token 或样式变化，可能要先停用插件。

安装：

1. 先启动一次鲸坞，让它生成 `%LOCALAPPDATA%\WhaleDock\harness-bridge\`。
2. 在 DSH 客户端的插件管理里，把 `dsh-whaledock-background` 这个本地目录添加为插件（或按你的 DSH 版本的本地插件安装方式安装），启用。
3. 打开 DSH 设置 → **鲸坞背景**。更多设计取舍和兼容性说明见 [`dsh-whaledock-background/README.md`](dsh-whaledock-background/README.md)。

## 从源码运行

需要 Windows 10/11、Python 3.12。依赖在 `app/requirements.txt`：

```powershell
cd app
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

首次启动后在「设置」里填 Wallhaven API 密钥（可选；不填也可以以游客身份浏览 / 抓取允许的尺度，Wallhaven 上「仅限成人」需要账号允许的 API 密钥）。鲸坞会把密钥用 Windows DPAPI 加密保存在本机，只发给 Wallhaven API。

运行测试：

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
```

打包（PyInstaller，onedir；会先跑测试并重建图标）：

```powershell
.\scripts\build.ps1
# 产物：app\dist\WhaleDock\WhaleDock.exe
```

## 数据放在哪里

源码仓库里**没有**你的壁纸库、API 密钥或个人配置；运行时数据都在本机：

| 数据 | 默认位置 |
| --- | --- |
| 壁纸原图仓库 | `%USERPROFILE%\Pictures\Wallhaven`（可在设置里更改并迁移） |
| 配置 / 图库数据库 / 缩略图 | `%LOCALAPPDATA%\WhaleDock\` |
| API 密钥 | `%LOCALAPPDATA%\WhaleDock\api_key.dat`（Windows DPAPI 加密，仅当前 Windows 用户可解密） |
| DSH 背景桥 | `%LOCALAPPDATA%\WhaleDock\harness-bridge\state.json`、`library.json` |

鲸坞只通过官方 Wallhaven API 访问数据，没有遥测，不抓站内网页、不操作浏览器自动登录。仓库目录里不属于鲸坞记录的其它文件不会被清理。

## 目录结构

```text
app/                          鲸坞主程序（PySide6）
  main.py
  requirements.txt
  whaledock/                  业务、数据、界面
  scripts/                    构建 / 图标生成
  tests/                      pytest
dsh-whaledock-background/     可选的 DSH 背景插件
  host.js                     本机只读路由 / 设置持久化
  client.js                   背景层与设置页
  cordis.patch.yml, locale/, icon.png
```

## 已知边界

- 仅支持 Windows 10/11；UI 与桌面壁纸显示方式按单显示器设计，不把不同壁纸分到多块屏幕。
- 只做静态壁纸；不做动态壁纸、锁屏、站内收藏同步或向 Wallhaven 写数据。
- Wallhaven API 的规则与尺度由 Wallhaven 决定；如果接口或排序参数变化，部分抓取可能退回「最新」补货或提示错误。
- 同时启用其他整套接管 DSH 主题 token 的第三方皮肤时，样式可能重叠；建议和本插件二选一。

## 许可与素材

代码以 **MIT License** 开源，见 [`LICENSE`](LICENSE)。第三方依赖（PySide6、requests、Pillow 等）遵循各自许可。

`app/whaledock/assets/` 与插件 `icon.png` 中的鲸鱼娘头像 / 图标素材由项目作者提供。若你 fork 后要再分发，请先确认自己有权使用这些美术素材，或换成你自己的图标与头像。

## 参与

欢迎 issue 和 PR。改动后请运行上面的测试；涉及界面或壁纸 / 气泡行为时，也请在 Windows 上手动验证。提交前请不要把 `%LOCALAPPDATA%\WhaleDock`、壁纸原图、API 密钥、日志或个人截图带进仓库。
