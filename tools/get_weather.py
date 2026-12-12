"""Current weather using the NAS dashboard location when no city is supplied."""
import httpx
import re
from datetime import datetime


def local_clock_reply(text, now=None):
    query=re.sub(r'^(?:(?:can|could|would) you tell me\s+|please\s+)+','',text.casefold().strip()).rstrip('?.!')
    now=now or datetime.now().astimezone()
    if re.fullmatch(r"what(?:['’]s| is) the (?:local |current )?time(?: (?:here|right now|locally))?|what time is it(?: (?:here|right now|locally))?",query):
        return f"It’s {now.strftime('%I:%M %p').lstrip('0')} local time."
    if re.fullmatch(r"what(?:['’]s| is) (?:today['’]s date|the (?:current )?date)(?: today)?|what day is it(?: today)?",query):
        return f"It’s {now:%A, %B} {now.day}, {now.year}."
    return None


def weather_conditions(code):
    for codes,label in (
        ((0,1),'clear'),((2,),'partly cloudy'),((3,),'overcast'),((45,48),'foggy'),
        ((51,53,55,56,57),'drizzly'),((61,63,65,66,67,80,81,82),'rainy'),
        ((71,73,75,77,85,86),'snowy'),((95,96,99),'stormy'),
    ):
        if code in codes:return ' and '+label
    return ''


def current_intent(text):
    if re.search(r"(?:^|[.!?;,]\s*|\s)(?:how(?:['’]s| is) it outside|what(?:['’]s| is) it like outside)[?!.]*$", str(text).strip(), re.I):
        return ''
    match=re.fullmatch(r"(?:what(?:['’]?s| is) (?:the )?(?:current )?weather|(?:current )?weather)(?: (?:like )?(?:in|for) ([^?!\n]{2,100})| (?:here|outside|right now|today))?[?!.]*",str(text).strip(),re.I)
    if not match:return None
    return re.sub(r'\s+(?:right now|today)$','',match[1] or '',flags=re.I).strip()


def split_current_request(text):
    """Return (city, remainder) for standalone or compound current weather requests."""
    clauses = re.split(r'(?<=[?!])\s+(?:and\s+)?|\s+(?:and|also)\s+(?=(?:what|how|can|could|tell|calculate|compute|\d)\b)',
                       text.strip(), flags=re.I)
    for index, clause in enumerate(clauses):
        city = current_intent(clause)
        if city is not None:
            return city, ' '.join(clauses[:index] + clauses[index+1:])
    return None, text


def current_reply(nas, city):
    if not city:
        local = nas.current_weather()
        if not local['available'] or local.get('stale'):
            return False, 'I couldn’t check the local weather right now.'
        return True, f"It’s {local['temperature']}°F{weather_conditions(local.get('code'))} in {local['location']} right now."
    observed = execute_get_weather({'city':city})
    if not isinstance(observed,dict):
        return False, observed.removeprefix('Error: ')
    temperature = observed['current']['temperature_2m']
    unit = observed['units']['temperature_2m']
    return True, f"It’s {temperature}{unit}{weather_conditions(observed['current'].get('weather_code'))} in {observed['location']} right now."


def execute_get_weather(args):
    from beta.nas_context import NasContext
    from helpers.agent_settings import data_root

    city = str(args.get('city') or '').strip()
    try:
        with httpx.Client(timeout=8, trust_env=False) as client:
            if not city or city.casefold() in ('here','local','near me','my location'):
                location = NasContext(data_root()).weather_location()
                if not location:
                    return 'Error: The NAS weather location is unavailable. Specify a city.'
            else:
                parts=[part.strip() for part in city.split(',') if part.strip()]
                response = client.get('https://geocoding-api.open-meteo.com/v1/search',params={'name':parts[0] if parts else city,'count':20})
                response.raise_for_status()
                matches = [item for item in response.json().get('results',[]) if item.get('feature_code','').startswith('PPL')]
                if len(parts)>1:
                    qualifiers=[part.casefold() for part in parts[1:]]
                    matches=[item for item in matches if all(q in {str(item.get(field,'')).casefold() for field in ('admin1','admin2','country','country_code')} for q in qualifiers)]
                exact=[item for item in matches if parts and item.get('name','').casefold()==parts[0].casefold()]
                if exact:matches=exact
                if not matches:
                    return f'Error: Specify a city and state or country for {city!r}.'
                if ',' not in city and not any(item.get('name','').casefold()==city.casefold() for item in matches):
                    return f'Error: Specify a city and state or country for {city!r}.'
                if ',' not in city and len({(item.get('admin1'),item.get('country')) for item in matches
                                             if item.get('name','').casefold()==city.casefold()})>1:
                    return 'Error: More than one city matched. Include the state or country.'
                place = matches[0]
                label = ', '.join(dict.fromkeys(place[key] for key in ('name','admin1','country') if place.get(key)))
                location = {**place,'label':label,'units':'imperial'}
            imperial = location['units']=='imperial'
            params = {'latitude':location['latitude'],'longitude':location['longitude'],'timezone':'auto',
                      'current':'temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,weather_code',
                      'temperature_unit':'fahrenheit' if imperial else 'celsius','wind_speed_unit':'mph' if imperial else 'kmh'}
            if args.get('forecast'):
                params.update(daily='temperature_2m_max,temperature_2m_min,precipitation_probability_max',forecast_days=3)
            response = client.get('https://api.open-meteo.com/v1/forecast',params=params)
            response.raise_for_status()
            data = response.json()
        return {'status':'success','verified':True,'location':location['label'],'timezone':data['timezone'],
                'current':data['current'],'units':data['current_units'],
                **({'forecast':data['daily']} if 'daily' in data else {}),'source':'https://open-meteo.com/'}
    except (httpx.HTTPError, ValueError, KeyError, OSError):
        return 'Error: Open-Meteo weather is unavailable right now.'


tools = {
    'get_weather': {
        'description': 'Fetch current weather or a three-day forecast. Defaults to the location from the local NAS dashboard.',
        'arguments': 'city: optional city and state or country. Omit for local weather.\nforecast: true to include a three-day forecast.',
        'execute': execute_get_weather,
    }
}
