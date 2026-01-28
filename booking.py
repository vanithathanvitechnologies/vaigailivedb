from fastapi import FastAPI, HTTPException, Request, status, Query
from pydantic import BaseModel
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from typing import List, Optional
import math
import hashlib
from firebase_admin import messaging, exceptions
import asyncio
from datetime import datetime
import random
import string
from contextlib import asynccontextmanager
import aiomysql
import configparser
from mysql.connector import Error
import base64
import pytz
import database


# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

DB_CONFIG = config['database']
trip_statuses = {}

# creates a Trip when a customer starts Booking - from Customer Flutter to Server
class TripCreate(BaseModel):
    trip_id: str
    customer_phone_number: str
    customer_start_latitude: str
    customer_start_longitude: str
    customer_end_latitude: str
    customer_end_longitude: str
    customer_start_address: str
    customer_end_address: str
    customer_trip_status: str
    trip_distance: Optional[str] = None

# sends the accepted or declined to customer only after a driver sends responce 
class TripResponse(BaseModel):
    id: str
    customer_name: str
    customer_phone_number: str
    customer_start_latitude: float
    customer_start_longitude: float
    customer_end_latitude: float
    customer_end_longitude: float
    customer_start_address: Optional[str] = None
    customer_end_address: Optional[str] = None
    customer_fcm_token: Optional[str] = None
    trip_status: Optional[str] = None
    trip_OTP: Optional[str] = None
    
    class Config:
        from_attributes = True

# Model for driver accepting or declining a trip
class DriverAcceptDecline(BaseModel):
    TripId: str
    TripStatus: str
    TotalFare: str
    phoneNumber: str
    DriverName: str  
    AutoNumber: str
    DriverLat: str
    DriverLong: str

class TripOTPVerify(BaseModel):
    TripId: str
    OTP: str
    ride_type: str

class TripOTPVerifyResponse(BaseModel):
    customer_phone_number: str
    customer_start_address: str
    customer_end_address: str

class NearbyDriver(BaseModel):
    name: str
    phone_number: str
    latitude: float
    longitude: float
    distance: float

class NearbyDriversResponse(BaseModel):
    message: Optional[str] = None
    drivers: Optional[List[NearbyDriver]] = None

class NotificationStatus(BaseModel):
    TripId: str
    Message: str

class TripRouteUpdate(BaseModel):
    tripId: str
    Driverlat: float
    Driverlong: float

class DriverLastTripRequest(BaseModel):
    driver_phone_number: str

# Allows checking the current status of a driver's trip
class TripStatusRequest(BaseModel):
    phone: str

# Add new model for the response
class DriverLastTripResponse(BaseModel):
    trip_id: str
    customer_name: str
    customer_phone_number: str
    customer_start_latitude: str
    customer_start_longitude: str
    customer_end_latitude: str
    customer_end_longitude: str
    start_address: str
    end_address: str
    trip_status: str
    timeStamp: str
    driver_name: str
    auto_number: str
    driver_phone: str
    is_arrived: str
    otp: str

class DriverTripDetailForRating(BaseModel):
    trip_id: str
    driver_name: str
    driver_phone_number: str
    start_address: str
    end_address: str
    trip_status: str
    timeStamp: str
    driver_image: str

class RatingResponse(BaseModel):
    status: str
    message: str
    trip_id: str
    rating: Optional[int] = None  # Optional rating
    comments: Optional[str] = None  # Optional comments

class RatingError(BaseModel):
    detail: str
    error_type: str = "validation_error"

class ErrorResponse(BaseModel):
    detail: str
    error_type: str = "validation_error"
    field_errors: Optional[dict] = None


def dehash_otp(hashed_otp):
    # Try all possible 4-digit OTPs
    for i in range(10000):
        otp = f"{i:04d}"  # Format as 4-digit string
        if hashlib.md5(otp.encode()).hexdigest() == hashed_otp:
            return otp
    return None 

def generateTripOTP():
    # Generate a 4-digit OTP
    otp = ''.join(random.choices(string.digits, k=4))
    
    # Create MD5 hash of the OTP
    md5_hash = hashlib.md5(otp.encode()).hexdigest()
    return md5_hash, otp




     
