"""
Geo helpers: great-circle distance and a coarse geocoder for Indian cities/states.

The geocoder is a fallback for suppliers imported without coordinates. It resolves a
city or state name to a representative point, which is accurate enough for ranking by
proximity and rough ETAs. Use a real geocoding service for street-level accuracy.
"""
import math
from typing import Optional, Tuple

EARTH_RADIUS_KM = 6371.0

# Major industrial cities (lat, lon)
CITY_COORDS = {
    "ahmedabad": (23.0225, 72.5714), "surat": (21.1702, 72.8311), "vadodara": (22.3072, 73.1812),
    "rajkot": (22.3039, 70.8022), "mumbai": (19.0760, 72.8777), "pune": (18.5204, 73.8567),
    "nashik": (19.9975, 73.7898), "aurangabad": (19.8762, 75.3433), "nagpur": (21.1458, 79.0882),
    "delhi": (28.7041, 77.1025), "new delhi": (28.6139, 77.2090), "noida": (28.5355, 77.3910),
    "gurugram": (28.4595, 77.0266), "gurgaon": (28.4595, 77.0266), "faridabad": (28.4089, 77.3178),
    "ludhiana": (30.9010, 75.8573), "jalandhar": (31.3260, 75.5762), "amritsar": (31.6340, 74.8723),
    "jaipur": (26.9124, 75.7873), "jodhpur": (26.2389, 73.0243), "kanpur": (26.4499, 80.3319),
    "lucknow": (26.8467, 80.9462), "agra": (27.1767, 78.0081), "moradabad": (28.8386, 78.7733),
    "kolkata": (22.5726, 88.3639), "howrah": (22.5958, 88.2636), "bhubaneswar": (20.2961, 85.8245),
    "jamshedpur": (22.8046, 86.2029), "ranchi": (23.3441, 85.3096), "patna": (25.5941, 85.1376),
    "bengaluru": (12.9716, 77.5946), "bangalore": (12.9716, 77.5946), "mysuru": (12.2958, 76.6394),
    "chennai": (13.0827, 80.2707), "coimbatore": (11.0168, 76.9558), "tiruppur": (11.1085, 77.3411),
    "madurai": (9.9252, 78.1198), "hyderabad": (17.3850, 78.4867), "visakhapatnam": (17.6868, 83.2185),
    "vijayawada": (16.5062, 80.6480), "kochi": (9.9312, 76.2673), "thiruvananthapuram": (8.5241, 76.9366),
    "indore": (22.7196, 75.8577), "bhopal": (23.2599, 77.4126), "raipur": (21.2514, 81.6296),
    "guwahati": (26.1445, 91.7362), "chandigarh": (30.7333, 76.7794), "dehradun": (30.3165, 78.0322),
    "goa": (15.2993, 74.1240), "panipat": (29.3909, 76.9635), "morbi": (22.8173, 70.8370),
}

# Representative point per state/UT (roughly the main industrial centre)
STATE_COORDS = {
    "gujarat": CITY_COORDS["ahmedabad"], "maharashtra": CITY_COORDS["mumbai"],
    "delhi": CITY_COORDS["delhi"], "haryana": CITY_COORDS["gurugram"], "punjab": CITY_COORDS["ludhiana"],
    "rajasthan": CITY_COORDS["jaipur"], "uttar pradesh": CITY_COORDS["kanpur"],
    "west bengal": CITY_COORDS["kolkata"], "odisha": CITY_COORDS["bhubaneswar"],
    "jharkhand": CITY_COORDS["jamshedpur"], "bihar": CITY_COORDS["patna"],
    "karnataka": CITY_COORDS["bengaluru"], "tamil nadu": CITY_COORDS["chennai"],
    "telangana": CITY_COORDS["hyderabad"], "andhra pradesh": CITY_COORDS["visakhapatnam"],
    "kerala": CITY_COORDS["kochi"], "madhya pradesh": CITY_COORDS["indore"],
    "chhattisgarh": CITY_COORDS["raipur"], "assam": CITY_COORDS["guwahati"],
    "chandigarh": CITY_COORDS["chandigarh"], "uttarakhand": CITY_COORDS["dehradun"],
    "goa": CITY_COORDS["goa"],
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points, in kilometres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def road_distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Approximate road distance: straight line times a typical Indian road circuity factor."""
    return haversine_km(lat1, lon1, lat2, lon2) * 1.3


def geocode(city: Optional[str] = None, state: Optional[str] = None) -> Optional[Tuple[float, float]]:
    """Resolve a city (preferred) or state name to coordinates; None if unknown."""
    if city:
        hit = CITY_COORDS.get(city.strip().lower())
        if hit:
            return hit
    if state:
        hit = STATE_COORDS.get(state.strip().lower())
        if hit:
            return hit
    return None
