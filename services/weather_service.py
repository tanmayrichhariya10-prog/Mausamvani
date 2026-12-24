import requests
import time
import logging
from threading import Lock
from copy import deepcopy
from config import REQUEST_TIMEOUT

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"

logger = logging.getLogger(__name__)

class WeatherServiceError(Exception):
    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.status_code = status_code

class WeatherService:
    def __init__(self, session=None):
        self.session = session or requests.Session()
        # Reuse a just-fetched forecast when the dashboard immediately checks
        # alerts for the same selected coordinates.
        self._forecast_cache = {}
        self._forecast_cache_lock = Lock()
        self._forecast_cache_ttl = 60
        # Cache provider responses by endpoint + complete query parameters.
        # Short TTLs keep live weather fresh while avoiding duplicate requests
        # caused by dashboard widgets asking for the same data repeatedly.
        self._response_cache = {}
        self._response_cache_lock = Lock()
        self._response_cache_ttls = {
            GEOCODING_URL: 3600,   # City coordinates change infrequently.
            FORECAST_URL: 60,      # Current conditions and forecasts refresh often.
            AIR_QUALITY_URL: 300,  # Modelled air quality updates less frequently.
        }
        self._response_cache_max_entries = 256

    def _get(self, url, params):
        cache_key = (url, tuple(sorted((str(key), str(value)) for key, value in (params or {}).items())))
        ttl = self._response_cache_ttls.get(url, 0)
        now = time.monotonic()

        if ttl > 0:
            with self._response_cache_lock:
                cached = self._response_cache.get(cache_key)
                if cached and now - cached[0] < ttl:
                    return deepcopy(cached[1])
                if cached:
                    self._response_cache.pop(cache_key, None)

        try:
            response = self.session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            payload = response.json()
            if ttl > 0:
                with self._response_cache_lock:
                    # Remove expired entries and keep memory use bounded.
                    expired = [key for key, (created, _) in self._response_cache.items()
                               if now - created >= self._response_cache_ttls.get(key[0], ttl)]
                    for key in expired:
                        self._response_cache.pop(key, None)
                    if len(self._response_cache) >= self._response_cache_max_entries:
                        oldest_key = min(self._response_cache, key=lambda key: self._response_cache[key][0])
                        self._response_cache.pop(oldest_key, None)
                    self._response_cache[cache_key] = (time.monotonic(), deepcopy(payload))
            return payload
        except requests.Timeout as exc:
            logger.warning(
                "Weather provider timeout: endpoint=%s error_type=%s detail=%s",
                url, type(exc).__name__, str(exc)[:500]
            )
            raise WeatherServiceError("The weather service took too long to respond. Please try again.")
        except requests.RequestException as exc:
            response = getattr(exc, "response", None)
            provider_status = getattr(response, "status_code", None)
            logger.error(
                "Weather provider request failed: endpoint=%s provider_status=%s error_type=%s detail=%s",
                url, provider_status, type(exc).__name__, str(exc)[:500]
            )
            raise WeatherServiceError("Weather data is temporarily unavailable. Please try again later.")
        except ValueError as exc:
            logger.error(
                "Weather provider returned invalid JSON: endpoint=%s error_type=%s detail=%s",
                url, type(exc).__name__, str(exc)[:500]
            )
            raise WeatherServiceError("The weather provider returned an unreadable response.")

    def by_city(self, city):
        data = self._get(GEOCODING_URL, {
            "name": city, "count": 1, "language": "en", "format": "json"
        })
        results = data.get("results") or []
        if not results:
            raise WeatherServiceError(f"We couldn't find '{city}'. Check the spelling and try again.", 404)
        place = results[0]
        return self.by_coordinates(
            place["latitude"], place["longitude"],
            location_name=place["name"],
            country=place.get("country", ""),
            admin1=place.get("admin1", "")
        )

    def temperature_grid(self, coordinates):
        """Fetch current temperatures for a batch of map coordinates."""
        if not coordinates:
            return []
        latitudes = []
        longitudes = []
        for latitude, longitude in coordinates:
            latitude = float(latitude)
            longitude = float(longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise WeatherServiceError("The requested map area contains invalid coordinates.", 400)
            latitudes.append(latitude)
            longitudes.append(longitude)

        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "temperature_2m",
            "timezone": "auto"
        })
        # Open-Meteo returns one object per requested coordinate for multi-location requests.
        locations = data if isinstance(data, list) else [data]
        points = []
        for (latitude, longitude), item in zip(coordinates, locations):
            current = (item or {}).get("current") or {}
            temperature = current.get("temperature_2m")
            if temperature is None:
                continue
            points.append({"latitude": latitude, "longitude": longitude, "temperature": temperature})
        return points

    def rainfall_grid(self, coordinates):
        """Fetch current precipitation readings for a batch of map coordinates."""
        if not coordinates:
            return []
        latitudes = []
        longitudes = []
        for latitude, longitude in coordinates:
            latitude = float(latitude)
            longitude = float(longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise WeatherServiceError("The requested map area contains invalid coordinates.", 400)
            latitudes.append(latitude)
            longitudes.append(longitude)

        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "precipitation",
            "timezone": "auto"
        })
        locations = data if isinstance(data, list) else [data]
        points = []
        for (latitude, longitude), item in zip(coordinates, locations):
            current = (item or {}).get("current") or {}
            precipitation = current.get("precipitation")
            if precipitation is None:
                continue
            points.append({"latitude": latitude, "longitude": longitude, "precipitation": precipitation})
        return points

    def wind_grid(self, coordinates):
        """Fetch current 10 m wind speeds (km/h) for map coordinates."""
        if not coordinates:
            return []
        latitudes, longitudes = [], []
        for latitude, longitude in coordinates:
            latitude, longitude = float(latitude), float(longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise WeatherServiceError("The requested map area contains invalid coordinates.", 400)
            latitudes.append(latitude)
            longitudes.append(longitude)
        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "wind_speed_10m",
            "wind_speed_unit": "kmh",
            "timezone": "auto"
        })
        locations = data if isinstance(data, list) else [data]
        points = []
        for (latitude, longitude), item in zip(coordinates, locations):
            current = (item or {}).get("current") or {}
            speed = current.get("wind_speed_10m")
            if speed is not None:
                points.append({"latitude": latitude, "longitude": longitude, "wind_speed": speed})
        return points

    def cloud_grid(self, coordinates):
        """Fetch current total cloud-cover percentages for map coordinates."""
        if not coordinates:
            return []
        latitudes, longitudes = [], []
        for latitude, longitude in coordinates:
            latitude, longitude = float(latitude), float(longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise WeatherServiceError("The requested map area contains invalid coordinates.", 400)
            latitudes.append(latitude)
            longitudes.append(longitude)
        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "cloud_cover",
            "timezone": "auto"
        })
        locations = data if isinstance(data, list) else [data]
        points = []
        for (latitude, longitude), item in zip(coordinates, locations):
            current = (item or {}).get("current") or {}
            cover = current.get("cloud_cover")
            if cover is not None:
                points.append({"latitude": latitude, "longitude": longitude, "cloud_cover": cover})
        return points

    def alert_grid(self, coordinates):
        """Fetch current temperature, precipitation and wind for map alert screening."""
        if not coordinates:
            return []
        latitudes, longitudes = [], []
        for latitude, longitude in coordinates:
            latitude, longitude = float(latitude), float(longitude)
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise WeatherServiceError("The requested map area contains invalid coordinates.", 400)
            latitudes.append(latitude)
            longitudes.append(longitude)
        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "temperature_2m,precipitation,wind_speed_10m",
            "wind_speed_unit": "kmh",
            "timezone": "auto"
        })
        locations = data if isinstance(data, list) else [data]
        points = []
        for (latitude, longitude), item in zip(coordinates, locations):
            current = (item or {}).get("current") or {}
            points.append({
                "latitude": latitude,
                "longitude": longitude,
                "temperature": current.get("temperature_2m"),
                "precipitation": current.get("precipitation"),
                "wind_speed": current.get("wind_speed_10m"),
                "time": current.get("time")
            })
        return points


    def air_quality(self, latitude, longitude):
        """Fetch current US AQI and common pollutant concentrations."""
        latitude, longitude = float(latitude), float(longitude)
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise WeatherServiceError("The selected coordinates are outside the valid range.", 400)
        data = self._get(AIR_QUALITY_URL, {
            "latitude": latitude,
            "longitude": longitude,
            "current": "us_aqi,pm2_5,pm10,carbon_monoxide,nitrogen_dioxide,ozone,sulphur_dioxide",
            "timezone": "auto"
        })
        current = data.get("current") or {}
        if current.get("us_aqi") is None:
            raise WeatherServiceError("Air-quality data is not available for this location right now.")
        aqi = float(current["us_aqi"])
        if aqi <= 50:
            category, color, advice = "Good", "#22a06b", "Air quality is satisfactory."
        elif aqi <= 100:
            category, color, advice = "Moderate", "#d6a300", "Generally acceptable; unusually sensitive people may notice effects."
        elif aqi <= 150:
            category, color, advice = "Poor for sensitive groups", "#e88928", "Sensitive people should consider reducing prolonged outdoor exertion."
        elif aqi <= 200:
            category, color, advice = "Poor", "#d94b45", "Consider limiting prolonged outdoor exertion."
        elif aqi <= 300:
            category, color, advice = "Very poor", "#8b5ac2", "Reduce outdoor exertion, especially if you are sensitive."
        else:
            category, color, advice = "Severe", "#7b2638", "Avoid prolonged outdoor exertion."
        return {
            "location": {"latitude": latitude, "longitude": longitude, "timezone": data.get("timezone")},
            "current": current,
            "category": category,
            "color": color,
            "advice": advice,
            "source": "Open-Meteo Air Quality",
            "updated_at": current.get("time"),
            "notice": "Modelled air-quality data; not a regulatory monitoring-station reading."
        }

    def by_coordinates(self, latitude, longitude, location_name=None, country="", admin1=""):
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise WeatherServiceError("The selected map coordinates are outside the valid range.", 400)

        cache_key = (round(float(latitude), 5), round(float(longitude), 5))
        now = time.monotonic()
        with self._forecast_cache_lock:
            cached = self._forecast_cache.get(cache_key)
            if cached and now - cached[0] < self._forecast_cache_ttl:
                result = deepcopy(cached[1])
                result["location"].update({
                    "name": location_name or result["location"].get("name"),
                    "country": country or result["location"].get("country", ""),
                    "region": admin1 or result["location"].get("region", ""),
                })
                return result

        data = self._get(FORECAST_URL, {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,wind_speed_10m,wind_direction_10m",
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
            "timezone": "auto",
            "forecast_days": 7
        })
        current = data.get("current") or {}
        hourly = data.get("hourly") or {}
        daily = data.get("daily") or {}
        if not current:
            raise WeatherServiceError("The weather provider returned incomplete current conditions.")
        result = {
            "location": {
                "name": location_name or f"{latitude:.2f}, {longitude:.2f}",
                "country": country,
                "region": admin1,
                "latitude": latitude,
                "longitude": longitude,
                "timezone": data.get("timezone", "Local time")
            },
            "current": current,
            "hourly": hourly,
            "daily": daily,
            "units": {
                "temperature": data.get("current_units", {}).get("temperature_2m", "°C"),
                "wind_speed": data.get("current_units", {}).get("wind_speed_10m", "km/h"),
                "precipitation": data.get("current_units", {}).get("precipitation", "mm")
            },
            "source": "Open-Meteo",
            "updated_at": current.get("time")
        }
        with self._forecast_cache_lock:
            # Keep the cache bounded during long-running development sessions.
            if len(self._forecast_cache) >= 128:
                self._forecast_cache.clear()
            self._forecast_cache[cache_key] = (time.monotonic(), deepcopy(result))
        return result
