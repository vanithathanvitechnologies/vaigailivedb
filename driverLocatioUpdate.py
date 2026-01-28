from fastapi import FastAPI
from pydantic import BaseModel
from contextlib import asynccontextmanager
import aiomysql
import configparser
from datetime import datetime
import math
from fastapi.responses import JSONResponse
from urllib.parse import unquote
import pytz
import database
import logging


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)



# Allows checking the current status of a driver's trip
class TripStatusRequest(BaseModel):
    phone: str


class DriverLocationCreateAndUpdate(BaseModel):
    PhoneNumber: str
    Lat: float
    Long: float
    DutyStatus: str
    FCM: str

class DriverLocationResponse(BaseModel):
    Id: int
    PhoneNumber: str
    Lat: str
    Long: str
    DutyStatus: str
    LastUpdated: str
    FCM: str

    class Config:
        from_attributes = True

class DriverArrivalRequest(BaseModel):
    TripId: str
    phoneNumber: str
    currentlatitude: float
    currentlongitude: float

# Request model
class SaveGoToAddressRequest(BaseModel):
    CurrentPhoneNumber: str
    GoLat: float
    GoLang: float
    GoToAddress: str

class GetGoToAddressRequest(BaseModel):
    CurrentPhoneNumber: str

class UpdatePrimaryAddressRequest(BaseModel):
    phoneNumber: str
    address: str

class DeleteAddressRequest(BaseModel):
    phoneNumber: str
    address: str

# Pydantic model to parse input data
class GotoRequest(BaseModel):
    phonenumber: str
    gotostatus: str

config = configparser.ConfigParser()
config.read("config.cfg")
DB_CONFIG = config['database']

def haversine_distance(lat1, lon1, lat2, lon2):
    # Convert latitude and longitude from degrees to radians
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])

    # Haversine formula
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    r = 6371000  # Radius of Earth in meters
    return r * c  # Distance in meters

