# 开发说明

## 框架适配

参考 [GsCore 插件开发指南](https://docs.sayu-bot.com/CodePlugins/CookBook.html) 和 [AstrBot 插件开发指南](https://docs.astrbot.app/dev/star/plugin-new.html)。

| GsCore 用法 | AstrBot 实现 |
| --- | --- |
| `SV` 注册处理函数 | `main.py` 中继承 `Star`，使用 `filter.regex` |
| `on_fullmatch`、`on_command` 别名 | 正则匹配命令与别名，支持直接发送及 `/` 前缀 |
| `bot.send` | `event.plain_result`、`event.chain_result`、`Image.fromBytes` |
| `ev.user_pm` | `filter.permission_type(filter.PermissionType.ADMIN)` |
| `StringConfig`、`Gs*Config` | `_conf_schema.json` 与构造函数注入的 `AstrBotConfig` |
| `get_res_path` 中的每日 JSON | AstrBot 数据目录内的 SQLite 记录 |
| `ev.at_list`、`ev.reply` | `At`、`Reply` 消息组件 |

数据目录使用 `astrbot.core.utils.astrbot_path.get_astrbot_data_path()`，兼容 AstrBot 4.26.7 及以上版本。

命令使用正则触发器独立匹配，管理入口同时保留 `PermissionType.ADMIN` 过滤器。测试通过实际 `WakingCheckStage` 检查群聊、私聊、空唤醒词列表及默认 `/` 配置下的触发与权限。

用户头像先读取 `event.get_extra("sender_avatar")` 和原始消息头像。QQ 官方事件及继承它的 Webhook 事件提供 `get_user_info()` 时直接调用，复用框架的鉴权、接口和响应处理。4.26.7 使用平台实例的 AppID 与用户 OpenID 生成 QQ 头像地址。私聊背景查询使用 `event.is_private_chat()` 判断场景。

事件、消息、配置和持久化分别参考官方文档：[处理消息事件](https://docs.astrbot.app/dev/star/guides/listen-message-event.html)、[发送消息](https://docs.astrbot.app/dev/star/guides/send-message.html)、[插件配置](https://docs.astrbot.app/dev/star/guides/plugin-config.html)、[插件存储](https://docs.astrbot.app/dev/star/guides/storage.html)。

## 文件职责

| 文件 | 职责 |
| --- | --- |
| `main.py` | 命令、权限、消息组件、启动与关闭 |
| `config.py` | 默认配置、绝对资源路径、概率检查 |
| `fortune.py` | 签文与背景索引、随机选择、每日运势与悔签流程 |
| `storage.py` | 异步 SQLite 记录与过期清理 |
| `draw.py` | 异步下载、中文字体、Pillow 排版、JPEG 输出 |

每日记录按日期、平台实例 ID、用户 ID 组合保存。同一用户的生成与悔签使用同一把异步锁，数据库操作另有独立锁。卡片生成成功后保存记录。关闭插件时关闭 HTTP 客户端与数据库连接。

## 本地验证

在包含 `astrwishs` 的父目录执行：

```bash
python -m pip install -r astrwishs/requirements-dev.txt
python -m pytest astrwishs/tests -q
python astrwishs/tests/smoke_astrbot.py
ruff check astrwishs
ruff format --check astrwishs
```

测试直接使用随附的真实签文、背景图片、中文字体和 SQLite 文件。测试产物放在父目录的 `.work/` 中。

`smoke_astrbot.py` 在 `.work/` 的独立运行目录启动实际安装的 AstrBot 核心生命周期，通过真实 ZIP 安装入口检查依赖并加载插件，验证全部命令别名、管理员权限、卡片与背景图片消息、每日记录、悔签次数、提及和引用。同时验证 QQ 官方 WebSocket 与 Webhook 事件的头像、私聊背景查询及 11 项配置保存重载。可通过 `--archive 安装包路径` 指定需要验证的 ZIP 文件。验证版本为 4.26.7 和 4.30.3。

测试使用本地资源与真实框架对象。QQ 官方 `get_user_info()` 的在线鉴权及消息收发需要运行环境配置相应平台账户。

## 发布仓库

将本目录内的文件直接作为插件仓库根目录提交，保持 `main.py`、`metadata.yaml`、`requirements.txt`、`_conf_schema.json` 与 `data/` 同级。在 `metadata.yaml` 的 `repo` 字段填写实际发布仓库 URL，后续发布时更新 `version`。

用户通过管理面板的「从链接安装」填写 Git 仓库 URL。AstrBot 负责下载、安装 `requirements.txt` 中的依赖及加载插件。插件仓库独立于原 GsJrys 仓库。
