from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from typing import List, Optional
from firebase_admin import messaging, exceptions
from datetime import datetime
from contextlib import asynccontextmanager
import configparser
from mysql.connector import Error
import database

# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

DB_CONFIG = config['database']
trip_statuses = {}  
   
class TripCancelRequest(BaseModel):
    trip_id: str
    user_type: Optional[str] = None  
class DeclineTripRequest(BaseModel):
    trip_id: str

class DriverTripsRequest(BaseModel):
    customer_phone_number: str

class DriverTripDetail(BaseModel):
    trip_id: str
    driver_name: str
    driver_phone_number: str
    start_address: str
    end_address: str
    trip_status: str
    timeStamp: str
    totalfare: str
    ratings: str
class PhoneNumberRequest(BaseModel):
    Phone_Number: str

class DriverCancelRequest(BaseModel):
    TripId: str
    TripStatus: str
    PhoneNumber: str
class TripUpdateRequest(BaseModel):
    TripId: str
    TripStatus: str
    TripFare: str
    BillNumber: Optional[str] = None
    TripKM: Optional[str] = None
    TripDuration: Optional[str] = None

class Arrived(BaseModel):
    TripId: str
    phoneNumber: str
    is_Arrived: str
class TripCancelResponse(BaseModel):
    message: str
class DestinationResponse(BaseModel):
    endLatitude: str
    endLongitude: str

class DestinationRequest(BaseModel):
    globalTripId: str
    phoneNumber: str

