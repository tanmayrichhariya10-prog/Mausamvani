let activeWeather = null;
let celsius = true;
let map = null;
let marker = null;
let weatherRequestId = 0;
let cloudLayer = null;
let cloudLayerEnabled = false;
let cloudLayerTimer = null;
let cloudLayerController = null;
let alertLayer = null;
let alertsEnabled = false;
let alertRefreshTimer = null;
let alertController = null;
let selectedAlertController = null;
let selectedAlertRequestId = 0;
let browserNotificationsEnabled = localStorage.getItem("mausamvani_browser_notifications") === "enabled";

const $ = (id) => document.getElementById(id);
// Initialize the language before any startup functions call isHindi().
let dashboardLanguage = localStorage.getItem("mausamvani_language") || "en";
const weatherLabels = {
  0:"Clear sky",1:"Mainly clear",2:"Partly cloudy",3:"Overcast",45:"Fog",48:"Rime fog",
  51:"Light drizzle",53:"Drizzle",55:"Dense drizzle",61:"Light rain",63:"Rain",65:"Heavy rain",
  71:"Light snow",73:"Snow",75:"Heavy snow",80:"Rain showers",81:"Rain showers",
  82:"Heavy rain showers",95:"Thunderstorm",96:"Thunderstorm with hail",99:"Thunderstorm with hail"
};
const weatherIcons = {
  0:"☀",1:"🌤",2:"⛅",3:"☁",45:"🌫",48:"🌫",51:"🌦",53:"🌦",55:"🌧",
  61:"🌧",63:"🌧",65:"🌧",71:"❄",73:"❄",75:"❄",80:"🌦",81:"🌧",82:"🌧",
  95:"⛈",96:"⛈",99:"⛈"
};

const weatherLabelsHindi = {
  0:"साफ़ आसमान",1:"मुख्यतः साफ़",2:"आंशिक बादल",3:"बादल छाए हुए",45:"कोहरा",48:"पाला युक्त कोहरा",
  51:"हल्की बूंदाबांदी",53:"बूंदाबांदी",55:"घनी बूंदाबांदी",61:"हल्की बारिश",63:"बारिश",65:"तेज़ बारिश",
  71:"हल्की बर्फ़बारी",73:"बर्फ़बारी",75:"भारी बर्फ़बारी",80:"बारिश की बौछारें",81:"बारिश की बौछारें",
  82:"तेज़ बारिश की बौछारें",95:"आंधी-तूफ़ान",96:"ओलों के साथ आंधी-तूफ़ान",99:"ओलों के साथ आंधी-तूफ़ान"
};
function isHindi() { return typeof dashboardLanguage !== "undefined" && dashboardLanguage === "hi"; }
function tr(en, hi) { return isHindi() ? hi : en; }
function label(code) { return isHindi() ? (weatherLabelsHindi[code] || "मौसम की स्थिति") : (weatherLabels[code] || "Weather conditions"); }
function icon(code) { return weatherIcons[code] || "🌤"; }
function temp(value) {
  if (value === undefined || value === null || Number.isNaN(Number(value))) return "--";
  return Math.round(celsius ? Number(value) : (Number(value) * 9 / 5 + 32));
}
function unit() { return celsius ? "°C" : "°F"; }
function showNotice(message = "") { $("notice").textContent = message; }

// Phase 6, Step 5 — browser notifications for newly detected selected-location alerts.
function updateBrowserNotificationControl() {
  const button = $("weather-notification-toggle");
  const status = $("weather-notification-status");
  if (!button || !status) return;
  if (!("Notification" in window)) {
    button.disabled = true;
    button.textContent = "Notifications not supported";
    status.textContent = "This browser does not support desktop notifications.";
    return;
  }
  if (Notification.permission === "denied") {
    button.disabled = true;
    button.textContent = "Notifications blocked";
    status.textContent = "Notifications are blocked by your browser. Change this site's permission in browser settings to enable them.";
    return;
  }
  if (browserNotificationsEnabled && Notification.permission === "granted") {
    button.textContent = "Disable browser notifications";
    status.textContent = "Browser notifications are enabled for newly detected alerts.";
  } else {
    button.textContent = "Enable browser notifications";
    status.textContent = Notification.permission === "default"
      ? "Click Enable to allow browser notifications."
      : "Notifications are off. You can still view alerts on this dashboard.";
  }
}

let mausamvaniNotificationRegistration = null;

async function getMausamvaniNotificationRegistration() {
  if (!("serviceWorker" in navigator)) {
    throw new Error("This browser does not support service-worker notifications.");
  }
  if (!window.isSecureContext) {
    throw new Error("Notifications require a secure context such as localhost.");
  }
  if (!mausamvaniNotificationRegistration) {
    // Use the registration returned by register(). navigator.serviceWorker.ready
    // can wait forever here because this worker intentionally has /static/js/
    // scope and does not control the dashboard page at /.
    mausamvaniNotificationRegistration = navigator.serviceWorker
      .register("/static/js/mausamvani-notifications-sw.js", { scope: "/static/js/" })
      .then(async registration => {
        let worker = registration.active;
        if (!worker) worker = registration.waiting || registration.installing;
        if (worker && worker.state !== "activated") {
          await new Promise((resolve, reject) => {
            const timer = window.setTimeout(() => reject(new Error("Notification Service Worker did not activate. Open Application → Service Workers and check for errors.")), 8000);
            const onStateChange = () => {
              if (worker.state === "activated") {
                window.clearTimeout(timer);
                worker.removeEventListener("statechange", onStateChange);
                resolve();
              } else if (worker.state === "redundant") {
                window.clearTimeout(timer);
                worker.removeEventListener("statechange", onStateChange);
                reject(new Error("Notification Service Worker became redundant. Try refreshing the page."));
              }
            };
            worker.addEventListener("statechange", onStateChange);
            onStateChange();
          });
        }
        if (!registration.active && worker?.state === "activated") {
          // The registration's active reference can update asynchronously.
          await new Promise(resolve => window.setTimeout(resolve, 0));
        }
        if (!registration.active) throw new Error("No active notification Service Worker was found.");
        return registration;
      })
      .catch(error => {
        mausamvaniNotificationRegistration = null;
        throw error;
      });
  }
  return mausamvaniNotificationRegistration;
}

async function showMausamvaniNotification(title, options) {
  if (!("Notification" in window) || Notification.permission !== "granted") {
    throw new Error("Notification permission is not granted.");
  }
  const registration = await getMausamvaniNotificationRegistration();
  await registration.showNotification(title, options);
}

async function sendTestBrowserNotification() {
  const status = $("weather-notification-status");
  if (!("Notification" in window) || Notification.permission !== "granted" || !browserNotificationsEnabled) {
    if (status) status.textContent = "Enable browser notifications first, then send the test.";
    return;
  }

  if (status) status.textContent = "Sending test notification…";
  let timeoutId;
  try {
    const notificationRequest = showMausamvaniNotification("Mausamvani · Test notification", {
      body: "This notification was requested from the Mausamvani dashboard.",
      tag: `mausamvani-test-${Date.now()}`,
      data: { url: window.location.origin }
    });
    await Promise.race([
      notificationRequest,
      new Promise((_, reject) => {
        timeoutId = window.setTimeout(
          () => reject(new Error("Chrome did not confirm the notification request within 10 seconds. Check the Service Worker status and try again.")),
          10000
        );
      })
    ]);
    if (status) status.textContent = "Test notification request completed. Check the Windows notification centre.";
  } catch (error) {
    console.error("Could not display test notification:", error);
    if (status) status.textContent = `Notification failed: ${error.message || "Check Chrome notification settings."}`;
  } finally {
    if (timeoutId) window.clearTimeout(timeoutId);
  }
}

async function toggleBrowserNotifications() {
  if (!("Notification" in window)) {
    updateBrowserNotificationControl();
    return;
  }
  if (browserNotificationsEnabled && Notification.permission === "granted") {
    browserNotificationsEnabled = false;
    localStorage.setItem("mausamvani_browser_notifications", "disabled");
    updateBrowserNotificationControl();
    return;
  }
  let permission = Notification.permission;
  if (permission === "default") {
    try { permission = await Notification.requestPermission(); }
    catch (_) { permission = Notification.permission; }
  }
  if (permission === "granted") {
    browserNotificationsEnabled = true;
    localStorage.setItem("mausamvani_browser_notifications", "enabled");
    updateBrowserNotificationControl();
    if (activeWeather) refreshSelectedLocationAlerts(activeWeather);
  } else {
    browserNotificationsEnabled = false;
    localStorage.setItem("mausamvani_browser_notifications", "disabled");
    updateBrowserNotificationControl();
  }
}

function notifyForNewWeatherAlerts(payload, location) {
  if (!browserNotificationsEnabled || !("Notification" in window) || Notification.permission !== "granted") return;
  const alerts = Array.isArray(payload?.alerts) ? payload.alerts : [];
  const locationName = location?.name || payload?.location?.name || "Selected location";
  const storageKey = "mausamvani_notified_alerts_v1";
  let sent = {};
  try { sent = JSON.parse(localStorage.getItem(storageKey) || "{}") || {}; } catch (_) { sent = {}; }
  const now = Date.now();
  // Keep the browser's local de-duplication ledger bounded to the last 30 days.
  Object.keys(sent).forEach(key => { if (!sent[key] || now - sent[key] > 30 * 86400000) delete sent[key]; });
  alerts.forEach(alert => {
    const signature = `${locationName}|${alert.id || alert.type || "weather"}|${alert.starts_at || ""}|${alert.title || ""}`;
    if (sent[signature]) return;
    const severity = String(alert.severity || "moderate").toUpperCase();
    try {
      showMausamvaniNotification(`Mausamvani · ${severity} weather alert`, {
        body: `${locationName}: ${alert.title || "Weather alert"}. ${alert.detail || "Check the dashboard for details."}`,
        tag: `mausamvani-${signature}`,
        icon: "/static/favicon.ico",
        data: { url: window.location.origin }
      }).then(() => {
        sent[signature] = now;
        try { localStorage.setItem(storageKey, JSON.stringify(sent)); } catch (_) {}
      }).catch(error => console.warn("Could not display weather notification:", error));
    } catch (error) {
      console.warn("Could not queue browser notification:", error);
    }
  });
}


// QA-only simulation: sends a synthetic alert through the same notification
// pipeline as a real detected alert. It does not call the API or write to the DB.
function sendSimulatedWeatherAlert() {
  const status = $("weather-notification-status");
  if (!browserNotificationsEnabled || !("Notification" in window) || Notification.permission !== "granted") {
    if (status) status.textContent = "Enable browser notifications first, then simulate a weather alert.";
    return;
  }
  const locationName = activeWeather?.location?.name || "Bhopal";
  const simulatedAt = new Date().toISOString();
  const payload = {
    location: { name: locationName },
    alerts: [{
      id: "qa-simulated-heavy-rain",
      type: "rain",
      severity: "high",
      title: "SIMULATED · Heavy rainfall forecast",
      detail: "QA test only: simulated heavy rainfall alert. This is not a real weather warning.",
      starts_at: simulatedAt
    }]
  };
  notifyForNewWeatherAlerts(payload, { name: locationName });
  if (status) status.textContent = "Simulated weather alert requested. Check your Windows notification centre; this test does not change weather data or alert history.";
}


function setDateGreeting() {
  const hour = new Date().getHours();
  $("greeting").textContent = isHindi() ? "नमस्कार।" : hour < 12 ? "Good morning." : hour < 17 ? "Good afternoon." : "Good evening.";
  $("today-date").textContent = new Date().toLocaleDateString(isHindi() ? "hi-IN" : "en-IN", {
    weekday: "long", day: "numeric", month: "long", year: "numeric"
  });
}
function localHour(dateString) {
  const date = new Date(dateString);
  return Number.isNaN(date.getTime()) ? "--" : date.toLocaleTimeString(isHindi() ? "hi-IN" : "en-IN", {hour: "numeric"});
}
function dayName(date) {
  return new Date(date + "T12:00:00").toLocaleDateString(isHindi() ? "hi-IN" : "en-IN", {weekday: "short"});
}

let hourlyTimelineRows = [];

function updateTimelineSelection(index) {
  const row = hourlyTimelineRows[index];
  if (!row) return;
  const timeLabel = row.time ? new Date(row.time).toLocaleString(isHindi() ? "hi-IN" : "en-IN", {weekday:"short", hour:"numeric", minute:"2-digit"}) : tr("Selected hour", "चुना हुआ घंटा");
  $("timeline-hour-label").textContent = timeLabel;
  const details = $("timeline-details");
  details.replaceChildren();
  const summary = document.createElement("div");
  summary.className = "timeline-summary";
  const iconNode = document.createElement("span"); iconNode.className = "timeline-weather-icon"; iconNode.textContent = icon(row.code);
  const condition = document.createElement("b"); condition.textContent = label(row.code);
  const temperature = document.createElement("strong"); temperature.textContent = `${temp(row.temperature)}${unit()}`;
  summary.append(iconNode, condition, temperature);
  const metrics = document.createElement("div"); metrics.className = "timeline-metrics";
  [[tr("Rain chance", "बारिश की संभावना"), `${row.rainChance ?? 0}%`], [tr("Precipitation", "वर्षा"), `${Number(row.precipitation ?? 0).toFixed(1)} mm`]].forEach(([name, value]) => {
    const item = document.createElement("span"); item.textContent = `${name}: ${value}`; metrics.appendChild(item);
  });
  details.append(summary, metrics);
  $("hourly-slider").value = String(index);
  document.querySelectorAll(".hour-item").forEach((node, i) => {
    node.classList.toggle("selected-hour", i === index);
    node.setAttribute("aria-pressed", i === index ? "true" : "false");
  });
}

function renderHourly(hourly) {
  const el = $("hourly-list");
  el.replaceChildren();
  const times = hourly?.time || [];
  const now = activeWeather?.current?.time;
  let start = now ? times.findIndex(t => t >= now) : 0;
  if (start < 0) start = 0;
  hourlyTimelineRows = times.slice(start, start + 24).map((time, offset) => {
    const i = start + offset;
    return {time, code: hourly.weather_code?.[i] ?? 0, temperature: hourly.temperature_2m?.[i],
      rainChance: hourly.precipitation_probability?.[i], precipitation: hourly.precipitation?.[i]};
  });
  if (!hourlyTimelineRows.length) {
    el.innerHTML = '<div class="loading-line">Hourly forecast is not available.</div>';
    $("timeline-details").textContent = tr("Hourly forecast details are unavailable for this location.", "इस स्थान के लिए घंटेवार मौसम की जानकारी उपलब्ध नहीं है।");
    return;
  }
  hourlyTimelineRows.forEach((row, index) => {
    const item = document.createElement("button");
    item.type = "button"; item.className = "hour-item"; item.setAttribute("aria-label", `${localHour(row.time)}, ${temp(row.temperature)} degrees, ${label(row.code)}`);
    item.addEventListener("click", () => updateTimelineSelection(index));
    const time = document.createElement("span"); time.className = "hour-time"; time.textContent = index === 0 ? tr("Now", "अभी") : localHour(row.time);
    const weatherIcon = document.createElement("span"); weatherIcon.className = "hour-icon"; weatherIcon.textContent = icon(row.code);
    const temperature = document.createElement("b"); temperature.className = "hour-temp"; temperature.textContent = `${temp(row.temperature)}${unit()}`;
    const rain = document.createElement("small"); rain.textContent = `${row.rainChance ?? 0}% ${tr("rain", "बारिश")}`;
    item.append(time, weatherIcon, temperature, rain); el.appendChild(item);
  });
  $("hourly-slider").max = String(hourlyTimelineRows.length - 1);
  $("hourly-slider").value = "0";
  updateTimelineSelection(0);
}

