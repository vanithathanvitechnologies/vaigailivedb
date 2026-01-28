from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from typing import Optional
import configparser
from contextlib import asynccontextmanager
import aiomysql
from datetime import datetime
import logging
from urllib.parse import unquote
import database
from aiomysql import Error

config = configparser.ConfigParser()
config.read("config.cfg")
DB_CONFIG = config['database']

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TripData(BaseModel):
    startTime: Optional[str] = None
    endTime: str
    pickup: str
    drop_location: str
    phoneNumber: str
    initialFare: str
    distance: str
    distanceFare: str
    waitingTime: str
    waitingFare: str
    totalFare: str
    duration: str
    peakfare: str
    farewithpeak: str
    tripId: Optional[str] = None
    rideType: str

class PerdayEarningRequest(BaseModel):
    phoneNumber: str
    date: str

# Define the Pydantic model for a request to delete a trip
class TripDeleteRequest(BaseModel):
    phonenumber: str
    billnumber: str

async def get_next_bill_number(phone_number: str, connection) -> str:
    async with connection.cursor() as cursor:
        # First check if there are any existing trips for this phone number
        check_trips_query = """
        SELECT COUNT(*) as trip_count 
        FROM billingdetails 
        WHERE phoneNumber = %s
        """
        await cursor.execute(check_trips_query, (phone_number,))
        result = await cursor.fetchone()
        existing_trips = result['trip_count']

        if existing_trips == 0:
            # This is the first trip for this user
            return f"1"
        else:
            # Get the highest bill number for this phone number
            get_max_query = """
            SELECT MAX(CAST(SUBSTRING_INDEX(tripId, '_', -1) AS UNSIGNED)) as max_bill
            FROM billingdetails
            WHERE phoneNumber = %s
            """
            await cursor.execute(get_max_query, (phone_number,))
            result = await cursor.fetchone()
            current_max = result['max_bill'] if result['max_bill'] is not None else 0
            return f"{current_max + 1}"

# Function to calculate and return trip details (total fare, total distance, total trips)
async def calculate_trip_details(phone_number: str, connection) -> dict:
    try:
        logger.info(f"Calculating trip details for phone number: {phone_number}")
        # Step 1: Retrieve the last trip for the given phone number
        async with connection.cursor() as cursor:
            query = """
            SELECT SUM(CAST(totalFare AS DECIMAL(10,2))) AS total_fare_sum,
                SUM(CAST(distance AS DECIMAL(10,2))) AS total_distance_sum,
                COUNT(*) AS total_trips
            FROM billingdetails 
            WHERE phoneNumber = %s
            """
            await cursor.execute(query, (phone_number,))
            result = await cursor.fetchone()

            if result is None or result['total_fare_sum'] is None or result['total_distance_sum'] is None:
                return {
                    "tripCount": 0,  # Return the most recent trip ID
                    "totalFare": 0.0,
                    "distance": 0.0
                } 

            total_fare_sum = float(result['total_fare_sum'])
            total_distance_sum = float(result['total_distance_sum'])
            trip_count = int(result['total_trips'])
            logger.info(f"Trip details for phone number {phone_number} - Total Fare: {total_fare_sum}, Total Distance: {total_distance_sum}, Total Trips: {trip_count}")

            return {
                "tripCount": trip_count,  # Return the most recent trip ID
                "totalFare": total_fare_sum,
                "distance": total_distance_sum
            }
    except Exception as e:
        logger.error(f"Error calculating trip details for phone number {phone_number}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error calculating trip details")

