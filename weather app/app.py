import secrets, smtplib, os, requests
from flask import Flask, render_template, request, session, send_from_directory, jsonify
from flask_cors import CORS
from weather_logic import WeatherFetcher
from flight_logic import FlightFetcher
from email.mime.text import MIMEText
from twilio.rest import Client
from dotenv import load_dotenv

# load environment variables from .env file
load_dotenv()

app = Flask(__name__)
CORS(app)
app.secret_key = os.getenv("FLASK_SECRET_KEY", secrets.token_hex(16))

API_KEY = os.getenv("WEATHER_API_KEY")
fetcher = WeatherFetcher(API_KEY)

FLIGHT_API_KEY = os.getenv("AVIATIONSTACK_API_KEY")
flight_fetcher = FlightFetcher(FLIGHT_API_KEY)

# Alerts Config
EMAIL_ADDR = os.getenv("EMAIL_ADDR")
EMAIL_PASS = os.getenv("EMAIL_PASS")    
TW_SID = os.getenv("TW_SID")
TW_TOKEN = os.getenv("TW_TOKEN")
TW_PHONE = os.getenv("TW_PHONE")

# PWA service Routes
@app.route('/manifest.json')
def serve_manifest():
    return send_from_directory('static', 'manifest.json')

@app.route('/sw.js')
def serve_sw():
    return send_from_directory('static', 'sw.js')

def trigger_alerts(city, rain_chance, user_email, user_phone):
    try:
        rain_chance = float(rain_chance)
    except (TypeError, ValueError):
        return

    if rain_chance > 70 and city:
        msg = f"⚠️ Alert: High Rain Chance ({rain_chance}%) in {city}!"
        if user_email and EMAIL_ADDR and EMAIL_PASS:
            try:
                mail = MIMEText(msg)
                mail['Subject'] = "Weather Alert"
                mail['From'] = EMAIL_ADDR
                mail['To'] = user_email
                with smtplib.SMTP_SSL('smtp.gmail.com', 465) as s:
                    s.login(EMAIL_ADDR, EMAIL_PASS)
                    s.send_message(mail)
            except Exception:
                pass

        if user_phone and TW_SID and TW_TOKEN and TW_PHONE:
            try:
                Client(TW_SID, TW_TOKEN).messages.create(body=msg, from_=TW_PHONE, to=user_phone)
            except Exception:
                pass

@app.route('/api/weather', methods=['GET', 'POST'])
def api_weather():
    weather_data, weather_data2 = None, None
    history_graph = []
    h_labels, h_temps = [], []
    news_articles = fetcher.fetch_weather_news()
    
    if 'history' not in session: session['history'] = []

    if request.method == 'POST':
        data_req = request.get_json(silent=True) or request.form
        city = data_req.get('city')
        city2 = data_req.get('city2')
        email = data_req.get('email')
        phone = data_req.get('phone')
        
        # Save to session for persistence
        if city:
            session['last_city'] = city
        if city2:
            session['last_city2'] = city2
        session.modified = True
        
        if city:
            weather_data = fetcher.fetch_weather(city)
        if city2:
            weather_data2 = fetcher.fetch_weather(city2)# Get weather for second city if provided

        if weather_data and isinstance(weather_data, dict) and 'forecast' in weather_data and 'location' in weather_data:
            history_graph = fetcher.fetch_7day_history(city)

            rain_chance = None
            try:
                rain_chance = weather_data['forecast']['forecastday'][0]['day'].get('daily_chance_of_rain')
            except Exception:
                rain_chance = None

            trigger_alerts(city, rain_chance, email, phone)

            try:
                for hour in weather_data['forecast']['forecastday'][0]['hour']:
                    h_labels.append(hour['time'].split(' ')[1])
                    h_temps.append(hour['temp_c'])
            except Exception:
                pass

            name = weather_data['location'].get('name')
            if name:
                if name not in session['history']:
                    session['history'] = [name] + session['history'][:4]
                    session.modified = True
    else:
        city = session.get('last_city')
        city2 = session.get('last_city2')
        if not city and request.args.get('auto_ip') == '1':
            city = 'auto:ip'
        if city:
            weather_data = fetcher.fetch_weather(city)
            if city2:
                weather_data2 = fetcher.fetch_weather(city2)
            
            if weather_data and isinstance(weather_data, dict) and 'forecast' in weather_data:
                history_graph = fetcher.fetch_7day_history(city)
                try:
                    for hour in weather_data['forecast']['forecastday'][0]['hour']:
                        h_labels.append(hour['time'].split(' ')[1])
                        h_temps.append(hour['temp_c'])
                except Exception:
                    pass

    packing_list = fetcher.generate_packing_list(weather_data) if weather_data else None
    travel_comfort = fetcher.calculate_travel_comfort(weather_data) if weather_data else None

    return jsonify({
        'data': weather_data,
        'data2': weather_data2,
        'history_list': session['history'],
        'labels': h_labels,
        'temps': h_temps,
        'history_graph': history_graph,
        'news': news_articles,
        'packing_list': packing_list,
        'travel_comfort': travel_comfort
    })

