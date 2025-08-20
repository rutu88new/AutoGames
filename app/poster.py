
from __future__ import annotations
import logging
from typing import Dict, List, Optional
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from .utils import sanitize_for_html

def build_caption(payload: Dict) -> str:
    title = payload.get("title") or "New Game"
    date = payload.get("date") or ""
    desc = payload.get("description") or ""
    tags = payload.get("tags") or []
    tag_line = " ".join(f"#{t}" for t in tags[:10])
    parts = [f"<b>{sanitize_for_html(title)}</b>"]
    if date:
        parts.append(f"📅 {sanitize_for_html(date)}")
    if tag_line:
        parts.append(f"{sanitize_for_html(tag_line)}")
    if desc:
        parts.append(f"\n{sanitize_for_html(desc)}")
    return "\n".join(parts)[:1024]

def build_keyboard(payload: Dict, include_all_mirrors: bool = True) -> InlineKeyboardMarkup:
    primary = payload["links"]["primary"]
    mirrors = payload["links"]["mirrors"]
    rows = []
    # Primary buttons (one per platform if present)
    for plat, label in [("windows","Windows"), ("mac","Mac"), ("android","Android")]:
        url = primary.get(plat)
        if url:
            rows.append([InlineKeyboardButton(f"⬇️ Download for {label}", url=url)])
    # Mirrors row(s)
    if include_all_mirrors:
        for plat, links in mirrors.items():
            if not links:
                continue
            # Show up to 3 mirrors
            row = []
            for label, url in links[:3]:
                row.append(InlineKeyboardButton(label or "Mirror", url=url))
            rows.append(row)
    return InlineKeyboardMarkup(rows)

async def post_to_channel(bot: Bot, channel_id: str, payload: Dict, pin: bool = False):
    caption = build_caption(payload)
    kb = build_keyboard(payload, include_all_mirrors=True)
    image_urls = payload.get("preview_images") or []
    # Prefer to attach one image (Telegram will fetch by URL)
    if image_urls:
        msg = await bot.send_photo(chat_id=channel_id, photo=image_urls[0], caption=caption, parse_mode=ParseMode.HTML, reply_markup=kb, disable_notification=True)
    else:
        msg = await bot.send_message(chat_id=channel_id, text=caption, parse_mode=ParseMode.HTML, reply_markup=kb, disable_notification=True)
    if pin:
        try:
            await bot.pin_chat_message(chat_id=channel_id, message_id=msg.id, disable_notification=True)
        except Exception as e:
            logging.warning(f"Failed to pin message: {e}")
