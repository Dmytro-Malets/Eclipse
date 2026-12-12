from aiogram import Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from typing import Dict, Any
import logging, random, re
from database.models import User
from services.location_service import location_service, decimal_to_dms, format_utc_offset
from services.user_service import update_user_location
from services.redis_service import redis_service

logger = logging.getLogger(__name__)

def get_location_prompt(user: User) -> str:
    cities = [
        "London", "New York", "Kyiv", "Tokyo", "Paris",
        "Berlin", "Madrid", "Rome", "Melbourne", "Toronto",
        "Sydney", "Beijing", "Seoul", "Bangkok", "Dubai",
        "Singapore", "Amsterdam", "Lisbon", "Prague", "Vienna",
        "Warsaw", "Istanbul", "Los Angeles", "Chicago", "Mumbai",
        "Delhi", "Hong Kong", "Barcelona", "Budapest", "Copenhagen"
    ]

    example_city = random.choice(cities)

    if user.has_location:
        current_location = f"📍 <b>Your current location:</b> {user.city}\n\n"
    else:
        current_location = ""

    return (
        f"{current_location}"
        "<b>To register new location, reply to this message with:</b>\n\n"
        f"Place name. Example: <code>{example_city}</code> <b>or</b> Telegram location pin"
    )

async def remember_prompt(msg: Message, user: User):
    await redis_service.set_location_prompt_owner(msg.chat.id, msg.message_id, user.user_id)

async def cmd_location(message: Message, user: User):
    if any([message.photo, message.video, message.document, message.sticker,
            message.audio, message.voice, message.animation, message.video_note]):
        sent = await message.answer(
            "❌ <b>Invalid input</b>\n\n"
            "<b>Please send:</b>\n"
            "Location name as text, or use Telegram location pin\n\n" +
            get_location_prompt(user)
        )
        await remember_prompt(sent, user)
        return

    args = message.text.split(maxsplit=1)

    if len(args) < 2:
        await message.answer(
            "❌ Please specify a location!\n\n"
            "<b>Example:</b> <code>/location Miami</code>\n\n"
            "<i>You can also use the \"📍Location\" button</i>"
        )
        return

    location_name = args[1]
    await process_location_by_name(message, user, location_name)

async def location_button_handler(message: Message, user: User):
    sent = await message.answer(get_location_prompt(user))
    await remember_prompt(sent, user)

async def location_reply_handler(message: Message, user: User):
    owner_id = await redis_service.get_location_prompt_owner(message.chat.id, message.reply_to_message.message_id)
    if owner_id is not None and owner_id != user.user_id:
        await message.reply("❌ This message is not for you! Press 📍 Location to set your own")
        return

    # Check if user sent a location pin
    if message.location:
        await process_location_by_coordinates(message, user, message.location.latitude, message.location.longitude)
        return

    # Check if user sent text
    if message.text:
        location_name = message.text.strip()
        await process_location_by_name(message, user, location_name)
        return

    # User sent something else (photo, sticker, etc.)
    sent = await message.answer(
        "❌ <b>Invalid input</b>\n\n"
        "<b>Please send:</b>\n"
        "Location name as text, or Telegram location pin\n\n" +
        get_location_prompt(user)
    )
    await remember_prompt(sent, user)

async def process_location_by_name(message: Message, user: User, location_name: str):
    processing_msg = await message.answer("🔍 Searching for location...")
    try:
        location_data = await location_service.process_location(location_name)

        if not location_data:
            error_and_prompt = (
                    f"❌ <b>Location not found: '{location_name}'</b>\n\n"
                    "Please check spelling and try again\n\n"
                    "<b>Tips:</b>\n"
                    "▫️ Try English names\n"
                    "▫️ Check for typos\n\n"
                    "💡 <i>Try searching for a larger nearby city</i>\n\n" +
                    get_location_prompt(user)
            )
            await processing_msg.edit_text(error_and_prompt)
            await remember_prompt(processing_msg, user)
            return

        await show_location_confirmation(message, processing_msg, user, location_data)

    except Exception as e:
        logger.error(f"Error processing location by name: {e}")
        await processing_msg.edit_text(
            "❌ <b>Error processing location</b>\n\n"
            "Please try again later or contact support\n\n" +
            get_location_prompt(user)
        )
        await remember_prompt(processing_msg, user)

