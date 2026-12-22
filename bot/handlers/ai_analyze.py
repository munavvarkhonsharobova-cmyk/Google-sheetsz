"""Gemini AI analysis handlers: text, photo/receipt, voice, document, group/channel, and sheet reports."""

from __future__ import annotations

import io
import logging
from contextlib import suppress
from datetime import UTC, datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db.repository import BotRepository
from bot.keyboards import (
    BTN_AI,
    BTN_REPORT,
    AIReportSaveCB,
    AIWriteConfirmCB,
    ai_report_save_kb,
    ai_write_confirm_kb,
    cancel_kb,
    main_menu_kb,
)
from bot.models.schemas import BotPermissions, UserRecord
from bot.services.ai_analyzer import (
    AIAnalyzerError,
    AIAnalyzerService,
    MediaKind,
    SheetReportResult,
)
from bot.services.sheets import SheetsService, SheetsServiceError
from bot.states.forms import AIAnalyzeStates
from bot.utils.formatting import escape_html, truncate_text

logger = logging.getLogger(__name__)

router = Router(name="ai_analyze")

_MAX_DOWNLOAD_BYTES = 15 * 1024 * 1024  # 15 MB safety guard (Telegram Bot API limit is 20 MB)

_GROUP_SHEET_HEADERS = [
    "Sana",
    "Manba",
    "Muallif",
    "Turi",
    "Kategoriya",
    "Kayfiyat",
    "Qisqa xulosa",
    "Kalit ma'lumotlar",
    "Asl matn",
]