$("hourly-slider")?.addEventListener("input", event => updateTimelineSelection(Number(event.target.value)));

function renderForecast(daily) {
  const el = $("forecast-list");
  el.replaceChildren();
  (daily?.time || []).slice(0, 7).forEach((date, i) => {
    const code = daily.weather_code?.[i] ?? 0;
    const node = document.createElement("div");
    node.className = "forecast-day";
    const day = document.createElement("div"); day.className = "day";
    day.textContent = i === 0 ? tr("Today", "आज") : dayName(date);
    const symbol = document.createElement("div"); symbol.className = "icon"; symbol.textContent = icon(code);
    const temps = document.createElement("b");
    temps.textContent = `${temp(daily.temperature_2m_max?.[i])}° `;
    const low = document.createElement("span"); low.className = "low-temp";
    low.textContent = `${temp(daily.temperature_2m_min?.[i])}°`;
    temps.appendChild(low);
    const condition = document.createElement("small"); condition.textContent = label(code);
    const rain = document.createElement("small");
    rain.textContent = `${tr("Rain", "बारिश")} ${daily.precipitation_probability_max?.[i] ?? 0}%`;
    node.append(day, symbol, temps, condition, rain);
    el.appendChild(node);
  });
}

function buildWeatherPopup(data) {
  const current = data.current || {};
  const location = data.location || {};
  const popup = document.createElement("div");
  popup.className = "map-weather-popup";

  const heading = document.createElement("strong");
  heading.textContent = [location.name, location.region, location.country].filter(Boolean).join(", ");
  popup.appendChild(heading);

  const condition = document.createElement("div");
  condition.className = "map-popup-condition";
  condition.textContent = `${icon(current.weather_code)} ${label(current.weather_code)}`;
  popup.appendChild(condition);

  const metrics = [
    [tr("Temperature", "तापमान"), `${temp(current.temperature_2m)}${unit()}`],
    [tr("Feels like", "महसूस होता है"), `${temp(current.apparent_temperature)}${unit()}`],
    [tr("Humidity", "नमी"), `${current.relative_humidity_2m ?? "--"}%`],
    [tr("Wind", "हवा"), `${Math.round(Number(current.wind_speed_10m ?? 0))} ${data.units?.wind_speed || "km/h"}`],
    [tr("Precipitation", "वर्षा"), `${current.precipitation ?? 0} ${data.units?.precipitation || "mm"}`],
    [tr("Cloud cover", "बादलों का आवरण"), current.cloud_cover == null ? "--" : `${current.cloud_cover}%`]
  ];
  const list = document.createElement("div");
  list.className = "map-popup-metrics";
  metrics.forEach(([name, value]) => {
    const row = document.createElement("div");
    const labelNode = document.createElement("span");
    labelNode.textContent = name;
    const valueNode = document.createElement("b");
    valueNode.textContent = value;
    row.append(labelNode, valueNode);
    list.appendChild(row);
  });
  popup.appendChild(list);

  const updated = document.createElement("small");
  updated.textContent = current.time ? `${tr("Updated", "अपडेट किया गया")} ${String(current.time).replace("T", " ")}` : tr("Latest available conditions", "उपलब्ध नवीनतम मौसम जानकारी");
  popup.appendChild(updated);
  return popup;
}

function renderPersonalizedSuggestions(data) {
  const current = data.current || {};
  const daily = data.daily || {};
  const hourly = data.hourly || {};
  const tempC = Number(current.temperature_2m);
  const feelsC = Number(current.apparent_temperature ?? tempC);
  const wind = Number(current.wind_speed_10m ?? 0);
  const humidity = Number(current.relative_humidity_2m ?? 0);
  const rainChance = Number(daily.precipitation_probability_max?.[0] ?? 0);
  const maxTemp = Number(daily.temperature_2m_max?.[0] ?? tempC);
  const nextHoursRain = (hourly.precipitation_probability || []).slice(0, 6).some(v => Number(v) >= 50);
  const cards = [];

  let clothing = tempC >= 32 ? "Choose light, breathable clothing and consider sun protection." :
    tempC >= 24 ? "Light, comfortable clothing should be suitable." :
    tempC >= 16 ? "A light layer may be useful, especially later in the day." :
    "Wear warm layers; add a jacket if you will be outdoors.";
  if (feelsC >= tempC + 3) clothing += " It may feel warmer than the air temperature.";
  if (feelsC <= tempC - 3) clothing += " It may feel cooler than the air temperature.";
  cards.push(["👕", "Clothing", clothing]);

  const rainAdvice = rainChance >= 60 || nextHoursRain ? "Carry an umbrella or raincoat; check the hourly forecast before leaving." :
    rainChance >= 30 ? "A shower is possible. Consider carrying a compact umbrella." :
    "Rain risk looks relatively low in the available forecast; check again before a long trip.";
  cards.push(["☂️", "Rain protection", rainAdvice]);

  const outdoor = (rainChance >= 70 || wind >= 40 || maxTemp >= 40) ?
    "Consider shorter or indoor plans during the more uncomfortable periods. Recheck conditions before heading out." :
    (rainChance >= 40 || wind >= 25 || maxTemp >= 35) ?
    "Outdoor plans may be manageable with precautions. Prefer cooler hours and check the hourly outlook." :
    "No major weather obstacle is indicated by the available readings. Normal outdoor plans look reasonable.";
  cards.push(["🌳", "Outdoor plans", outdoor]);

  const comfort = tempC >= 32 || feelsC >= 35 ? "Warm conditions: drink water regularly and take breaks in the shade." :
    humidity >= 80 ? "Humidity is high: take breaks if you feel uncomfortable and stay hydrated." :
    "Keep water handy and adjust activity to how you feel, especially during longer outings.";
  if (wind >= 40) cards.push(["💧", "Comfort & hydration", comfort + " Strong winds may also affect exposed areas."]);
  else cards.push(["💧", "Comfort & hydration", comfort]);

  const grid = $("personalized-grid");
  if (!grid) return;
  grid.replaceChildren();
  cards.forEach(([symbol, title, message]) => {
    const card = document.createElement("article"); card.className = "personalized-card";
    const iconNode = document.createElement("span"); iconNode.textContent = symbol;
    const heading = document.createElement("b"); heading.textContent = tr(title, ({"Clothing":"कपड़े", "Rain protection":"बारिश से बचाव", "Outdoor plans":"बाहरी गतिविधियां", "Comfort & hydration":"आराम और पानी"})[title] || title);
    const paragraph = document.createElement("p"); paragraph.textContent = translateDynamicWeatherText(message);
    card.append(iconNode, heading, paragraph); grid.appendChild(card);
  });
  $("personalized-location").textContent = data.location?.name ? `${tr("For", "के लिए")} ${data.location.name}` : tr("Based on selected location", "चुने गए स्थान पर आधारित");
  $("personalized-summary").textContent = isHindi() ? `सुझाव मौजूदा मौसम और आज के पूर्वानुमान पर आधारित हैं: अभी ${Math.round(tempC)}°C, अधिकतम ${Math.round(maxTemp)}°C और बारिश की अधिकतम संभावना ${Math.round(rainChance)}% है।` : `Suggestions use current conditions and today's forecast: ${Math.round(tempC)}°C now, up to ${Math.round(maxTemp)}°C, with ${Math.round(rainChance)}% maximum rain probability.`;
}

function renderWeather(data) {
  activeWeather = data;
  const c = data.current || {};
  const loc = data.location || {};
  const daily = data.daily || {};
  $("location-name").textContent = loc.name || "Selected location";
  $("location-meta").textContent = [loc.region, loc.country].filter(Boolean).join(" · ") ||
    (Number.isFinite(loc.latitude) ? `${loc.latitude.toFixed(2)}, ${loc.longitude.toFixed(2)}` : "");
  $("temperature").textContent = temp(c.temperature_2m);
  $("temperature-unit").textContent = unit();
  $("condition").textContent = label(c.weather_code);
  $("weather-icon").textContent = icon(c.weather_code);
  $("feels").textContent = `${tr("Feels like", "महसूस होता है")} ${temp(c.apparent_temperature)}${unit()}`;
  $("humidity").textContent = `${c.relative_humidity_2m ?? "--"}%`;
  $("wind").textContent = `${Math.round(c.wind_speed_10m ?? 0)} ${data.units?.wind_speed || "km/h"}`;
  $("precipitation").textContent = `${c.precipitation ?? 0} ${data.units?.precipitation || "mm"}`;
  $("today-high").textContent = `${temp(daily.temperature_2m_max?.[0])}°`;
  $("today-low").textContent = `${temp(daily.temperature_2m_min?.[0])}°`;
  $("rain-chance").textContent = `${daily.precipitation_probability_max?.[0] ?? 0}%`;
  $("outlook-title").textContent = label(daily.weather_code?.[0] ?? c.weather_code);
  $("outlook-icon").textContent = icon(daily.weather_code?.[0] ?? c.weather_code);
  $("outlook-text").textContent =
    isHindi() ? `आज तापमान ${temp(daily.temperature_2m_min?.[0])}° से ${temp(daily.temperature_2m_max?.[0])}° तक रहने की संभावना है। बारिश की संभावना ${daily.precipitation_probability_max?.[0] ?? 0}% तक हो सकती है।` : `Today's temperature is expected to range from ${temp(daily.temperature_2m_min?.[0])}° to ${temp(daily.temperature_2m_max?.[0])}°. Rain probability may reach ${daily.precipitation_probability_max?.[0] ?? 0}%.`;
  $("updated").textContent = c.time ? `${tr("Updated", "अपडेट किया गया")} ${String(c.time).replace("T", " ")} · ${loc.timezone || tr("local time", "स्थानीय समय")}` : tr("Latest available conditions", "उपलब्ध नवीनतम मौसम जानकारी");
  renderHourly(data.hourly || {});
  renderForecast(daily);
  renderPersonalizedSuggestions(data);

  if (map && Number.isFinite(Number(loc.latitude)) && Number.isFinite(Number(loc.longitude))) {
    const point = [Number(loc.latitude), Number(loc.longitude)];
    map.setView(point, 10);
    if (marker) marker.setLatLng(point);
    else marker = L.marker(point).addTo(map);
    marker.bindPopup(buildWeatherPopup(data), { maxWidth: 260 });
  }
}

