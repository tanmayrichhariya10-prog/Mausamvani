import logging
import requests
import time
from threading import Lock
from copy import deepcopy
from config import REQUEST_TIMEOUT

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
logger = logging.getLogger(__name__)

# Process-wide provider protection. Keeping this outside WeatherService means
# every WeatherService instance in this Gunicorn worker observes the same
# cooldown, rather than resetting it when another instance is constructed.
_PROVIDER_COOLDOWNS = {}
_PROVIDER_STATE_LOCK = Lock()
_PROVIDER_REQUEST_LOCKS = {
    FORECAST_URL: Lock(),
    AIR_QUALITY_URL: Lock(),
    GEOCODING_URL: Lock(),
}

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
        self._request_locks = {}
        self._response_cache_ttls = {
            GEOCODING_URL: 3600,   # City coordinates change infrequently.
            FORECAST_URL: 300,     # Five-minute reuse reduces provider calls during dashboard use.
            AIR_QUALITY_URL: 300,  # Modelled air quality updates less frequently.
        }
        # Keep expired forecast data briefly so a provider rate-limit response
        # does not make the dashboard completely unavailable.
        self._stale_cache_ttl = 1800
        self._response_cache_max_entries = 256

    def _get(self, url, params):
        """Fetch provider data with per-query request deduplication and 429 cooldown."""
        cache_key = (url, tuple(sorted((str(key), str(value)) for key, value in (params or {}).items())))

        # A per-query lock prevents concurrent dashboard requests from all
        # missing the cache and sending duplicate requests to Open-Meteo.
        with self._response_cache_lock:
            request_lock = self._request_locks.setdefault(cache_key, Lock())

        # Serialize requests per provider endpoint. This ensures that once one
        # request receives HTTP 429, other query variants wait and then observe
        # the shared cooldown instead of already hitting the provider in parallel.
        endpoint_lock = _PROVIDER_REQUEST_LOCKS.setdefault(url, Lock())
        with request_lock:
            with endpoint_lock:
                return self._get_locked(url, params, cache_key)

    def _get_locked(self, url, params, cache_key):
        ttl = self._response_cache_ttls.get(url, 0)
        now = time.monotonic()
        stale_payload = None

        if ttl > 0:
            with self._response_cache_lock:
                cached = self._response_cache.get(cache_key)
                if cached:
                    age = now - cached[0]
                    if age < ttl:
                        return deepcopy(cached[1])
                    if url == FORECAST_URL and age <= self._stale_cache_ttl:
                        stale_payload = deepcopy(cached[1])
                    else:
                        self._response_cache.pop(cache_key, None)

            with _PROVIDER_STATE_LOCK:
                cooldown_until = _PROVIDER_COOLDOWNS.get(url, 0)
            if now < cooldown_until:
                if stale_payload is not None:
                    logger.warning(
                        "Open-Meteo cooldown active; serving stale response: endpoint=%s cooldown_remaining=%.0fs",
                        url, cooldown_until - now
                    )
                    return stale_payload
                logger.warning(
                    "Provider request suppressed by active cooldown: endpoint=%s cooldown_remaining=%.0fs",
                    url, cooldown_until - now
                )
                raise WeatherServiceError(
                    "The weather provider is rate-limiting requests. Please retry in a few minutes."
                )

        try:
            response = self.session.get(url, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            payload = response.json()
            if ttl > 0:
                with _PROVIDER_STATE_LOCK:
                    _PROVIDER_COOLDOWNS.pop(url, None)
                with self._response_cache_lock:
                    expired = [
                        key for key, (created, _) in self._response_cache.items()
                        if now - created >= max(
                            self._response_cache_ttls.get(key[0], ttl),
                            self._stale_cache_ttl if key[0] == FORECAST_URL else ttl
                        )
                    ]
                    for key in expired:
                        self._response_cache.pop(key, None)
                    if len(self._response_cache) >= self._response_cache_max_entries:
                        oldest_key = min(
                            self._response_cache,
                            key=lambda key: self._response_cache[key][0]
                        )
                        self._response_cache.pop(oldest_key, None)
                    self._response_cache[cache_key] = (time.monotonic(), deepcopy(payload))
            return payload

        except requests.Timeout as exc:
            logger.warning(
                "Weather provider timeout: endpoint=%s error_type=%s detail=%s",
                url, type(exc).__name__, exc
            )
            if stale_payload is not None:
                logger.warning("Serving stale weather response after provider timeout: endpoint=%s", url)
                return stale_payload
            raise WeatherServiceError("The weather service took too long to respond. Please try again.")

        except requests.RequestException as exc:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
            logger.warning(
                "Weather provider request failed: endpoint=%s provider_status=%s error_type=%s detail=%s",
                url, status, type(exc).__name__, exc
            )
            if status == 429:
                # Respect Retry-After when supplied; otherwise pause this
                # endpoint for 90 seconds. This is a cooldown, not a quota bypass.
                retry_after = getattr(response, "headers", {}).get("Retry-After")
                try:
                    cooldown_seconds = max(30, min(300, int(float(retry_after))))
                except (TypeError, ValueError):
                    cooldown_seconds = 90
                with _PROVIDER_STATE_LOCK:
                    _PROVIDER_COOLDOWNS[url] = time.monotonic() + cooldown_seconds

                # A 429 means the provider has refused fresh forecast requests.
                # Drop this service instance's forecast caches so the dashboard
                # does not mistake cached data for a newly refreshed forecast.
                # Keep geocoding and air-quality caches untouched.
                if url == FORECAST_URL:
                    with self._response_cache_lock:
                        forecast_keys = [
                            key for key in self._response_cache
                            if key[0] == FORECAST_URL
                        ]
                        for key in forecast_keys:
                            self._response_cache.pop(key, None)
                    with self._forecast_cache_lock:
                        self._forecast_cache.clear()
                    stale_payload = None
                    logger.warning(
                        "Forecast caches cleared after provider rate limit: response_entries=%s",
                        len(forecast_keys)
                    )

                logger.warning(
                    "Provider rate-limit cooldown activated: endpoint=%s seconds=%s",
                    url, cooldown_seconds
                )
            if stale_payload is not None:
                logger.warning("Serving stale weather response after provider request failure: endpoint=%s", url)
                return stale_payload
            raise WeatherServiceError("Weather data is temporarily unavailable. Please try again later.")

        except ValueError as exc:
            logger.warning(
                "Weather provider returned invalid JSON: endpoint=%s error_type=%s detail=%s",
                url, type(exc).__name__, exc
            )
            if stale_payload is not None:
                logger.warning("Serving stale weather response after invalid JSON: endpoint=%s", url)
                return stale_payload
            raise WeatherServiceError("The weather provider returned an unreadable response.")

    def by_coordinates_batch(self, locations):
        """Fetch full forecasts for multiple named locations in one provider request."""
        if not locations:
            return []
        latitudes = [float(item["latitude"]) for item in locations]
        longitudes = [float(item["longitude"]) for item in locations]
        if any(not (-90 <= lat <= 90) for lat in latitudes) or any(not (-180 <= lon <= 180) for lon in longitudes):
            raise WeatherServiceError("The selected map coordinates are outside the valid range.", 400)
        data = self._get(FORECAST_URL, {
            "latitude": ",".join(str(value) for value in latitudes),
            "longitude": ",".join(str(value) for value in longitudes),
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,wind_speed_10m,wind_direction_10m",
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
            "timezone": "auto",
            "forecast_days": 7
        })
        items = data if isinstance(data, list) else [data]
        results = []
        for location, item in zip(locations, items):
            current = (item or {}).get("current") or {}
            if not current:
                continue
            latitude, longitude = float(location["latitude"]), float(location["longitude"])
            results.append({
                "location": {
                    "name": location.get("name") or f"{latitude:.2f}, {longitude:.2f}",
                    "country": location.get("country", ""),
                    "region": location.get("admin1", ""),
                    "latitude": latitude,
                    "longitude": longitude,
                    "timezone": item.get("timezone", "Local time")
                },
                "current": current,
                "hourly": item.get("hourly") or {},
                "daily": item.get("daily") or {},
                "units": {
                    "temperature": item.get("current_units", {}).get("temperature_2m", "°C"),
                    "wind_speed": item.get("current_units", {}).get("wind_speed_10m", "km/h"),
                    "precipitation": item.get("current_units", {}).get("precipitation", "mm")
                },
                "source": "Open-Meteo",
                "updated_at": current.get("time")
            })
        return results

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