async def driver_location_update(app: FastAPI):
    @app.post("/Driver/LocationUpdate/", response_model=DriverLocationResponse)
    async def create_or_update_driver_location(location: DriverLocationCreateAndUpdate):
        try:
            async for connection in database.get_db():  # ✅ Correct way to get connection
           
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    local_tz = pytz.timezone('Asia/Kolkata')
                    current_time = datetime.now(local_tz).strftime('%Y-%m-%d %H:%M:%S')                   
                    # Check if the phone number already exists
                    await cursor.execute(
                        "SELECT * FROM driverLiveLocation WHERE PhoneNumber = %s",
                        (location.PhoneNumber,)
                    )
                    existing_record = await cursor.fetchone()
                    if existing_record:
                        await cursor.execute(
                            """
                            UPDATE driverLiveLocation
                            SET driverLatitude = %s, 
                                driverLongitude = %s, 
                                FCM = %s, 
                                DutyStatus = %s, 
                                timeStamp = %s, 
                                goto_status = CASE WHEN %s = 'OffDuty' THEN 0 ELSE goto_status END
                            WHERE PhoneNumber = %s
                            AND (driverLatitude != %s OR driverLongitude != %s OR FCM != %s OR DutyStatus != %s)
                            """,
                            (location.Lat, location.Long, location.FCM, location.DutyStatus, current_time, 
                            location.DutyStatus, location.PhoneNumber,
                            location.Lat, location.Long, location.FCM, location.DutyStatus)
                        )
                        await connection.commit()
                        location_data = {
                            'Id': "1",
                            'Name': existing_record['Name'],
                            'PhoneNumber': location.PhoneNumber,
                            'Lat': location.Lat,
                            'Long': location.Long,
                            'DutyStatus': location.DutyStatus,
                            'FCM': location.FCM,
                            'TimeStamp': current_time
                        }
                    else:
                        # First try to get the driver's name from DriverInfo table
                        await cursor.execute(
                            """
                            SELECT driverName AS Name, AutoNumber FROM DriverInfo WHERE driverPhoneNumber = %s
                            UNION
                            SELECT Name, AutoNumber FROM SuperAdmin WHERE phoneNumber = %s
                            UNION
                            SELECT adminName AS Name, AutoNumber FROM AdminInfo WHERE PhoneNumber = %s
                            LIMIT 1
                            """,
                            (location.PhoneNumber, location.PhoneNumber, location.PhoneNumber)
                        )
                        driver_record = await cursor.fetchone()                       
                        if not driver_record:
                            return JSONResponse(
                                status_code=404,
                                content={"detail": "Driver not found in either DriverInfo or SuperAdmin tables. Please ensure the driver is registered."}
                            )

                        # Insert new record
                        await cursor.execute(
                            """
                            INSERT INTO driverLiveLocation (PhoneNumber, driverLatitude, `driverLongitude`, FCM, DutyStatus, TimeStamp, Name, AutoNumber)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (location.PhoneNumber, location.Lat, location.Long, location.FCM, location.DutyStatus, current_time, driver_record['Name'], driver_record['AutoNumber'])
                        )
                        await connection.commit()
                        location_id = cursor.lastrowid
                       
                        # Check for duplicates and remove the older one if exists
                        await cursor.execute(
                            """
                            SELECT id FROM driverLiveLocation
                            WHERE PhoneNumber = %s
                            ORDER BY TimeStamp DESC
                            """,
                            (location.PhoneNumber,)
                        )
                        duplicate_records = await cursor.fetchall()
                       
                        if len(duplicate_records) > 1:
                            # Keep the latest record and delete others
                            duplicate_ids = [record['id'] for record in duplicate_records[1:]]
                            await cursor.execute(
                                """
                                DELETE FROM driverLiveLocation
                                WHERE id IN ({})
                                """.format(','.join(['%s'] * len(duplicate_ids))),
                                duplicate_ids
                            )
                            await connection.commit()
                       
                        location_data = {
                            'Id': location_id,
                            'Name': driver_record['Name'],
                            'PhoneNumber': location.PhoneNumber,
                            'Lat': location.Lat,
                            'Long': location.Long,
                            'DutyStatus': location.DutyStatus,
                            'FCM': location.FCM,
                            'TimeStamp': current_time
                        }

                    # Return the response model
                    return DriverLocationResponse(
                        Id=location_data['Id'],
                        PhoneNumber=location_data['PhoneNumber'],
                        Lat=str(location_data['Lat']),
                        Long=str(location_data['Long']),
                        DutyStatus=str(location_data['DutyStatus']),
                        FCM=location_data['FCM'],
                        LastUpdated=str(location_data['TimeStamp'])
                    )

        except Exception as e:
            print(f"Error: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={"detail": f"Internal Server Error: {str(e)}"}
            )

    @app.post("/Driver/ArrivedPickUpLocation/")
    async def arrived_pickup_location(request: DriverArrivalRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    # Query to fetch trip details
                    query = """
                    SELECT TripId, StartLat, StartLong FROM trips WHERE TripId = %s
                    """
                    await cursor.execute(query, (request.TripId,))
                    trip = await cursor.fetchone()   
                    if not trip:
                        return JSONResponse(status_code=404, content={"detail": "Trip not found"})

                    # Extract required data from the database
                    start_lat = float(trip['StartLat'])
                    start_long = float(trip['StartLong'])
                   
                    # Calculate distance using the haversine theorem
                    distance = haversine_distance(
                        request.currentlatitude, request.currentlongitude, start_lat, start_long
                    )
                    # Check if the driver has arrived
                    if distance <= 1000:  # Distance in meters
                        # Update DriverTripStatus in the trips table
                        update_query = """
                        UPDATE trips
                        SET is_Arrived = 'Arrived'
                        WHERE TripId = %s
                        """
                        await cursor.execute(update_query, (request.TripId,))
                        await connection.commit()

                        return JSONResponse(status_code=200, content={"status": "Reached", "distance": distance})
                    else:
                        return JSONResponse(status_code=200, content={"status": "Not Reached", "distance": distance})
        except Exception as e:
            return JSONResponse(status_code=500, content={"detail": f"Internal server error: {str(e)}"})



    @app.post("/checkFullTripStatus")
    async def check_full_trip_status(request: TripStatusRequest):
        try:
            phone = request.phone
            trip_data = None
            trip_has_active = 0
            trip_history_status = 0

            async for connection in database.get_db():
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    # ---------- Check latest trip from trips ----------
                    await cursor.execute(
                        """
                        SELECT 
                            t.*, 
                            d.FCM as DriverFCM, 
                            d.goto_status, 
                            d.cancel_count
                        FROM 
                            trips t
                        LEFT JOIN 
                            driverLiveLocation d ON t.DriverPhoneNumber = d.PhoneNumber
                        WHERE 
                            t.DriverPhoneNumber = %s
                        ORDER BY 
                            t.Id DESC
                        LIMIT 1
                        """,
                        (phone,)
                    )
                    latest_trip = await cursor.fetchone()

                    if latest_trip:
                        trip_data = {
                            key: str(value) if isinstance(value, datetime) else value
                            for key, value in latest_trip.items()
                        }
                        trip_has_active = int(trip_data.get("hasActiveTrip", 0) or 0)

                    # ---------- Check trip_driver_history ----------
                    await cursor.execute(
                        """
                        SELECT hasActiveTrip, TripId, StartAddress, EndAddress
                        FROM trip_driver_history
                        WHERE first_driver = %s
                        OR second_driver = %s
                        OR third_driver = %s
                        OR fourth_driver = %s
                        OR fifth_driver = %s
                        ORDER BY created_at DESC LIMIT 1;
                        """,
                        (phone, phone, phone, phone, phone)
                    )
                    history_result = await cursor.fetchone()

                    if history_result:
                        trip_history_status = int(history_result["hasActiveTrip"] or 0)

                        # If there is an active trip in history, return that
                        if trip_history_status == 1:
                            trip_id = history_result.get('TripId')
                            
                            # Fetch DriverTripStatus and CustomerTripStatus from trips table using TripId
                            await cursor.execute(
                                """
                                SELECT DriverTripStatus, CustomerTripStatus
                                FROM trips
                                WHERE TripId = %s
                                LIMIT 1;
                                """,
                                (trip_id,)
                            )
                            trip_status_result = await cursor.fetchone()

                            return {
                                "tripHasActive": trip_has_active,
                                "tripHistoryHasActive": trip_history_status,
                                "tripData": {
                                    "tripId": history_result.get('TripId'),
                                    "pickup": history_result.get('StartAddress', ''),
                                    "dropoff": history_result.get('EndAddress', ''),
                                    "DriverTripStatus": trip_status_result.get('DriverTripStatus') if trip_status_result else "",
                                    "CustomerTripStatus": trip_status_result.get('CustomerTripStatus') if trip_status_result else ""
                                }
                            }

            # ---------- Default response ----------
            response = {
                "tripHasActive": trip_has_active,
                "tripHistoryHasActive": trip_history_status,
            }

            if trip_data:
                response["tripData"] = {
                    "tripId": trip_data.get('TripId'),
                    "pickup": trip_data.get('StartAddress', ''),
                    "dropoff": trip_data.get('EndAddress', ''),
                    "DriverTripStatus": trip_data.get('DriverTripStatus', ''),
                    "CustomerTripStatus": trip_data.get('CustomerTripStatus', ''),
                    "customerName": trip_data.get('CustomerName', ''),
                    "customerPhone": trip_data.get('PhoneNumber', ''),
                    "customerFCM": trip_data.get('FCMToken', ''),
                    "driverFCM": trip_data.get('DriverFCM', ''),
                    "otp": trip_data.get('OTP', ''),
                    "trip_distance": trip_data.get('trip_distance', ''),
                    "is_Arrived": trip_data.get('is_Arrived', ''),
                    "cancel_count": trip_data.get('cancel_count', 0),
                    "ride_type": "goto" if trip_data.get('ride_type') == "goto" else "onduty"
                }

            return response

        except Exception as e:
            logger.error(f"Error while checking full trip status: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={"error": "An unexpected error occurred", "details": str(e)}
            )

