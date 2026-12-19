"""Approximate distance calculation; no donor coordinates are made public."""
from math import radians, sin, cos, asin, sqrt
from .config import MATCH_RADIUS_KM

def distance_km(lat1, lon1, lat2, lon2):
    a, b = radians(lat1), radians(lat2)
    dlat, dlon = b-a, radians(lon2-lon1)
    h = sin(dlat/2)**2 + cos(a)*cos(b)*sin(dlon/2)**2
    return 6371 * 2 * asin(sqrt(min(1, max(0, h))))

def distance_to_hospital(donor, request):
    if donor['latitude'] is None or donor['longitude'] is None:
        return None
    return distance_km(donor['latitude'], donor['longitude'], request['hospital_latitude'], request['hospital_longitude'])

def in_matching_area(donor, request):
    distance = distance_to_hospital(donor, request)
    if distance is not None:
        return distance <= MATCH_RADIUS_KM
    return donor['city'].strip().casefold() == request['city'].strip().casefold()