async function loadWeather(query) {
  const requestId = ++weatherRequestId;
  showNotice("");
  $("condition").textContent = "Loading weather…";
  try {
    const response = await fetch(`/api/weather?${query}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Unable to load weather.");
    if (requestId !== weatherRequestId) return;
    renderWeather(data);
    refreshSelectedLocationAlerts(data, data.alert_summary || null);
    pendingAnalyticsCity = data.location?.name || "";
    if (analyticsLoaded) loadAnalytics("");
    if (notificationsLoaded) loadAlertHistory();
    return data;
  } catch (error) {
    if (requestId !== weatherRequestId) return null;
    showNotice(error.message || "Weather is temporarily unavailable.");
    $("condition").textContent = "Weather unavailable";
    return null;
  }
}

// Phase 6, Step 3: check alerts for the exact location currently selected in the dashboard.
function renderSelectedLocationAlerts(payload, location) {
  const container = $("selected-location-alerts");
  if (!container) return;
  container.replaceChildren();
  const alerts = payload.alerts || [];
  if (!alerts.length) {
    const empty = document.createElement("div");
    empty.className = "selected-alert-empty";
    empty.textContent = "✓ No threshold-based weather alerts for this location in the checked forecast.";
    container.appendChild(empty);
    return;
  }
  alerts.forEach(alert => {
    const card = document.createElement("article");
    card.className = `selected-alert-card severity-${alert.severity || "moderate"}`;
    const top = document.createElement("div"); top.className = "selected-alert-card-top";
    const title = document.createElement("b"); title.textContent = alert.title || "Weather alert";
    const severity = document.createElement("span"); severity.className = `selected-alert-severity ${alert.severity || "moderate"}`;
    severity.textContent = String(alert.severity || "info").toUpperCase();
    top.append(title, severity);
    const detail = document.createElement("p"); detail.textContent = alert.detail || "Check the forecast for more information.";
    const when = document.createElement("small"); when.textContent = alert.starts_at ? `Expected: ${alert.starts_at}` : "Current conditions";
    card.append(top, detail, when); container.appendChild(card);
  });
}

async function refreshSelectedLocationAlerts(weather = activeWeather, embeddedPayload = null) {
  const refreshButton = $("refresh-selected-alerts");
  const container = $("selected-location-alerts");
  if (!refreshButton || !container) return;
  const location = weather?.location;
  if (!location || !Number.isFinite(Number(location.latitude)) || !Number.isFinite(Number(location.longitude))) {
    $("selected-alerts-location").textContent = "Selected location alerts";
    $("selected-alerts-meta").textContent = "Load weather to check this location.";
    refreshButton.disabled = true;
    return;
  }

  const requestId = ++selectedAlertRequestId;
  if (selectedAlertController) selectedAlertController.abort();
  selectedAlertController = new AbortController();
  refreshButton.disabled = true;
  $("selected-alerts-location").textContent = `Alerts for ${location.name || "selected location"}`;
  $("selected-alerts-meta").textContent = "Checking the next 24 hours…";
  container.replaceChildren();
  const loading = document.createElement("p"); loading.className = "muted"; loading.textContent = "Checking forecast for this location…"; container.appendChild(loading);

  const params = new URLSearchParams({lat: String(location.latitude), lon: String(location.longitude)});
  try {
    let payload = embeddedPayload;
    if (!payload) {
      const response = await fetch(`/api/alerts?${params.toString()}`, {signal: selectedAlertController.signal});
      payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Unable to check alerts for this location.");
    }
    if (requestId !== selectedAlertRequestId) return;
    renderSelectedLocationAlerts(payload, location);
    notifyForNewWeatherAlerts(payload, location);
    const checked = payload.checked_at ? `Checked ${String(payload.checked_at).replace("T", " ")}` : "Latest forecast checked";
    $("selected-alerts-meta").textContent = `${payload.alert_count || 0} alert(s) · ${checked} · ${payload.forecast_hours_checked || 24}-hour outlook`;
    if (notificationsLoaded) await loadAlertHistory();
  } catch (error) {
    if (error.name === "AbortError" || requestId !== selectedAlertRequestId) return;
    container.replaceChildren();
    const message = document.createElement("p"); message.className = "selected-alert-error"; message.textContent = error.message || "Could not check location alerts."; container.appendChild(message);
    $("selected-alerts-meta").textContent = "Alert check unavailable.";
  } finally {
    if (requestId === selectedAlertRequestId) refreshButton.disabled = false;
  }
}

async function loadAlertHistory() {
  const list = $("alert-history-list");
  if (!list) return;
  const city = activeWeather?.location?.name || "";
  const params = new URLSearchParams({limit: "50"});
  if (city) params.set("city", city);
  list.replaceChildren();
  const loading = document.createElement("p"); loading.className = "muted"; loading.textContent = "Loading alert history…"; list.appendChild(loading);
  try {
    const response = await fetch(`/api/alert-history?${params.toString()}`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Unable to load alert history.");
    list.replaceChildren();
    const items = payload.items || [];
    $("alert-history-meta").textContent = `${payload.count || 0} saved detected alert(s)${city ? ` for ${city}` : " across all locations"}. Checks with zero alerts are not stored.`;
    if (!items.length) {
      const empty = document.createElement("p"); empty.className = "alert-history-empty";
      empty.textContent = city ? `No detected alerts have been recorded for ${city} yet.` : "No detected weather alerts have been recorded yet.";
      list.appendChild(empty); return;
    }
    items.forEach(item => {
      const card = document.createElement("article"); card.className = `alert-history-card severity-${item.severity || "moderate"}`;
      const top = document.createElement("div"); top.className = "alert-history-card-top";
      const title = document.createElement("b"); title.textContent = item.title || "Weather alert";
      const badge = document.createElement("span"); badge.className = `selected-alert-severity ${item.severity || "moderate"}`; badge.textContent = String(item.severity || "info").toUpperCase();
      top.append(title, badge);
      const place = document.createElement("small"); place.textContent = `${item.location_name} · ${item.alert_type}`;
      const detail = document.createElement("p"); detail.textContent = item.detail || "No additional details.";
      const time = document.createElement("small"); time.textContent = `Detected: ${formatSavedTime(item.detected_at)}${item.starts_at ? ` · Expected: ${item.starts_at}` : ""}`;
      card.append(top, place, detail, time); list.appendChild(card);
    });
  } catch (error) {
    list.replaceChildren(); const message = document.createElement("p"); message.className = "selected-alert-error"; message.textContent = error.message; list.appendChild(message);
  }
}

$("refresh-alert-history")?.addEventListener("click", () => { activateNotificationsSection(); loadAlertHistory(); });
$("clear-alert-history")?.addEventListener("click", async () => {
  const city = activeWeather?.location?.name || "";
  const query = city ? `?city=${encodeURIComponent(city)}` : "";
  if (!window.confirm(city ? `Clear saved alert history for ${city}?` : "Clear all saved alert history?")) return;
  const password = window.prompt("Enter the admin password to clear alert history:");
  if (!password) return;
  try {
    const response = await fetch(`/api/alert-history${query}`, {method: "DELETE", headers: {"X-Admin-Password": encodeURIComponent(password)}});
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Unable to clear alert history.");
    loadAlertHistory();
  } catch (error) {
    $("alert-history-meta").textContent = error.message;
  }
});

$("refresh-selected-alerts")?.addEventListener("click", () => refreshSelectedLocationAlerts(activeWeather));
$("weather-notification-toggle")?.addEventListener("click", toggleBrowserNotifications);
$("weather-notification-test")?.addEventListener("click", sendTestBrowserNotification);
$("weather-alert-simulation-test")?.addEventListener("click", sendSimulatedWeatherAlert);
updateBrowserNotificationControl();

// Phase 5, Step 5: download a fresh PDF report for the currently selected location.
$("export-weather-csv")?.addEventListener("click", () => {
  const city = activeWeather?.location?.name || "";
  window.location.href = `/api/analytics/export.csv${city ? `?city=${encodeURIComponent(city)}` : ""}`;
});

$("download-weather-report")?.addEventListener("click", () => {
  if (!activeWeather?.location) {
    showNotice("Load a city or select a map location before generating the PDF report.");
    return;
  }
  const location = activeWeather.location;
  const params = new URLSearchParams({
    lat: String(location.latitude),
    lon: String(location.longitude)
  });
  const button = $("download-weather-report");
  button.disabled = true;
  button.textContent = "Preparing PDF…";
  // Navigate directly so the browser handles the PDF attachment download.
  window.location.href = `/api/weather-report?${params.toString()}`;
  window.setTimeout(() => {
    button.disabled = false;
    button.textContent = "⬇ Download PDF report";
  }, 1800);
});

$("search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const city = $("city-input").value.trim();
  if (city) loadWeather(`city=${encodeURIComponent(city)}`);
});

// Phase 4, Step 1: search for a city from the map panel.
$("map-city-search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("map-city-search-input");
  const button = $("map-city-search-button");
  const status = $("map-city-search-status");
  const city = input.value.trim();
  if (!city) {
    status.textContent = "Enter a city name first.";
    input.focus();
    return;
  }
  button.disabled = true;
  status.textContent = `Searching for ${city}…`;
  const data = await loadWeather(`city=${encodeURIComponent(city)}`);
  button.disabled = false;
  if (!data || !data.location) {
    status.textContent = `Could not find weather for “${city}”. Try another spelling.`;
    return;
  }
  const location = data.location;
  status.textContent = `Showing ${location.name}${location.country ? `, ${location.country}` : ""}.`;
  $("city-input").value = location.name;
  if (map && marker) marker.openPopup();
});

$("locate-btn").addEventListener("click", () => {
  if (!navigator.geolocation) {
    showNotice("Location access is not supported by this browser.");
    return;
  }
  showNotice("Getting your location…");
  navigator.geolocation.getCurrentPosition(
    p => loadWeather(`lat=${p.coords.latitude}&lon=${p.coords.longitude}`),
    () => showNotice("Location permission was unavailable. Search for a city instead."),
    {timeout: 10000, maximumAge: 300000}
  );
});
$("unit-toggle").addEventListener("click", () => {
  celsius = !celsius;
  $("unit-toggle").innerHTML = celsius ? '°C <span>/ °F</span>' : '°F <span>/ °C</span>';
  if (activeWeather) renderWeather(activeWeather);
});


// Phase 8, Step 5 — defer analytics, history and chart library until the section is needed.
let analyticsLoaded = false;
let notificationsLoaded = false;
let pendingAnalyticsCity = "";
let chartLibraryPromise = null;

function ensureChartLibrary() {
  if (window.Chart) return Promise.resolve();
  if (!chartLibraryPromise) {
    chartLibraryPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://cdn.jsdelivr.net/npm/chart.js";
      script.onload = resolve;
      script.onerror = () => reject(new Error("Chart library could not be loaded."));
      document.head.appendChild(script);
    });
  }
  return chartLibraryPromise;
}

function activateAnalyticsSection() {
  if (!analyticsLoaded) {
    analyticsLoaded = true;
    loadAnalytics("");
    loadHistory();
  }
}

function activateNotificationsSection() {
  if (!notificationsLoaded) {
    notificationsLoaded = true;
    loadAlertHistory();
  }
}

if ("IntersectionObserver" in window) {
  const sectionLoader = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (!entry.isIntersecting) return;
      if (entry.target.id === "analytics") {
        activateAnalyticsSection();
        sectionLoader.unobserve(entry.target);
      } else if (entry.target.id === "weather-notifications") {
        activateNotificationsSection();
        sectionLoader.unobserve(entry.target);
      }
    });
  }, {rootMargin: "180px 0px"});
  const analyticsSection = $("analytics");
  const notificationsSection = $("weather-notifications");
  if (analyticsSection) sectionLoader.observe(analyticsSection);
  if (notificationsSection) sectionLoader.observe(notificationsSection);
} else {
  activateAnalyticsSection();
  activateNotificationsSection();
}

// Phase 2: analytics dashboard
let temperatureChart = null;
let precipitationChart = null;
let edaDistributionChart = null;
let edaCorrelationChart = null;
let edaCityChart = null;
let statisticsComparisonChart = null;
let mlModelComparisonChart = null;
let mlActualPredictedChart = null;
let tsModelMaeChart = null;
let tsActualPredictedChart = null;
let tsAccuracyRequestId = 0;
let mlRequestId = 0;
let edaRequestId = 0;
let statisticsRequestId = 0;
let latestEdaPayload = null;

function getSelectedAnalyticsCities() {
  return [...document.querySelectorAll('#analytics-city-filter input[type="checkbox"]:checked')].map(input => input.value);
}
function getAnalyticsScope() { return $("analytics-scope-filter")?.value || "all"; }
function formatSavedTime(value) {
  if (!value) return "Time unavailable";
  // The database stores UTC as "YYYY-MM-DD HH:MM:SS"; mark it so the browser converts to local time.
  const text = String(value);
  const date = new Date(/^\d{4}-\d\d-\d\d \d\d:\d\d(:\d\d)?$/.test(text) ? `${text.replace(" ", "T")}Z` : text);
  return Number.isNaN(date.getTime()) ? String(value) :
    date.toLocaleString([], {month:"short", day:"numeric", hour:"numeric", minute:"2-digit"});
}
function safeMetric(value, suffix = "") {
  return value === null || value === undefined || Number.isNaN(Number(value)) ? "--" : `${Number(value).toFixed(1)}${suffix}`;
}
function renderAnalytics(data) {
  const allRecords = Array.isArray(data.records) ? [...data.records].reverse() : [];
  const cityFilter = $("analytics-city-filter");
  const previousSelections = getSelectedAnalyticsCities();
  const cities = [...new Set(allRecords.map(r => r.location_name).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  // Keep the forecasting selector independent from the multi-city chart filter.
  const forecastCitySelect = $("forecast-city-select");
  if (forecastCitySelect) {
    const previousForecastCity = forecastCitySelect.value;
    const preferredCity = activeWeather?.location?.name || "";
    forecastCitySelect.replaceChildren();
    cities.forEach(city => {
      const option = document.createElement("option");
      option.value = city;
      option.textContent = city;
      forecastCitySelect.append(option);
    });
    if (cities.length) {
      forecastCitySelect.value = cities.includes(previousForecastCity) ? previousForecastCity :
        (cities.includes(preferredCity) ? preferredCity : cities[0]);
    } else {
      const option = document.createElement("option");
      option.value = ""; option.textContent = "No saved cities";
      forecastCitySelect.append(option);
    }
  }
  if (cityFilter) {
    cityFilter.replaceChildren();
    cities.forEach(city => {
      const label = document.createElement("label");
      label.className = "analytics-city-option";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.value = city;
      checkbox.checked = previousSelections.includes(city);
      const text = document.createElement("span");
      text.textContent = city;
      label.append(checkbox, text);
      cityFilter.append(label);
    });
  }
  const selectedCities = getSelectedAnalyticsCities();
  const records = selectedCities.length
    ? allRecords.filter(record => selectedCities.includes(record.location_name))
    : allRecords;

  const grouped = new Map();
  records.forEach((record, index) => {
    const city = record.location_name || "Unknown location";
    if (!grouped.has(city)) grouped.set(city, []);
    grouped.get(city).push({index, record});
  });
  // When the user selects cities, keep both chart legends limited to that
  // selection. With no selection, retain the complete automatic-city legend.
  // Never create synthetic values for cities without observations.
  const automaticCityNames = ["Bhopal", "Indore", "Jabalpur", "Delhi", "Mumbai", "Hyderabad", "Bengaluru", "Pune", "Chennai", "Kolkata"];
  const chartCityNames = selectedCities.length
    ? [...selectedCities]
    : getAnalyticsScope() === "automatic"
      ? automaticCityNames.filter(city => grouped.has(city))
      : [...grouped.keys()];
  const allCities = selectedCities.length !== 1;
  const displayCity = selectedCities.length === 1 ? selectedCities[0] : selectedCities.length ? `${selectedCities.length} selected cities` : "All saved cities";
  $("analytics-location").textContent = displayCity;
  const averageOf = key => {
    const values = records.map(record => Number(record[key])).filter(Number.isFinite);
    return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
  };
  const temperatureValues = records.map(record => Number(record.temperature)).filter(Number.isFinite);
  $("analytics-count").textContent = records.length;
  $("analytics-temp-avg").textContent = safeMetric(averageOf("temperature"), "°C");
  $("analytics-temp-range").textContent = `Min ${safeMetric(temperatureValues.length ? Math.min(...temperatureValues) : null, "°")} · Max ${safeMetric(temperatureValues.length ? Math.max(...temperatureValues) : null, "°")}`;
  $("analytics-humidity").textContent = safeMetric(averageOf("humidity"), "%");
  $("analytics-wind").textContent = safeMetric(averageOf("wind_speed"), " km/h");

  const labels = records.map((r, i) => r.saved_at ? formatSavedTime(r.saved_at) : `Reading ${i + 1}`);
  const palette = ["#416de8", "#159b83", "#d97706", "#8b5cf6", "#dc5277", "#0891b2", "#64748b", "#65a30d", "#c2410c", "#0f766e"];
  const citySeries = chartCityNames.map(city => [city, grouped.get(city) || []]);
  const temperatureDatasets = citySeries.map(([city, entries], i) => {
    const values = Array(records.length).fill(null);
    entries.forEach(({index, record}) => { values[index] = record.temperature == null ? null : Number(record.temperature); });
    return {label: city, data: values, borderColor: palette[i % palette.length], backgroundColor: palette[i % palette.length] + "22", tension: .3, spanGaps: true, pointRadius: allCities ? 2 : 3};
  });
  const precipitationDatasets = citySeries.map(([city, entries], i) => {
    const values = Array(records.length).fill(null);
    entries.forEach(({index, record}) => {
      const value = record.precipitation;
      values[index] = value == null || value === "" || !Number.isFinite(Number(value)) ? null : Number(value);
    });
    return {
      label: city,
      data: values,
      borderColor: palette[i % palette.length],
      backgroundColor: palette[i % palette.length] + "22",
      pointBackgroundColor: palette[i % palette.length],
      pointBorderColor: palette[i % palette.length],
      // Use a different marker and dash pattern for each city. Zero-rainfall
      // markers are shown sparsely when a city has many readings, but every
      // reading remains available in the tooltip. Cities with few readings
      // keep all their markers so they are not invisible.
      pointStyle: ["circle", "rectRot", "triangle", "rect", "cross", "star", "dash", "line"][i % 8],
      borderDash: [[], [7, 4], [3, 3], [10, 3, 2, 3], [2, 2], [8, 2]][i % 6],
      pointRadius: context => {
        const value = context.raw;
        if (value == null) return 0;
        if (Number(value) > 0) return 4;
        const cityData = context.dataset.data;
        const totalCityReadings = cityData.filter(item => item !== null && item !== undefined).length;
        if (totalCityReadings <= 8) return 3;
        const readingNumber = cityData.slice(0, context.dataIndex + 1)
          .filter(item => item !== null && item !== undefined).length;
        return readingNumber % 10 === 1 ? 2 : 0;
      },
      pointHoverRadius: 6,
      pointHitRadius: 8,
      borderWidth: 2,
      tension: 0,
      // Each city's observations are interleaved with other cities in the
      // shared timeline; bridge those null slots to connect that city's own
      // real readings without inventing additional observations.
      spanGaps: true
    };
  });
  const precipitationValues = records
    .map(record => record.precipitation)
    .filter(value => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value)))
    .map(Number);
  const positivePrecipitationCount = precipitationValues.filter(value => value > 0).length;
  const zeroPrecipitationCount = precipitationValues.filter(value => value === 0).length;
  const precipitationNote = $("precipitation-note");
  if (precipitationNote) {
    precipitationNote.textContent = precipitationValues.length === 0
      ? "No precipitation values are available for the selected cities."
      : positivePrecipitationCount === 0
        ? `All ${zeroPrecipitationCount} available readings are 0 mm. City lines overlap at the baseline where values are identical; distinct dash patterns and sparse markers identify each city. No rainfall has been added or estimated.`
        : `${positivePrecipitationCount} of ${precipitationValues.length} readings show precipitation above 0 mm. Identical zero values overlap at the baseline; city-specific dash patterns and markers distinguish the series.`;
  }
  if (window.Chart) {
    const commonOptions = {responsive:true, maintainAspectRatio:false, interaction:{mode:"nearest", intersect:false}, plugins:{legend:{display:true, position:"bottom", labels:{usePointStyle:true, pointStyle:"circle", boxWidth:9, boxHeight:9, padding:16, color:"#c9dced", font:{size:11, weight:"600"}}}}, scales:{x:{ticks:{maxRotation:0,autoSkip:true,maxTicksLimit:8}}}};
    if (!temperatureChart) {
      temperatureChart = new Chart($("temperature-chart"), {type:"line", data:{labels, datasets:temperatureDatasets}, options:{...commonOptions, scales:{...commonOptions.scales, y:{title:{display:true,text:"°C"}}}}});
    } else {
      temperatureChart.data.labels = labels;
      temperatureChart.data.datasets = temperatureDatasets;
      temperatureChart.options.plugins.legend.display = temperatureDatasets.length > 0;
      temperatureChart.options.plugins.legend.labels = {usePointStyle:true, pointStyle:"circle", boxWidth:9, boxHeight:9, padding:16, color:"#c9dced", font:{size:11, weight:"600"}};
      temperatureChart.update("none");
    }
    if (!precipitationChart) {
      precipitationChart = new Chart($("precipitation-chart"), {type:"line", data:{labels, datasets:precipitationDatasets}, options:{...commonOptions, interaction:{mode:"nearest",intersect:false}, scales:{...commonOptions.scales, y:{beginAtZero:true,suggestedMax:1,title:{display:true,text:"Precipitation · mm"}}}, plugins:{...commonOptions.plugins, tooltip:{callbacks:{label:context => `${context.dataset.label}: ${context.parsed.y == null ? "No reading" : `${context.parsed.y} mm`}`}}}}});
    } else {
      precipitationChart.data.labels = labels;
      precipitationChart.data.datasets = precipitationDatasets;
      // Chart.js retains per-dataset hidden state when datasets are replaced.
      // Reset visibility so refreshed precipitation series are not all struck through.
      precipitationDatasets.forEach((_, index) => precipitationChart.setDatasetVisibility(index, true));
      precipitationChart.options.plugins.legend.display = precipitationDatasets.length > 0;
      precipitationChart.options.plugins.legend.labels = {usePointStyle:true, pointStyle:"circle", boxWidth:9, boxHeight:9, padding:16, color:"#c9dced", font:{size:11, weight:"600"}};
      precipitationChart.update("none");
    }
  }
  $("analytics-note").textContent = records.length < 2
    ? "Too few saved observations are available to show a meaningful trend. Search cities at different times to build a comparison. These are saved snapshots, not continuous monitoring or official historical climate records."
    : `${records.length} saved weather snapshots across ${cities.length} ${cities.length === 1 ? "city" : "cities"}. Each city has its own chart series. Readings are captured when Mausamvani searches are made; they are not continuous monitoring or official historical climate records.`;
}

function renderMLDashboard(payload, city) {
  $("ml-dashboard-city").textContent = city || payload.city || "Selected city";
  if (payload.status !== "ok") {
    $("ml-dashboard-note").textContent = payload.message || "Not enough saved observations to evaluate the models yet.";
    $("ml-best-model").textContent = "Not available";
    $("ml-mae").textContent = "--"; $("ml-rmse").textContent = "--"; $("ml-r2").textContent = "--";
    $("ml-training-summary").textContent = `Usable observations: ${payload.usable_observations ?? 0}. Minimum required: ${payload.minimum_required ?? 33}.`;
    if (mlModelComparisonChart) { mlModelComparisonChart.data.labels = []; mlModelComparisonChart.data.datasets[0].data = []; mlModelComparisonChart.update("none"); }
    if (mlActualPredictedChart) { mlActualPredictedChart.data.labels = []; mlActualPredictedChart.data.datasets.forEach(ds => ds.data = []); mlActualPredictedChart.update("none"); }
    return;
  }
  const evaluation = payload.evaluation || {};
  const training = payload.training || {};
  $("ml-best-model").textContent = payload.model || "--";
  $("ml-mae").textContent = evaluation.mae_celsius == null ? "--" : `${Number(evaluation.mae_celsius).toFixed(3)} °C`;
  $("ml-rmse").textContent = evaluation.rmse_celsius == null ? "--" : `${Number(evaluation.rmse_celsius).toFixed(3)} °C`;
  $("ml-r2").textContent = evaluation.r2 == null ? "N/A" : Number(evaluation.r2).toFixed(3);
  $("ml-training-summary").textContent = `Observations: ${training.usable_observations ?? 0} · Supervised samples: ${training.supervised_samples ?? 0} · Train: ${training.training_samples ?? 0} · Validation: ${training.validation_samples ?? 0} · Test: ${training.test_samples ?? 0}`;
  $("ml-dashboard-note").textContent = `Selected ${payload.model} using the lowest validation MAE for ${city || payload.city || "the selected city"}. Prediction: ${payload.prediction_celsius ?? "--"} °C for the next saved-observation step.`;

  const comparisons = payload.validation_comparison || [];
  const comparisonData = {labels:comparisons.map(item => item.model),datasets:[{label:"Validation MAE (°C)",data:comparisons.map(item => Number(item.mae_celsius)),backgroundColor:comparisons.map(item => item.model === payload.model ? "#159b83cc" : "#416de8aa"),borderRadius:5}]};
  const comparisonOptions = {indexAxis:"y",responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{beginAtZero:true,title:{display:true,text:"Lower is better · °C"}},y:{ticks:{autoSkip:false}}}};
  if (!mlModelComparisonChart) mlModelComparisonChart = new Chart($("ml-model-comparison-chart"),{type:"bar",data:comparisonData,options:comparisonOptions});
  else {mlModelComparisonChart.data=comparisonData;mlModelComparisonChart.update("none");}

  const points = payload.actual_vs_predicted || [];
  const actualData = {labels:points.map(item => `Test ${item.sample}`),datasets:[
    {label:"Actual temperature",data:points.map(item => Number(item.actual_celsius)),borderColor:"#159b83",backgroundColor:"#159b83",tension:.2,pointRadius:3},
    {label:"Predicted temperature",data:points.map(item => Number(item.predicted_celsius)),borderColor:"#416de8",backgroundColor:"#416de8",borderDash:[5,4],tension:.2,pointRadius:3}
  ]};
  const actualOptions = {responsive:true,maintainAspectRatio:false,interaction:{mode:"index",intersect:false},plugins:{legend:{position:"bottom"}},scales:{y:{title:{display:true,text:"Temperature · °C"}}}};
  if (!mlActualPredictedChart) mlActualPredictedChart = new Chart($("ml-actual-predicted-chart"),{type:"line",data:actualData,options:actualOptions});
  else {mlActualPredictedChart.data=actualData;mlActualPredictedChart.update("none");}
}

async function loadMLDashboard(city = "") {
  const requestId = ++mlRequestId;
  const targetCity = (city || activeWeather?.location?.name || "").trim();
  if (!targetCity) {
    $("ml-dashboard-note").textContent = "Load a city first to evaluate its saved observations.";
    $("ml-dashboard-city").textContent = "No city selected";
    return;
  }
  try {
    await ensureChartLibrary();
    const response = await fetch(`/api/ml-predictions?city=${encodeURIComponent(targetCity)}&limit=500`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "ML performance data unavailable.");
    if (requestId !== mlRequestId) return;
    renderMLDashboard(payload, targetCity);
  } catch (error) {
    if (requestId === mlRequestId) $("ml-dashboard-note").textContent = error.message || "ML performance data could not be loaded.";
  }
}

function renderTimeSeriesAccuracy(payload, city) {
  $("ts-accuracy-city").textContent = city || payload.city || "Selected city";
  if (payload.status !== "ok") {
    $("ts-accuracy-note").textContent = payload.message || "Not enough timestamped observations to compare forecasting models.";
    $("ts-best-model").textContent = "Not available";
    $("ts-best-mae").textContent = "--"; $("ts-test-count").textContent = "--"; $("ts-training-count").textContent = "--";
    $("ts-model-metrics-table").textContent = `Usable observations: ${payload.usable_observations ?? 0}.`;
    const reliability = payload.reliability || {};
    if ($("ts-reliability-level")) { $("ts-reliability-level").textContent = reliability.level || "Insufficient data"; $("ts-reliability-level").className = "ts-reliability-badge is-limited"; }
    if ($("ts-reliability-explanation")) $("ts-reliability-explanation").textContent = reliability.explanation || "More timestamped observations are required.";
    if ($("ts-reliability-warnings")) { const list=$("ts-reliability-warnings"); list.replaceChildren(); (reliability.warnings || ["Collect more timestamped observations."]).forEach(item=>{const li=document.createElement("li");li.textContent=String(item);list.appendChild(li);}); }
    if ($("ts-reliability-recommendations")) { const list=$("ts-reliability-recommendations"); list.replaceChildren(); (reliability.recommendations || ["Collect more observations at regular intervals."]).forEach(item=>{const li=document.createElement("li");li.textContent=String(item);list.appendChild(li);}); }

    // Do not leave another city's charts visible when this city has insufficient data.
    if (tsModelMaeChart) {
      tsModelMaeChart.data = {labels:[], datasets:[{label:"MAE (°C) · lower is better", data:[]}]};
      tsModelMaeChart.update("none");
    }
    if (tsActualPredictedChart) {
      tsActualPredictedChart.data = {labels:[], datasets:[
        {label:"Actual", data:[]},
        {label:"Persistence baseline", data:[]},
        {label:"Moving average (3)", data:[]},
        {label:"Linear regression", data:[]}
      ]};
      tsActualPredictedChart.update("none");
    }
    return;
  }
  const reliability = payload.reliability || {};
  const level = $("ts-reliability-level");
  if (level) {
    level.textContent = reliability.level || "Not available";
    level.className = "ts-reliability-badge" + (String(reliability.level || "").toLowerCase().includes("promising") ? " is-promising" : " is-limited");
  }
  const explanation = $("ts-reliability-explanation");
  if (explanation) explanation.textContent = reliability.explanation || "Reliability assessment is unavailable.";
  const warnings = $("ts-reliability-warnings");
  if (warnings) { warnings.replaceChildren(); (reliability.warnings?.length ? reliability.warnings : ["No major data-quality warnings were detected by these checks."]).forEach(item => { const li=document.createElement("li"); li.textContent=String(item); warnings.appendChild(li); }); }
  const recommendations = $("ts-reliability-recommendations");
  if (recommendations) { recommendations.replaceChildren(); (reliability.recommendations?.length ? reliability.recommendations : ["Continue monitoring performance as new observations arrive."]).forEach(item => { const li=document.createElement("li"); li.textContent=String(item); recommendations.appendChild(li); }); }
  const models = payload.model_comparison || [];
  const best = models.find(item => item.model === payload.best_model_by_mae);
  $("ts-best-model").textContent = payload.best_model_by_mae || "--";
  $("ts-best-mae").textContent = best ? `${Number(best.mae_celsius).toFixed(3)} °C` : "--";
  $("ts-test-count").textContent = String(payload.test_samples ?? 0);
  $("ts-training-count").textContent = String(payload.training_observations ?? 0);
  $("ts-accuracy-note").textContent = `${payload.method || "Chronological evaluation"} · ${payload.usable_observations ?? 0} usable observations for ${city || payload.city || "this city"}.`;
  const labels = models.map(item => item.model);
  const values = models.map(item => Number(item.mae_celsius));
  const maeData = {labels, datasets:[{label:"MAE (°C) · lower is better",data:values,backgroundColor:models.map(item => item.model === payload.best_model_by_mae ? "#159b83cc" : "#416de8aa"),borderRadius:5}]};
  const maeOptions = {indexAxis:"y",responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{beginAtZero:true,title:{display:true,text:"Mean absolute error · °C"}},y:{ticks:{autoSkip:false}}}};
  if (!tsModelMaeChart) tsModelMaeChart = new Chart($("ts-model-mae-chart"),{type:"bar",data:maeData,options:maeOptions});
  else {tsModelMaeChart.data=maeData;tsModelMaeChart.update("none");}
  const points = payload.actual_vs_predicted || [];
  const series = [
    {key:"actual_celsius",label:"Actual",color:"#159b83",dash:[]},
    {key:"PersistenceBaseline",label:"Persistence baseline",color:"#416de8",dash:[5,4]},
    {key:"MovingAverage3",label:"Moving average (3)",color:"#d97706",dash:[3,3]},
    {key:"LinearRegressionAutoregression",label:"Linear regression",color:"#8b5cf6",dash:[8,3]}
  ];
  const lineData = {labels:points.map(item => String(item.timestamp || "").replace("T"," ")),datasets:series.map(item=>({label:item.label,data:points.map(row=>row[item.key] == null ? null : Number(row[item.key])),borderColor:item.color,backgroundColor:item.color,borderDash:item.dash,tension:.15,pointRadius:3,spanGaps:false}))};
  const lineOptions = {responsive:true,maintainAspectRatio:false,interaction:{mode:"index",intersect:false},plugins:{legend:{position:"bottom"}},scales:{x:{ticks:{maxRotation:35,autoSkip:true}},y:{title:{display:true,text:"Temperature · °C"}}}};
  if (!tsActualPredictedChart) tsActualPredictedChart = new Chart($("ts-actual-predicted-chart"),{type:"line",data:lineData,options:lineOptions});
  else {tsActualPredictedChart.data=lineData;tsActualPredictedChart.update("none");}
  // Render API-provided model names and limitations as text, never as HTML.
  const metricsContainer = $("ts-model-metrics-table");
  metricsContainer.replaceChildren();
  const metricsHeading = document.createElement("b");
  metricsHeading.textContent = "Model evaluation metrics";
  metricsContainer.appendChild(metricsHeading);
  metricsContainer.appendChild(document.createElement("br"));
  if (models.length) {
    models.forEach((item, index) => {
      const metricLine = document.createElement("span");
      const mae = Number(item.mae_celsius);
      const rmse = Number(item.rmse_celsius);
      const r2 = item.r2 == null ? "N/A" : Number(item.r2).toFixed(3);
      metricLine.textContent = `${String(item.model ?? "Unknown model")}: MAE ${Number.isFinite(mae) ? mae.toFixed(3) : "N/A"}°C · RMSE ${Number.isFinite(rmse) ? rmse.toFixed(3) : "N/A"}°C · R² ${r2} · n=${String(item.test_samples ?? "N/A")}`;
      metricsContainer.appendChild(metricLine);
      if (index < models.length - 1) metricsContainer.appendChild(document.createElement("br"));
    });
  } else {
    metricsContainer.appendChild(document.createTextNode("No model metrics available."));
  }
  metricsContainer.appendChild(document.createElement("br"));
  const limitations = document.createElement("span");
  limitations.className = "muted";
  limitations.textContent = Array.isArray(payload.limitations)
    ? payload.limitations.map(item => String(item ?? "")).filter(Boolean).join(" ")
    : "";
  metricsContainer.appendChild(limitations);
}

function renderTimeSeriesForecast(payload, city) {
  $("ts-forecast-city").textContent = city;
  const grid = $("ts-forecast-grid");
  const summary = $("ts-forecast-summary");
  const quality = $("ts-forecast-quality");
  if (!payload || payload.status !== "ok") {
    summary.textContent = payload?.message || "A forecast is not available for this city yet.";
    grid.textContent = `At least ${payload?.minimum_required || 15} usable timestamped observations are required.`;
    quality.textContent = "Collect more real weather snapshots; missing readings are not invented or filled in.";
    return;
  }
  const latest = payload.latest_observation || {};
  const schedule = payload.forecast_schedule || {};
  summary.textContent = `Latest saved reading: ${latest.temperature_celsius ?? "--"}°C at ${latest.timestamp || "unknown time"}. Estimated interval: ${schedule.interval_minutes ?? "--"} minutes. ${payload.method || ""}`;
  const rows = Array.isArray(payload.forecast) ? payload.forecast : [];
  grid.replaceChildren();
  if (!rows.length) {
    grid.textContent = "No future forecast steps were returned.";
  } else {
    rows.forEach(item => {
      const card = document.createElement("article");
      card.className = "ts-forecast-step";
      const label = document.createElement("span");
      label.textContent = `STEP ${item.step}`;
      const value = document.createElement("strong");
      value.textContent = `${Number(item.temperature_celsius).toFixed(1)}°C`;
      const time = document.createElement("small");
      time.textContent = String(item.timestamp || "").replace("T", " ");
      card.append(label, value, time);
      grid.appendChild(card);
    });
  }
  const warnings = payload.data_quality?.warnings || [];
  quality.textContent = warnings.length ? warnings.join(" ") : "No major timestamp-quality warnings were reported for this dataset.";
}

async function loadTimeSeriesAccuracy(city = "") {
  const requestId = ++tsAccuracyRequestId;
  const targetCity = (city || activeWeather?.location?.name || "").trim();
  if (!targetCity) { $("ts-accuracy-note").textContent = "Load a city first to compare forecasting models."; return; }
  try {
    await ensureChartLibrary();
    const encodedCity = encodeURIComponent(targetCity);
    const [comparisonResponse, forecastResponse] = await Promise.all([
      fetch(`/api/time-series-model-comparison?city=${encodedCity}`),
      fetch(`/api/time-series-forecast?city=${encodedCity}&steps=6`)
    ]);
    const [comparisonPayload, forecastPayload] = await Promise.all([comparisonResponse.json(), forecastResponse.json()]);
    if (!comparisonResponse.ok) throw new Error(comparisonPayload.error || "Time-series model comparison unavailable.");
    if (requestId !== tsAccuracyRequestId) return;
    renderTimeSeriesAccuracy(comparisonPayload, targetCity);
    renderTimeSeriesForecast(forecastPayload, targetCity);
  } catch (error) {
    if (requestId === tsAccuracyRequestId) $("ts-accuracy-note").textContent = error.message || "Forecasting data could not be loaded.";
  }
}

async function loadAnalytics(city = "") {
  try {
    await ensureChartLibrary();
    const response = await fetch(`/api/analytics?city=${encodeURIComponent(city)}&scope=${encodeURIComponent(getAnalyticsScope())}&limit=10000`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Analytics unavailable");
    renderAnalytics(data);
    loadEda(city);
    loadStatistics(city);
    loadStatistics(city);
    loadMLDashboard(city);
    loadTimeSeriesAccuracy(city);
  } catch (error) { $("analytics-note").textContent = error.message || "Analytics could not be loaded."; }
}

const edaVariableLabels = {
  temperature: "Temperature (°C)", humidity: "Humidity (%)",
  wind_speed: "Wind speed (km/h)", precipitation: "Precipitation (mm)", feels_like: "Feels like (°C)"
};
function renderEda(payload) {
  latestEdaPayload = payload;
  const variable = $("eda-variable-filter")?.value || "temperature";
  const distribution = payload.distributions?.[variable];
  const bins = distribution?.bins || [];
  const distributionLabels = bins.map(bin => `${Number(bin.from).toFixed(1)}–${Number(bin.to).toFixed(1)}`);
  const distributionValues = bins.map(bin => Number(bin.count || 0));
  $("eda-distribution-title").textContent = `${edaVariableLabels[variable] || variable} distribution`;
  const distributionData = {labels:distributionLabels, datasets:[{label:"Saved observations",data:distributionValues,backgroundColor:"#416de8bb",borderRadius:5}]};
  const baseOptions = {responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{ticks:{maxRotation:0,autoSkip:true}},y:{beginAtZero:true,ticks:{precision:0}}}};
  if (!edaDistributionChart) edaDistributionChart = new Chart($("eda-distribution-chart"),{type:"bar",data:distributionData,options:baseOptions});
  else {edaDistributionChart.data=distributionData;edaDistributionChart.update("none");}

  const row = payload.correlation_matrix?.[variable] || {};
  const correlations = Object.entries(row).filter(([key,value])=>key!==variable && value!==null && Number.isFinite(Number(value))).sort((a,b)=>Math.abs(Number(b[1]))-Math.abs(Number(a[1])));
  $("eda-correlation-title").textContent = `Relationships with ${edaVariableLabels[variable] || variable}`;
  const correlationData = {labels:correlations.map(([key])=>edaVariableLabels[key]||key),datasets:[{label:"Pearson correlation",data:correlations.map(([,value])=>Number(value)),backgroundColor:"#159b83bb",borderRadius:5}]};
  const correlationOptions = {responsive:true,maintainAspectRatio:false,indexAxis:"y",plugins:{legend:{display:false}},scales:{x:{min:-1,max:1,title:{display:true,text:"-1 to +1"}},y:{ticks:{autoSkip:false}}}};
  if (!edaCorrelationChart) edaCorrelationChart = new Chart($("eda-correlation-chart"),{type:"bar",data:correlationData,options:correlationOptions});
  else {edaCorrelationChart.data=correlationData;edaCorrelationChart.update("none");}

  const cities = (payload.city_comparison||[]).filter(item=>item.temperature_average!==null && item.temperature_average!==undefined);
  const cityData = {labels:cities.map(item=>item.city),datasets:[{label:"Average temperature (°C)",data:cities.map(item=>Number(item.temperature_average)),backgroundColor:"#d97706bb",borderRadius:5}]};
  const cityOptions = {...baseOptions,scales:{...baseOptions.scales,y:{...baseOptions.scales.y,title:{display:true,text:"°C"}}}};
  if (!edaCityChart) edaCityChart = new Chart($("eda-city-chart"),{type:"bar",data:cityData,options:cityOptions});
  else {edaCityChart.data=cityData;edaCityChart.update("none");}

  const count = Number(payload.record_count || 0);
  $("eda-note").textContent = count ? `Analysed ${count} saved observations using Pandas and NumPy. ${payload.insights_note || ""}` : "No saved observations are available for EDA yet.";
  if (!bins.length) $("eda-note").textContent += ` No ${variable.replaceAll("_"," ")} distribution values are available.`;
}
async function loadEda(city = "") {
  const requestId = ++edaRequestId;
  try {
    const response = await fetch(`/api/eda?city=${encodeURIComponent(city)}&scope=${encodeURIComponent(getAnalyticsScope())}&limit=10000`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "EDA data unavailable");
    if (requestId !== edaRequestId) return;
    renderEda(payload);
  } catch (error) {
    if (requestId === edaRequestId) $("eda-note").textContent = error.message || "EDA could not be loaded.";
  }
}
const edaVariableFilter = $("eda-variable-filter");
if (edaVariableFilter) edaVariableFilter.addEventListener("change", () => { if (latestEdaPayload) renderEda(latestEdaPayload); loadStatistics((getSelectedAnalyticsCities().length === 1 ? getSelectedAnalyticsCities()[0] : "")); });

const statisticsVariableLabels = {
  temperature: "Temperature (°C)", feels_like: "Feels like (°C)", humidity: "Humidity (%)",
  wind_speed: "Wind speed (km/h)", precipitation: "Precipitation (mm)"
};
function renderStatistics(payload, city = "") {
  const variable = $("eda-variable-filter")?.value || "temperature";
  const item = payload.statistics?.[variable] || {};
  const suffix = variable === "temperature" || variable === "feels_like" ? " °C" : variable === "humidity" ? " %" : variable === "wind_speed" ? " km/h" : " mm";
  const fmt = value => value === null || value === undefined || !Number.isFinite(Number(value)) ? "--" : `${Number(value).toFixed(2)}${suffix}`;
  const cityLabel = String(city || "").trim();
  $("statistics-count").textContent = `${Number(payload.record_count || 0)} saved observations${cityLabel ? ` · ${cityLabel}` : " · All locations"}`;
  $("statistics-chart-title").textContent = `${statisticsVariableLabels[variable] || variable}: mean vs median`;
  $("stat-mean").textContent = fmt(item.mean);
  $("stat-median").textContent = fmt(item.median);
  $("stat-mode").textContent = Array.isArray(item.mode) && item.mode.length ? item.mode.map(v => Number(v).toFixed(2)).join(", ") + suffix : "No unique mode";
  $("stat-std").textContent = fmt(item.standard_deviation);
  $("stat-variance").textContent = item.variance === null || item.variance === undefined ? "--" : Number(item.variance).toFixed(2);
  $("stat-outliers").textContent = String(item.outlier_count ?? 0);
  $("stat-min").textContent = fmt(item.minimum); $("stat-q1").textContent = fmt(item.q1);
  $("stat-q3").textContent = fmt(item.q3); $("stat-p90").textContent = fmt(item.percentile_90);
  $("stat-max").textContent = fmt(item.maximum); $("stat-iqr").textContent = fmt(item.iqr);
  const comparisonValues = [item.mean, item.median].map(value => value == null ? null : Number(value));
  const validComparisonValues = comparisonValues.filter(value => Number.isFinite(value));
  // Give close mean/median values a visible range instead of letting Chart.js
  // collapse the Y axis when both values are equal or nearly equal.
  const comparisonMin = validComparisonValues.length ? Math.min(...validComparisonValues) : 0;
  const comparisonMax = validComparisonValues.length ? Math.max(...validComparisonValues) : 1;
  const comparisonSpan = comparisonMax - comparisonMin;
  const comparisonPadding = comparisonSpan > 0
    ? Math.max(comparisonSpan * 0.25, Math.abs(comparisonMin) * 0.005, 0.01)
    : Math.max(Math.abs(comparisonMin) * 0.02, 0.5);
  const comparisonData = {labels:["Mean", "Median"],datasets:[{label:statisticsVariableLabels[variable] || variable,data:comparisonValues,backgroundColor:["#416de8bb","#159b83bb"],borderRadius:6,minBarLength:2}]};
  const chartOptions = {responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{beginAtZero:false,min:validComparisonValues.length ? comparisonMin - comparisonPadding : 0,max:validComparisonValues.length ? comparisonMax + comparisonPadding : 1}}};
  if (!statisticsComparisonChart) statisticsComparisonChart = new Chart($("statistics-comparison-chart"),{type:"bar",data:comparisonData,options:chartOptions});
  else {statisticsComparisonChart.data=comparisonData;statisticsComparisonChart.options=chartOptions;statisticsComparisonChart.update("none");}
  const rows = (payload.outliers || []).slice(0, 100);
  $("statistics-outlier-total").textContent = `${rows.length}${payload.outlier_limit && rows.length >= payload.outlier_limit ? "+" : ""} detected (max 100 shown)`;
  const escape = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  $("statistics-outlier-rows").innerHTML = rows.length ? rows.map(row => `<tr><td>${escape(statisticsVariableLabels[row.variable] || row.variable)}</td><td>${escape(row.value)}</td><td>${escape(row.city)}</td><td>${escape(row.observed_at || "—")}</td><td>${escape(row.method || "IQR")}</td></tr>`).join("") : '<tr><td colspan="5">No statistical outliers found in these observations.</td></tr>';
  $("statistics-note").textContent = payload.record_count ? `Showing ${statisticsVariableLabels[variable] || variable} statistics from ${payload.record_count} saved observations. Outliers are identified using the IQR method.` : "No saved observations are available for statistical analysis.";
}
const outlierToggleButton = $("toggle-statistical-outliers");
const outlierTableWrap = $("statistics-outlier-table-wrap");
if (outlierToggleButton && outlierTableWrap) {
  outlierToggleButton.addEventListener("click", () => {
    const willShow = outlierTableWrap.hidden;
    outlierTableWrap.hidden = !willShow;
    outlierToggleButton.textContent = willShow ? "Hide table" : "Show table";
    outlierToggleButton.setAttribute("aria-expanded", String(willShow));
  });
}

async function loadStatistics(city = "") {
  const requestId = ++statisticsRequestId;
  try {
    const response = await fetch(`/api/statistics?city=${encodeURIComponent(city)}&scope=${encodeURIComponent(getAnalyticsScope())}&limit=10000`);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "Statistical analysis unavailable");
    if (requestId !== statisticsRequestId) return;
    renderStatistics(payload, city);
  } catch (error) {
    if (requestId === statisticsRequestId) $("statistics-note").textContent = error.message || "Statistical analysis could not be loaded.";
  }
}
const forecastCitySelect = $("forecast-city-select");
if (forecastCitySelect) {
  forecastCitySelect.addEventListener("change", () => {
    const city = forecastCitySelect.value;
    if (!city) return;
    loadMLDashboard(city);
    loadTimeSeriesAccuracy(city);
  });
}
const analyticsScopeFilter = $("analytics-scope-filter");
if (analyticsScopeFilter) analyticsScopeFilter.addEventListener("change", () => loadAnalytics(""));
const analyticsCityFilter = $("analytics-city-filter");
if (analyticsCityFilter) {
  analyticsCityFilter.addEventListener("change", () => {
    // Checkbox selections filter the complete saved snapshot set locally.
    loadAnalytics("");
    const selected = getSelectedAnalyticsCities();
    loadStatistics(selected.length === 1 ? selected[0] : "");
  });
}
async function loadHistory() {
  const list = $("history-list");
  try {
    const response = await fetch("/api/history?limit=12");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "History unavailable");
    list.replaceChildren();
    (data.items || []).forEach(item => {
      const row = document.createElement("div"); row.className = "history-item";
      const details = document.createElement("div");
      const name = document.createElement("b"); name.textContent = item.location_name || "Unknown location";
      const time = document.createElement("small"); time.textContent = formatSavedTime(item.searched_at);
      details.append(name, time);
      const button = document.createElement("button"); button.type = "button"; button.className = "history-open"; button.textContent = "View";
      button.addEventListener("click", () => loadWeather(`lat=${encodeURIComponent(item.latitude)}&lon=${encodeURIComponent(item.longitude)}`));
      row.append(details, button); list.appendChild(row);
    });
    if (!data.items?.length) list.textContent = "No searches saved yet.";
  } catch (error) { list.textContent = error.message || "Could not load search history."; }
}
async function compareCity(city) {
  if (!activeWeather) { $("compare-result").textContent = "Load a location first."; return; }
  $("compare-result").textContent = "Loading comparison…";
  try {
    const response = await fetch(`/api/weather?city=${encodeURIComponent(city)}`);
    const other = await response.json();
    if (!response.ok) throw new Error(other.error || "Could not load comparison city.");
    const card = (name, current, units) => {
      const wrapper = document.createElement("div"); wrapper.className = "compare-city-card";
      const title = document.createElement("span"); title.textContent = name;
      const value = document.createElement("b"); value.textContent = `${temp(current.temperature_2m)}${unit()}`;
      const details = document.createElement("small");
      details.textContent = `Feels like ${temp(current.apparent_temperature)}${unit()} · Humidity ${current.relative_humidity_2m ?? "--"}% · Wind ${Math.round(current.wind_speed_10m ?? 0)} ${units?.wind_speed || "km/h"}`;
      wrapper.append(title, value, details); return wrapper;
    };
    const cards = document.createElement("div"); cards.className = "compare-cards";
    cards.append(card(activeWeather.location?.name || "Selected city", activeWeather.current || {}, activeWeather.units),
                 card(other.location?.name || city, other.current || {}, other.units));
    $("compare-result").replaceChildren(cards);
    loadHistory();
  } catch (error) { $("compare-result").textContent = error.message || "Comparison failed."; }
}
$("refresh-history")?.addEventListener("click", () => { activateAnalyticsSection(); loadHistory(); });
$("compare-form")?.addEventListener("submit", event => {
  event.preventDefault();
  const city = $("compare-city").value.trim();
  if (city) compareCity(city);
});


function addMessage(message, who) {
  const el = document.createElement("div");
  el.className = who === "user" ? "user-message" : "bot-message";
  el.textContent = message;
  $("chat-messages").appendChild(el);
  $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
}
async function ask(message) {
  if (!activeWeather) {
    addMessage("Please wait for weather data to load, or search for a city first.", "bot");
    return;
  }
  addMessage(message, "user");
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({message, weather: activeWeather, language: $("language-select").value})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Assistant unavailable.");
    addMessage(data.reply, "bot");
    speakAssistantReply(data.reply);
  } catch (error) {
    addMessage(error.message || "The assistant could not respond.", "bot");
  }
}
$("chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("chat-input");
  const message = input.value.trim();
  if (message) { input.value = ""; ask(message); }
});
document.querySelectorAll(".suggestions button").forEach(button => {
  button.addEventListener("click", () => ask(button.dataset.question));
});
$("language-select").addEventListener("change", () => {
  addMessage($("language-select").value === "hi"
    ? "अब आप हिंदी में प्रश्न पूछ सकते हैं।"
    : "You can now ask questions in English.", "bot");
});

// Browser-native speech recognition and speech synthesis; no audio is uploaded.
let voiceOutputEnabled = false;
let speechRecognition = null;
const voiceInputButton = $("voice-input-button");
const voiceStatus = $("voice-status");
const voiceOutputButton = $("voice-output-button");
const SpeechRecognitionAPI = window.SpeechRecognition || window.webkitSpeechRecognition;

function speakAssistantReply(message) {
  if (!voiceOutputEnabled || !("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(message);
  utterance.lang = $("language-select").value === "hi" ? "hi-IN" : "en-IN";
  window.speechSynthesis.speak(utterance);
}

if (SpeechRecognitionAPI) {
  speechRecognition = new SpeechRecognitionAPI();
  speechRecognition.interimResults = false;
  speechRecognition.continuous = false;
  speechRecognition.onstart = () => {
    voiceInputButton.classList.add("listening");
    voiceStatus.textContent = "Listening… Speak now.";
  };
  speechRecognition.onresult = (event) => {
    const transcript = event.results[0][0].transcript.trim();
    $("chat-input").value = transcript;
    voiceStatus.textContent = `Heard: ${transcript}`;
    if (transcript) ask(transcript);
  };
  speechRecognition.onerror = (event) => {
    voiceStatus.textContent = event.error === "not-allowed"
      ? "Microphone permission was denied. Allow microphone access in your browser."
      : `Voice input error: ${event.error}. You can type your question instead.`;
  };
  speechRecognition.onend = () => voiceInputButton.classList.remove("listening");
  voiceInputButton.addEventListener("click", () => {
    speechRecognition.lang = $("language-select").value === "hi" ? "hi-IN" : "en-IN";
    try { speechRecognition.start(); }
    catch (_) { voiceStatus.textContent = "Voice input is already active. Please wait."; }
  });
} else {
  voiceInputButton.disabled = true;
  voiceStatus.textContent = "Speech recognition is not supported in this browser. Try Chrome or Edge, or type your question.";
}

voiceOutputButton.addEventListener("click", () => {
  voiceOutputEnabled = !voiceOutputEnabled;
  voiceOutputButton.setAttribute("aria-pressed", String(voiceOutputEnabled));
  voiceOutputButton.textContent = voiceOutputEnabled ? "🔊 Read answers: On" : "🔊 Read answers: Off";
  if (!voiceOutputEnabled && "speechSynthesis" in window) window.speechSynthesis.cancel();
  if (voiceOutputEnabled && !("speechSynthesis" in window)) {
    voiceStatus.textContent = "Spoken answers are not supported in this browser.";
    voiceOutputEnabled = false;
    voiceOutputButton.setAttribute("aria-pressed", "false");
    voiceOutputButton.textContent = "🔊 Read answers: Off";
  }
});

let temperatureLayer = null;
let temperatureLayerEnabled = false;
let temperatureLayerTimer = null;
let temperatureLayerController = null;
let rainfallLayer = null;
let rainfallLayerEnabled = false;
let rainfallLayerTimer = null;
let rainfallLayerController = null;
let windLayer = null;
let windLayerEnabled = false;
let windLayerTimer = null;
let windLayerController = null;
let mapOverlayRefreshTimer = null;

// One debounced map listener coordinates all enabled overlays.
function scheduleMapOverlayRefresh() {
  if (!map) return;
  clearTimeout(mapOverlayRefreshTimer);
  mapOverlayRefreshTimer = setTimeout(() => {
    if (temperatureLayerEnabled) refreshTemperatureLayer();
    if (rainfallLayerEnabled) refreshRainfallLayer();
    if (windLayerEnabled) refreshWindLayer();
    if (cloudLayerEnabled) refreshCloudLayer();
    if (alertsEnabled) refreshWeatherAlerts();
  }, 500);
}

function rainfallIntensity(value) {
  // Current precipitation is reported in mm; cap the visual scale at 10 mm.
  const amount = Math.max(0, Number(value) || 0);
  return amount === 0 ? 0 : Math.max(0.08, Math.min(1, amount / 10));
}

async function refreshRainfallLayer() {
  if (!map || !rainfallLayerEnabled || !window.L || !L.heatLayer) return;
  if (rainfallLayerController) rainfallLayerController.abort();
  rainfallLayerController = new AbortController();
  const bounds = map.getBounds();
  const params = new URLSearchParams({
    north: bounds.getNorth().toFixed(4), south: bounds.getSouth().toFixed(4),
    east: bounds.getEast().toFixed(4), west: bounds.getWest().toFixed(4)
  });
  $("rainfall-layer-status").textContent = "Loading rainfall…";
  try {
    const response = await fetch(`/api/rainfall-grid?${params}`, {signal: rainfallLayerController.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Rainfall overlay unavailable.");
    if (!rainfallLayerEnabled) return;
    const points = (data.points || []).map(point => [
      Number(point.latitude), Number(point.longitude), rainfallIntensity(point.precipitation)
    ]).filter(point => point[2] > 0);
    if (!points.length) {
      if (rainfallLayer && map.hasLayer(rainfallLayer)) map.removeLayer(rainfallLayer);
      $("rainfall-layer-status").textContent = "No current precipitation in sampled area";
      return;
    }
    if (!rainfallLayer) {
      rainfallLayer = L.heatLayer(points, {
        radius: 42, blur: 30, maxZoom: 12, max: 1, minOpacity: 0.38,
        gradient: {0.0: "#e9f7ff", 0.25: "#9bdcf2", 0.5: "#42b8df", 0.75: "#1876c9", 1.0: "#5429a6"}
      }).addTo(map);
    } else {
      rainfallLayer.setLatLngs(points);
      if (!map.hasLayer(rainfallLayer)) rainfallLayer.addTo(map);
    }
    $("rainfall-layer-status").textContent = `Showing ${points.length} wet samples · Open-Meteo`;
  } catch (error) {
    if (error.name === "AbortError") return;
    $("rainfall-layer-status").textContent = error.message || "Could not load rainfall layer.";
  }
}

function scheduleRainfallLayerRefresh() {
  if (!rainfallLayerEnabled) return;
  clearTimeout(rainfallLayerTimer);
  rainfallLayerTimer = setTimeout(refreshRainfallLayer, 450);
}

function windIntensity(value) {
  // Open-Meteo wind_speed_10m is requested in km/h; cap display intensity at 60 km/h.
  return Math.max(0.06, Math.min(1, (Number(value) || 0) / 60));
}

async function refreshWindLayer() {
  if (!map || !windLayerEnabled || !window.L || !L.heatLayer) return;
  if (windLayerController) windLayerController.abort();
  windLayerController = new AbortController();
  const bounds = map.getBounds();
  const params = new URLSearchParams({
    north: bounds.getNorth().toFixed(4), south: bounds.getSouth().toFixed(4),
    east: bounds.getEast().toFixed(4), west: bounds.getWest().toFixed(4)
  });
  $("wind-layer-status").textContent = "Loading wind speeds…";
  try {
    const response = await fetch(`/api/wind-grid?${params}`, {signal: windLayerController.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Wind overlay unavailable.");
    if (!windLayerEnabled) return;
    const points = (data.points || []).map(point => [
      Number(point.latitude), Number(point.longitude), windIntensity(point.wind_speed)
    ]);
    if (!points.length) throw new Error("No wind readings for this map area.");
    if (!windLayer) {
      windLayer = L.heatLayer(points, {
        radius: 40, blur: 28, maxZoom: 12, max: 1, minOpacity: 0.34,
        gradient: {0.0: "#2c7bb6", 0.25: "#00a6ca", 0.45: "#00ccbc", 0.60: "#90eb9d", 0.72: "#ffff8c", 0.82: "#f9d057", 0.91: "#f29e2e", 1.0: "#d7191c"}
      }).addTo(map);
    } else {
      windLayer.setLatLngs(points);
      if (!map.hasLayer(windLayer)) windLayer.addTo(map);
    }
    $("wind-layer-status").textContent = `Showing ${points.length} sampled readings · km/h`;
  } catch (error) {
    if (error.name === "AbortError") return;
    $("wind-layer-status").textContent = error.message || "Could not load wind layer.";
  }
}

function scheduleWindLayerRefresh() {
  if (!windLayerEnabled) return;
  clearTimeout(windLayerTimer);
  windLayerTimer = setTimeout(refreshWindLayer, 450);
}

function cloudIntensity(value) {
  return Math.max(0.04, Math.min(1, Number(value) / 100));
}

async function refreshCloudLayer() {
  if (!map || !cloudLayerEnabled || !window.L || !L.heatLayer) return;
  if (cloudLayerController) cloudLayerController.abort();
  cloudLayerController = new AbortController();
  const bounds = map.getBounds();
  const params = new URLSearchParams({
    north: bounds.getNorth().toFixed(4), south: bounds.getSouth().toFixed(4),
    east: bounds.getEast().toFixed(4), west: bounds.getWest().toFixed(4)
  });
  $("cloud-layer-status").textContent = "Loading cloud cover…";
  try {
    const response = await fetch(`/api/cloud-grid?${params}`, {signal: cloudLayerController.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Cloud overlay unavailable.");
    if (!cloudLayerEnabled) return;
    const points = (data.points || []).map(point => [
      Number(point.latitude), Number(point.longitude), cloudIntensity(point.cloud_cover)
    ]);
    if (!points.length) throw new Error("No cloud-cover readings for this map area.");
    if (!cloudLayer) {
      cloudLayer = L.heatLayer(points, {
        radius: 42, blur: 30, maxZoom: 12, max: 1, minOpacity: 0.3,
        gradient: {0.0: "#eaf3ff", 0.25: "#b8c9dc", 0.5: "#8198b5", 0.75: "#536b8b", 1.0: "#263b59"}
      }).addTo(map);
    } else {
      cloudLayer.setLatLngs(points);
      if (!map.hasLayer(cloudLayer)) cloudLayer.addTo(map);
    }
    $("cloud-layer-status").textContent = `Showing ${points.length} sampled readings · %`;
  } catch (error) {
    if (error.name === "AbortError") return;
    $("cloud-layer-status").textContent = error.message || "Could not load cloud layer.";
  }
}

function scheduleCloudLayerRefresh() {
  if (!cloudLayerEnabled) return;
  clearTimeout(cloudLayerTimer);
  cloudLayerTimer = setTimeout(refreshCloudLayer, 450);
}

function temperatureIntensity(value) {
  // Normalize Celsius values to Leaflet.heat's 0..1 intensity range.
  return Math.max(0.08, Math.min(1, (Number(value) + 10) / 50));
}

async function refreshTemperatureLayer() {
  if (!map || !temperatureLayerEnabled || !window.L || !L.heatLayer) return;
  if (temperatureLayerController) temperatureLayerController.abort();
  temperatureLayerController = new AbortController();
  const bounds = map.getBounds();
  const params = new URLSearchParams({
    north: bounds.getNorth().toFixed(4),
    south: bounds.getSouth().toFixed(4),
    east: bounds.getEast().toFixed(4),
    west: bounds.getWest().toFixed(4)
  });
  $("temperature-layer-status").textContent = "Loading temperatures…";
  try {
    const response = await fetch(`/api/temperature-grid?${params}`, {signal: temperatureLayerController.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Temperature overlay unavailable.");
    if (!temperatureLayerEnabled) return;
    const points = (data.points || []).map(point => [
      Number(point.latitude), Number(point.longitude), temperatureIntensity(point.temperature)
    ]);
    if (!points.length) throw new Error("No temperature readings for this map area.");
    if (!temperatureLayer) {
      temperatureLayer = L.heatLayer(points, {
        radius: 38,
        blur: 30,
        maxZoom: 12,
        max: 1,
        minOpacity: 0.32,
        gradient: {0.0: "#313695", 0.15: "#4575b4", 0.30: "#74add1", 0.42: "#abd9e9", 0.55: "#ffffbf", 0.72: "#fdae61", 0.86: "#f46d43", 1.0: "#a50026"}
      }).addTo(map);
    } else {
      temperatureLayer.setLatLngs(points);
      if (!map.hasLayer(temperatureLayer)) temperatureLayer.addTo(map);
    }
    $("temperature-layer-status").textContent = `Showing ${points.length} sampled readings · Open-Meteo`;
  } catch (error) {
    if (error.name === "AbortError") return;
    $("temperature-layer-status").textContent = error.message || "Could not load temperature layer.";
  }
}

function scheduleTemperatureLayerRefresh() {
  if (!temperatureLayerEnabled) return;
  clearTimeout(temperatureLayerTimer);
  temperatureLayerTimer = setTimeout(refreshTemperatureLayer, 450);
}

function scheduleAlertRefresh() {
  if (!alertsEnabled || !map) return;
  clearTimeout(alertRefreshTimer);
  alertRefreshTimer = setTimeout(refreshWeatherAlerts, 500);
}

async function refreshWeatherAlerts() {
  if (!map || !alertsEnabled) return;
  if (alertController) alertController.abort();
  alertController = new AbortController();
  const bounds = map.getBounds();
  const params = new URLSearchParams({
    north: bounds.getNorth().toFixed(4), south: bounds.getSouth().toFixed(4),
    east: bounds.getEast().toFixed(4), west: bounds.getWest().toFixed(4)
  });
  $("weather-alert-status").textContent = "Checking current conditions…";
  try {
    const response = await fetch(`/api/alerts-grid?${params}`, {signal: alertController.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Weather alerts unavailable.");
    if (!alertsEnabled) return;
    alertLayer.clearLayers();
    (data.alerts || []).forEach(alert => {
      const symbol = alert.type === "heat" ? "🌡" : alert.type === "rain" ? "🌧" : "💨";
      const markerIcon = L.divIcon({
        className: "weather-alert-marker",
        html: `<span class="alert-marker-${alert.severity}">${symbol}</span>`,
        iconSize: [30, 30], iconAnchor: [15, 15]
      });
      const alertMarker = L.marker([alert.latitude, alert.longitude], {
        icon: markerIcon, keyboard: true, title: alert.title
      });
      const popup = document.createElement("div");
      popup.className = "weather-alert-popup";
      const title = document.createElement("strong");
      title.textContent = `${alert.severity === "high" ? "HIGH" : "MODERATE"} · ${alert.title}`;
      const detail = document.createElement("p");
      detail.textContent = alert.detail;
      const time = document.createElement("small");
      time.textContent = alert.observed_at ? `Observed: ${alert.observed_at}` : "Latest available reading";
      popup.append(title, detail, time);
      alertMarker.bindPopup(popup);
      alertLayer.addLayer(alertMarker);
    });
    const count = (data.alerts || []).length;
    $("weather-alert-status").textContent = count
      ? `${count} alert marker(s) · ${data.sample_count} locations checked`
      : `No threshold alerts in ${data.sample_count} sampled locations`;
  } catch (error) {
    if (error.name === "AbortError") return;
    $("weather-alert-status").textContent = error.message || "Could not check weather alerts.";
  }
}

if (window.L) {
  map = L.map("weather-map").setView([23.2599, 77.4126], 9);
  alertLayer = L.layerGroup().addTo(map);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap contributors"
  }).addTo(map);
  map.on("click", event => loadWeather(`lat=${event.latlng.lat}&lon=${event.latlng.lng}`));

  // Phase 3, Step 5: locate the user and center the map without changing map layers.
  const mapLocateButton = $("map-locate-button");
  mapLocateButton.addEventListener("click", () => {
    if (!navigator.geolocation) {
      $("map-location-status").textContent = "Geolocation is not supported";
      return;
    }
    mapLocateButton.disabled = true;
    $("map-location-status").textContent = "Finding your location…";
    navigator.geolocation.getCurrentPosition(
      position => {
        const lat = position.coords.latitude;
        const lon = position.coords.longitude;
        map.flyTo([lat, lon], 12, { duration: 0.8 });
        $("map-location-status").textContent = "Showing your location";
        loadWeather(`lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
        mapLocateButton.disabled = false;
      },
      error => {
        const message = error.code === 1
          ? "Location permission denied"
          : error.code === 3 ? "Location request timed out" : "Unable to get location";
        $("map-location-status").textContent = message;
        mapLocateButton.disabled = false;
      },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 300000 }
    );
  });
  // One debounced handler refreshes only overlays currently enabled.
  map.on("moveend zoomend", scheduleMapOverlayRefresh);

  $("weather-alert-toggle").addEventListener("click", () => {
    alertsEnabled = !alertsEnabled;
    const button = $("weather-alert-toggle");
    button.setAttribute("aria-pressed", String(alertsEnabled));
    button.textContent = alertsEnabled ? "🚨 Weather alerts: On" : "🚨 Weather alerts: Off";
    if (alertsEnabled) refreshWeatherAlerts();
    else {
      clearTimeout(alertRefreshTimer);
      if (alertController) alertController.abort();
      alertLayer.clearLayers();
      $("weather-alert-status").textContent = "Weather alerts off";
    }
  });

  // Phase 4, Step 3: animate visible weather heatmaps with a gentle opacity pulse.
  const weatherAnimationToggle = $("weather-animation-toggle");
  weatherAnimationToggle.addEventListener("click", () => {
    const enabled = weatherAnimationToggle.getAttribute("aria-pressed") !== "true";
    weatherAnimationToggle.setAttribute("aria-pressed", String(enabled));
    weatherAnimationToggle.textContent = enabled ? "✨ Animate overlays: On" : "✨ Animate overlays: Off";
    $("weather-map").classList.toggle("weather-overlays-animated", enabled);
  });

  $("rainfall-layer-toggle").addEventListener("click", () => {
    rainfallLayerEnabled = !rainfallLayerEnabled;
    const button = $("rainfall-layer-toggle");
    button.setAttribute("aria-pressed", String(rainfallLayerEnabled));
    button.textContent = rainfallLayerEnabled ? "🌧 Rainfall layer: On" : "🌧 Rainfall layer: Off";
    $("rainfall-legend").hidden = !rainfallLayerEnabled;
    if (rainfallLayerEnabled) {
      refreshRainfallLayer();
    } else {
      clearTimeout(rainfallLayerTimer);
      if (rainfallLayerController) rainfallLayerController.abort();
      if (rainfallLayer && map.hasLayer(rainfallLayer)) map.removeLayer(rainfallLayer);
      $("rainfall-layer-status").textContent = "Rainfall off";
    }
  });

  $("wind-layer-toggle").addEventListener("click", () => {
    windLayerEnabled = !windLayerEnabled;
    const button = $("wind-layer-toggle");
    button.setAttribute("aria-pressed", String(windLayerEnabled));
    button.textContent = windLayerEnabled ? "💨 Wind-speed layer: On" : "💨 Wind-speed layer: Off";
    $("wind-legend").hidden = !windLayerEnabled;
    if (windLayerEnabled) {
      refreshWindLayer();
    } else {
      clearTimeout(windLayerTimer);
      if (windLayerController) windLayerController.abort();
      if (windLayer && map.hasLayer(windLayer)) map.removeLayer(windLayer);
      $("wind-layer-status").textContent = "Wind off";
    }
  });

  $("cloud-layer-toggle").addEventListener("click", () => {
    cloudLayerEnabled = !cloudLayerEnabled;
    const button = $("cloud-layer-toggle");
    button.setAttribute("aria-pressed", String(cloudLayerEnabled));
    button.textContent = cloudLayerEnabled ? "☁ Cloud-coverage layer: On" : "☁ Cloud-coverage layer: Off";
    $("cloud-legend").hidden = !cloudLayerEnabled;
    if (cloudLayerEnabled) {
      refreshCloudLayer();
    } else {
      clearTimeout(cloudLayerTimer);
      if (cloudLayerController) cloudLayerController.abort();
      if (cloudLayer && map.hasLayer(cloudLayer)) map.removeLayer(cloudLayer);
      $("cloud-layer-status").textContent = "Clouds off";
    }
  });

  $("temperature-layer-toggle").addEventListener("click", () => {
    temperatureLayerEnabled = !temperatureLayerEnabled;
    const button = $("temperature-layer-toggle");
    button.setAttribute("aria-pressed", String(temperatureLayerEnabled));
    button.textContent = temperatureLayerEnabled ? "🌡 Temperature layer: On" : "🌡 Temperature layer: Off";
    $("temperature-legend").hidden = !temperatureLayerEnabled;
    if (temperatureLayerEnabled) {
      refreshTemperatureLayer();
    } else {
      clearTimeout(temperatureLayerTimer);
      if (temperatureLayerController) temperatureLayerController.abort();
      if (temperatureLayer && map.hasLayer(temperatureLayer)) map.removeLayer(temperatureLayer);
      $("temperature-layer-status").textContent = "Base map";
    }
  });
}
setDateGreeting();
loadWeather("city=Bhopal");

