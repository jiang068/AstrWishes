from datetime import date
from pathlib import Path
from urllib.parse import quote

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import At, Image, Reply
from astrbot.api.star import Context, Star
from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import QQOfficialMessageEvent
from astrbot.core.utils.astrbot_path import get_astrbot_data_path

from .config import Settings
from .draw import FortuneRenderer
from .fortune import FortuneService
from .storage import FortuneStore


class AstrWishs(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.settings = Settings(config)
        self.store = FortuneStore(
            Path(get_astrbot_data_path()) / "plugin_data" / "astrbot_plugin_astrwishs"
        )
        self.renderer = FortuneRenderer(self.settings)
        self.service = FortuneService(self.settings, self.store, self.renderer)

    async def initialize(self):
        await self.store.open()

    async def avatar_url(self, event: AstrMessageEvent) -> str:
        if not self.settings["enable_qq_avatar"]:
            return ""
        avatar = event.get_extra("sender_avatar")
        if isinstance(avatar, str) and avatar.strip():
            return avatar.strip()
        if isinstance(event, QQOfficialMessageEvent):
            source = event.message_obj.raw_message
            avatar = getattr(getattr(source, "author", None), "avatar", None)
            if isinstance(avatar, str) and avatar.strip():
                return avatar.strip()
            raw_data = getattr(source, "raw_data", {})
            avatar = raw_data.get("author", {}).get("avatar")
            if isinstance(avatar, str) and avatar.strip():
                return avatar.strip()
            get_user_info = getattr(event, "get_user_info", None)
            if callable(get_user_info):
                profile = await get_user_info(event.get_sender_id())
                return profile.get("avatar", "") if profile else ""
            platform = self.context.get_platform_inst(event.get_platform_id())
            if platform is None or not platform.appid:
                raise ValueError("QQ 官方平台实例缺少 AppID，无法获取用户头像")
            appid = quote(str(platform.appid), safe="")
            user_id = quote(event.get_sender_id(), safe="")
            return f"https://q.qlogo.cn/qqapp/{appid}/{user_id}/640"
        user_id = event.get_sender_id()
        if event.get_platform_name() == "aiocqhttp" and user_id.isdecimal():
            return f"https://q1.qlogo.cn/g?b=qq&nk={user_id}&s=640"
        return ""

    async def draw_result(self, event: AstrMessageEvent, redraw: bool):
        event.stop_event()
        try:
            result = await self.service.draw(
                event.get_platform_id(),
                event.get_sender_id(),
                event.get_sender_name(),
                await self.avatar_url(event),
                redraw,
            )
        except Exception as error:
            logger.exception("[AstrWishs] 运势卡片生成失败")
            return event.plain_result(f"运势生成失败：{error}")
        if isinstance(result, str):
            return event.plain_result(result)
        return event.chain_result([Image.fromBytes(result)])

    @filter.regex(r"^/?(?:运势|jrys|今日运势|抽签)$")
    async def get_fortune(self, event: AstrMessageEvent):
        """查看自己的今日运势卡片。"""
        yield await self.draw_result(event, False)

    @filter.regex(r"^/?(?:毁签|悔签|重抽|逆天改命)$")
    async def redraw_fortune(self, event: AstrMessageEvent):
        """在每日次数内重新抽取运势。"""
        yield await self.draw_result(event, True)

    @staticmethod
    def target_user(event: AstrMessageEvent) -> str | None:
        if event.is_private_chat():
            return event.get_sender_id()
        ignored_ids = {str(event.get_self_id()), "qq_official", "unknown_selfid", "all", "0", ""}
        for component in event.get_messages():
            if isinstance(component, At) and str(component.qq) not in ignored_ids:
                return str(component.qq)
        if isinstance(event, QQOfficialMessageEvent):
            source = event.message_obj.raw_message
            for mention in getattr(source, "mentions", ()):
                user_id = str(getattr(mention, "id", None) or "")
                if user_id not in ignored_ids and not getattr(mention, "is_you", False):
                    return user_id
        for component in event.get_messages():
            if isinstance(component, Reply):
                sender = str(component.sender_id or "")
                if sender not in ignored_ids:
                    return sender
                return None
        return event.get_sender_id()

    @filter.regex(r"^/?(?:运势背景图|运势背景|运势图|背景图)(?=$|\s|<@|<qqbot-at-user\b)")
    async def send_fortune_bg(self, event: AstrMessageEvent):
        """获取自己的背景图，或使用 @ 查询他人的背景图。"""
        event.stop_event()
        target = self.target_user(event)
        if target is None:
            yield event.plain_result("请发送【运势背景图 @抽取那张运势图的人】来获取背景图。")
            return
        try:
            record = await self.store.get(event.get_platform_id(), target, date.today())
            if record is None:
                text = (
                    "你今天还没有抽取运势呢！请先发送【运势】。"
                    if target == event.get_sender_id()
                    else "这位群友今天还没有抽取运势呢！"
                )
                yield event.plain_result(text)
                return
            data = await self.renderer.background(record["fortune_data"]["backgroundImage"])
            yield event.chain_result([Image.fromBytes(data)])
        except Exception as error:
            logger.exception("[AstrWishs] 背景图获取失败")
            yield event.plain_result(f"获取背景图失败：{error}")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.regex(r"^/?清理运势记录$")
    async def clean_fortune_records(self, event: AstrMessageEvent):
        """管理员清理超过保存期限的运势记录。"""
        event.stop_event()
        count = await self.store.cleanup(date.today(), self.settings["keep_days"])
        yield event.plain_result(f"清理完成，共删除 {count} 条过期记录。")

    @filter.permission_type(filter.PermissionType.ADMIN)
    @filter.regex(r"^/?查看运势等级$")
    async def view_fortune_levels(self, event: AstrMessageEvent):
        """管理员查看各星级的实际抽中概率。"""
        event.stop_event()
        total = sum(weight for _, weight in self.settings.levels)
        lines = ["当前运势星级与概率配置："]
        for level, weight in self.settings.levels:
            stars = "★" * level + "☆" * (7 - level)
            lines.append(
                f"{stars}（{level}星）：权重 {weight:g}，实际概率 {weight / total * 100:.2f}%"
            )
        lines.append(f"权重总和：{total:g}，按比例计算概率。")
        yield event.plain_result("\n".join(lines))

    async def terminate(self):
        try:
            await self.renderer.close()
        finally:
            await self.store.close()