async def bookingactivity(app: FastAPI):
    @app.post("/cancel_trip/", response_model=TripCancelResponse)
    async def cancel_trip(cancel_data: TripCancelRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch the trip details to ensure it exists and to notify the driver and customer
                    await cursor.execute(
                        """
                        SELECT PhoneNumber, DriverPhoneNumber, FCMToken, DriverName, 
                               DriverLat, DriverLong, DriverTripStatus 
                        FROM trips 
                        WHERE TripId = %s
                        """,
                        (cancel_data.trip_id,)
                    )
                    trip_info = await cursor.fetchone()

                    if not trip_info:
                        return JSONResponse(
                            status_code=404,
                            content={"detail": "Trip not found"}
                        )

                    # Check if the trip is already completed or cancelled
                    if trip_info['DriverTripStatus'] in ['Completed']:
                        return JSONResponse(
                            status_code=400,
                            content={"detail": "Cannot cancel a completed or already cancelled trip"}
                        )

                    # Prepare the update query
                    if cancel_data.user_type:
                        # If user_type is provided, update finalDeclained
                        await cursor.execute(
                            """
                            UPDATE trips 
                            SET CustomerTripStatus = %s, 
                                DriverTripStatus = %s, 
                                hasActiveTrip = 0, 
                                finalDeclained = %s 
                            WHERE TripId = %s
                            """,
                            ("Declined", "Declined", cancel_data.user_type, cancel_data.trip_id)
                        )
                    else:
                        # If no user_type, update trip status without changing finalDeclained
                        await cursor.execute(
                            """
                            UPDATE trips 
                            SET CustomerTripStatus = %s, 
                                DriverTripStatus = %s, 
                                hasActiveTrip = 0 
                            WHERE TripId = %s
                            """,
                            ("Declined", "Declined", cancel_data.trip_id)
                        )

                    # Also update trip_driver_history to deactivate trip
                    await cursor.execute(
                        """
                        UPDATE trip_driver_history 
                        SET hasActiveTrip = 0 
                        WHERE TripId = %s
                        """,
                        (cancel_data.trip_id,)
                    )

                    await connection.commit()

                    return TripCancelResponse(message=f"Trip {cancel_data.trip_id} cancelled successfully")

        except Error as e:
            return JSONResponse(
                status_code=500,
                content={"detail": str(e)}
            )


    @app.post("/decline_trip/", response_model=TripCancelResponse)
    async def decline_trip(decline_data: DeclineTripRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch the trip details to ensure it exists
                    await cursor.execute(
                        "SELECT DriverTripStatus FROM trips WHERE TripId = %s",
                        (decline_data.trip_id,)
                    )
                    trip_info = await cursor.fetchone()

                    if not trip_info:
                        return JSONResponse(
                            status_code=404, 
                            content={"detail": "Trip not found"}
                        )
                    
                    # Check if the trip is already completed
                    if trip_info['DriverTripStatus'] in ['Completed']:
                        return JSONResponse(
                            status_code=400, 
                            content={"detail": "Cannot decline a completed trip"}
                        )
                    
                    # Update the trip status to declined in the 'trips' table
                    await cursor.execute(
                        """
                        UPDATE trips 
                        SET CustomerTripStatus = %s, 
                            DriverTripStatus = %s, 
                            hasActiveTrip = 0, 
                            finalDeclained = %s 
                        WHERE TripId = %s
                        """,
                        ("Declined", "Declined", "Not_Attend", decline_data.trip_id)
                    )

                    # Also update hasActiveTrip in the 'trip_driver_history' table
                    await cursor.execute(
                        """
                        UPDATE trip_driver_history 
                        SET hasActiveTrip = 0 
                        WHERE TripId = %s
                        """,
                        (decline_data.trip_id,)
                    )

                    await connection.commit()

                    return TripCancelResponse(message=f"Trip {decline_data.trip_id} declined successfully")

        except Error as e:
            return JSONResponse(
                status_code=500, 
                content={"detail": str(e)}
            )


    @app.post("/Customer/RideHistory/", response_model=List[DriverTripDetail])
    async def get_all_trips(request: DriverTripsRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Query all trips for the specified driver phone number
                    await cursor.execute(
                        """
                        SELECT 
                            TripId,
                            DriverName,
                            DriverPhoneNumber as DriverPhoneNumber,
                            StartAddress,
                            EndAddress,
                            DriverTripStatus,
                            Id,
                            timeStamp,
                            TotalFare,
                            tripRatings
                        FROM trips 
                        WHERE PhoneNumber = %s AND DriverTripStatus = 'Completed'
                        ORDER BY Id DESC
                        """,
                        (request.customer_phone_number,)
                    )
                    trips = await cursor.fetchall()

                    if not trips:
                        return JSONResponse(
                            content={"message": "No trips found for this customer"},
                            status_code=404
                        )
                    # Format each trip's details
                    return [
                        DriverTripDetail(
                            trip_id=trip['TripId'],
                            driver_name=trip['DriverName'],
                            driver_phone_number=trip['DriverPhoneNumber'],
                            start_address=trip['StartAddress'],
                            end_address=trip['EndAddress'],
                            trip_status=trip['DriverTripStatus'],
                            timeStamp=trip['timeStamp'],
                            totalfare=trip['TotalFare'],
                            ratings=trip['tripRatings']
                        )
                        for trip in trips
                    ]

        except Error as e:
            print("Error in /Customer/RideHistory/")
            return JSONResponse(content={"message": str(e)}, status_code=500)


    @app.post("/customerfeedback/")
    async def get_customer_feedback(data: PhoneNumberRequest):
        """
        Fetch specific trip data (CustomerName, PhoneNumber, ratings, feedback) for a given phone number from the trips table.
        """
        phonenumber = data.Phone_Number
        query = """
            SELECT 
                BillId,
                TripKM,
                TripDuration,
                TotalFare,
                tripRatings,
                Feedback,
                timeStamp
            FROM trips
            WHERE DriverPhoneNumber = %s
        """

        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    await cursor.execute(query, (phonenumber,))
                    trips = await cursor.fetchall()
                    if not trips:
                        print(f"No trips found for phone number: {phonenumber}")
                        return JSONResponse(status_code=200, content={"message": "No trips found."})
                    return {"phonenumber": phonenumber, "trips": trips}

        except Exception as e:
            print(f"Error in /customerfeedback/ -> fetching trips: {str(e)}")
            return JSONResponse(status_code=500, content={"error": "Internal server error", "details": str(e)})
        
    @app.post("/Booking/DriverCancel/")
    async def driver_cancel(request: DriverCancelRequest):
        """Driver cancels a trip, updates status, and increases cancel count."""
        async for connection in database.get_db():  # Correct async generator usage
            async with connection.cursor() as cursor:
                try:
                    await cursor.execute(
                        "SELECT cancel_count FROM driverLiveLocation WHERE PhoneNumber = %s",
                        (request.PhoneNumber,)
                    )
                    driver_data = await cursor.fetchone()
                    if not driver_data:
                        raise HTTPException(status_code=404, detail="Driver record not found")

                    # Update DriverTripStatus in trips table
                    await cursor.execute(
                        "UPDATE trips SET DriverTripStatus = %s, hasActiveTrip = 0, finalDeclained = 'Driver' WHERE TripId = %s",
                        (request.TripStatus, request.TripId)
                    )
                    return {
                        "status": "success",
                        "message": "Trip cancellation updated",
                        "data": {
                            "phone_number": request.PhoneNumber,
                            
                        }
                    }

                except HTTPException as http_error:
                    raise http_error
                except Exception as e:
                    print("Error in /Booking/DriverCancel/")
                    # logging.error(f"Error in trip cancellation: {str(e)}")
                    raise HTTPException(status_code=500, detail="Internal Server Error")    

    @app.post("/Booking/TripCompleted/")
    async def trip_completed(trip_update: TripUpdateRequest):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Base query and values
                    query = """
                    UPDATE trips
                    SET DriverTripStatus = %s,
                        TotalFare = %s
                    """
                    values = [trip_update.TripStatus, trip_update.TripFare]

                    # Conditionally add TripKM and TripDuration
                    if trip_update.TripKM is not None:
                        query += ", TripKM = %s"
                        values.append(trip_update.TripKM)
                    if trip_update.TripDuration is not None:
                        query += ", TripDuration = %s"
                        values.append(trip_update.TripDuration)
                    if trip_update.BillNumber is not None:
                        query += ", BillId = %s"
                        values.append(trip_update.BillNumber)


                    # Add WHERE clause
                    query += " WHERE TripId = %s"
                    values.append(trip_update.TripId)

                    # Execute query
                    await cursor.execute(query, tuple(values))
                    await connection.commit()

                    if cursor.rowcount == 0:
                        return JSONResponse(content={"message": "Trip not found"}, status_code=404)

                return JSONResponse(content={"message": "Trip updated successfully"}, status_code=200)
        except Exception as e:
            return JSONResponse(content={"message": str(e)}, status_code=500)
        

    @app.post("/Booking/is_Arrived/")
    async def driver_response(response: Arrived):
        # logger.info(f"Driver response received for Trip ID: {response.TripId}, Phone: {response.phoneNumber}")
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First, verify the trip exists and get current status
                    await cursor.execute(
                        """
                        SELECT * FROM trips 
                        WHERE TripId = %s AND DriverPhoneNumber = %s
                        """, 
                        (response.TripId, response.phoneNumber)
                    )
                    trip = await cursor.fetchone()

                    if not trip:
                        # logger.warning(f"No matching trip found for Trip ID {response.TripId} and Phone {response.phoneNumber}")
                        return JSONResponse(
                            status_code=404, 
                            content={"status": "Error", "message": "Trip not found or driver mismatch"}
                        )

                    # Update based on driver's response
                    if response.is_Arrived.lower() == "arrived":
                        # logger.info(f"Driver {response.phoneNumber} accepted the trip.")
                        await cursor.execute(
                            """
                            UPDATE trips 
                            SET is_Arrived = 'Arrived'
                            WHERE TripId = %s
                            """,
                            (response.TripId,)
                        )

                        # Commit the changes
                        await connection.commit()

                        return {
                            "status": "Arrived", 
                            "message": "Driver Arrived"
                        }

        except Exception as e:
            # logger.error(f"Error in driver response for Trip ID {response.TripId}: {str(e)}")
            return JSONResponse(
                status_code=500, 
                content={"status": "Error", "message": "An unexpected error occurred", "details": str(e)}
            )

    @app.post("/Driver/get-destination/", response_model=DestinationResponse)
    async def get_destination(request: DestinationRequest):
        try:
            # Get database connection
            async for connection in database.get_db():
                async with connection.cursor() as cursor:                    
                    # Execute query with parameters
                    await cursor.execute(
                        """
                        SELECT EndLat, EndLong 
                        FROM trips 
                        WHERE TripId = %s AND DriverPhoneNumber = %s
                        """, 
                        (request.globalTripId, request.phoneNumber)
                    )
                    result = await cursor.fetchone()
                    
                    # Close database connection
                    await connection.commit()

                    if result is None:
                        raise HTTPException(
                            status_code=404,
                            detail="Trip not found"
                        )

                    # Return successful response
                    return DestinationResponse(
                        endLatitude=result['EndLat'],
                        endLongitude=result['EndLong']
                    )

        except Exception as e:
            print("Error in /Driver/get-destination/")
            print(f"Error: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="Internal server error"
            )

  