def _attach_flight_weather(flight_data):
    """Attach live departure/arrival airport weather and delay risk to flight results."""
    if not isinstance(flight_data, dict):
        return flight_data

    # Airport search result
    if flight_data.get('type') == 'airport' and flight_data.get('code'):
        ap_query = flight_fetcher.get_airport_location_query(flight_data['code'])
        flight_data['airport_weather'] = fetcher.fetch_airport_weather(ap_query)
        return flight_data

    # Single flight result
    if 'type' not in flight_data and ('departure' in flight_data or 'arrival' in flight_data):
        dep = flight_data.get('departure') or {}
        arr = flight_data.get('arrival') or {}

        dep_query = flight_fetcher.get_airport_location_query(dep.get('iata'), dep.get('airport'))
        arr_query = flight_fetcher.get_airport_location_query(arr.get('iata'), arr.get('airport'))

        dep_weather = fetcher.fetch_airport_weather(dep_query) if dep_query else None
        arr_weather = fetcher.fetch_airport_weather(arr_query) if arr_query else None

        risk_rank = {'Unknown': -1, 'Low': 0, 'Moderate': 1, 'High': 2}
        overall_level = 'Unknown'
        combined_reasons = []

        for label, w in [('Departure', dep_weather), ('Arrival', arr_weather)]:
            if w and w.get('delay_risk'):
                dr = w['delay_risk']
                lvl = dr.get('level', 'Unknown')
                if risk_rank.get(lvl, -1) > risk_rank.get(overall_level, -1):
                    overall_level = lvl
                for r in dr.get('reasons', []):
                    combined_reasons.append(f"{label}: {r}")

        if overall_level == 'Low' and not combined_reasons:
            summary = 'Clear flying conditions at both airports'
        elif overall_level == 'Unknown':
            summary = 'Airport weather data unavailable'
        else:
            summary = '; '.join(combined_reasons) if combined_reasons else f'{overall_level} weather risk'

        flight_data['weather'] = {
            'departure': dep_weather,
            'arrival': arr_weather,
            'delay_risk': {
                'level': overall_level,
                'reasons': combined_reasons,
                'summary': summary
            }
        }

    return flight_data


@app.route('/api/flight', methods=['GET', 'POST'])
def api_flight():
    flight_data = None
    if 'flight_history' not in session: session['flight_history'] = []
    
    if request.method == 'POST':
        data_req = request.get_json(silent=True) or request.form
        search_type = data_req.get('search_type', 'flight')
        search_query = data_req.get('search_query') or data_req.get('flight_number')
        
        if search_query:
            session['last_flight_query'] = search_query
            session['last_flight_type'] = search_type
            session.modified = True

            flight_fetcher.api_key = os.getenv("AVIATIONSTACK_API_KEY")
            
            if search_type == 'airport':
                flight_data = flight_fetcher.fetch_flights_by_airport(search_query)
            elif search_type == 'country':
                flight_data = flight_fetcher.fetch_flights_by_country(search_query)
            else:
                flight_data = flight_fetcher.fetch_flight(search_query)

            flight_data = _attach_flight_weather(flight_data)
            
            hist_item = f"{search_type.upper()}: {search_query.upper()}" if search_type != 'flight' else search_query.upper()
            if hist_item not in session['flight_history']:
                session['flight_history'] = [hist_item] + session['flight_history'][:4]
                session.modified = True
                
        return jsonify({
            'data': flight_data,
            'history_list': session['flight_history'],
            'search_type': search_type,
            'search_query': search_query
        })

    search_query = session.get('last_flight_query')
    search_type = session.get('last_flight_type', 'flight')
    
    if search_query:
        flight_fetcher.api_key = os.getenv("AVIATIONSTACK_API_KEY")
        if search_type == 'airport':
            flight_data = flight_fetcher.fetch_flights_by_airport(search_query)
        elif search_type == 'country':
            flight_data = flight_fetcher.fetch_flights_by_country(search_query)
        else:
            flight_data = flight_fetcher.fetch_flight(search_query)

        flight_data = _attach_flight_weather(flight_data)

    return jsonify({
        'data': flight_data,
        'history_list': session['flight_history'],
        'search_type': search_type,
        'search_query': search_query or ''
    })