async def process_location_by_coordinates(message: Message, user: User, latitude: float, longitude: float):
    processing_msg = await message.answer("📍 Processing location coordinates...")
    try:
        location_data = await location_service.process_location_by_coordinates(latitude, longitude)

        if not location_data:
            error_and_prompt = (
                    "❌ <b>Could not determine location from coordinates</b>\n\n"
                    "Please try again or use location name instead\n\n" +
                    get_location_prompt(user)
            )
            await processing_msg.edit_text(error_and_prompt)
            await remember_prompt(processing_msg, user)
            return

        await show_location_confirmation(message, processing_msg, user, location_data)

    except Exception as e:
        logger.error(f"Error processing location by coordinates: {e}")
        await processing_msg.edit_text(
            "❌ <b>Error processing location</b>\n\n"
            "Please try again later or contact support\n\n" +
            get_location_prompt(user)
        )
        await remember_prompt(processing_msg, user)

async def show_location_confirmation(message: Message, processing_msg: Message, user: User, location_data: Dict[str, Any]):
    await message.answer_location(latitude=location_data['latitude'], longitude=location_data['longitude'])
    await processing_msg.delete()

    confirmation_text = format_location_confirmation(location_data)
    callback_data = f"loc_confirm:{user.user_id}"

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Confirm", callback_data=callback_data),
            InlineKeyboardButton(text="🔄 Change Location", callback_data=f"loc_different:{user.user_id}")
        ]
    ])

    await message.answer(text=confirmation_text, reply_markup=keyboard)

    # Store in Redis for 10 minutes
    await redis_service.set_temp_location(user.user_id, location_data, expire_seconds=600)

def format_location_confirmation(location_data: Dict[str, Any]) -> str:
    time_info = location_data['current_time']

    # Convert coordinates to user-friendly format
    lat_dms = decimal_to_dms(location_data['latitude'], False)
    lng_dms = decimal_to_dms(location_data['longitude'], True)

    # Format GMT offset
    gmt_offset = format_utc_offset(time_info['utc_offset'])

    # Check if timezone_abbr is just a numeric offset (like +03, -05)
    timezone_abbr = time_info['timezone_abbr']
    is_numeric_timezone = bool(re.match(r'^[+-]\d{2,3}$', timezone_abbr))

    if is_numeric_timezone:
        timezone_display = f"({gmt_offset})"
    else:
        timezone_display = f"({timezone_abbr}, {gmt_offset})"

    return f"""📍 <b>{location_data['name']}</b>
🌍 {location_data['full_name']}

<b>Coordinates:</b>
<b>DMS:</b> {lat_dms}, {lng_dms}
<b>Decimal:</b> {location_data['latitude']:.4f}° (lat), {location_data['longitude']:.4f}° (lon)

🌐 <b>Current Time:</b> {time_info['time']} on {time_info['date']} {timezone_display}

<i>Please confirm if this is your correct location:</i>""".strip()

async def location_confirm_callback(callback: CallbackQuery, user: User):
    try:
        callback_user_id = int(callback.data.split(':')[1])

        if callback_user_id != user.user_id:
            await callback.answer("❌ This confirmation is not for you!", show_alert=True)
            return

        # Get from Redis
        location_data = await redis_service.get_temp_location(user.user_id)

        if not location_data:
            await callback.message.edit_text(
                "⌛️ <b>Location data expired</b>\n\n" + get_location_prompt(user), reply_markup=None
            )
            await remember_prompt(callback.message, user)
            await callback.answer("Please enter your location again", show_alert=True)
            return

        # Save to database
        updated_user = await update_user_location(user, location_data)

        # Clean up Redis
        await redis_service.delete_temp_location(user.user_id)

        await callback.message.edit_text(
            f"✅ <b>Location Successfully Registered!</b>\n\n"
            f"<b>Location:</b> {updated_user.city}\n\n"
            f"<i>To change your location, use /location command or \"📍Location\" button</i>"
        )

        await callback.answer("✅ Location confirmed and saved!")

    except Exception as e:
        logger.error(f"Error confirming location: {e}")
        await callback.message.edit_text("❌ <b>Error occurred</b>\n\n" + get_location_prompt(user), reply_markup=None)
        await remember_prompt(callback.message, user)
        await callback.answer("❌ Error occurred, please try again", show_alert=True)

async def location_different_callback(callback: CallbackQuery, user: User):
    callback_user_id = int(callback.data.split(':')[1])

    if callback_user_id != user.user_id:
        await callback.answer("❌ This button is not for you!", show_alert=True)
        return

    edited = await callback.message.edit_text(get_location_prompt(user))
    await remember_prompt(edited, user)
    await callback.answer()

def register_location_handlers(dp: Dispatcher):
    dp.message.register(cmd_location, Command("location"))
    dp.message.register(location_button_handler, F.text == "📍 Location")
    dp.message.register(location_reply_handler, F.reply_to_message.from_user.is_bot, F.reply_to_message.text.contains("To register new location"))
    dp.callback_query.register(location_confirm_callback, F.data.startswith("loc_confirm:"))
    dp.callback_query.register(location_different_callback, F.data.startswith("loc_different:"))