# Function to calculate daily totals for a given date and phone number
async def calculate_daily_totals(connection, phone_number, start_date):
    try:
        # Convert from "January 3, 2025" to the format matching your startTime column
        from datetime import datetime
        parsed_date = datetime.strptime(start_date, "%B %d, %Y")
        db_date = parsed_date.strftime("%-d-%b-%Y")  # Converts to "3-Jan-2025"
        logger.debug(f"Calculating daily totals with date: '{db_date}'")

        logger.info(f"Calculating daily totals for phone number {phone_number} on date {db_date}")
        # Calculate daily totals for the given phone number
        async with connection.cursor() as cursor:
            daily_totals_query = """
            SELECT 
                COUNT(*) AS dailyRide,
                COALESCE(SUM(CAST(distance AS DECIMAL(10,2))), 0.00) AS dailyDistance,
                COALESCE(SUM(CAST(totalFare AS DECIMAL(10,2))), 0.00) AS dailyFare
            FROM billingdetails
            WHERE LEFT(startTime, LOCATE(' ', startTime) - 1) = %s
            AND phoneNumber = %s
            """
            await cursor.execute(daily_totals_query, (db_date, phone_number,))
            daily_totals = await cursor.fetchone()

            # Create the response dictionary with correct key mapping
            daily_totals = {
                "perdayRide": int(daily_totals['dailyRide'] or 0),
                "perdayFare": float(daily_totals['dailyFare'] or 0.0),
                "perdayKM": float(daily_totals['dailyDistance'] or 0.0)
            }
            logger.info(f"Daily totals for phone number {phone_number} on {start_date} - Rides: {daily_totals['perdayRide']}, Fare: {daily_totals['perdayFare']}, Distance: {daily_totals['perdayKM']}")
            return daily_totals

    except Exception as e:
        logger.error(f"Error calculating daily totals for phone number {phone_number} on {start_date}: {str(e)}")
        return {"Error calculating daily totals"}