@app.route('/api/nearby-places', methods=['GET'])
def api_nearby_places():
    try:
        lat = float(request.args.get('lat'))
        lon = float(request.args.get('lon'))
    except (TypeError, ValueError):
        return jsonify({'error': 'Valid lat and lon parameters are required'}), 400

    try:
        user_lat = float(request.args.get('user_lat'))
        user_lon = float(request.args.get('user_lon'))
    except (TypeError, ValueError):
        user_lat, user_lon = lat, lon

    airports = flight_fetcher.get_nearby_airports(lat, lon, radius_km=200, limit=6)
    for ap in airports:
        ap['distance_km'] = round(flight_fetcher._haversine_km(user_lat, user_lon, ap['lat'], ap['lon']), 1)
    airports.sort(key=lambda x: x['distance_km'])

    attractions, hotels, hospitals = [], [], []

    overpass_query = f"""
    [out:json][timeout:15];
    (
      nwr["tourism"~"attraction|museum|viewpoint|theme_park|zoo|gallery"](around:25000,{lat},{lon});
      nwr["historic"~"monument|memorial|castle|ruins|archaeological_site"](around:25000,{lat},{lon});
      nwr["tourism"~"hotel|resort|guest_house|hostel|motel|chalet"](around:25000,{lat},{lon});
      nwr["amenity"~"hospital|clinic|doctors"](around:25000,{lat},{lon});
    );
    out center 250;
    """
    overpass_urls = [
        'https://overpass-api.de/api/interpreter',
        'https://overpass.kumi.systems/api/interpreter',
        'https://maps.mail.ru/osm/tools/overpass/api/interpreter',
    ]
    elements = []
    for url in overpass_urls:
        try:
            resp = requests.post(
                url,
                data={'data': overpass_query},
                headers={'User-Agent': 'WeatherProElite/1.0'},
                timeout=12
            )
            if resp.status_code == 200:
                elements = resp.json().get('elements', [])
                if elements:
                    break
        except requests.RequestException:
            continue

    seen_names = set()
    for el in elements:
        tags = el.get('tags') or {}
        name = tags.get('name:en') or tags.get('name')
        if not name or name in seen_names:
            continue
        el_lat = el.get('lat') or (el.get('center') or {}).get('lat')
        el_lon = el.get('lon') or (el.get('center') or {}).get('lon')
        if el_lat is None or el_lon is None:
            continue
        seen_names.add(name)
        dist = round(flight_fetcher._haversine_km(user_lat, user_lon, float(el_lat), float(el_lon)), 1)
        tourism = tags.get('tourism', '')
        historic = tags.get('historic', '')
        amenity = tags.get('amenity', '')

        item = {
            'name': name,
            'lat': float(el_lat),
            'lon': float(el_lon),
            'distance_km': dist,
        }
        if amenity in ('hospital', 'clinic', 'doctors'):
            item['category'] = 'hospital'
            hospitals.append(item)
        elif tourism in ('hotel', 'resort', 'guest_house', 'hostel', 'motel', 'chalet'):
            item['category'] = 'hotel'
            hotels.append(item)
        elif tourism in ('attraction', 'museum', 'viewpoint', 'theme_park', 'zoo', 'gallery') or historic:
            item['category'] = 'attraction'
            attractions.append(item)

    attractions.sort(key=lambda x: x['distance_km'])
    hotels.sort(key=lambda x: x['distance_km'])
    hospitals.sort(key=lambda x: x['distance_km'])

    return jsonify({
        'airports': airports[:6],
        'attractions': attractions[:8],
        'hotels': hotels[:8],
        'hospitals': hospitals[:8],
    })


@app.route('/')
def index_spa():
    return send_from_directory('www', 'index.html')

@app.route('/index.html')
def index_html_spa():
    return send_from_directory('www', 'index.html')

@app.route('/flight')
@app.route('/flight.html')
def flight_spa():
    return send_from_directory('www', 'flight.html')

@app.route('/<path:filename>')
def serve_www_static(filename):
    return send_from_directory('www', filename)

if __name__ == '__main__':
    app.run(debug=True)