import argparse
import asyncio
import base64
import json
import os
import shutil
import sys
from datetime import date
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image as PILImage

SOURCE = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--archive", type=Path)
args = parser.parse_args()
PROJECT = SOURCE
RUNTIME = PROJECT / ".work" / f"astrbot-integration-{uuid4().hex}"
RUNTIME.mkdir(parents=True)
os.environ["ASTRBOT_ROOT"] = str(RUNTIME)
os.environ["TEMP"] = str(RUNTIME)
os.environ["TMP"] = str(RUNTIME)
sys.path.insert(0, str(RUNTIME))
PLUGIN_NAME = "astrbot_plugin_astrwishs"
PLUGIN = RUNTIME / "data" / "plugins" / PLUGIN_NAME
PLUGIN.parent.mkdir(parents=True, exist_ok=True)
ARCHIVE = RUNTIME / "astrwishs.zip"
if args.archive:
    shutil.copyfile(args.archive, ARCHIVE)
else:
    with ZipFile(ARCHIVE, "w", ZIP_DEFLATED) as archive:
        paths = [*SOURCE.iterdir(), *(SOURCE / "data").rglob("*"), *(SOURCE / "tests").glob("*.py")]
        for path in paths:
            if path.is_file() and not path.name.startswith("."):
                archive.write(path, path.relative_to(SOURCE).as_posix())
BACKGROUNDS = RUNTIME / "backgrounds"
BACKGROUNDS.mkdir(exist_ok=True)
shutil.copyfile(SOURCE / "data" / "backgroundFolder" / "miao.jpg", BACKGROUNDS / "miao.jpg")

from astrbot.core import LogBroker, astrbot_config, db_helper
from astrbot.core.config import AstrBotConfig
from astrbot.core.core_lifecycle import AstrBotCoreLifecycle
from astrbot.core.message.components import At, Image, Plain, Reply
from astrbot.core.pipeline.context import PipelineContext
from astrbot.core.pipeline.waking_check.stage import WakingCheckStage
from astrbot.core.platform.astr_message_event import AstrMessageEvent
from astrbot.core.platform.astrbot_message import AstrBotMessage, MessageMember
from astrbot.core.platform.message_type import MessageType
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import QQOfficialMessageEvent
from astrbot.core.platform.sources.qqofficial.qqofficial_platform_adapter import (
    PatchedC2CMessage,
    PatchedGroupMessage,
    QQOfficialPlatformAdapter,
)
from astrbot.core.platform.sources.qqofficial_webhook.qo_webhook_event import (
    QQOfficialWebhookMessageEvent,
)
from astrbot.core.star.filter.permission import PermissionTypeFilter
from astrbot.core.star.filter.regex import RegexFilter
from astrbot.core.star.star_handler import star_handlers_registry
from astrbot.dashboard.services.config_service import ConfigFileService
from botpy import Client, Intents

schema = json.loads((SOURCE / "_conf_schema.json").read_text(encoding="utf-8"))
(RUNTIME / "data" / "config").mkdir(parents=True, exist_ok=True)
config = AstrBotConfig(
    str(RUNTIME / "data" / "config" / f"{PLUGIN_NAME}_config.json"), schema=schema
)
config["custom_bg_path"] = str(BACKGROUNDS)
config.save_config()


def event(command, components=None, admin=False, group=False):
    message = AstrBotMessage()
    message.type = MessageType.GROUP_MESSAGE if group else MessageType.FRIEND_MESSAGE
    if group:
        message.group_id = "astrwishs"
    message.self_id = "astrbot"
    message.session_id = "jiang068"
    message.message_id = command
    message.sender = MessageMember("jiang068", "jiang068")
    message.message = [Plain(command), *(components or [])]
    message.message_str = command
    message.raw_message = None
    result = AstrMessageEvent(
        command, message, PlatformMetadata("webchat", "WebChat", "webchat"), "jiang068"
    )
    if admin:
        result.role = "admin"
    return result


