"""Bilingual, context-aware weather assistant for Mausamvani."""


def _number(value, default=None):
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _weather_summary(weather):
    if not isinstance(weather, dict) or not isinstance(weather.get("current"), dict):
        return None
    current = weather["current"]
    return {
        "location": (weather.get("location") or {}).get("name", "the selected location"),
        "temp": _number(current.get("temperature_2m")),
        "feels": _number(current.get("apparent_temperature")),
        "humidity": _number(current.get("relative_humidity_2m")),
        "wind": _number(current.get("wind_speed_10m")),
        "rain": _number(current.get("precipitation"), 0),
        "cloud": _number(current.get("cloud_cover")),
    }


def _fmt(value, unit="", hindi=False):
    if value is None:
        return "उपलब्ध नहीं" if hindi else "unavailable"
    return f"{value:g}{unit}"


def answer_weather_question(message, weather, language="en"):
    """Respond in the selected language using only the supplied weather data."""
    hi = str(language or "en").lower().startswith("hi")
    data = _weather_summary(weather)
    if not data:
        return ("कृपया पहले कोई शहर खोजें, ताकि मैं मौसम की जानकारी दे सकूँ।" if hi
                else "Please search for a city first so I can use its weather data.")

    q = str(message or "").strip().lower()
    loc = data["location"]
    temp, feels = data["temp"], data["feels"]
    humidity, wind, rain = data["humidity"], data["wind"], data["rain"]
    hourly = (weather or {}).get("hourly") or {}
    daily = (weather or {}).get("daily") or {}

    rain_intent = any(k in q for k in ("rain", "umbrella", "precipitation", "बारिश", "वर्षा", "छाता", "पानी"))
    wind_intent = any(k in q for k in ("wind", "breezy", "storm", "हवा", "आंधी", "तूफान"))
    humidity_intent = any(k in q for k in ("humid", "humidity", "moist", "नमी", "आर्द्रता"))
    forecast_intent = any(k in q for k in ("week", "7 day", "forecast", "tomorrow", "कल", "सप्ताह", "अगले सात दिन"))
    temp_intent = any(k in q for k in ("temperature", "hot", "cold", "feel", "clothing", "गर्मी", "ठंड", "तापमान", "कपड़े"))
    outdoor_intent = any(k in q for k in ("good", "outside", "outdoor", "activity", "go out", "travel", "बाहर", "घूमने", "यात्रा", "खेल"))

    if rain_intent:
        probs = [_number(x) for x in hourly.get("precipitation_probability", [])[:12]]
        probs = [x for x in probs if x is not None]
        chance = max(probs) if probs else None
        if hi:
            advice = ("अभी बारिश हो रही है, इसलिए छाता रखें।" if rain and rain > 0 else
                      "बारिश की संभावना अधिक है, छाता रखना बेहतर होगा।" if chance is not None and chance >= 60 else
                      "अगले 12 घंटों में बारिश की संभावना अपेक्षाकृत कम है।" if chance is not None else
                      "घंटेवार बारिश की संभावना का डेटा उपलब्ध नहीं है।")
            return f"{loc} में वर्तमान वर्षा {_fmt(rain, ' mm', True)} है। अगले 12 घंटों में बारिश की अधिकतम संभावना {_fmt(chance, '%', True)} है। {advice}"
        advice = ("It is currently raining; carry an umbrella." if rain and rain > 0 else
                  "Rain is likely; carrying an umbrella is sensible." if chance is not None and chance >= 60 else
                  "The rain chance over the next 12 hours looks relatively low." if chance is not None else
                  "Hourly rain-probability data is unavailable.")
        return f"For {loc}, current precipitation is {_fmt(rain, ' mm')}. The highest rain probability in the next 12 hours is {_fmt(chance, '%')}. {advice}"

    if wind_intent:
        if hi:
            advice = "तेज़ हवा के कारण बाहर रखी हल्की वस्तुओं को सुरक्षित रखें।" if wind is not None and wind >= 40 else "हवा की गति फिलहाल तेज़ हवा की सीमा में नहीं है।"
            return f"{loc} में हवा की गति {_fmt(wind, ' km/h', True)} है। {advice}"
        advice = "Strong winds: secure loose outdoor items." if wind is not None and wind >= 40 else "Winds are not currently in the strong-wind range."
        return f"Wind in {loc} is {_fmt(wind, ' km/h')}. {advice}"

    if humidity_intent:
        if hi:
            return f"{loc} में सापेक्ष नमी {_fmt(humidity, '%', True)} है। अधिक नमी होने पर गर्मी ज़्यादा महसूस हो सकती है।"
        return f"Relative humidity in {loc} is {_fmt(humidity, '%')}. High humidity can make warm conditions feel more uncomfortable."

    if forecast_intent:
        dates, highs, lows = daily.get("time") or [], daily.get("temperature_2m_max") or [], daily.get("temperature_2m_min") or []
        lines = []
        for i, day in enumerate(dates[:7]):
            high = _number(highs[i]) if i < len(highs) else None
            low = _number(lows[i]) if i < len(lows) else None
            if hi:
                lines.append(f"{day}: अधिकतम {_fmt(high, '°C', True)}, न्यूनतम {_fmt(low, '°C', True)}")
            else:
                lines.append(f"{day}: high {_fmt(high, '°C')}, low {_fmt(low, '°C')}")
        if hi:
            return f"{loc} का 7-दिन का पूर्वानुमान: " + ("; ".join(lines) if lines else "दैनिक पूर्वानुमान उपलब्ध नहीं है।")
        return f"7-day outlook for {loc}: " + ("; ".join(lines) if lines else "Daily forecast data is unavailable.")

    # Clothing questions are separated by intent; broad outfit advice and
    # fabric/weather suitability must not collapse into the same response.
    jacket_intent = any(k in q for k in ("jacket", "coat", "sweater", "hoodie", "cardigan", "need a layer", "need layers", "जैकेट", "स्वेटर", "कोट"))
    jeans_intent = any(k in q for k in ("jeans", "denim", "too hot for", "गर्म है जींस", "जींस"))
    suitable_intent = any(k in q for k in (
        "what clothes are suitable", "what clothing is suitable", "suitable clothes",
        "clothes suitable for", " कपड़े इस मौसम", "मौसम के अनुसार कपड़े"
    ))
    wear_intent = any(k in q for k in ("what should i wear", "what to wear", "which clothes", "clothing", "outfit", "dress for", "कपड़े पहन", "क्या पहन"))

    if jacket_intent:
        feels_now = feels if feels is not None else temp
        if feels_now is None:
            advice = "I can't judge whether you need a jacket because the feels-like temperature is unavailable."
        elif feels_now < 16:
            advice = "Yes. Wear a warm jacket or sweater, especially in the morning and evening."
        elif feels_now < 22:
            advice = "A light jacket or hoodie is optional, particularly in the morning or evening; you probably won't need a heavy jacket during the day."
        else:
            advice = "A jacket is probably unnecessary; a breathable shirt or T-shirt should be comfortable."
        if hi:
            if feels_now is None: advice = "महसूस होने वाला तापमान उपलब्ध नहीं है, इसलिए जैकेट की ज़रूरत तय नहीं कर सकता।"
            elif feels_now < 16: advice = "हाँ, खासकर सुबह और शाम गर्म जैकेट या स्वेटर पहनें।"
            elif feels_now < 22: advice = "हल्की जैकेट या हुडी वैकल्पिक है, खासकर सुबह और शाम; दिन में भारी जैकेट की ज़रूरत नहीं होगी।"
            else: advice = "जैकेट की शायद ज़रूरत नहीं है; हल्की और आरामदायक टी-शर्ट या शर्ट ठीक रहेगी।"
            return f"{loc} में तापमान {_fmt(temp, '°C', True)} और महसूस होने वाला तापमान {_fmt(feels, '°C', True)} है। {advice}"
        return f"For {loc}, it is {_fmt(temp, '°C')} and feels like {_fmt(feels, '°C')}. {advice}"

    if jeans_intent:
        feels_now = feels if feels is not None else temp
        if feels_now is None:
            advice = "The feels-like temperature is unavailable, so I can't assess whether jeans will feel too warm."
        elif feels_now >= 32:
            advice = "Jeans may feel too warm. Consider lightweight, breathable trousers or shorts instead."
        elif feels_now >= 27:
            advice = "Jeans are possible, but lightweight or breathable fabric may feel more comfortable."
        else:
            advice = "No. At this temperature, jeans should generally be comfortable; choose a breathable fit if you'll be active."
        if hi:
            if feels_now is None: advice = "महसूस होने वाला तापमान उपलब्ध नहीं है, इसलिए जींस के आराम का अनुमान नहीं लगा सकता।"
            elif feels_now >= 32: advice = "जींस ज़्यादा गर्म लग सकती है; हल्के और हवादार ट्राउज़र या शॉर्ट्स बेहतर रहेंगे।"
            elif feels_now >= 27: advice = "जींस पहन सकते हैं, लेकिन हल्का और हवादार कपड़ा अधिक आरामदायक हो सकता है।"
            else: advice = "नहीं। इस तापमान पर जींस आमतौर पर आरामदायक रहेगी; सक्रिय रहने पर हवादार फिट चुनें।"
            return f"{loc} में महसूस होने वाला तापमान {_fmt(feels, '°C', True)} है। {advice}"
        return f"For {loc}, it feels like {_fmt(feels, '°C')}. {advice}"

    if suitable_intent:
        feels_now = feels if feels is not None else temp
        if feels_now is None:
            advice = "Choose breathable, comfortable layers; the temperature reading is unavailable, so this is a general suggestion."
        elif feels_now >= 30:
            advice = "Prefer loose cotton or linen and light-coloured, breathable fabrics. Avoid thick denim and heavy layers."
        elif feels_now >= 24:
            advice = "Light cotton or other breathable fabrics are suitable. A shirt or T-shirt with lightweight trousers should work well."
        elif feels_now < 16:
            advice = "Choose warm full-length clothing and add an insulating outer layer, especially during mornings and evenings."
        elif feels_now < 22:
            advice = "Mid-weight, breathable clothing is suitable. Full-length trousers work well; keep a light outer layer handy for cooler periods."
        else:
            advice = "Comfortable everyday fabrics such as cotton are suitable. Choose a light top and trousers, adjusting layers for the time of day."
        if humidity is not None and humidity >= 75:
            advice += " Because humidity is high, prioritise quick-drying, breathable fabric."
        if hi:
            if feels_now is None: advice = "हवादार और आरामदायक कपड़ों की परतें चुनें; तापमान उपलब्ध नहीं है, इसलिए यह सामान्य सुझाव है।"
            elif feels_now >= 30: advice = "ढीले सूती या लिनन के हल्के रंग के कपड़े चुनें। मोटी डेनिम और भारी परतों से बचें।"
            elif feels_now >= 24: advice = "हल्के सूती या हवादार कपड़े उपयुक्त हैं। हल्की शर्ट या टी-शर्ट के साथ ट्राउज़र अच्छे रहेंगे।"
            elif feels_now < 16: advice = "गर्म, पूरी लंबाई के कपड़े पहनें और सुबह-शाम ऊपर से गर्म परत रखें।"
            elif feels_now < 22: advice = "मध्यम मोटाई के हवादार कपड़े उपयुक्त हैं। पूरी लंबाई की पैंट पहनें और ठंडे समय के लिए हल्की बाहरी परत रखें।"
            else: advice = "सूती जैसे आरामदायक रोज़मर्रा के कपड़े उपयुक्त हैं। हल्का ऊपरी कपड़ा और ट्राउज़र चुनें।"
            if humidity is not None and humidity >= 75: advice += " नमी अधिक होने पर जल्दी सूखने वाला हवादार कपड़ा चुनें।"
            return f"{loc} के मौसम के लिए उपयुक्त कपड़े: {advice} महसूस होने वाला तापमान {_fmt(feels, '°C', True)} और नमी {_fmt(humidity, '%', True)} है।"
        return f"Weather-suitable clothing for {loc}: {advice} It feels like {_fmt(feels, '°C')} with humidity at {_fmt(humidity, '%')}."

    if wear_intent:
        feels_now = feels if feels is not None else temp
        if feels_now is None:
            advice = "Choose comfortable clothing; the temperature reading is unavailable for a more specific suggestion."
        elif feels_now >= 32:
            advice = "Choose a loose, breathable cotton T-shirt and lightweight trousers; avoid heavy layers. Keep sun protection handy."
        elif feels_now >= 26:
            advice = "A breathable T-shirt or light shirt with lightweight trousers should be comfortable."
        elif feels_now < 16:
            advice = "Wear a warm top with full-length trousers and add a jacket or sweater, especially in the morning and evening."
        elif feels_now < 22:
            advice = "A T-shirt or comfortable shirt with jeans or trousers should work; carry a light jacket for cooler mornings or evenings."
        else:
            advice = "A comfortable T-shirt or shirt with jeans, chinos or trousers should work well."
        if humidity is not None and humidity >= 75:
            advice += " High humidity may make you feel warmer, so prefer breathable fabric."
        if hi:
            if feels_now is None: advice = "आरामदायक कपड़े चुनें; अधिक सटीक सुझाव के लिए तापमान उपलब्ध नहीं है।"
            elif feels_now >= 32: advice = "ढीली, हवादार सूती टी-शर्ट और हल्के ट्राउज़र पहनें; मोटी परतों से बचें। धूप से बचाव रखें।"
            elif feels_now >= 26: advice = "हवादार टी-शर्ट या हल्की शर्ट के साथ हल्के ट्राउज़र आरामदायक रहेंगे।"
            elif feels_now < 16: advice = "पूरी लंबाई की पैंट के साथ गर्म कपड़े पहनें और सुबह-शाम जैकेट या स्वेटर रखें।"
            elif feels_now < 22: advice = "टी-शर्ट या आरामदायक शर्ट के साथ जींस या ट्राउज़र ठीक रहेंगे; सुबह-शाम हल्की जैकेट रखें।"
            else: advice = "आरामदायक टी-शर्ट या शर्ट के साथ जींस, चिनोज़ या ट्राउज़र अच्छे रहेंगे।"
            if humidity is not None and humidity >= 75: advice += " नमी अधिक होने के कारण हवादार कपड़ा चुनें।"
            return f"{loc} के मौसम के अनुसार कपड़ों का सुझाव: {advice} तापमान {_fmt(temp, '°C', True)}, महसूस {_fmt(feels, '°C', True)} और नमी {_fmt(humidity, '%', True)} है।"
        return f"Clothing suggestion for {loc}: {advice} Temperature is {_fmt(temp, '°C')}, feels like {_fmt(feels, '°C')}, and humidity is {_fmt(humidity, '%')}."

    if temp_intent:
        if hi:
            advice = ("हल्के कपड़े पहनें और धूप से बचें।" if temp is not None and temp >= 32 else
                      "हल्की गर्म परत वाले कपड़े आरामदायक हो सकते हैं।" if temp is not None and temp < 18 else
                      "मौसम बाहरी गतिविधियों के लिए अपेक्षाकृत सुहावना है।")
            return f"{loc} में तापमान {_fmt(temp, '°C', True)} है और ऐसा महसूस {_fmt(feels, '°C', True)} हो रहा है। {advice}"
        advice = ("Light clothing and shade are sensible." if temp is not None and temp >= 32 else
                  "A light layer may be comfortable." if temp is not None and temp < 18 else
                  "Conditions are relatively mild for outdoor activities.")
        return f"In {loc}, it is {_fmt(temp, '°C')} and feels like {_fmt(feels, '°C')}. {advice}"

    if outdoor_intent:
        concerns = []
        if temp is not None and temp >= 38: concerns.append("अधिक गर्मी" if hi else "high heat")
        if wind is not None and wind >= 40: concerns.append("तेज़ हवा" if hi else "strong wind")
        if rain and rain > 0: concerns.append("वर्तमान वर्षा" if hi else "current rain")
        if hi:
            advice = "सावधानी रखें और कठिन बाहरी गतिविधियाँ टालने पर विचार करें: " + ", ".join(concerns) + "।" if concerns else "उपलब्ध तापमान, हवा और वर्षा के डेटा में कोई बड़ी बाधा नहीं दिखती। बाहर जाने से पहले पूर्वानुमान और स्थानीय सलाह देखें।"
            return f"{loc} में बाहर जाने के लिए सुझाव: {advice}"
        advice = "Be cautious and consider postponing strenuous outdoor plans because of " + ", ".join(concerns) + "." if concerns else "No major concern is indicated by the available readings. Check the forecast before longer trips."
        return f"For outdoor plans in {loc}: {advice}"

    if hi:
        return (f"{loc} का वर्तमान मौसम: तापमान {_fmt(temp, '°C', True)} (महसूस {_fmt(feels, '°C', True)}), "
                f"नमी {_fmt(humidity, '%', True)}, हवा {_fmt(wind, ' km/h', True)}, वर्षा {_fmt(rain, ' mm', True)} "
                f"और बादल {_fmt(data['cloud'], '%', True)} हैं। आप बारिश, तापमान, हवा, नमी या 7-दिन के पूर्वानुमान के बारे में पूछ सकते हैं।")
    return (f"Current conditions in {loc}: temperature {_fmt(temp, '°C')} (feels like {_fmt(feels, '°C')}), "
            f"humidity {_fmt(humidity, '%')}, wind {_fmt(wind, ' km/h')}, precipitation {_fmt(rain, ' mm')} "
            f"and cloud cover {_fmt(data['cloud'], '%')}. Ask about rain, temperature, wind, humidity, outdoor plans or the 7-day forecast.")