// Phase 7, Step 1 — bilingual dashboard interface (English/Hindi).
// Language preference is local to this browser; weather values and city names remain unchanged.
const dashboardTranslations = {"WEATHER INTELLIGENCE": "मौसम जानकारी", "WORKSPACE": "कार्यस्थल", "Overview": "मुख्य पृष्ठ", "Forecast": "पूर्वानुमान", "Analytics": "विश्लेषण", "Weather map": "मौसम मानचित्र", "Assistant": "सहायक", "Weather, made clearer.": "मौसम को समझना अब आसान।", "Explore current conditions and plan the days ahead.": "मौजूदा मौसम जानें और आने वाले दिनों की योजना बनाएं।", "Weather data service": "मौसम डेटा सेवा", "Connected*": "जुड़ा हुआ*", "*Live availability depends on provider": "*लाइव उपलब्धता सेवा प्रदाता पर निर्भर है", "YOUR WEATHER, UNDERSTOOD": "आपका मौसम, आपकी समझ में", "Good day.": "नमस्कार।", "A clearer view of the day ahead.": "आने वाले दिन के मौसम की स्पष्ट जानकारी।", "Dashboard language": "डैशबोर्ड की भाषा", "Search": "खोजें", "Use my location": "मेरी लोकेशन इस्तेमाल करें", "CURRENT CONDITIONS": "मौजूदा मौसम", "Loading weather...": "मौसम लोड हो रहा है...", "Feels like --°": "महसूस --°", "HUMIDITY": "नमी", "WIND": "हवा", "PRECIPITATION": "वर्षा", "Waiting for weather data": "मौसम डेटा की प्रतीक्षा है", "Powered by Open-Meteo": "Open-Meteo द्वारा संचालित", "AT A GLANCE": "एक नज़र में", "Today's outlook": "आज का मौसम", "Your local forecast": "आपके क्षेत्र का पूर्वानुमान", "Search for a city to see today's conditions and forecast.": "आज का मौसम और पूर्वानुमान देखने के लिए शहर खोजें।", "HIGH": "अधिकतम", "LOW": "न्यूनतम", "RAIN CHANCE": "बारिश की संभावना", "Forecast based on the selected location": "चुने गए स्थान के आधार पर पूर्वानुमान", "YOUR WEATHER, YOUR PLAN": "आपका मौसम, आपकी योजना", "Personalized weather suggestions": "मौसम के अनुसार सुझाव", "Based on selected location": "चुने गए स्थान पर आधारित", "Search for a city to get suggestions tailored to its current weather and forecast.": "मौसम के अनुसार सुझाव पाने के लिए शहर खोजें।", "Clothing": "कपड़े", "Suggestions will appear here.": "सुझाव यहां दिखाई देंगे।", "Rain protection": "बारिश से बचाव", "Outdoor plans": "बाहरी गतिविधियां", "Comfort & hydration": "आराम और पानी", "Suggestions are general guidance based on available forecast data, not medical or safety guarantees.": "ये उपलब्ध पूर्वानुमान पर आधारित सामान्य सुझाव हैं, चिकित्सा या सुरक्षा की गारंटी नहीं।", "NEXT HOURS": "आने वाले घंटे", "Hourly conditions": "प्रति घंटे का मौसम", "Temperature & rain chance": "तापमान और बारिश की संभावना", "Loading hourly forecast…": "घंटेवार पूर्वानुमान लोड हो रहा है…", "Explore the next 24 hours": "अगले 24 घंटे देखें", "Select an hour": "एक घंटा चुनें", "Hourly forecast details will appear here.": "घंटेवार मौसम की जानकारी यहां दिखाई देगी।", "STAY PREPARED": "तैयार रहें", "Weather notifications": "मौसम सूचनाएं", "Optional browser alerts": "वैकल्पिक ब्राउज़र अलर्ट", "Enable browser notifications to receive an alert when the selected location has a detected weather risk. Permission is requested only after you click the button.": "चुने गए स्थान पर मौसम का जोखिम मिलने पर सूचना पाने के लिए ब्राउज़र नोटिफिकेशन चालू करें। अनुमति बटन क्लिक करने के बाद ही मांगी जाएगी।", "Enable browser notifications": "ब्राउज़र नोटिफिकेशन चालू करें", "Disable browser notifications": "ब्राउज़र नोटिफिकेशन बंद करें", "Notifications are off. You can still view alerts on this dashboard.": "नोटिफिकेशन बंद हैं। अलर्ट डैशबोर्ड पर देख सकते हैं।", "Selected location alerts": "चुने गए स्थान के अलर्ट", "Load weather to check this location.": "इस स्थान की जांच के लिए मौसम लोड करें।", "↻ Refresh": "↻ रीफ्रेश", "No location selected yet.": "अभी कोई स्थान नहीं चुना गया।", "These are app-generated screening alerts based on forecast data, not official weather warnings.": "ये पूर्वानुमान पर आधारित ऐप द्वारा बनाए गए अलर्ट हैं, आधिकारिक मौसम चेतावनी नहीं।", "Detected alert history": "पहले मिले अलर्ट का इतिहास", "Previously detected alerts will appear here.": "पहले मिले अलर्ट यहां दिखाई देंगे।", "Refresh history": "इतिहास रीफ्रेश करें", "Clear history": "इतिहास मिटाएं", "Loading alert history…": "अलर्ट इतिहास लोड हो रहा है…", "PLAN AHEAD": "आगे की योजना बनाएं", "7-day forecast": "7-दिन का पूर्वानुमान", "Next 7 days": "अगले 7 दिन", "⬇ Download PDF report": "⬇ PDF रिपोर्ट डाउनलोड करें", "Loading forecast…": "पूर्वानुमान लोड हो रहा है…", "WEATHER INSIGHTS": "मौसम की जानकारी", "Weather analytics": "मौसम विश्लेषण", "Saved observations": "सहेजे गए अवलोकन", "Analytics are calculated from weather snapshots saved when you search for a location. They are not continuous monitoring or official historical climate records.": "विश्लेषण स्थान खोजते समय सहेजे गए मौसम रिकॉर्ड से बनता है। यह लगातार निगरानी या आधिकारिक ऐतिहासिक जलवायु रिकॉर्ड नहीं है।", "AVERAGE TEMPERATURE": "औसत तापमान", "Min -- · Max --": "न्यूनतम -- · अधिकतम --", "AVERAGE HUMIDITY": "औसत नमी", "Across saved observations": "सहेजे गए रिकॉर्ड के आधार पर", "AVERAGE WIND": "औसत हवा", "SAVED OBSERVATIONS": "सहेजे गए रिकॉर्ड", "For the selected location": "चुने गए स्थान के लिए", "TEMPERATURE": "तापमान", "Saved temperature readings": "सहेजे गए तापमान रिकॉर्ड", "Saved precipitation readings": "सहेजे गए वर्षा रिकॉर्ड", "RECENT ACTIVITY": "हाल की गतिविधि", "Search history": "खोज इतिहास", "Refresh": "रीफ्रेश", "Loading search history…": "खोज इतिहास लोड हो रहा है…", "CITY COMPARISON": "शहरों की तुलना", "Compare another city": "दूसरे शहर से तुलना करें", "Compare": "तुलना करें", "Load weather for a city, then enter another city to compare current conditions.": "पहले एक शहर का मौसम लोड करें, फिर मौजूदा मौसम की तुलना के लिए दूसरा शहर दर्ज करें।", "EXPLORE YOUR AREA": "अपने आसपास देखें", "Select any point": "कोई भी बिंदु चुनें", "Find on map": "मानचित्र पर खोजें", "Search for a city to move the map.": "मानचित्र को उस स्थान पर ले जाने के लिए शहर खोजें।", "🌡 Temperature layer: Off": "🌡 तापमान लेयर: बंद", "🌧 Rainfall layer: Off": "🌧 वर्षा लेयर: बंद", "💨 Wind-speed layer: Off": "💨 हवा की गति लेयर: बंद", "☁ Cloud-coverage layer: Off": "☁ बादल लेयर: बंद", "🚨 Weather alerts: Off": "🚨 मौसम अलर्ट: बंद", "✨ Animate overlays: Off": "✨ लेयर एनिमेशन: बंद", "◎ My location": "◎ मेरी लोकेशन", "Location not set": "लोकेशन सेट नहीं है", "Base map": "मूल मानचित्र", "Rainfall off": "वर्षा बंद", "Wind off": "हवा बंद", "Clouds off": "बादल बंद", "Weather alerts off": "मौसम अलर्ट बंद", "Air temperature · °C": "हवा का तापमान · °C", "Current precipitation · mm": "मौजूदा वर्षा · mm", "Wind speed at 10 m · km/h": "10 मीटर पर हवा की गति · km/h", "Total cloud cover · %": "कुल बादल आवरण · %", "Select a point to retrieve weather for its coordinates. Temperature, rainfall, wind and cloud overlays show sampled current conditions from Open-Meteo. Use “Animate overlays” for a gentle visual pulse. “Weather alerts” screens sampled current conditions using app thresholds; these are not official warnings. Map tiles © OpenStreetMap contributors.": "निर्देशांक के मौसम की जानकारी पाने के लिए मानचित्र पर बिंदु चुनें। तापमान, वर्षा, हवा और बादल की लेयर Open-Meteo के मौजूदा नमूना डेटा दिखाती हैं। हल्के एनीमेशन के लिए “लेयर एनिमेशन” चुनें। “मौसम अलर्ट” ऐप की सीमाओं के आधार पर जांच करता है; ये आधिकारिक चेतावनी नहीं हैं। मानचित्र टाइल्स © OpenStreetMap योगदानकर्ता।", "ASK MAUSAMVANI": "मौसमवाणी से पूछें", "Weather assistant": "मौसम सहायक", "✧ ASSISTANT": "✧ सहायक", "Namaste! I'm Mausamvani. Ask me about temperature, rain chance or wind for your selected city.": "नमस्ते! मैं मौसमवाणी हूं। चुने गए शहर के तापमान, बारिश की संभावना या हवा के बारे में पूछें।", "Rain outlook": "बारिश का पूर्वानुमान", "7-day outlook": "7-दिन का पूर्वानुमान", "Wind": "हवा", "Voice input ready when supported by your browser.": "ब्राउज़र समर्थन होने पर वॉइस इनपुट उपलब्ध है।", "🔊 Read answers: Off": "🔊 जवाब सुनें: बंद", "Ask about rain, temperature, wind, humidity, outdoor plans or the 7-day outlook. Answers are generated from the weather data currently displayed; they are not official warnings.": "बारिश, तापमान, हवा, नमी, बाहरी गतिविधियों या 7-दिन के पूर्वानुमान के बारे में पूछें। जवाब स्क्रीन पर दिख रहे मौसम डेटा से बनते हैं; ये आधिकारिक चेतावनी नहीं हैं।", "Your Intelligent Weather Companion": "आपका बुद्धिमान मौसम साथी", "Weather: Open-Meteo · Maps: OpenStreetMap": "मौसम: Open-Meteo · मानचित्र: OpenStreetMap", "Assistant language": "डैशबोर्ड की भाषा"};

