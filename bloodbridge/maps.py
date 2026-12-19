"""Optional Google Routes integration. Origin is never stored by this function."""
import httpx
from fastapi import HTTPException
from . import config

async def road_estimate(origin,destination):
    if not config.GOOGLE_ROUTES_SERVER_KEY:
        raise HTTPException(503,'Google Routes is not configured. Straight-line distance is still available.')
    def waypoint(lat,lon):
        return {'location':{'latLng':{'latitude':lat,'longitude':lon}}}
    body={'origin':waypoint(*origin),'destination':waypoint(*destination),'travelMode':'DRIVE','routingPreference':'TRAFFIC_UNAWARE'}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response=await client.post('https://routes.googleapis.com/directions/v2:computeRoutes',
                                      json=body,headers={'X-Goog-Api-Key':config.GOOGLE_ROUTES_SERVER_KEY,
                                      'X-Goog-FieldMask':'routes.distanceMeters,routes.duration'})
            response.raise_for_status()
            route=response.json()['routes'][0]
            return {'distance_km':round(route['distanceMeters']/1000,1),'minutes':round(float(route['duration'].removesuffix('s'))/60,1),'provider':'Google Routes','traffic_aware':False}
    except (httpx.HTTPError,ValueError,KeyError,IndexError,TypeError,ImportError):
        raise HTTPException(502,'Google Routes could not provide an estimate. Check configuration or try later.')
