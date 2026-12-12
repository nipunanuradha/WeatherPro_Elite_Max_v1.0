import requests, os
from datetime import datetime, timedelta
from dotenv import load_dotenv

class WeatherFetcher:
    def __init__(self, api_key):
        self.api_key = api_key
        self.forecast_url = "http://api.weatherapi.com/v1/forecast.json"
        self.history_url = "http://api.weatherapi.com/v1/history.json"
        #self.news_api_key = "e1a536d8f3d146fca027ce533789ecb8" 
        self.news_api_key = os.getenv("NEWS_API_KEY")
        self.news_url = "https://newsapi.org/v2/everything"

    def fetch_weather(self, city):
        if not city or not str(city).strip():
            return None

        params = {'key': self.api_key, 'q': city, 'days': 7, 'aqi': 'yes'}
        try:
            response = requests.get(self.forecast_url, params=params, timeout=10)
            if response.status_code != 200:
                return None
            data = response.json()
            if isinstance(data, dict) and data.get('error'):
                return None
            return data
        except requests.RequestException:
            return None

    def fetch_7day_history(self, city):
        history_data = []
        for i in range(1, 8):
            date = (datetime.now() - timedelta(days=i)).strftime('%Y-%m-%d')
            params = {'key': self.api_key, 'q': city, 'dt': date}
            try:
                res = requests.get(self.history_url, params=params).json()
                history_data.append({
                    'date': date[5:], 
                    'temp': res['forecast']['forecastday'][0]['day']['avgtemp_c']
                })
            except: continue
        return history_data[::-1]

    def fetch_weather_news(self):
        if not self.news_api_key:
            return []

        params = {
            'q': 'weather AND climate',
            'language': 'en',
            'sortBy': 'publishedAt',
            'apiKey': self.news_api_key
        }
        try:
            response = requests.get(self.news_url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                articles = data.get('articles', [])
                news_list = []
                for article in articles[:50]: # Get top 50 articles
                    news_list.append({
                        "title": article.get("title"),
                        "description": article.get("description"),
                        "image": article.get("urlToImage"),
                        "publishedAt": article.get("publishedAt"),
                        "url": article.get("url")
                    })
                return news_list
            return []
        except requests.RequestException:
            return []

    @staticmethod
    def assess_weather_delay_risk(current):
        """Estimate flight weather delay risk from current airport conditions."""
        if not current:
            return {"level": "Unknown", "reasons": [], "summary": "Weather data unavailable"}

        reasons = []
        level_rank = 0  # 0=Low, 1=Moderate, 2=High

        cond_text = (current.get("condition") or {}).get("text", "")
        cond_lower = cond_text.lower()
        wind_kph = float(current.get("wind_kph") or 0)
        gust_kph = float(current.get("gust_kph") or 0)
        vis_km = float(current.get("vis_km") if current.get("vis_km") is not None else 10)
        precip_mm = float(current.get("precip_mm") or 0)

        severe_keywords = ("thunder", "storm", "blizzard", "hurricane", "cyclone", "ice", "freezing", "squall")
        if any(k in cond_lower for k in severe_keywords):
            level_rank = max(level_rank, 2)
            reasons.append(f"Severe weather: {cond_text}")

        if vis_km < 1.5:
            level_rank = max(level_rank, 2)
            reasons.append(f"Very low visibility ({vis_km} km)")
        elif vis_km < 4.0:
            level_rank = max(level_rank, 1)
            reasons.append(f"Reduced visibility ({vis_km} km)")

        if wind_kph >= 55 or gust_kph >= 70:
            level_rank = max(level_rank, 2)
            reasons.append(f"High winds ({wind_kph} km/h, gusts {gust_kph} km/h)")
        elif wind_kph >= 35 or gust_kph >= 50:
            level_rank = max(level_rank, 1)
            reasons.append(f"Gusty winds ({wind_kph} km/h)")

        if precip_mm >= 10:
            level_rank = max(level_rank, 2)
            reasons.append(f"Heavy precipitation ({precip_mm} mm)")
        elif precip_mm >= 3:
            level_rank = max(level_rank, 1)
            reasons.append(f"Moderate rain ({precip_mm} mm)")

        levels = ["Low", "Moderate", "High"]
        level = levels[level_rank]
        if not reasons:
            summary = "Clear flying conditions"
        else:
            summary = "; ".join(reasons)

        return {"level": level, "reasons": reasons, "summary": summary}

    def fetch_airport_weather(self, query):
        """Fetch current weather summary and delay risk for an airport location query."""
        if not query or not str(query).strip() or not self.api_key:
            return None

        params = {'key': self.api_key, 'q': query, 'days': 1, 'aqi': 'no'}
        try:
            response = requests.get(self.forecast_url, params=params, timeout=8)
            if response.status_code != 200:
                return None
            data = response.json()
            if not isinstance(data, dict) or data.get('error'):
                return None

            loc = data.get('location', {})
            cur = data.get('current', {})
            cond = cur.get('condition', {})
            icon = cond.get('icon', '')
            if icon.startswith('//'):
                icon = 'https:' + icon

            summary = {
                'city': loc.get('name'),
                'country': loc.get('country'),
                'localtime': loc.get('localtime'),
                'temp_c': cur.get('temp_c'),
                'feelslike_c': cur.get('feelslike_c'),
                'condition': {
                    'text': cond.get('text'),
                    'icon': icon
                },
                'wind_kph': cur.get('wind_kph'),
                'gust_kph': cur.get('gust_kph'),
                'vis_km': cur.get('vis_km'),
                'precip_mm': cur.get('precip_mm'),
                'humidity': cur.get('humidity'),
                'cloud': cur.get('cloud')
            }
            summary['delay_risk'] = self.assess_weather_delay_risk(summary)
            return summary
        except requests.RequestException:
            return None

    @staticmethod
    def generate_packing_list(weather_data):
        """Analyze 3-7 day forecast to build a smart packing & outfit checklist."""
        if not isinstance(weather_data, dict):
            return None

        forecast_days = (weather_data.get('forecast') or {}).get('forecastday') or []
        if not forecast_days:
            return None

        location = weather_data.get('location') or {}
        min_temps, max_temps, rain_chances, uv_values, wind_speeds = [], [], [], [], []
        has_snow = False

        for fd in forecast_days:
            day = fd.get('day') or {}
            if day.get('mintemp_c') is not None:
                min_temps.append(float(day['mintemp_c']))
            if day.get('maxtemp_c') is not None:
                max_temps.append(float(day['maxtemp_c']))
            if day.get('daily_chance_of_rain') is not None:
                rain_chances.append(float(day['daily_chance_of_rain']))
            if day.get('uv') is not None:
                uv_values.append(float(day['uv']))
            if day.get('maxwind_kph') is not None:
                wind_speeds.append(float(day['maxwind_kph']))
            cond_text = ((day.get('condition') or {}).get('text') or '').lower()
            if day.get('daily_will_it_snow') or 'snow' in cond_text:
                has_snow = True

        min_temp = round(min(min_temps), 1) if min_temps else 20.0
        max_temp = round(max(max_temps), 1) if max_temps else 25.0
        max_rain = int(max(rain_chances)) if rain_chances else 0
        max_uv = round(max(uv_values), 1) if uv_values else 0.0
        max_wind = round(max(wind_speeds), 1) if wind_speeds else 0.0

        items = [
            {'id': 'power-bank', 'name': 'Power Bank & Charging Cable', 'category': 'Essentials', 'icon': '🔋', 'reason': 'Stay charged while navigating'},
            {'id': 'water-bottle', 'name': 'Reusable Water Bottle', 'category': 'Essentials', 'icon': '💧', 'reason': 'Stay hydrated on the go'},
            {'id': 'travel-docs', 'name': 'ID / Passport & Travel Docs', 'category': 'Essentials', 'icon': '🪪', 'reason': 'Trip essential'},
        ]

        # Outfit & temperature recommendations
        if min_temp <= 10:
            items.append({'id': 'heavy-jacket', 'name': 'Heavy Winter Jacket & Thermals', 'category': 'Outfit', 'icon': '🧥', 'reason': f'Lows down to {min_temp}°C'})
        elif min_temp <= 18:
            items.append({'id': 'light-jacket', 'name': 'Light Jacket or Hoodie', 'category': 'Outfit', 'icon': '🧥', 'reason': f'Cool lows around {min_temp}°C'})

        if max_temp >= 26:
            items.append({'id': 'light-clothes', 'name': 'Breathable Cotton / Light Outfits', 'category': 'Outfit', 'icon': '👕', 'reason': f'Warm highs up to {max_temp}°C'})

        if (max_temp - min_temp) >= 10:
            items.append({'id': 'layering', 'name': 'Layerable Tops & Sweaters', 'category': 'Outfit', 'icon': '🧣', 'reason': f'Wide {round(max_temp - min_temp, 1)}°C temp swing'})

        if has_snow or min_temp <= 5:
            items.append({'id': 'winter-acc', 'name': 'Warm Gloves & Beanie', 'category': 'Cold Gear', 'icon': '🧤', 'reason': 'Cold / snow conditions'})

        # Rain & wind gear
        if max_rain >= 40:
            items.append({'id': 'umbrella', 'name': 'Compact Umbrella & Raincoat', 'category': 'Rain Gear', 'icon': '☔', 'reason': f'Up to {max_rain}% rain chance'})
        if max_rain >= 65:
            items.append({'id': 'waterproof-gear', 'name': 'Waterproof Bag Cover & Extra Socks', 'category': 'Rain Gear', 'icon': '🎒', 'reason': 'High rain probability'})
        if max_wind >= 35:
            items.append({'id': 'windbreaker', 'name': 'Windbreaker Jacket', 'category': 'Outfit', 'icon': '💨', 'reason': f'Gusty winds up to {max_wind} km/h'})

        # Sun & UV protection
        if max_uv >= 5 or max_temp >= 25:
            items.append({'id': 'sunscreen', 'name': 'Sunscreen (SPF 50+) & Sunglasses', 'category': 'Sun Care', 'icon': '🕶️', 'reason': f'Max UV index {max_uv}'})
        if max_uv >= 7:
            items.append({'id': 'sun-hat', 'name': 'Cap or Wide-Brim Hat', 'category': 'Sun Care', 'icon': '🧢', 'reason': 'High UV exposure'})

        items.append({'id': 'walking-shoes', 'name': 'Waterproof Boots' if max_rain >= 65 or has_snow else 'Comfortable Walking Shoes', 'category': 'Footwear', 'icon': '👟', 'reason': 'All-day travel comfort'})

        if min_temp <= 12:
            outfit_tip = f'Pack warm layers for {min_temp}°C lows' + (' and rain protection.' if max_rain >= 40 else '.')
        elif max_temp >= 28:
            outfit_tip = f'Light, breathable outfits for {max_temp}°C highs' + (' + umbrella for showers.' if max_rain >= 40 else ' + sun protection.')
        else:
            outfit_tip = f'Mild {min_temp}°C–{max_temp}°C weather; smart casual layers work best.'

        return {
            'destination': location.get('name') or 'Destination',
            'days_analyzed': len(forecast_days),
            'summary': {
                'min_temp_c': min_temp,
                'max_temp_c': max_temp,
                'max_rain_chance': max_rain,
                'max_uv': max_uv,
                'max_wind_kph': max_wind,
                'outfit_tip': outfit_tip,
            },
            'items': items,
        }