// Phase 7 Step 2: translate dynamic weather conditions, recommendations and chart labels.
const dynamicWeatherTranslations = {
  "Choose light, breathable clothing and consider sun protection.":"हल्के और आरामदायक कपड़े पहनें तथा धूप से बचाव पर ध्यान दें।",
  "Light, comfortable clothing should be suitable.":"हल्के और आरामदायक कपड़े उपयुक्त रहेंगे।",
  "A light layer may be useful, especially later in the day.":"खासकर दिन के बाद के समय में हल्का गर्म कपड़ा उपयोगी हो सकता है।",
  "Wear warm layers; add a jacket if you will be outdoors.":"गर्म कपड़े पहनें; बाहर जाने पर जैकेट साथ रखें।",
  " It may feel warmer than the air temperature.":" हवा के तापमान से अधिक गर्म महसूस हो सकता है।",
  " It may feel cooler than the air temperature.":" हवा के तापमान से अधिक ठंडा महसूस हो सकता है।",
  "Carry an umbrella or raincoat; check the hourly forecast before leaving.":"छाता या रेनकोट साथ रखें; निकलने से पहले घंटेवार पूर्वानुमान देखें।",
  "A shower is possible. Consider carrying a compact umbrella.":"बारिश की बौछार संभव है। छोटा छाता साथ रखने पर विचार करें।",
  "Rain risk looks relatively low in the available forecast; check again before a long trip.":"उपलब्ध पूर्वानुमान में बारिश की संभावना कम दिखती है; लंबी यात्रा से पहले दोबारा जांचें।",
  "Consider shorter or indoor plans during the more uncomfortable periods. Recheck conditions before heading out.":"असुविधाजनक मौसम के दौरान कम समय की या घर के अंदर की गतिविधियां चुनें। बाहर जाने से पहले मौसम फिर जांचें।",
  "Outdoor plans may be manageable with precautions. Prefer cooler hours and check the hourly outlook.":"सावधानी के साथ बाहरी गतिविधियां की जा सकती हैं। ठंडे समय को प्राथमिकता दें और घंटेवार पूर्वानुमान देखें।",
  "No major weather obstacle is indicated by the available readings. Normal outdoor plans look reasonable.":"उपलब्ध जानकारी के अनुसार मौसम की कोई बड़ी बाधा नहीं दिखती। सामान्य बाहरी गतिविधियां ठीक रहेंगी।",
  "Warm conditions: drink water regularly and take breaks in the shade.":"गर्म मौसम है: नियमित रूप से पानी पिएं और छाया में विश्राम करें।",
  "Humidity is high: take breaks if you feel uncomfortable and stay hydrated.":"नमी अधिक है: असहज महसूस होने पर आराम करें और पर्याप्त पानी पिएं।",
  "Keep water handy and adjust activity to how you feel, especially during longer outings.":"पानी साथ रखें और अपनी सहजता के अनुसार गतिविधि करें, खासकर लंबी अवधि के लिए बाहर रहने पर।",
  " Strong winds may also affect exposed areas.":" तेज़ हवा खुले स्थानों को भी प्रभावित कर सकती है।"
};
function translateDynamicWeatherText(value) {
  if (!isHindi() || !value) return value;
  let result = value;
  Object.entries(dynamicWeatherTranslations).forEach(([en, hi]) => { result = result.split(en).join(hi); });
  return result;
}

