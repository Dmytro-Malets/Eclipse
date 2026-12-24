# Eclipse

[![Telegram](https://img.shields.io/badge/eclipse-26A5E4?logo=telegram&logoColor=white)](https://t.me/TG_eclipse_bot)
[![GitHub Release](https://img.shields.io/github/v/release/Dmytro-Malets/Eclipse?color=blue&label=release)](https://github.com/Dmytro-Malets/Eclipse/releases)
[![License](https://img.shields.io/github/license/Dmytro-Malets/Eclipse)](https://github.com/Dmytro-Malets/Eclipse/blob/main/LICENSE)

**Eclipse** - your personal astronomy assistant in Telegram. The bot provides up-to-date information about celestial objects, space weather, ISS, and much more based on your location.

## Key Features

- 🌙 **Moon Phases** - detailed information about current phase, illumination, altitude, and distance
- ☀️ **Sun & UV** - sunrise/sunset times, UV index, sun position
- 🔭 **Night Sky** - visible planets and brightest stars from your location
- 🪐 **Space News** - NASA Picture of the Day and near-Earth object information
- 🌑 **Eclipses** - forecast of upcoming lunar and solar eclipses
- 🛰 **ISS Tracking** - current ISS position and visible passes over your location
- ⚡ **Space Weather** - aurora probability, geomagnetic storms, solar flares
- 📸 **Mars Rovers** - latest photos from Perseverance and Curiosity
- 🕒 **Local Time** - your time zone is detected automatically from your location

## 🛠️ Technology Stack

* **Bot Framework:** **aiogram 3.22.0** - asynchronous framework for building Telegram bots
* **Astronomical Calculations:**
   * **Skyfield 1.46** - library for precise astronomical calculations
   * **matplotlib 3.8.4** - moon phase visualization
   * **numpy 1.26.4** - mathematical computations
   * **NASA JPL Ephemeris (DE421)** — utilizes binary SPICE kernels for precise gravity-based celestial mechanics.
* **External APIs:**
   * **NASA API** - (APOD, NEO)
   * **N2YO API** - (ISS tracking)
   * **Google Maps API** - (Geocoding, Time zones)
   * **OpenWeatherMap API** - (Atmospheric conditions)
   * **NOAA Space Weather API** - (Space Weather)
   * **Open-Meteo API** - (UV index)

## 📋 Available Commands

- `/start` - Start the bot and show welcome message
- `/help` - Show list of available commands
- `/location` *place* - Set your location
- `/moon` - Moon phase and position information
- `/sun` - Sunrise/sunset times and UV index
- `/sky` - Visible planets and stars
- `/space` - NASA Picture of the Day and NEO
- `/eclipses` - Upcoming lunar and solar eclipses
- `/iss` - ISS tracking and visible passes
- `/spaceweather` - Space weather report
- `/rovers` - Mars rover photo gallery
- `/perseverance` - Photos from Perseverance rover
- `/curiosity` - Photos from Curiosity rover

## License

Copyright (C) 2025-2026 Dmytro Malets

Eclipse is licensed under the GNU General Public License v3.0 or later. See the LICENSE file.

The Moon brightness model is ported from Stellarium (Planet::getVMagnitude), which is licensed under GPL-2.0-or-later. It combines Russell (1916), Krisciunas & Schaefer (1991) and Agrawal (2016).