def get_base64_image(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')


async def setup_error_handlers(app: FastAPI):
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        error_messages = []
        for error in exc.errors():
            error_location = " -> ".join(str(loc) for loc in error["loc"])
            error_messages.append({
                "field": error_location,
                "message": error["msg"],
                "error_type": error["type"]
            })
            
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": "Validation Error",
                "errors": error_messages
            }
        )

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception):
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Internal Server Error",
                "message": str(exc)
            }
        )
    

#Step 2 Create Trip 
async def setup_api_routes(app: FastAPI):
    @app.post("/Booking/Create/", response_model=TripResponse)
    async def create_trip(trip: TripCreate):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:

                    # Step 1: Get customer info
                    await cursor.execute(
                        "SELECT customerName, customerFCM FROM customerInfo WHERE customerPhoneNumber = %s",
                        (trip.customer_phone_number,)
                    )
                    customer_info = await cursor.fetchone()
                    if not customer_info:
                        return JSONResponse(status_code=402, content={"detail": "Customer information not found."})

                    # Step 2: Use the provided query to fetch nearest drivers
                    await cursor.execute(
                        """
                        SELECT 
                            d.Id, 
                            d.Name, 
                            d.PhoneNumber, 
                            s.kmsearch, 
                            d.driverLatitude, 
                            d.driverLongitude,
                            (6371 * acos(
                                cos(radians(%s)) * cos(radians(d.driverLatitude)) 
                                * cos(radians(d.driverLongitude) - radians(%s)) 
                                + sin(radians(%s)) * sin(radians(d.driverLatitude))
                            )) AS distance
                        FROM 
                            driverLiveLocation d
                        JOIN 
                            searchLimit s ON d.search_limit_id = s.id
                        WHERE 
                            d.DutyStatus = 'OnDuty'
                        HAVING 
                            distance <= s.kmsearch
                        ORDER BY 
                            distance ASC
                        LIMIT 5
                        """,
                        (
                            trip.customer_start_latitude,
                            trip.customer_start_longitude,
                            trip.customer_start_latitude,
                        )
                    )

                    drivers = await cursor.fetchall()

                    # Step 3: If no drivers are available, return an error
                    if not drivers:
                        return JSONResponse(status_code=404, content={"detail": "No available drivers found."})

                    # Step 4: Insert trip driver history
                    insert_query = """
                    INSERT INTO trip_driver_history (
                        TripId,
                        first_driver, first_ride_type,
                        second_driver, second_ride_type,
                        third_driver, third_ride_type,
                        fourth_driver, fourth_ride_type,
                        fifth_driver, fifth_ride_type,
                        StartAddress, EndAddress,
                        created_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    """

                    values = [trip.trip_id]
                    for i in range(5):
                        if i < len(drivers):
                            values.append(drivers[i]["PhoneNumber"])
                            values.append("onduty")
                        else:
                            values.append(None)
                            values.append(None)

                    values.append(trip.customer_start_address)
                    values.append(trip.customer_end_address)
                    await cursor.execute(insert_query, tuple(values))
                    await connection.commit()

                    # Step 5: Generate OTP and insert into trips table
                    hashed_verification_code, verification_code = generateTripOTP()
                    local_tz = pytz.timezone('Asia/Kolkata')
                    current_timestamp = datetime.now(local_tz).strftime("%a, %b %d, %Y %H:%M:%S")
                    try:
                        await cursor.execute(
                            """
                            INSERT INTO trips (
                                CustomerName, PhoneNumber, StartLat, StartLong, EndLat, EndLong, FCMToken,
                                StartAddress, EndAddress, OTP, TripId, CustomerTripStatus, MessageStatus,
                                trip_distance, timeStamp, TotalFare, tripRatings, hasActiveTrip
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                customer_info['customerName'],
                                trip.customer_phone_number,
                                trip.customer_start_latitude,
                                trip.customer_start_longitude,
                                trip.customer_end_latitude,
                                trip.customer_end_longitude,
                                customer_info['customerFCM'],
                                trip.customer_start_address,
                                trip.customer_end_address,
                                hashed_verification_code,
                                trip.trip_id,
                                "Accepted",
                                "Not Sent",
                                trip.trip_distance or "0",
                                current_timestamp,
                                "0.0",
                                "0",
                                1
                            )
                        )
                    except Exception as insert_error:
                        print(f"Error inserting into trips table: {insert_error}")
                        raise insert_error

                    await connection.commit()

                    # Step 6: Notify drivers
                    driver_phone_numbers = [driver["PhoneNumber"] for driver in drivers]
                    await send_fcm_notification(driver_phone_numbers)

                    # Step 7: Update status
                    trip_statuses[trip.trip_id] = "pending"
                    return TripResponse(
                        id=trip.trip_id,
                        phone=trip.customer_phone_number,
                        otp=verification_code,
                        status="Trip Created",
                        timestamp=current_timestamp,
                        customer_name=customer_info['customerName'],
                        customer_phone_number=trip.customer_phone_number,
                        customer_start_latitude=trip.customer_start_latitude,
                        customer_start_longitude=trip.customer_start_longitude,
                        customer_end_latitude=trip.customer_end_latitude,
                        customer_end_longitude=trip.customer_end_longitude
                    )


        except Exception as e:
            print("Exception occurred: Trip Create", e)
            return JSONResponse(status_code=500, content={"detail": f"Internal Server Error: {str(e)}"})


#Step 3 Send Fcm message to 5 drivers(Trip Notification)
    async def send_fcm_notification(driver_phone_numbers: List[str]):
        async for connection in database.get_db():
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                # Get FCM tokens
                query = """
                    SELECT PhoneNumber, FCM 
                    FROM driverLiveLocation 
                    WHERE PhoneNumber IN %s
                """
                await cursor.execute(query, (tuple(driver_phone_numbers),))
                fcm_records = await cursor.fetchall()

                if not fcm_records:
                    return
                tokens = [(driver["PhoneNumber"], driver["FCM"]) for driver in fcm_records if driver["FCM"]]

                if not tokens:
                    return

                # Send notifications and mark as 'InTrip'
                updated_phones = []
                for i in range(min(5, len(tokens))):  # Limit to 5 drivers
                    phone, token = tokens[i]
                    message = messaging.Message(
                        notification=messaging.Notification(
                            title="New Trip Assigned",
                            body="You have a new trip assignment. Please check the app."
                        ),
                        token=token
                    )

                    try:
                        response = messaging.send(message)
                        updated_phones.append(phone)  # Add to update list
                    except exceptions.FirebaseError as e:
                        print(f"Firebase error for {token}: {e}")
                    except Exception as e:
                        print(f"Error in send_fcm_notification -> sending notification to {token}: {e}")

                # Update DutyStatusIndex to 'InTrip'
                if updated_phones:
                    update_query = """
                        UPDATE driverLiveLocation 
                        SET DutyStatus = %s 
                        WHERE PhoneNumber IN %s
                    """
                    await cursor.execute(update_query, ("OffDuty", tuple(updated_phones)))
                    await connection.commit()
                   

 #Step 4 Get response from driver and update in trip
    @app.post("/Booking/Response/")
    async def driver_response(response: DriverAcceptDecline):
        try:  
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First check if trip exists and phone number matches any driver slots
                    await cursor.execute("""
                        SELECT * FROM trip_driver_history 
                        WHERE TripId = %s AND 
                        (%s IN (first_driver, second_driver, third_driver, fourth_driver, fifth_driver))
                    """, (response.TripId, response.phoneNumber))

                    trip_driver_history = await cursor.fetchone()

                    if not trip_driver_history:
                        return JSONResponse(
                            status_code=404,
                            content={"status": "Error", "message": "Trip not found or driver mismatch"}
                        )

                    # Check current status of the trip in the trips table
                    await cursor.execute("""
                        SELECT DriverTripStatus FROM trips
                        WHERE TripId = %s
                    """, (response.TripId,))
                    
                    trip_status = await cursor.fetchone()
                    
                    if not trip_status:
                        return JSONResponse(
                            status_code=404,
                            content={"status": "Error", "message": "Trip not found"}
                        )
                    
                    current_status = trip_status["DriverTripStatus"]
                    
                    if response.TripStatus.lower() == "accepted":
                        # Only allow acceptance if current status is "Pending"
                        if current_status != "Pending":
                            return JSONResponse(
                                status_code=400,
                                content={"status": "AlreadyTaken", "message": "This trip has already been accepted by another driver"}
                            )
                        
                        # Update the trips table
                        await cursor.execute("""
                            UPDATE trips 
                            SET 
                                DriverName = %s, 
                                DriverPhoneNumber = %s, 
                                DriverTripStatus = 'Accepted',
                                AutoNumber = %s,
                                DriverLat = %s,
                                DriverLong = %s
                            WHERE TripId = %s AND DriverTripStatus = 'Pending'
                        """, (
                            response.DriverName, 
                            response.phoneNumber, 
                            response.AutoNumber,
                            response.DriverLat,
                            response.DriverLong,
                            response.TripId
                        ))
                        
                        # Check if update was successful (affected rows > 0)
                        if cursor.rowcount == 0:
                            return JSONResponse(
                                status_code=400,
                                content={"status": "AlreadyTaken", "message": "This trip has already been accepted by another driver"}
                            )

                        # Update the trip_driver_history table, set hasActiveTrip = 0
                        await cursor.execute("""
                            UPDATE trip_driver_history
                            SET hasActiveTrip = 0
                            WHERE TripId = %s
                        """, (response.TripId,))

                        await connection.commit()
                        return {
                            "status": "Accepted",
                            "message": "Driver accepted the trip successfully"
                        }

                    else:  # Driver declined
                        # Remove driver from tripdriverhistory
                        await cursor.execute("""
                            UPDATE trip_driver_history
                            SET 
                                first_driver = IF(first_driver = %s, NULL, first_driver),
                                second_driver = IF(second_driver = %s, NULL, second_driver),
                                third_driver = IF(third_driver = %s, NULL, third_driver),
                                fourth_driver = IF(fourth_driver = %s, NULL, fourth_driver),
                                fifth_driver = IF(fifth_driver = %s, NULL, fifth_driver)
                            WHERE TripId = %s
                        """, (response.phoneNumber, response.phoneNumber, response.phoneNumber,
                            response.phoneNumber, response.phoneNumber, response.TripId))

                        await connection.commit()
                        return {
                            "status": "Declined",
                            "message": "Trip declined by driver"
                        }

        except Exception as e:
            return JSONResponse(
                status_code=500,
                content={"status": "Error", "message": "An unexpected error occurred", "details": str(e)}
            )
        


    @app.post("/Booking/Notification/Status/")
    async def notification_status(status: NotificationStatus):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Update the messageStatus column for the given trip_id
                    await cursor.execute(
                        "UPDATE trips SET MessageStatus = %s WHERE TripId = %s",
                        (status.Message, status.TripId)
                    )
                    await connection.commit()

            return {"message": "Status updated successfully"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/Booking/Response/otpverify/", response_model=TripOTPVerifyResponse)
    async def trip_otp_verify(verify_data: TripOTPVerify):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch OTP, ride_type from trips and goto_count from driverLiveLocation
                    await cursor.execute(
                        """
                        SELECT 
                            t.OTP, 
                            t.DriverPhoneNumber, 
                            t.PhoneNumber, 
                            t.StartAddress, 
                            t.EndAddress,
                            d.goto_count 
                        FROM 
                            trips t
                        LEFT JOIN 
                            driverLiveLocation d 
                        ON 
                            t.DriverPhoneNumber = d.PhoneNumber
                        WHERE 
                            t.TripId = %s
                        """,
                        (verify_data.TripId,)
                    )
                    result = await cursor.fetchone()
                    if not result:
                        raise HTTPException(status_code=404, detail="Trip not found")

                    stored_hashed_otp = result['OTP']
                    driver_phone_number = result['DriverPhoneNumber']
                    customer_phone_number = result['PhoneNumber']
                    start_address = result['StartAddress']
                    end_address = result['EndAddress']
                    goto_count = result['goto_count']

                    # Hash the provided OTP
                    provided_hashed_otp = hashlib.md5(verify_data.OTP.encode()).hexdigest()

                    # Compare the hashed OTPs
                    if provided_hashed_otp == stored_hashed_otp:
                        # OTP is correct, update trip status to "Started"
                        await cursor.execute(
                            "UPDATE trips SET DriverTripStatus = 'Started', hasActiveTrip = %s WHERE TripId = %s",
                            (0, verify_data.TripId)
                        )

                        # Increment goto_count if ride_type is "gototrip" and goto_count <= 2
                        if verify_data.ride_type == "gototrip" and goto_count <= 1:
                            await cursor.execute(
                                "UPDATE driverLiveLocation SET goto_count = %s, goto_status = %s WHERE PhoneNumber = %s",
                                (goto_count + 1, 0, driver_phone_number)
                            )

                        await connection.commit()

                        return TripOTPVerifyResponse(
                            customer_phone_number=customer_phone_number,
                            customer_start_address=start_address,
                            customer_end_address=end_address
                        )
                    else:
                        raise HTTPException(status_code=400, detail="Invalid OTP")

        except Error as e:
            print("Error in /Booking/Response/otpverify/")
            raise HTTPException(status_code=500, detail=str(e))

 
        
    @app.post("/Driver/TripRoutes/")
    async def l(route_data: TripRouteUpdate):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First verify if this is an active trip
                    await cursor.execute(
                        "SELECT DriverTripStatus FROM trips WHERE TripId = %s",
                        (route_data.tripId,)
                    )
                    trip_status = await cursor.fetchone()
                    
                    if not trip_status:
                        return JSONResponse(status_code=404, content={"detail": "Trip not found"})
                    
                    if trip_status['DriverTripStatus'] in ['Completed']:
                        return JSONResponse(status_code=400, content={"detail": "Cannot update route for inactive trip"})
                    
                    local_tz = pytz.timezone('Asia/Kolkata')
                    # Insert the new route point
                    current_time = datetime.now(local_tz).strftime('%Y-%m-%d %H:%M:%S')
                    await cursor.execute(
                        """UPDATE trips
                        SET DriverLat = %s, DriverLong = %s
                        WHERE TripId = %s
                        """,
                        (route_data.Driverlat, route_data.Driverlong, route_data.tripId)
                    )
                    await connection.commit()         
                    return {
                        "status": "success",
                        "message": "Route point added successfully",
                        "timestamp": current_time
                    }
                    
        except Exception as e:
            # Log the error for debugging
            print(f"Unexpected error: {e}"),
            print("Error in /Driver/TripRoutes/")
            return JSONResponse(
                status_code=500,
                content={"detail": f"An unexpected error occurred: {str(e)}"}
            )
            


    @app.post("/Customer/LastTrip/", response_model=DriverLastTripResponse)
    async def get_driver_last_trip(request: DriverLastTripRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch the most recent trip for the driver
                    await cursor.execute(
                        """
                        SELECT 
                            TripId,
                            CustomerName,
                            PhoneNumber as CustomerPhoneNumber,
                            StartLat,
                            StartLong,
                            EndLat,
                            EndLong,
                            StartAddress,
                            EndAddress,
                            DriverTripStatus,
                            Id,
                            timeStamp,
                            DriverName,
                            DriverPhoneNumber,
                            AutoNumber,
                            is_Arrived,
                            OTP
                        FROM trips 
                        WHERE PhoneNumber = %s
                        ORDER BY Id DESC
                        LIMIT 1
                        """,
                        (request.driver_phone_number,)
                    )
                    trip_info = await cursor.fetchone()

                    if not trip_info:
                        raise HTTPException(
                            status_code=404,
                            detail="No trips found for this driver"
                        )

                    return DriverLastTripResponse(
                        trip_id=trip_info['TripId'],
                        customer_name=trip_info['CustomerName'],
                        customer_phone_number=trip_info['CustomerPhoneNumber'],
                        customer_start_latitude = trip_info['StartLat'],
                        customer_start_longitude = trip_info['StartLong'],
                        customer_end_latitude = trip_info['EndLat'],
                        customer_end_longitude = trip_info['EndLong'],
                        start_address=trip_info['StartAddress'],
                        end_address=trip_info['EndAddress'],
                        trip_status=trip_info['DriverTripStatus'],
                        timeStamp=trip_info['timeStamp'],
                        driver_name=trip_info.get('DriverName') or 'Unknown Driver',
                        auto_number=trip_info.get('AutoNumber') or 'Not Available',
                        driver_phone=trip_info.get('DriverPhoneNumber') or '',
                        is_arrived=trip_info.get('is_Arrived') or 'Pending',
                        otp = dehash_otp(trip_info.get('OTP'))  or 'Waiting for OTP...'
            
                    )

        except Error as e:
            raise HTTPException(status_code=500, detail=str(e))
        

        
    @app.get("/{trip_id}", response_model=RatingResponse,responses={422: {"model": ErrorResponse},404: {"model": ErrorResponse},500: {"model": ErrorResponse}})
    async def get_trip_details(trip_id: str,Rating: Optional[str] = Query(..., description="Rating for the trip"), Comments: Optional[str] = Query(None, description="Comments for the trip")):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First check if trip exists
                    await cursor.execute(
                        "SELECT TripId FROM trips WHERE TripId = %s",
                        (trip_id,)
                    )
                    trip = await cursor.fetchone()                    
                    if not trip:
                        raise HTTPException(
                            status_code=status.HTTP_404_NOT_FOUND,
                            detail=f"Trip with ID {trip_id} not found"
                        )
                        
                    # Update the rating and/or comments if provided
                    updates = []
                    values = []
                    if Rating is not None:
                        updates.append("tripRatings = %s")
                        values.append(Rating)
                    if Comments is not None:
                        updates.append("Feedback = %s")
                        values.append(Comments)
                    
                    if updates:
                        query = f"UPDATE trips SET {', '.join(updates)} WHERE TripId = %s"
                        values.append(trip_id)
                        await cursor.execute(query, tuple(values))
                        await connection.commit()
                    # Prepare response
                    response_data = {
                        "status": "success",
                        "message": "Trip updated successfully",
                        "trip_id": trip_id
                    }
                    if Rating is not None:
                        response_data["rating"] = Rating
                    if Comments is not None:
                        response_data["comments"] = Comments
                
                    return RatingResponse(**response_data)

        except Error as db_err:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": f"Database error: {str(db_err)}"}
            )
        except ValueError as val_err:
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={
                    "detail": str(val_err),
                    "error_type": "validation_error",
                    "field_errors": {"ratings": str(val_err)}
                }
            )
        except Exception as e:
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": f"An unexpected error occurred: {str(e)}"}
            )

    @app.get("/{trip_id}", response_model=DriverTripDetailForRating)
    async def get_trip_details_by_id(trip_id: str):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Query the trip details for the given trip_id
                    await cursor.execute(
                        """
                        SELECT 
                            TripId,
                            DriverName,
                            DriverPhoneNumber,
                            StartAddress,
                            EndAddress,
                            DriverTripStatus,
                            timeStamp
                        FROM trips
                        WHERE TripId = %s
                        """,
                        (trip_id,)
                    )
                    trip_info = await cursor.fetchone()
                    await cursor.execute(
                        """
                        SELECT profile_image_path 
                        FROM DriverInfo 
                        WHERE driverPhoneNumber = %s
                        """,
                        (trip_info['DriverPhoneNumber'],)
                    )
                    driver_info = await cursor.fetchone()
                    driver_image_path = driver_info['profile_image_path'] if driver_info else None
                    driver_image = get_base64_image(driver_image_path) if driver_image_path else None
                    if not trip_info:
                        raise HTTPException(status_code=404, detail="Trip not found")

                    return DriverTripDetailForRating(
                        trip_id=trip_info['TripId'],
                        driver_name=trip_info['DriverName'],
                        driver_phone_number=trip_info['DriverPhoneNumber'],
                        start_address=trip_info['StartAddress'],
                        end_address=trip_info['EndAddress'],
                        trip_status=trip_info['DriverTripStatus'],
                        timeStamp=trip_info['timeStamp'],
                        driver_image=driver_image
                    )

        except Exception as e:
            print("Error in get_trip_details_by_id")
            raise HTTPException(status_code=500, detail=str(e))  