function translateDashboardText(root = document) {
  if (dashboardLanguage !== "hi") return;
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
      const parent = node.parentElement;
      if (!parent || parent.closest("script,style,textarea,input,option")) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    }
  });
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  nodes.forEach(node => {
    const original = node.nodeValue.trim();
    const translated = dashboardTranslations[original];
    if (translated) {
      const leading = node.nodeValue.match(/^\\s*/)?.[0] || "";
      const trailing = node.nodeValue.match(/\\s*$/)?.[0] || "";
      node.nodeValue = leading + translated + trailing;
    }
  });

  // Translate accessible labels only inside the requested subtree.
  // Scanning the whole document for every dynamically added node was expensive.
  const attributeRoot = root && root.nodeType === Node.ELEMENT_NODE ? root : document;
  const attributeSelector = "[placeholder],[aria-label],[title]";
  const attributeElements = [];
  if (attributeRoot.nodeType === Node.ELEMENT_NODE &&
      attributeRoot.matches(attributeSelector)) {
    attributeElements.push(attributeRoot);
  }
  attributeElements.push(...attributeRoot.querySelectorAll(attributeSelector));
  attributeElements.forEach(el => {
    ["placeholder", "aria-label", "title"].forEach(attr => {
      const value = el.getAttribute(attr);
      if (value && dashboardTranslations[value]) el.setAttribute(attr, dashboardTranslations[value]);
    });
  });
  document.documentElement.lang = "hi";
}

