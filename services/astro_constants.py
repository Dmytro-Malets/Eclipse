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

"""Shared astronomical constants for the services."""

# Apparent angular radius of the Sun and the Moon, degrees (16 arcminutes)
SUN_MOON_ANGULAR_RADIUS_DEG = 16.0 / 60.0

# Radii, km
EARTH_EQUATORIAL_RADIUS_KM = 6378.137
EARTH_MEAN_RADIUS_KM = 6371.0
MOON_RADIUS_KM = 1737.4

# Mean Earth-Moon distance, km
MEAN_MOON_DISTANCE_KM = 384399.0

# Unit conversion
KM_TO_MILES = 0.621371

# ---------------------------------------------------------------------------
# Moon brightness model, ported from Stellarium (Planet::getVMagnitude).
# Copyright (C) 2002 Fabien Chereau and the Stellarium contributors, GPL-2.0-or-later.
# Based on Russell (1916), Krisciunas & Schaefer (1991) and Agrawal (2016)
# ---------------------------------------------------------------------------

# Russell (1916) phase curve: signed phase angle in degrees (negative = waxing, positive = waning)
# to magnitude shift, polynomial coefficients from the highest degree down
MOON_PHASE_COEFFS_WAXING = [4.208547e-12, 1.754857e-09, 2.749700e-07, 1.860811e-05,
                            5.590310e-04, -1.628691e-02, 4.807056e-03]
MOON_PHASE_COEFFS_WANING = [4.609790e-12, -1.977692e-09, 3.305454e-07, -2.582825e-05,
                            9.593360e-04, 1.213761e-02, 7.710015e-03]

# Magnitude of the full Moon at mean distance, added to the polynomial value
MOON_PHASE_ZERO_POINT = -12.73

# Earthshine (Agrawal 2016)
EARTH_ALBEDO = 0.367
MOON_ALBEDO = 0.12
SOLAR_ILLUMINANCE_LUX = 133100.0    # Sunlight illuminance at the Earth's distance
ZERO_MAG_ILLUMINANCE_LUX = 2.56e-6  # Illuminance of a 0 mag object