async def main():
    core = AstrBotCoreLifecycle(LogBroker(), db_helper)
    await core.initialize()
    try:
        await core.plugin_manager.install_plugin_from_file(str(ARCHIVE))
        metadata = next(
            item
            for item in core.star_context.get_all_stars()
            if item.name == "astrbot_plugin_astrwishs"
        )
        plugin = metadata.star_cls
        assert plugin is not None
        assert not core.plugin_manager.failed_plugin_dict
        print("PASS: real AstrBot archive installation, dependency checks and plugin loader")
        handlers = [
            handler
            for handler in star_handlers_registry
            if "astrwishs" in handler.handler_full_name
        ]
        commands = {
            "get_fortune": ("运势", "jrys", "今日运势", "抽签"),
            "redraw_fortune": ("毁签", "悔签", "重抽", "逆天改命"),
            "send_fortune_bg": ("运势背景图", "运势背景", "运势图", "背景图"),
            "clean_fortune_records": ("清理运势记录",),
            "view_fortune_levels": ("查看运势等级",),
        }
        admin_handlers = {"clean_fortune_records", "view_fortune_levels"}
        for handler in handlers:
            assert any(isinstance(item, RegexFilter) for item in handler.event_filters)
            if handler.handler_name in admin_handlers:
                assert any(isinstance(item, PermissionTypeFilter) for item in handler.event_filters)
        pipeline_config = AstrBotConfig(
            str(RUNTIME / "pipeline_config.json"), default_config=dict(astrbot_config)
        )
        pipeline_config["plugin_set"] = [PLUGIN_NAME]
        pipeline_config["platform_settings"]["no_permission_reply"] = False
        waking = WakingCheckStage()
        await waking.initialize(PipelineContext(pipeline_config, core.plugin_manager, "default"))

        def selected(incoming):
            return [
                item
                for item in incoming.get_extra("activated_handlers", [])
                if PLUGIN_NAME in item.handler_module_path
            ]

        for prefixes in (["/"], []):
            pipeline_config["wake_prefix"] = prefixes
            for group in (False, True):
                for prefix in ("", "/"):
                    for handler_name, names in commands.items():
                        for name in names:
                            pipeline_config["admins_id"] = (
                                ["jiang068"] if handler_name in admin_handlers else []
                            )
                            incoming = event(prefix + name, group=group)
                            assert not incoming.is_at_or_wake_command
                            await waking.process(incoming)
                            assert [item.handler_name for item in selected(incoming)] == [
                                handler_name
                            ]
                            assert incoming.is_wake
                            if handler_name in admin_handlers:
                                pipeline_config["admins_id"] = []
                                denied = event(prefix + name, group=group)
                                await waking.process(denied)
                                assert not selected(denied)
                                assert denied.is_stopped()
                    for name in commands["send_fortune_bg"]:
                        incoming = event(prefix + name, [At(qq="jiang068")], group=group)
                        await waking.process(incoming)
                        assert [item.handler_name for item in selected(incoming)] == [
                            "send_fortune_bg"
                        ]
                    for text in ("帮我看看运势", "今日运势很好", "背景图片", "运势图集"):
                        incoming = event(prefix + text, group=group)
                        await waking.process(incoming)
                        assert not selected(incoming)
        print(
            "PASS: all 14 command names, bare and slash forms, group/private wake checks and administrator access"
        )

        async def dispatch(command, platform_id="webchat"):
            pipeline_config["wake_prefix"] = ["/"]
            pipeline_config["admins_id"] = []
            incoming = event(command, group=True)
            incoming.platform_meta.id = platform_id
            await waking.process(incoming)
            active = selected(incoming)
            assert len(active) == 1
            return [result async for result in active[0].handler(incoming)]

        first = await dispatch("运势")
        assert isinstance(first[0].chain[0], Image)
        data = base64.b64decode(first[0].chain[0].file.removeprefix("base64://"))
        with PILImage.open(BytesIO(data)) as image:
            assert image.size == (1080, 1920)
        (RUNTIME / "fortune-card.jpg").write_bytes(data)
        record = await plugin.store.get("webchat", "jiang068", date.today())
        repeated = await dispatch("今日运势")
        assert isinstance(repeated[0].chain[0], Image)
        assert await plugin.store.get("webchat", "jiang068", date.today()) == record
        for name in ("背景图", "悔签"):
            result = await dispatch(name)
            assert isinstance(result[0].chain[0], Image)
        exhausted = await dispatch("重抽")
        assert exhausted[0].chain[0].text == plugin.settings["redraw_empty_message"]
        assert (
            plugin.target_user(
                event("运势背景图", [At(qq="astrbot"), At(qq="jiang068")], group=True)
            )
            == "jiang068"
        )
        assert (
            plugin.target_user(
                event("运势背景图", [Reply(id="运势", sender_id="astrbot")], group=True)
            )
            is None
        )
        print(
            "PASS: actual command handlers, daily persistence, redraw limits, background images, mentions and replies"
        )
        bot = Client(intents=Intents(public_messages=True), bot_log=False)
        try:
            for event_class, platform_name in (
                (QQOfficialMessageEvent, "qq_official"),
                (QQOfficialWebhookMessageEvent, "qq_official_webhook"),
            ):
                incoming = event("运势背景图", [At(qq="qq_official")])
                incoming.message_obj.self_id = "unknown_selfid"
                official = event_class(
                    incoming.message_str,
                    incoming.message_obj,
                    PlatformMetadata(platform_name, platform_name, platform_name),
                    incoming.session_id,
                    bot,
                )
                official.set_extra("sender_avatar", str(BACKGROUNDS / "miao.jpg"))
                assert await plugin.avatar_url(official) == str(BACKGROUNDS / "miao.jpg")
                assert plugin.target_user(official) == official.get_sender_id()
                assert plugin.target_user(official) != "qq_official"
                results = [item async for item in plugin.get_fortune(official)]
                assert isinstance(results[0].chain[0], Image)
                images = [item async for item in plugin.send_fortune_bg(official)]
                assert isinstance(images[0].chain[0], Image)
                group_event = event(
                    "运势背景图",
                    [At(qq="qq_official"), At(qq=official.get_sender_id())],
                    group=True,
                )
                group_event.platform_meta = official.platform_meta
                assert plugin.target_user(group_event) == official.get_sender_id()
                images = [item async for item in plugin.send_fortune_bg(group_event)]
                assert isinstance(images[0].chain[0], Image)
                for source_class, message_type, sender_field in (
                    (PatchedGroupMessage, MessageType.GROUP_MESSAGE, "member_openid"),
                    (PatchedC2CMessage, MessageType.FRIEND_MESSAGE, "user_openid"),
                ):
                    source = source_class(
                        bot.api,
                        None,
                        {
                            "id": "运势背景图",
                            "content": "<@astrbot> 运势背景图 <@jiang068>",
                            "group_openid": "astrwishs",
                            "author": {
                                sender_field: "jiang068",
                                "avatar": str(BACKGROUNDS / "miao.jpg"),
                            },
                            "mentions": [
                                {"id": "astrbot", "is_you": True},
                                {"id": "jiang068"},
                            ],
                        },
                    )
                    parsed = await QQOfficialPlatformAdapter._parse_from_qqofficial(
                        source, message_type
                    )
                    parsed.session_id = parsed.group_id or parsed.sender.user_id
                    native = event_class(
                        parsed.message_str, parsed, official.platform_meta, parsed.session_id, bot
                    )
                    native.set_extra("sender_avatar", "")
                    assert await plugin.avatar_url(native) == str(BACKGROUNDS / "miao.jpg")
                    assert plugin.target_user(native) == "jiang068"
                    images = [item async for item in plugin.send_fortune_bg(native)]
                    assert isinstance(images[0].chain[0], Image)
                print(
                    f"PASS: {platform_name} sender_avatar, opaque user ID, C2C background and group mentions"
                )
        finally:
            await bot.close()

        values = {
            "keep_days": 14,
            "enable_auto_cleanup": False,
            "footer_text": "今日运势 | AstrWishs",
            "panel_opacity": 96,
            "redraw_limit": 3,
            "redraw_empty_message": "今日次数已用完",
            "font_path": "data/AaTianMeiXinDongNaiLaoTi-2.ttf",
            "custom_json_path": "data/jrys.json",
            "custom_bg_path": str(BACKGROUNDS),
            "enable_qq_avatar": False,
            "fortune_levels": ["0:1", "7:3"],
        }
        assert set(values) == set(schema)
        config.update(values)
        config.save_config()
        record_before_reload = await plugin.store.get("webchat", "jiang068", date.today())
        old_plugin = plugin
        success, error = await core.plugin_manager.reload(specified_plugin_name=PLUGIN_NAME)
        assert success, error
        plugin = next(
            item.star_cls for item in core.star_context.get_all_stars() if item.name == PLUGIN_NAME
        )
        assert all(plugin.settings[key] == value for key, value in values.items())
        assert old_plugin.renderer.client.is_closed
        assert old_plugin.store.connection is None
        assert await plugin.avatar_url(event("运势")) == ""
        assert await plugin.store.get("webchat", "jiang068", date.today()) == record_before_reload
        result = [item async for item in plugin.redraw_fortune(event("悔签"))]
        assert isinstance(result[0].chain[0], Image)
        print(
            "PASS: all 11 configuration fields applied through actual plugin reload and resources closed"
        )
        config_service = ConfigFileService(core)
        for limit in (0, 1, 2):
            metadata = next(
                item for item in core.star_context.get_all_stars() if item.name == PLUGIN_NAME
            )
            updated = dict(metadata.config)
            updated["redraw_limit"] = limit
            await config_service.save_plugin_configs(updated, PLUGIN_NAME)
            plugin = next(
                item.star_cls
                for item in core.star_context.get_all_stars()
                if item.name == PLUGIN_NAME
            )
            assert plugin.settings["redraw_limit"] == limit
            platform_id = f"redraw-limit-{limit}"
            result = await dispatch("运势", platform_id)
            assert isinstance(result[0].chain[0], Image)
            first = await plugin.store.get(platform_id, "jiang068", date.today())
            assert first["redraw_count"] == 0
            for used in range(1, limit + 1):
                result = await dispatch("悔签", platform_id)
                assert isinstance(result[0].chain[0], Image)
                record = await plugin.store.get(platform_id, "jiang068", date.today())
                assert record["redraw_count"] == used
            result = await dispatch("悔签", platform_id)
            assert result[0].chain[0].text == plugin.settings["redraw_empty_message"]
        print(
            "PASS: actual dashboard save/reload with limits 0, 1 and 2 allows exactly 0, 1 and 2 redraws"
        )
    finally:
        await core.stop()


asyncio.run(main())