function applyDashboardLanguage(language) {
  dashboardLanguage = language === "hi" ? "hi" : "en";
  localStorage.setItem("mausamvani_language", dashboardLanguage);
  const selector = $("language-select");
  if (selector && selector.value !== dashboardLanguage) selector.value = dashboardLanguage;
  document.documentElement.lang = dashboardLanguage;
  if (dashboardLanguage === "hi") {
    translateDashboardText(document);
    if (activeWeather) renderWeather(activeWeather);
    if (activeWeather) { pendingAnalyticsCity = activeWeather.location?.name || ""; if (analyticsLoaded) loadAnalytics(""); }
    const greeting = $("greeting");
    if (greeting) greeting.textContent = "नमस्कार।";
  } else {
    // Reloading restores the original English strings cleanly without corrupting generated UI.
    window.location.reload();
  }
}

const savedDashboardLanguage = localStorage.getItem("mausamvani_language");
if ($("language-select")) {
  $("language-select").setAttribute("aria-label", "Dashboard language");
  $("language-select").value = savedDashboardLanguage === "hi" ? "hi" : "en";
  if (savedDashboardLanguage === "hi") {
    translateDashboardText(document);
    if ($("greeting")) $("greeting").textContent = "नमस्कार।";
    setTimeout(() => { if (activeWeather) renderWeather(activeWeather); }, 0);
  }
  $("language-select").addEventListener("change", event => applyDashboardLanguage(event.target.value));
}