_SUPPORTED_DOC_MIMES = frozenset(
    {
        "application/pdf",
        "text/csv",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
)


async def _extract_message_payload(
    bot: Bot,
    message: Message,
) -> tuple[str, bytes | None, str | None, MediaKind | None, str]:
    """Download supported media from a Telegram message and extract text + source hint."""
    text = (message.text or message.caption or "").strip()
    media_bytes: bytes | None = None
    media_mime: str | None = None
    media_kind: MediaKind | None = None
    media_label = "Matn"

    # Identify forwarded origin when present (aiogram 3 forward_origin)
    source_hint = ""
    origin = message.forward_origin
    if origin is not None:
        origin_chat = getattr(origin, "chat", None)
        origin_sender = getattr(origin, "sender_user", None)
        origin_name = getattr(origin, "sender_user_name", None)
        if origin_chat is not None:
            source_hint = f"Forward ({origin_chat.title or origin_chat.username or 'Kanal/Guruh'})"
        elif origin_sender is not None:
            source_hint = f"Forward ({origin_sender.full_name})"
        elif origin_name:
            source_hint = f"Forward ({origin_name})"

    file_id: str | None = None
    file_size: int | None = None

    if message.photo:
        largest = message.photo[-1]
        file_id = largest.file_id
        file_size = largest.file_size
        media_kind = "image"
        media_mime = "image/jpeg"
        media_label = "Rasm"
    elif message.voice:
        file_id = message.voice.file_id
        file_size = message.voice.file_size
        media_kind = "audio"
        media_mime = message.voice.mime_type or "audio/ogg"
        media_label = "Ovozli xabar"
    elif message.audio:
        file_id = message.audio.file_id
        file_size = message.audio.file_size
        media_kind = "audio"
        media_mime = message.audio.mime_type or "audio/mpeg"
        media_label = "Audio"
    elif message.document:
        doc = message.document
        mime = (doc.mime_type or "").lower()
        file_size = doc.file_size
        if mime.startswith("image/"):
            file_id = doc.file_id
            media_kind = "image"
            media_mime = mime
            media_label = "Rasm (hujjat)"
        elif mime.startswith("audio/"):
            file_id = doc.file_id
            media_kind = "audio"
            media_mime = mime
            media_label = "Audio (hujjat)"
        elif mime in _SUPPORTED_DOC_MIMES:
            file_id = doc.file_id
            media_kind = "document"
            media_mime = mime
            media_label = f"Hujjat ({doc.file_name or mime})"
        elif mime in {"text/plain", "application/json"} and (file_size or 0) <= 500_000:
            buf = io.BytesIO()
            await bot.download(doc.file_id, destination=buf)
            decoded = buf.getvalue().decode("utf-8", errors="replace").strip()
            text = f"{text}\n\n{decoded}".strip() if text else decoded
            media_label = f"Matn fayl ({doc.file_name or 'fayl'})"

    if file_id is not None:
        if file_size and file_size > _MAX_DOWNLOAD_BYTES:
            raise AIAnalyzerError("Fayl hajmi 15 MB dan katta. Kichikroq fayl yuboring.")
        buf = io.BytesIO()
        await bot.download(file_id, destination=buf)
        media_bytes = buf.getvalue()

    if not source_hint:
        source_hint = media_label
    return text, media_bytes, media_mime, media_kind, source_hint


def _format_extraction_preview(
    sheet_title: str,
    headers: list[str],
    rows: list[list[str]],
    summary: str,
    *,
    creating_headers: bool,
) -> str:
    lines = [
        f"🤖 <b>AI Tahlil natijasi</b> — <b>{escape_html(sheet_title)}</b>",
        f"💡 {escape_html(summary)}",
        "",
    ]
    if creating_headers:
        lines.append(
            "✨ <i>Varaq bo'sh bo'lgani uchun quyidagi ustun sarlavhalari avtomatik yaratiladi:</i>\n"
            f"<code>{escape_html(', '.join(headers))}</code>\n"
        )

    lines.append(f"📋 <b>Jadvalga yoziladigan ma'lumot ({len(rows)} qator):</b>")
    for idx, row in enumerate(rows[:10], start=1):
        lines.append(f"\n<b>{idx}-qator:</b>")
        for col, val in zip(headers, row, strict=False):
            disp = escape_html(val) if val.strip() else "<i>(bo'sh)</i>"
            lines.append(f"  • <b>{escape_html(col)}:</b> {disp}")

    if len(rows) > 10:
        lines.append(f"\n<i>… va yana {len(rows) - 10} ta qator.</i>")

    return truncate_text("\n".join(lines))


def _format_report_message(sheet_title: str, report: SheetReportResult) -> str:
    lines = [
        f"📊 <b>{escape_html(report.title)}</b>",
        f"<i>Manba varaq: {escape_html(sheet_title)}</i>",
        "",
        f"📝 <b>Umumiy xulosa:</b>\n{escape_html(report.executive_summary)}",
    ]

    if report.metrics:
        lines.append("\n📈 <b>Asosiy ko'rsatkichlar (KPI):</b>")
        for item in report.metrics[:10]:
            comment = f" — <i>{escape_html(item.comment)}</i>" if item.comment.strip() else ""
            lines.append(f"• <b>{escape_html(item.name)}:</b> <code>{escape_html(item.value)}</code>{comment}")

    if report.insights:
        lines.append("\n🔎 <b>Muhim topilmalar:</b>")
        for item in report.insights[:8]:
            lines.append(f"• {escape_html(item)}")

    if report.recommendations:
        lines.append("\n✅ <b>Tavsiyalar:</b>")
        for item in report.recommendations[:6]:
            lines.append(f"• {escape_html(item)}")

    return truncate_text("\n".join(lines))


# ==================== MODE 1 & 2: PRIVATE AI EXTRACTION ====================


@router.message(F.chat.type == "private", Command("ai", "tahlil"))
@router.message(F.chat.type == "private", F.text == BTN_AI)
async def start_ai_mode(
    message: Message,
    state: FSMContext,
    ai: AIAnalyzerService,
) -> None:
    if not ai.is_configured:
        await message.answer(
            "⚠️ <b>AI Tahlilchi hali faollashtirilmagan.</b>\n\n"
            "<code>.env</code> fayliga <code>OPENAI_API_KEY</code> (yoki <code>GEMINI_API_KEY</code>) "
            "qo'shib botni qayta ishga tushiring."
        )
        return

    await state.set_state(AIAnalyzeStates.waiting_input)
    await message.answer(
        f"🤖 <b>AI Tahlil rejimi</b> (<code>{escape_html(ai.provider_label)}</code>)\n\n"
        "Menga quyidagilardan istalgan birini yuboring — AI tahlil qilib "
        "faol Google Sheets varag'iga moslab tayyorlaydi:\n"
        "• ✍️ Erkin matn (buyurtma, xarajat, mijoz ma'lumoti, eslatma)\n"
        "• 🖼 Rasm yoki chek / skrinshot\n"
        "• 🎤 Ovozli xabar yoki audio\n"
        "• 📎 PDF / Excel / CSV hujjat\n"
        "• ↪️ Kanal yoki guruhdan forward qilingan post\n\n"
        "<i>Maslahat: bu tugmani bosmasdan ham oddiy xabar/rasm/ovoz yuborsangiz, bot uni avtomatik tahlil qiladi!</i>",
        reply_markup=cancel_kb(),
    )


async def _run_private_ai_extraction(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
    ai: AIAnalyzerService,
) -> None:
    if not ai.is_configured:
        await message.answer(
            "⚠️ AI tahlil uchun <code>.env</code> fayliga <code>OPENAI_API_KEY</code> (yoki <code>GEMINI_API_KEY</code>) ni kiriting.",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        await state.clear()
        return

    if not (is_admin or perms.allow_user_add):
        await message.answer(
            "🚫 Jadvalga ma'lumot qo'shish huquqi cheklangan.",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        await state.clear()
        return

    status_msg = await message.answer(f"🤖 {escape_html(ai.provider_label)} tahlil qilmoqda...")

    try:
        text, media_bytes, media_mime, media_kind, source_hint = await _extract_message_payload(
            bot, message
        )
        if not text and media_bytes is None:
            await status_msg.edit_text(
                "⚠️ Bu turdagi xabarni tahlil qilib bo'lmadi. Matn, rasm, ovozli xabar yoki PDF/hujjat yuboring."
            )
            return

        active_ws = await sheets.resolve_worksheet(db_user.active_sheet_id)
        if db_user.active_sheet_id != active_ws.sheet_id:
            await repo.set_active_sheet(db_user.user_id, active_ws.sheet_id)
        sheet_data = await sheets.get_sheet_data(active_ws.sheet_id, force_refresh=True)

        extraction = await ai.extract_rows(
            text=text,
            headers=sheet_data.headers,
            media_bytes=media_bytes,
            media_mime_type=media_mime,
            media_kind=media_kind,
            source_hint=source_hint,
        )
    except (AIAnalyzerError, SheetsServiceError) as exc:
        await state.clear()
        await status_msg.edit_text(f"⚠️ Xatolik:\n<code>{escape_html(exc)}</code>")
        return

    creating_headers = not bool(sheet_data.headers)
    target_headers = list(sheet_data.headers) if sheet_data.headers else list(extraction.suggested_headers)

    if not extraction.rows or not target_headers:
        await state.clear()
        await status_msg.edit_text(
            f"🤖 <b>AI Xulosasi:</b> {escape_html(extraction.summary)}\n\n"
            "Jadvalga yoziladigan aniq qator ajratib bo'lmadi. Batafsilroq ma'lumot yuboring."
        )
        return

    await state.set_state(AIAnalyzeStates.confirming_rows)
    await state.update_data(
        ai_sheet_id=sheet_data.sheet_id,
        ai_sheet_title=sheet_data.title,
        ai_headers=target_headers,
        ai_rows=extraction.rows,
        ai_creating_headers=creating_headers,
        ai_summary=extraction.summary,
    )

    preview = _format_extraction_preview(
        sheet_title=sheet_data.title,
        headers=target_headers,
        rows=extraction.rows,
        summary=extraction.summary,
        creating_headers=creating_headers,
    )
    await status_msg.edit_text(preview, reply_markup=ai_write_confirm_kb(len(extraction.rows)))


@router.message(
    F.chat.type == "private",
    AIAnalyzeStates.waiting_input,
    F.content_type.in_({"text", "photo", "voice", "audio", "document"}),
)
async def handle_ai_explicit_input(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
    ai: AIAnalyzerService,
) -> None:
    if message.text and message.text.startswith("/"):
        return
    await _run_private_ai_extraction(
        message, state, bot, db_user, is_admin, perms, sheets, repo, ai
    )


@router.callback_query(AIAnalyzeStates.confirming_rows, AIWriteConfirmCB.filter())
async def confirm_ai_write(
    callback: CallbackQuery,
    callback_data: AIWriteConfirmCB,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if callback_data.action == "cancel":
        await state.clear()
        if callback.message:
            with suppress(TelegramBadRequest):
                await callback.message.edit_text("❌ AI tahlil natijasini saqlash bekor qilindi.")
            await callback.message.answer("Bosh menyu:", reply_markup=main_menu_kb(is_admin=is_admin))
        await callback.answer("Bekor qilindi")
        return

    fsm_data = await state.get_data()
    sheet_id = int(fsm_data["ai_sheet_id"])
    sheet_title = str(fsm_data["ai_sheet_title"])
    headers: list[str] = list(fsm_data["ai_headers"])
    rows: list[list[str]] = list(fsm_data["ai_rows"])
    await state.clear()

    try:
        updated = await sheets.ensure_headers_and_append_rows(
            sheet_id=sheet_id,
            suggested_headers=headers,
            rows=rows,
            allow_formulas=is_admin,
        )
    except SheetsServiceError as exc:
        if callback.message:
            with suppress(TelegramBadRequest):
                await callback.message.edit_text(
                    f"⚠️ Google Sheets ga yozishda xatolik:\n<code>{escape_html(exc)}</code>"
                )
        await callback.answer("Xatolik!", show_alert=True)
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="add_row",
        sheet_title=sheet_title,
        details=f"AI orqali {len(rows)} qator qo'shildi",
    )

    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text(
                f"✅ <b>{len(rows)} ta qator</b> AI orqali "
                f"<b>{escape_html(updated.title)}</b> varag'iga muvaffaqiyatli yozildi!\n"
                f"Jami yozuvlar: <b>{len(updated.rows)}</b> ta."
            )
        await callback.message.answer("Tayyor!", reply_markup=main_menu_kb(is_admin=is_admin))
    await callback.answer("Saqlandi!")


# ==================== MODE 4: SHEET DATA ANALYTICS & REPORT ====================


@router.message(F.chat.type == "private", Command("report", "analyze"))
@router.message(F.chat.type == "private", F.text == BTN_REPORT)
async def run_sheet_report(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
    ai: AIAnalyzerService,
) -> None:
    if not ai.is_configured:
        await message.answer(
            "⚠️ <b>AI Tahlilchi sozlanmagan.</b>\n"
            "<code>.env</code> fayliga <code>OPENAI_API_KEY</code> (yoki <code>GEMINI_API_KEY</code>) qo'shing."
        )
        return

    await state.clear()
    status_msg = await message.answer(
        f"📊 Jadval ma'lumotlari ({escape_html(ai.provider_label)}) tahlil qilinmoqda..."
    )

    try:
        active_ws = await sheets.resolve_worksheet(db_user.active_sheet_id)
        if db_user.active_sheet_id != active_ws.sheet_id:
            await repo.set_active_sheet(db_user.user_id, active_ws.sheet_id)
        data = await sheets.get_sheet_data(active_ws.sheet_id, force_refresh=True)
        report = await ai.analyze_sheet_data(data)
    except (AIAnalyzerError, SheetsServiceError) as exc:
        await status_msg.edit_text(f"⚠️ Hisobot tuzishda xatolik:\n<code>{escape_html(exc)}</code>")
        return

    await state.set_state(AIAnalyzeStates.confirming_report)
    await state.update_data(
        report_source_title=data.title,
        report_payload=report.model_dump(),
    )

    await status_msg.edit_text(
        _format_report_message(data.title, report),
        reply_markup=ai_report_save_kb(),
    )


@router.callback_query(AIAnalyzeStates.confirming_report, AIReportSaveCB.filter())
async def save_sheet_report(
    callback: CallbackQuery,
    callback_data: AIReportSaveCB,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if callback_data.action == "cancel":
        await state.clear()
        if callback.message:
            with suppress(TelegramBadRequest):
                await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer("Yopildi")
        return

    fsm_data = await state.get_data()
    source_title = str(fsm_data["report_source_title"])
    report = SheetReportResult.model_validate(fsm_data["report_payload"])
    await state.clear()

    await callback.answer("📝 Yangi varaq yaratilmoqda...")
    try:
        created = await sheets.write_report_worksheet(
            source_title=source_title,
            report_title=report.title,
            executive_summary=report.executive_summary,
            metrics=[(m.name, m.value, m.comment) for m in report.metrics],
            insights=report.insights,
            recommendations=report.recommendations,
        )
    except SheetsServiceError as exc:
        if callback.message:
            await callback.message.answer(f"⚠️ Hisobotni yozishda xatolik: <code>{escape_html(exc)}</code>")
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="create_sheet",
        sheet_title=created.title,
        details=f"AI hisobot ({source_title})",
    )
    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"✅ AI hisoboti yangi <b>«{escape_html(created.title)}»</b> varag'iga muvaffaqiyatli yozildi!"
        )


# ==================== MODE 3: GROUP & CHANNEL AUTO-ANALYSIS ====================


async def _process_group_or_channel_post(
    message: Message,
    bot: Bot,
    sheets: SheetsService,
    ai: AIAnalyzerService,
    settings: Settings,
    *,
    explicit_command: bool = False,
) -> None:
    if not ai.is_configured:
        if explicit_command:
            await message.reply("⚠️ AI uchun `OPENAI_API_KEY` yoki `GEMINI_API_KEY` sozlanmagan.")
        return

    if not explicit_command and not settings.ai_group_auto_save:
        return

    source_name = message.chat.title or message.chat.username or str(message.chat.id)
    if message.from_user:
        author = (
            f"{message.from_user.full_name} (@{message.from_user.username})"
            if message.from_user.username
            else message.from_user.full_name
        )
    else:
        author = message.author_signature or source_name

    # If replying to a message with /tahlil in a group, analyze the replied message
    target_msg = message.reply_to_message if (explicit_command and message.reply_to_message) else message

    try:
        text, media_bytes, media_mime, media_kind, media_label = await _extract_message_payload(
            bot, target_msg
        )
        if explicit_command and target_msg is message and text.startswith("/"):
            # Strip leading /tahlil command prefix
            parts = text.split(maxsplit=1)
            text = parts[1].strip() if len(parts) > 1 else ""

        if not text and media_bytes is None:
            if explicit_command:
                await message.reply("Tahlil qilish uchun xabarga javob (reply) qilib `/tahlil` yozing yoki matn qo'shing.")
            return

        analysis = await ai.analyze_group_message(
            source_name=source_name,
            author=author,
            text=text,
            media_bytes=media_bytes,
            media_mime_type=media_mime,
            media_kind=media_kind,
        )

        if not analysis.should_record and not explicit_command:
            return

        target_ws = await sheets.get_or_create_worksheet(
            title=settings.ai_group_sheet_title,
            headers=_GROUP_SHEET_HEADERS,
        )
        now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M")
        row = [
            now_str,
            source_name,
            author,
            media_label,
            analysis.category,
            analysis.sentiment,
            analysis.summary,
            analysis.key_entities,
            text[:500],
        ]
        await sheets.append_rows(target_ws.sheet_id, [row], allow_formulas=False)

        if explicit_command:
            await message.reply(
                f"✅ Tahlil qilinib <b>«{escape_html(target_ws.title)}»</b> varag'iga yozildi!\n"
                f"• Kategoriya: <b>{escape_html(analysis.category)}</b> ({escape_html(analysis.sentiment)})\n"
                f"• Xulosa: {escape_html(analysis.summary)}"
            )
    except Exception as exc:
        logger.warning("Group/channel AI analysis error (%s): %s", source_name, exc)
        if explicit_command:
            await message.reply(f"⚠️ Tahlilda xatolik: <code>{escape_html(exc)}</code>")


@router.channel_post(F.content_type.in_({"text", "photo", "voice", "audio", "document"}))
async def handle_channel_post(
    message: Message,
    bot: Bot,
    sheets: SheetsService,
    ai: AIAnalyzerService,
    settings: Settings,
) -> None:
    await _process_group_or_channel_post(
        message, bot, sheets, ai, settings, explicit_command=False
    )


@router.message(F.chat.type.in_({"group", "supergroup"}), Command("tahlil", "ai"))
async def handle_group_explicit_command(
    message: Message,
    bot: Bot,
    sheets: SheetsService,
    ai: AIAnalyzerService,
    settings: Settings,
) -> None:
    await _process_group_or_channel_post(
        message, bot, sheets, ai, settings, explicit_command=True
    )


@router.message(
    F.chat.type.in_({"group", "supergroup"}),
    F.content_type.in_({"text", "photo", "voice", "audio", "document"}),
)
async def handle_group_auto_message(
    message: Message,
    bot: Bot,
    sheets: SheetsService,
    ai: AIAnalyzerService,
    settings: Settings,
) -> None:
    if message.text and message.text.startswith("/"):
        return
    await _process_group_or_channel_post(
        message, bot, sheets, ai, settings, explicit_command=False
    )


# ==================== PRIVATE FALLBACK: INSTANT AI ANALYSIS ====================


@router.message(
    F.chat.type == "private",
    StateFilter(None),
    F.content_type.in_({"text", "photo", "voice", "audio", "document"}),
)
async def handle_private_smart_fallback(
    message: Message,
    state: FSMContext,
    bot: Bot,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
    ai: AIAnalyzerService,
) -> None:
    """Any free text, photo, voice, document, or forwarded post in private chat triggers AI analysis."""
    if message.text and message.text.startswith("/"):
        return
    await _run_private_ai_extraction(
        message, state, bot, db_user, is_admin, perms, sheets, repo, ai
    )