async def billing_routes(app: FastAPI):
    @app.post("/Ride/Billing_details/")
    async def receive_trip_data(trip_data: TripData):
        async for connection in database.get_db():
            try:
                # Get the next bill number for this user
                bill_number = await get_next_bill_number(trip_data.phoneNumber, connection)
                # logger.info(f"Bill Number", bill_number)
                
                async with connection.cursor() as cursor:
                    query = """
                    INSERT INTO billingdetails (
                        startTime, endTime, pickup, drop_location, phoneNumber, initialFare, distance, 
                        distanceFare, waitingTime, waitingFare, totalFare, duration, peakfare, 
                        farewithpeak, tripId, ridetype
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """
                    
                    await cursor.execute(query, (
                        trip_data.startTime, 
                        trip_data.endTime,
                        trip_data.pickup,
                        trip_data.drop_location,
                        trip_data.phoneNumber,
                        trip_data.initialFare,
                        trip_data.distance,
                        trip_data.distanceFare,
                        trip_data.waitingTime,
                        trip_data.waitingFare,
                        trip_data.totalFare,
                        trip_data.duration,
                        trip_data.peakfare,
                        trip_data.farewithpeak,
                        bill_number,
                        trip_data.rideType
                    ))
                    await connection.commit()

                async with connection.cursor() as cursor:
                    update_query = """
                    UPDATE trips
                    SET totalFare = %s
                    WHERE tripId = %s
                    """
                    await cursor.execute(update_query, (float(trip_data.totalFare), bill_number))
                    await connection.commit()
                    
                # Return response with the generated trip ID
                response_data = trip_data.dict()
                response_data['tripId'] = bill_number
                return {
                    "message": "Trip data received and saved successfully",
                    "tripData": response_data,
                    "billNumber": bill_number
                }

            except Exception as e:
                print(f"Error occurred while processing trip data: {e}")
                raise HTTPException(status_code=500, detail=f"Failed to save trip data: {str(e)}")

    # Handler for the /earnings/ endpoint to get earnings details
    @app.get("/earnings/")
    async def get_earnings(phone_number: str, date: str = None):
        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                logger.info(f"Fetching earnings for phone number: {phone_number} on date: {date}")
                phone_number = unquote(phone_number).strip()

                if not phone_number.startswith("+"):
                    phone_number = f"+{phone_number.strip()}"

                logger.debug(f"Sanitized phone number: {phone_number}")
                try:
                    logger.debug("Fetching trip details...")
                    # Step 1: Get trip details
                    trip_details = await calculate_trip_details(phone_number, connection)
                    
                    logger.debug("Fetching daily totals...")
                    # Step 2: Get daily totals
                    daily_totals = await calculate_daily_totals(connection, phone_number, date)

                    per_day_earnings = []

                    if date:
                        # Convert from "January 3, 2025" to "3-Jan-2025"
                        from datetime import datetime
                        parsed_date = datetime.strptime(date, "%B %d, %Y")
                        db_date = parsed_date.strftime("%-d-%b-%Y")

                        per_day_rows = []

                        logger.debug(f"Date filter for daily earnings: {db_date}")
                        per_day_query = """
                        SELECT 
                            startTime, endTime, pickup, drop_location, phoneNumber, initialFare, distance, 
                            distanceFare, waitingTime, waitingFare, totalFare, duration,
                            peakfare, farewithpeak,
                            tripId, ridetype,
                            dailyDistance, 
                            dailyFare, 
                            totalEarnings 
                        FROM billingdetails 
                        WHERE phoneNumber = %s 
                        AND LEFT(startTime, LOCATE(' ', startTime) - 1) = %s
                        ORDER BY TIME(STR_TO_DATE(startTime, '%%d-%%b-%%Y %%h:%%i %%p')) DESC
                        """
                        try:
                            logger.debug(f"Executing query with parameters - phone: '{phone_number}', date: '{db_date}'")
                            await cursor.execute(per_day_query, (phone_number, db_date))
                            per_day_rows = await cursor.fetchall()
                            logger.debug(f"Fetched per-day earnings rows: {per_day_rows}")
                        except Exception as e:
                            logger.error(f"SQL execution error: {e}, params: phone_number={phone_number}, date={db_date}")

                        if not per_day_rows:
                            logger.warning(f"No earnings found for phone number {phone_number} on date {date}.")
                            per_day_earnings = []
                        else:
                            per_day_earnings = per_day_rows
                    
                    logger.info(f"Earnings data fetched successfully for phone number: {phone_number}")
                    # Step 3: Return combined data
                    return {
                        'total_earnings': trip_details,
                        'daily_totals': daily_totals,
                        'per_day_earnings': per_day_earnings
                    }
                except Exception as e:
                    logger.error(f"Error fetching earnings for phone number {phone_number}: {e}")
                    return JSONResponse(
                        status_code=500,
                        content={"message": "Error fetching earnings", "details": str(e)}
                    )
                
    # Define the /trip/delete endpoint to handle trip deletion requests
    @app.post("/trip/delete")
    async def delete_trip(request: TripDeleteRequest):
        phone_number = request.phonenumber
        bill_number = request.billnumber

        # Validate phone number format (add + if missing)
        if not phone_number.startswith("+"):
            phone_number = f"+{phone_number.strip()}"
        
        try:
            logger.info(f"Deleting trip with bill number {bill_number} for phone number {phone_number}")
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    logger.debug(f"Creating delete query for phone number {phone_number} and bill number {bill_number}")
                    # Step 1: Create delete query
                    delete_query = """
                    DELETE FROM billingdetails
                    WHERE phoneNumber = %s AND tripId = %s
                    """                    
                    
                    # Step 2: Execute delete query
                    await cursor.execute(delete_query, (phone_number, bill_number))
                    await connection.commit()

                    # Step 3: Check if row is deleted
                    if cursor.rowcount == 0:
                        logger.warning(f"No matching trip found to delete for phone number {phone_number} and bill number {bill_number}")
                        raise HTTPException(status_code=404, detail="No matching record found")

                    updated_totals = await calculate_trip_details(phone_number, connection)

                    update_earnings_query = """
                    INSERT INTO totalEarnings (Phone_Number, totalRide, totalKM, totalFare)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        totalRide = %s,
                        totalKM = %s,
                        totalFare = %s
                    """
                    await cursor.execute(update_earnings_query, (
                        phone_number,
                        updated_totals['tripCount'],
                        updated_totals['distance'],
                        updated_totals['totalFare'],
                        updated_totals['tripCount'],
                        updated_totals['distance'],
                        updated_totals['totalFare']
                    ))
                    await connection.commit()
                        
                    logger.info(f"Trip with bill number {bill_number} deleted successfully for phone number {phone_number}")
                    # Step 4: Return success message
                    return {"message": "Trip deleted successfully"}

        except Error as e:
            logger.error(f"Error deleting trip for phone number {phone_number}: {e}")
            raise HTTPException(status_code=500, detail="Error deleting trip")