// Translate newly-rendered dashboard content in batches.
// Batching avoids repeatedly walking the same DOM subtree during chart/map updates.
let pendingTranslationRoots = new Set();
let translationFrameScheduled = false;
const dashboardTranslationObserver = new MutationObserver(records => {
  if (dashboardLanguage !== "hi") return;

  records.forEach(record => {
    record.addedNodes.forEach(node => {
      if (node.nodeType === Node.TEXT_NODE) {
        const translated = dashboardTranslations[node.nodeValue.trim()];
        if (translated) node.nodeValue = node.nodeValue.replace(node.nodeValue.trim(), translated);
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        pendingTranslationRoots.add(node);
      }
    });
  });

  if (translationFrameScheduled || pendingTranslationRoots.size === 0) return;
  translationFrameScheduled = true;
  requestAnimationFrame(() => {
    const roots = Array.from(pendingTranslationRoots);
    pendingTranslationRoots.clear();
    translationFrameScheduled = false;

    // If an ancestor is already queued, its subtree covers the descendant.
    const rootSet = new Set(roots);
    roots.forEach(node => {
      let parent = node.parentElement;
      while (parent && parent !== document.body) {
        if (rootSet.has(parent)) return;
        parent = parent.parentElement;
      }
      translateDashboardText(node);
    });
  });
});
dashboardTranslationObserver.observe(document.body, {childList: true, subtree: true});

window.addEventListener("beforeunload", () => {
  clearTimeout(mapOverlayRefreshTimer);
});
