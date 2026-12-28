import logging, pytz
from datetime import datetime, date, time, timedelta
from typing import Dict, Any
from skyfield.api import load, wgs84, utc
from skyfield import almanac
from database.models import User
from .uv_service import UVService
from .weather_api_service import weather_api_service, get_temp_pressure_conditions
from .astro_utils import calculate_apparent_altitude, calculate_horizon_refraction, round_to_second
from .astro_constants import SUN_MOON_ANGULAR_RADIUS_DEG

logger = logging.getLogger(__name__)


class SunService:
    def __init__(self):
        self.uv_service = UVService()
        # Load ephemeris data
        self.ts = load.timescale()
        self.eph = load('de421.bsp') # NASA JPL ephemeris
        self.earth = self.eph['earth']
        self.sun = self.eph['sun']

    async def get_sun_times(self, user: User, target_date: date = None) -> Dict[str, Any] | None:
        if not user.has_location:
            return None

        try:
            tz = pytz.timezone(user.timezone)
            now = datetime.now(tz)
            user_today = now.date()

            if target_date is None:
                target_date = user_today

            # Create observer location
            topos = wgs84.latlon(user.latitude, user.longitude)
            observer = self.earth + wgs84.latlon(user.latitude, user.longitude)

            weather_data = None
            if target_date == user_today:
                # Fetch real-time temperature and pressure data to improve refraction calculation accuracy
                weather_data = await weather_api_service.get_current_weather(user)

            # Determine the start and end of the 24-hour search range, localized to the user's timezone
            start_time_of_day = datetime.combine(target_date, time(0, 0))
            start_datetime_local = tz.localize(start_time_of_day)
            end_datetime_local = tz.localize(datetime.combine(target_date + timedelta(days=1), time(0, 0)))

            t0 = self.ts.from_datetime(start_datetime_local.astimezone(utc))
            t1 = self.ts.from_datetime(end_datetime_local.astimezone(utc))

            # Get sunrise and sunset
            events = self._calculate_sun_rise_set(topos, t0, t1, tz)

            # Get a solar noon
            solar_noon_dt = self._calculate_solar_noon(topos, t0, t1, tz)

            # Calculate sun position at solar noon and determine display time
            if noon_pos := (self._get_sun_position(observer, solar_noon_dt, weather_data) if solar_noon_dt else None):
                solar_noon_dt_display = None if not noon_pos['is_up'] else solar_noon_dt
            else:
                solar_noon_dt_display = None

            # Get current position (for today only)
            sun_position = self._get_sun_position(observer, now, weather_data) if target_date == user_today else None

            # Get the UV index (for today only)
            uv_data = None
            if target_date == user_today and self.uv_service:
                try:
                    uv_data = await self.uv_service.get_uv_index(user)
                except Exception as e:
                    logger.warning(f"UV Index could not be loaded: {e}")

            # Calculation of day length and status
            day_length_formatted = None
            sun_status = None

            if events or noon_pos:
                # Was the Sun up at the start of the day
                is_up = events[0][0] == 'set' if events else noon_pos['is_up']
                daylight = timedelta()
                cursor = start_datetime_local

                for event_type, event_time in events:
                    if is_up:
                        daylight += event_time - cursor
                    cursor = event_time
                    is_up = event_type == 'rise'

                if is_up:
                    daylight += end_datetime_local - cursor

                if not events and is_up:
                    day_length_formatted = "24h"
                else:
                    day_length_formatted = self._format_duration(daylight)

                if target_date == user_today:
                    next_event = next((e for e in events if e[1] > now), None)

                    if next_event:
                        action = "rises" if next_event[0] == 'rise' else "sets"
                        sun_status = f"<b>Sun {action} in:</b> {self._format_time_until(next_event[1] - now)}"
                    elif not events:
                        sun_status = "<b>Sun is up (Polar Day)</b>" if is_up else "<b>Sun is down (Polar Night)</b>"
                    else:
                        sun_status = "<b>Sun is up</b>" if is_up else "<b>Sun has set</b>"

            result = {
                'location': {
                    'city': user.city,
                    'coordinates': f"{user.latitude:.4f}, {user.longitude:.4f}",
                    'timezone': user.timezone
                },
                'date': target_date.strftime('%Y-%m-%d'),
                'date_formatted': target_date.strftime('%A, %B %d, %Y'),
                'events': [(event_type, event_time.strftime('%H:%M:%S')) for event_type, event_time in events],
                'solar_noon': solar_noon_dt_display.strftime('%H:%M:%S') if solar_noon_dt_display else None,
                'day_length': day_length_formatted,
                'sun_status': sun_status,
                'current_time': now.strftime('%H:%M:%S') if target_date == user_today else None
            }

            if sun_position:
                result['current_position'] = sun_position

            if uv_data is not None:
                result['uv_data'] = uv_data

            return result

        except Exception as e:
            logger.error(f"Error calculating sun times for user {user.user_id}: {e}", exc_info=True)
            return None

    def _calculate_sun_rise_set(self, topos, t0, t1, tz: pytz.tzinfo.BaseTzInfo) -> list:
        try:
            # Get weather conditions for refraction calculation
            conditions_def = get_temp_pressure_conditions(None)

            # Calculate horizon with atmospheric refraction
            horizon = calculate_horizon_refraction(conditions_def['temperature_C'], conditions_def['pressure_mbar'])

            f = almanac.risings_and_settings(self.eph, self.sun, topos, horizon_degrees = horizon, radius_degrees = SUN_MOON_ANGULAR_RADIUS_DEG)

            f.step_days = 0.001

            times, events = almanac.find_discrete(t0, t1, f)

            return [
                ('rise' if event == 1 else 'set',
                 round_to_second(time_obj.utc_datetime().replace(tzinfo=utc).astimezone(tz)))
                for time_obj, event in zip(times, events)
            ]

        except Exception as e:
            logger.error(f"Error calculating sun rise/set: {e}")
            return []

    def _calculate_solar_noon(self, topos, t0, t1, tz: pytz.tzinfo.BaseTzInfo) -> datetime | None:
        try:
            f = almanac.meridian_transits(self.eph, self.sun, topos)
            times, events = almanac.find_discrete(t0, t1, f)

            for time_obj, event in zip(times, events):
                if event == 1:  # 1 = Meridian transit
                    time_local = round_to_second(time_obj.utc_datetime().replace(tzinfo=utc).astimezone(tz))
                    return time_local

            return None

        except Exception as e:
            logger.error(f"Error calculating solar noon: {e}")
            return None

    def _get_sun_position(self, observer, target_datetime: datetime, weather_data: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        try:
            t = self.ts.from_datetime(target_datetime.astimezone(utc))
            sun_obs = observer.at(t).observe(self.sun).apparent()
            alt_geometric, az, _ = sun_obs.altaz()

            # Extract weather conditions
            conditions, conditions_def = get_temp_pressure_conditions(weather_data), get_temp_pressure_conditions(None)
            temp_c = conditions['temperature_C']
            pressure = conditions['pressure_mbar']
            temp_c_def = conditions_def['temperature_C']
            pressure_def = conditions_def['pressure_mbar']

            # Calculate accurate apparent altitude
            alt_apparent_deg = calculate_apparent_altitude(alt_geometric.degrees, temp_c, pressure)

            # Calculate the geometric horizon threshold
            horizon_refraction_standard = calculate_horizon_refraction(temp_c_def, pressure_def)

            # Geometric altitude threshold for the event
            geometric_alt_threshold = horizon_refraction_standard - SUN_MOON_ANGULAR_RADIUS_DEG

            return {
                'altitude': round(alt_apparent_deg, 1),
                'azimuth': round(az.degrees, 1),
                'is_up': alt_geometric.degrees > geometric_alt_threshold
            }
        except Exception as e:
            logger.error(f"Error getting sun position: {e}")
            return None

    @staticmethod
    def _format_duration(duration: timedelta) -> str:
        total_seconds = int(duration.total_seconds())
        if total_seconds < 0:
            total_seconds = 0

        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60

        parts = []
        if hours > 0:
            parts.append(f"{hours}h")
        if minutes > 0:
            parts.append(f"{minutes}m")
        if (hours == 0 and minutes == 0) or seconds > 0:
            parts.append(f"{seconds}s")

        if not parts:
            return "0s"
        return " ".join(parts)

    @staticmethod
    def _format_time_until(time_delta: timedelta) -> str:
        total_seconds = int(time_delta.total_seconds())
        if total_seconds < 0:
            total_seconds = 0

        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60

        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    @staticmethod
    def format_sun_info_message(sun_data: Dict[str, Any]) -> str:
        location_info = sun_data['location']

        def safe(val):
            return val if val is not None else "—"

        message = f"<b>{location_info['city']}. {sun_data['date_formatted']}</b>\n"
        if sun_data['current_time']:
            message += f"\n<b>Current Time:</b> {sun_data['current_time']}\n\n"
        else:
            message += f"\n"

        events = sun_data['events']

        for event_type, event_time in events:
            label = "🌅 <b>Sunrise:</b>" if event_type == 'rise' else "🌇 <b>Sunset:</b>"
            message += f"{label} {event_time}\n"

        event_types = [event_type for event_type, _ in events]
        if 'rise' not in event_types:
            message += "🌅 <b>Sunrise:</b> —\n"
        if 'set' not in event_types:
            message += "🌇 <b>Sunset:</b> —\n"

        message += f"☀️ <b>Solar Noon:</b> {safe(sun_data.get('solar_noon'))}\n"
        message += f"⏱ <b>Day Length:</b> {safe(sun_data.get('day_length'))}"

        if sun_data.get('current_time'):
            sun_status = sun_data.get('sun_status')
            if sun_status:
                message += f"\n\n{sun_status}\n\n"
            else:
                message += f"\n\n"

            if 'uv_data' in sun_data and sun_data['uv_data'] is not None:
                uv = sun_data['uv_data']
                message += f"<b>UV Index:</b> {uv['uv_index']} {uv['color']}\n\n"

            if 'current_position' in sun_data:
                pos = sun_data['current_position']
                message += f"<b>Current Sun Position:</b>\n"
                message += f"• <b>Azimuth:</b> {safe(pos.get('azimuth'))}°\n"
                message += f"• <b>Altitude:</b> {safe(pos.get('altitude'))}°\n"
                message += f"• <b>Status:</b> {'Above horizon' if pos.get('is_up') else 'Below horizon'}"

        return message


sun_service = SunService()

def get_user_today(user: User) -> date:
    try:
        tz = pytz.timezone(user.timezone)
        now = datetime.now(tz)
        return now.date()
    except (pytz.exceptions.UnknownTimeZoneError, ValueError, AttributeError):
        return date.today()