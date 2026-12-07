# Copyright (C) 2025-2026 Dmytro Malets
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import asyncio, logging, pytz, io
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
import matplotlib.patches as patches
import matplotlib.transforms as transforms
import numpy as np
from datetime import datetime, date, time, timedelta
from typing import Dict, Any, BinaryIO
from skyfield.api import load, wgs84, utc
from skyfield import almanac
from database.models import User
from .weather_api_service import weather_api_service, get_temp_pressure_conditions
from .astro_utils import calculate_apparent_altitude, calculate_horizon_refraction, round_to_second
from .astro_constants import *

logger = logging.getLogger(__name__)


class MoonService:
    def __init__(self):
        # Load ephemeris data
        self.ts = load.timescale()
        self.eph = load('de421.bsp')  # NASA JPL ephemeris
        self.earth = self.eph['earth']
        self.moon = self.eph['moon']
        self.sun = self.eph['sun']

    async def get_moon_data(self, user: User, target_date: date = None, target_time: time = None) -> Dict[str, Any] | None:
        if not user.has_location:
            return None

        try:
            tz = pytz.timezone(user.timezone)
            now = datetime.now(tz)
            user_today = now.date()

            if target_date is None:
                target_date = user_today

            meridian_time = None
            # Determine target time: current for today, meridian transit for other days
            if target_time is None:
                if target_date == user_today:
                    # For today - use current time
                    target_time = now.time()
                else:
                    # For other days - calculate meridian transit time
                    meridian_time = self._calculate_moon_meridian_transit(user, target_date)
                    if meridian_time:
                        target_time = meridian_time
                    else:
                        # Fallback to 10 PM if calculation fails
                        target_time = time(22, 0)

            # Create a datetime taking into account the user's time zone
            target_datetime = tz.localize(datetime.combine(target_date, target_time))

            # Create observer location
            observer = self.earth + wgs84.latlon(user.latitude, user.longitude)

            weather_data = None
            # Fetch real-time temperature and pressure data to improve refraction calculation accuracy
            if target_date == user_today:
                weather_data = await weather_api_service.get_current_weather(user)

            # Get moon phase
            moon_phase = self._calculate_moon_phase(target_datetime)

            # Find the exact moments of the main phases on this day
            major_phase_info = self._find_major_phase_on_date(target_date, tz)

            # Get current moon position
            moon_pos_data = self._get_moon_position(observer, target_datetime, weather_data)

            # Get moon distance
            distance = self._get_moon_distance(observer, target_datetime)

            # Calculate moon's apparent magnitude
            magnitude = self._calculate_moon_magnitude(observer, target_datetime, moon_phase['is_waxing'])

            # Get moonrise and moonset times
            moonrise_moonset = self._calculate_moonrise_moonset(user, target_date, tz)

            # Position angle of the Moon's bright limb, measured from celestial north
            bright_limb_position_angle = self._calculate_bright_limb_position_angle(target_datetime)

            # Parallactic angle: angle at the Moon between celestial north and the zenith
            parallactic_angle = self._calculate_parallactic_angle(observer, user, target_datetime)

            # Position angle of the bright limb measured from the observer's zenith
            bright_limb_zenith_angle = bright_limb_position_angle - parallactic_angle

            # Retrieve the loop instance for CPU-bound task offloading
            loop = asyncio.get_running_loop()

            # Generate moon phase image
            moon_image = await loop.run_in_executor(None, self._generate_moon_image, moon_phase['illumination'], bright_limb_zenith_angle)

            # Assign the pre-calculated position data only if the target date is today
            current_position = moon_pos_data if target_date == user_today else None

            result = {
                'location': {
                    'city': user.city,
                    'coordinates': f"{user.latitude:.4f}, {user.longitude:.4f}",
                    'timezone': user.timezone
                },
                'time': target_time.strftime('%H:%M:%S'),
                'date_formatted': target_date.strftime('%A, %B %d, %Y'),
                'current_time': now.strftime('%H:%M:%S') if target_date == user_today else None,
                'moon_phase': moon_phase,
                'major_phase_info': major_phase_info,
                'current_position': current_position,
                'distance': distance,
                'magnitude': magnitude,
                'moonrise_moonset': moonrise_moonset,
                'moon_image': moon_image,
                'is_meridian_time': meridian_time is not None and target_date != user_today
            }

            return result

        except Exception as e:
            logger.error(f"Error calculating moon data for user {user.user_id}: {e}")
            return None

    def _calculate_moon_meridian_transit(self, user: User, target_date: date) -> time | None:
        try:
            tz = pytz.timezone(user.timezone)
            topos = wgs84.latlon(user.latitude, user.longitude) # noqa
            start_datetime = tz.localize(datetime.combine(target_date, time(0, 0)))
            end_datetime = start_datetime + timedelta(days=1)

            # Convert to UTC for skyfield
            start_utc = start_datetime.astimezone(utc)
            end_utc = end_datetime.astimezone(utc)

            # Convert to skyfield time
            t0 = self.ts.from_datetime(start_utc)
            t1 = self.ts.from_datetime(end_utc)

            # Find meridian transit times
            times, events = almanac.find_discrete(t0, t1, almanac.meridian_transits(self.eph, self.moon, topos))

            if len(times) > 0:
                # Get the first meridian transit (1 = transit, 0 = antitransit)
                transit_indices = [i for i, event in enumerate(events) if event == 1]

                if transit_indices:
                    # Get the first transit time
                    transit_time_utc = times[transit_indices[0]].utc_datetime()
                    # Convert back to user's timezone
                    transit_time_local = round_to_second(transit_time_utc.replace(tzinfo=utc).astimezone(tz))
                    # Return just the time component
                    return transit_time_local.time()

            # If no transit was found on this day
            logger.warning(f"No moon transit found for {target_date}, using fallback 22:00")
            return None

        except Exception as e:
            logger.error(f"Error calculating moon meridian transit: {e}")
            return None

    def _calculate_moon_phase(self, target_datetime: datetime) -> Dict[str, Any]:
        try:
            # Convert to UTC for skyfield
            target_utc = target_datetime.astimezone(utc)
            t = self.ts.from_datetime(target_utc)

            # Geocentric apparent position of the Moon
            moon_apparent = self.earth.at(t).observe(self.moon).apparent()
            # True phase angle (Sun-Moon-Earth): 0° = full Moon, 180° = new Moon
            phase_angle = float(moon_apparent.phase_angle(self.sun).degrees)

            # Get ecliptic longitude angle. This determines the waxing/waning phase based on Moon's position in orbit
            moon_sun_longitude_diff = almanac.moon_phase(self.eph, t)
            is_waxing = moon_sun_longitude_diff.degrees < 180.0

            # Illuminated fraction of the lunar disc: 0% at new Moon, 100% at full Moon
            illumination = float(moon_apparent.fraction_illuminated(self.sun)) * 100
            moon_age = self._calculate_moon_age(t)
            illumination_rounded = round(illumination, 1)
            phase_name = self._get_phase_name(illumination_rounded, is_waxing)

            return {
                'phase_name': phase_name,
                'illumination': illumination_rounded,
                'phase_angle': round(phase_angle, 1),
                'age_days': round(moon_age, 1) if moon_age else 0,
                'is_waxing': is_waxing
            }

        except Exception as e:
            logger.error(f"Error calculating moon phase: {e}")
            return {
                'phase_name': 'Unknown',
                'illumination': 0,
                'phase_angle': 180,
                'age_days': 0,
                'is_waxing': True
            }

    def _find_major_phase_on_date(self, target_date: date, tz: pytz.tzinfo.BaseTzInfo) -> Dict[str, Any] | None:
        try:
            # Get 24-hour time range for the target date
            start_datetime_local = tz.localize(datetime.combine(target_date, time(0, 0)))
            end_datetime_local = start_datetime_local + timedelta(days=1)

            # Convert to skyfield time directly from UTC-converted date times
            t0 = self.ts.from_datetime(start_datetime_local.astimezone(utc))
            t1 = self.ts.from_datetime(end_datetime_local.astimezone(utc))

            # Find all moon phases within this 24-hour period
            times, phases = almanac.find_discrete(t0, t1, almanac.moon_phases(self.eph))

            if len(times) > 0:
                # Get the first phase occurrence in this day
                phase_time_utc = times[0].utc_datetime()
                # Convert back to user's local timezone
                phase_time_local = round_to_second(phase_time_utc.replace(tzinfo=utc).astimezone(tz))
                phase_code = int(phases[0])

                # Map phase codes to display names
                phase_names = {
                    0: "🌑 New Moon",
                    1: "🌓 First Quarter",
                    2: "🌕 Full Moon",
                    3: "🌗 Third Quarter"
                }

                return {
                    'phase_name': phase_names.get(phase_code, "Unknown"),
                    'time': phase_time_local.strftime('%H:%M:%S')
                }

            return None

        except Exception as e:
            logger.error(f"Error finding major phase on date: {e}")
            return None

    def _calculate_moon_age(self, t) -> float | None:
        try:
            # Finding the last new moon
            ts = self.ts
            eph = self.eph
            # Search window: 40 days back to 10 days ahead
            t_start = ts.tt_jd(t.tt - 40)
            t_end = ts.tt_jd(t.tt + 10)

            # Finding the moments of the new moon
            times, events = almanac.find_discrete(t_start, t_end, almanac.moon_phases(eph))

            # Filter only new moons (phase 0)
            new_moon_times = times[events == 0]

            if len(new_moon_times) > 0:
                # Finding the last new moon before the current time
                past_new_moons = [tm for tm in new_moon_times if tm.tt <= t.tt]
                if past_new_moons:
                    last_new_moon = max(past_new_moons, key=lambda x: x.tt)
                    age = t.tt - last_new_moon.tt
                    return max(0.0, age)

            return None

        except Exception as e:
            logger.warning(f"Error in proper moon age calculation, using fallback: {e}")
            return None

    @staticmethod
    def _get_phase_name(illumination: float, is_waxing: bool) -> str:

        if illumination < 0.1:
            return "🌑 New Moon" if is_waxing else "🌘 Waning Crescent"
        elif illumination < 50.0:
            return "🌒 Waxing Crescent" if is_waxing else "🌘 Waning Crescent"
        elif illumination == 50.0:
            return "🌓 First Quarter" if is_waxing else "🌗 Third Quarter"
        elif illumination <= 99.9:
            return "🌔 Waxing Gibbous" if is_waxing else "🌖 Waning Gibbous"
        else:
            return "🌕 Full Moon"

    def _get_moon_position(self, observer, target_datetime: datetime, weather_data: Dict[str, Any] | None = None) -> Dict[str, Any] | None:
        try:
            target_utc = target_datetime.astimezone(utc)
            t = self.ts.from_datetime(target_utc)
            moon = self.moon
            moon_obs = observer.at(t).observe(moon).apparent()
            alt_geometric, az, _ = moon_obs.altaz()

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
            logger.error(f"Error getting moon position: {e}")
            return None

    def _get_moon_distance(self, observer, target_datetime: datetime) -> Dict[str, Any]:
        try:
            target_utc = target_datetime.astimezone(utc)
            t = self.ts.from_datetime(target_utc)

            moon = self.moon
            moon_obs = observer.at(t).observe(moon)
            distance_to_center_km = moon_obs.distance().km

            distance_km = distance_to_center_km - MOON_RADIUS_KM
            distance_miles = distance_km * KM_TO_MILES

            return {
                'km': round(distance_km, 0),
                'miles': round(distance_miles, 0)
            }

        except Exception as e:
            logger.error(f"Error calculating moon distance: {e}")
            return {'km': 0, 'miles': 0}

    def _calculate_moon_magnitude(self, observer, target_datetime: datetime, is_waxing: bool) -> float:
        # Moon brightness model ported from Stellarium (GPL-2.0-or-later), see astro_constants.py
        try:
            t = self.ts.from_datetime(target_datetime.astimezone(utc))

            # Topocentric apparent position of the Moon (as seen by the observer)
            moon_obs = observer.at(t).observe(self.moon).apparent()
            distance_km = moon_obs.distance().km

            # Topocentric phase angle alpha (Sun-Moon-Observer): 0° = full Moon, 180° = new Moon
            alpha_deg = float(moon_obs.phase_angle(self.sun).degrees)

            # Signed phase angle: the two halves of the lunar disc have different albedo,
            # so waxing (negative) and waning (positive) phases use different polynomials
            if is_waxing:
                signed_alpha = -alpha_deg
                coeffs = MOON_PHASE_COEFFS_WAXING
            else:
                signed_alpha = alpha_deg
                coeffs = MOON_PHASE_COEFFS_WANING

            # Magnitude of the sunlit part at mean distance (Russell 1916 curve)
            phase_magnitude = np.polyval(coeffs, signed_alpha) + MOON_PHASE_ZERO_POINT

            # Opposition surge (Krisciunas-Schaefer 1991): extra brightness at small phase angles
            # The flux multiplier is 1.35 at alpha = 0 and fades out near 7°
            surge = max(1.0, 1.35 - 2.865 * np.radians(alpha_deg))

            # Flux of the sunlit part relative to a 0 mag object:
            # 10^(-0.4 m) converts magnitude to flux, the inverse square law scales it from the mean
            # to the actual observer-Moon distance (same as Δm = 5 × log₁₀(d/d₀) in magnitudes)
            lit_flux = 10 ** (-0.4 * phase_magnitude) * surge * (MEAN_MOON_DISTANCE_KM / distance_km) ** 2

            # Earthshine: geometric dilution (R/d)² of the Earth's disc seen from the Moon and of the Moon's disc seen from the Earth
            earth_fraction = (EARTH_EQUATORIAL_RADIUS_KM / distance_km) ** 2
            moon_fraction = (MOON_RADIUS_KM / distance_km) ** 2

            # Light the Earth reflects towards the Moon, then the share of it the Moon reflects back
            earth_light = SOLAR_ILLUMINANCE_LUX * EARTH_ALBEDO * earth_fraction
            full_earthshine = earth_light * MOON_ALBEDO * moon_fraction

            # The Earth seen from the Moon is "full" at new Moon and "new" at full Moon
            earthshine_phase = 0.5 * (1.0 - np.cos(np.radians(alpha_deg)))
            earthshine_flux = full_earthshine * earthshine_phase / ZERO_MAG_ILLUMINANCE_LUX

            # Final apparent magnitude from the total flux
            magnitude = -2.5 * np.log10(lit_flux + earthshine_flux)

            return round(float(magnitude), 2)

        except Exception as e:
            logger.error(f"Error calculating moon magnitude: {e}")
            return -12.74

    def _calculate_moonrise_moonset(self, user: User, target_date: date, tz: pytz.tzinfo.BaseTzInfo) -> Dict[str, Any]:
        try:
            topos = wgs84.latlon(user.latitude, user.longitude) # noqa

            start_datetime = tz.localize(datetime.combine(target_date, time(0, 0)))
            end_datetime = start_datetime + timedelta(days=1)

            start_utc = start_datetime.astimezone(utc)
            end_utc = end_datetime.astimezone(utc)

            t0 = self.ts.from_datetime(start_utc)
            t1 = self.ts.from_datetime(end_utc)

            # Get weather conditions for refraction calculation
            conditions_def = get_temp_pressure_conditions(None)

            # Calculate horizon with atmospheric refraction
            horizon = calculate_horizon_refraction(conditions_def['temperature_C'], conditions_def['pressure_mbar'])

            f = almanac.risings_and_settings(self.eph, self.moon, topos, horizon_degrees = horizon, radius_degrees = SUN_MOON_ANGULAR_RADIUS_DEG)

            f.step_days = 0.001

            times, events = almanac.find_discrete(t0, t1, f)

            # Keep track of all events over time.
            events_list = []
            for time_obj, event in zip(times, events):
                time_utc = time_obj.utc_datetime()
                time_local = round_to_second(time_utc.replace(tzinfo=utc).astimezone(tz))
                events_list.append({
                    'type': 'rise' if event == 1 else 'set',
                    'time': time_local.time(),
                    'datetime': time_local
                })

            # Sort by time
            events_list.sort(key=lambda x: x['datetime'])

            moonrise_time = None
            moonset_time = None

            for event_data in events_list:
                if event_data['type'] == 'rise' and moonrise_time is None:
                    moonrise_time = event_data['time']
                elif event_data['type'] == 'set' and moonset_time is None:
                    moonset_time = event_data['time']

            return {
                'moonrise': moonrise_time.strftime('%H:%M:%S') if moonrise_time else None,
                'moonset': moonset_time.strftime('%H:%M:%S') if moonset_time else None,
                'events_order': [e['type'] for e in events_list]  # ['set', 'rise'] or ['rise', 'set']
            }

        except Exception as e:
            logger.error(f"Error calculating moonrise/moonset: {e}")
            return {'moonrise': None, 'moonset': None, 'events_order': []}

    def _calculate_bright_limb_position_angle(self, target_datetime: datetime) -> float:
        try:
            target_utc = target_datetime.astimezone(utc)
            t = self.ts.from_datetime(target_utc)

            # Get apparent geocentric coordinates for Sun and Moon
            ra_moon, dec_moon, _ = self.earth.at(t).observe(self.moon).apparent().radec(epoch='date')
            ra_sun, dec_sun, _ = self.earth.at(t).observe(self.sun).apparent().radec(epoch='date')

            ra_moon_rad, dec_moon_rad = ra_moon.radians, dec_moon.radians
            ra_sun_rad, dec_sun_rad = ra_sun.radians, dec_sun.radians
            delta_ra = ra_sun_rad - ra_moon_rad

            # Calculate Position Angle of the Sun from Moon's center
            # (angle from North through East to the direction of the Sun)
            y = np.cos(dec_sun_rad) * np.sin(delta_ra)
            x = np.sin(dec_sun_rad) * np.cos(dec_moon_rad) - \
                np.cos(dec_sun_rad) * np.sin(dec_moon_rad) * np.cos(delta_ra)

            return np.degrees(np.arctan2(y, x))

        except Exception as e:
            logger.error(f"Error calculating bright limb position angle: {e}", exc_info=True)
            return 0.0

    def _calculate_parallactic_angle(self, observer, user: User, target_datetime: datetime) -> float:
        try:
            target_utc = target_datetime.astimezone(utc)
            t = self.ts.from_datetime(target_utc)

            # Get Moon's position
            moon_obs = observer.at(t).observe(self.moon).apparent()

            # Get Right Ascension and Declination
            ra, dec, _ = moon_obs.radec(epoch='date')

            # Get observer's latitude in radians from the user object
            lat_rad = np.radians(user.latitude)

            # Calculate hour angle
            # Using Greenwich Apparent Sidereal Time (GAST)
            gast_rad = t.gast * np.pi / 12.0  # GAST in hours to radians
            longitude_rad = np.radians(user.longitude)
            # Local Sidereal Time = GAST + Longitude
            lst_rad = gast_rad + longitude_rad
            # Hour Angle = LST - Right Ascension
            hour_angle_rad = lst_rad - ra.radians

            # Calculate parallactic angle. Formula: q = atan2(sin(h), cos(dec)*tan(lat) - sin(dec)*cos(h))
            dec_rad = dec.radians

            numerator = np.sin(hour_angle_rad)
            denominator = np.cos(dec_rad) * np.tan(lat_rad) - np.sin(dec_rad) * np.cos(hour_angle_rad)

            return np.degrees(np.arctan2(numerator, denominator))

        except Exception as e:
            logger.error(f"Error calculating parallactic angle: {e}")
            return 0.0

    def _generate_moon_image(self, illumination_percent: float, bright_limb_zenith_angle: float = 0.0) -> BinaryIO | None:
        try:
            fig = Figure(figsize=(6, 6))
            FigureCanvasAgg(fig)
            ax = fig.add_subplot(111)
            fig.patch.set_facecolor('black')
            ax.set_facecolor('black')
            ax.set_xlim(-1.2, 1.2)
            ax.set_ylim(-1.2, 1.2)
            ax.axis('off')

            # Create a transform for rotation around the center
            # +90°: the angle is measured from "up", while the drawn lit side faces +X
            transform = transforms.Affine2D().rotate_deg(bright_limb_zenith_angle + 90.0) + ax.transData

            moon_circle = patches.Circle((0, 0), 1, facecolor='#f8f8ff', edgecolor='#2c2c2c', linewidth=1, transform=transform)
            ax.add_patch(moon_circle)

            illumination_ratio = illumination_percent / 100.0

            if illumination_ratio < 0.005:
                # New Moon
                dark_circle = patches.Circle((0, 0), 1, facecolor='#2c2c2c', transform=transform)
                ax.add_patch(dark_circle)
            elif illumination_ratio < 0.99:
                self._draw_moon_phase(ax, illumination_ratio, transform)

            # Adding text
            ax.text(0, -1.3, f'{illumination_percent}%', ha='center', va='center', fontsize=16, color='white', weight='bold')

            # Save
            img_buffer = io.BytesIO()
            fig.savefig(img_buffer, format='png', dpi=250, bbox_inches='tight', facecolor='black')
            img_buffer.seek(0)

            return img_buffer

        except Exception as e:
            logger.error(f"Error generating moon image: {e}")
            return None

    @staticmethod
    def _draw_moon_phase(ax, illumination_ratio: float, transform=None):
        n_points = 400

        if illumination_ratio <= 0.5:
            # Crescent
            # k from -1 (new moon) to 0 (first/third quarter)
            k = 2 * illumination_ratio - 1

            # Right half of the circle (sunlit)
            theta_right = np.linspace(-np.pi / 2, np.pi / 2, n_points // 2)
            x_right = np.cos(theta_right)
            y_right = np.sin(theta_right)

            # Elliptical terminator boundary
            x_terminator = k * np.sqrt(1 - y_right ** 2)
            x_points = np.concatenate([-x_right, -x_terminator[::-1]])
            y_points = np.concatenate([y_right, y_right[::-1]])

            ax.fill(x_points, y_points, color='#2c2c2c', alpha=0.9, transform=transform)

        else:
            # Gibbous
            # k from 0 (quarter) to 1 (full moon)
            dark_width = 2 * (1 - illumination_ratio)  # Width of the dark part

            if dark_width > 0:
                theta_dark = np.linspace(np.pi / 2, 3 * np.pi / 2, n_points // 2)

                x_dark_edge = np.cos(theta_dark)
                y_dark_edge = np.sin(theta_dark)

                # Elliptical dark part boundary
                x_terminator = (dark_width - 1) * np.sqrt(1 - y_dark_edge ** 2)

                x_dark = np.concatenate([x_dark_edge, x_terminator[::-1]])
                y_dark = np.concatenate([y_dark_edge, y_dark_edge[::-1]])

                ax.fill(x_dark, y_dark, color='#2c2c2c', alpha=0.9, transform=transform)

    @staticmethod
    def format_moon_info_message(moon_data: Dict[str, Any]) -> str:
        location_info = moon_data['location']
        phase = moon_data['moon_phase']
        distance = moon_data['distance']
        major_phase = moon_data.get('major_phase_info')
        moonrise_moonset = moon_data.get('moonrise_moonset', {})

        message = f"<b>{location_info['city']}. {moon_data['date_formatted']}</b>\n"

        if moon_data['current_time']:
            message += f"\n<b>Current Time:</b> {moon_data['current_time']}\n\n"
        elif moon_data.get('is_meridian_time'):
            message += f"\n<b>Meridian Transit:</b> {moon_data['time']}\n\n"
        else:
            message += f"\n<b>Time:</b> {moon_data['time']} (no transit on this day)\n\n"

        events_order = moonrise_moonset.get('events_order', [])

        for event_type in events_order:
            if event_type == 'rise' and moonrise_moonset.get('moonrise'):
                message += f"<b>Moonrise:</b> {moonrise_moonset['moonrise']}\n"
            elif event_type == 'set' and moonrise_moonset.get('moonset'):
                message += f"<b>Moonset:</b> {moonrise_moonset['moonset']}\n"

        if not moonrise_moonset.get('moonrise') and 'rise' not in events_order:
            message += "<b>Moonrise:</b> —\n"
        if not moonrise_moonset.get('moonset') and 'set' not in events_order:
            message += "<b>Moonset:</b> —\n"

        message += "\n"

        if major_phase:
            message += f"<b>{major_phase['phase_name']} at {major_phase['time']}</b>\n\n"

        message += f"<b>Moon Phase:</b> {phase['phase_name']}\n"
        message += f"<b>Illumination:</b> {phase['illumination']}%\n"
        message += f"<b>Moon Age:</b> {phase['age_days']} days\n"
        message += f"<b>Apparent Magnitude:</b> {moon_data['magnitude']}\n"

        trend = "Waxing" if phase.get('is_waxing', True) else "Waning"
        message += f"<b>Trend:</b> {trend}\n\n"

        message += f"<b>Distance to the Moon's surface:</b>\n"
        message += f"• {distance['km']:,.0f} km\n".replace(',', ' ')
        message += f"• {distance['miles']:,.0f} miles".replace(',', ' ')

        if moon_data['current_position']:
            pos = moon_data['current_position']
            message += f"\n\n<b>Current Moon Position:</b>\n"
            message += f"• <b>Azimuth:</b> {pos['azimuth']}°\n"
            message += f"• <b>Altitude:</b> {pos['altitude']}°\n"
            message += f"• <b>Status:</b> {'Above horizon' if pos['is_up'] else 'Below horizon'}"

        return message


moon_service = MoonService()

def get_user_today(user: User) -> date:
    try:
        tz = pytz.timezone(user.timezone)
        now = datetime.now(tz)
        return now.date()
    except (pytz.exceptions.UnknownTimeZoneError, ValueError, AttributeError):
        return date.today()