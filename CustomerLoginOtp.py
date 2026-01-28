from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import requests
import random
import logging
import mysql.connector
from mysql.connector import Error
from datetime import datetime
import configparser
import database
import hashlib
import uvicorn
import os
import pytz

# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

DB_CONFIG = config['database']

# Define timezone (don't set current time at module level)
ist = pytz.timezone('Asia/Kolkata')

# SMS Gateway API Configuration
SMS_API_URL = config["otp"]["api_url"]
API_KEY = config["otp"]["Customer_api_key"]
SENDER_ID = "VA1GAI"

TEST_PHONE_NUMBER = "+911234567891"
TEST_OTP = "123456"
ENABLE_TEST_MODE = os.getenv("ENABLE_TEST_MODE", "true").lower() == "true"

class PhoneVerificationRequest(BaseModel):
    phone_number: str

class AuthOTPRequest(BaseModel):
    phone_number: str
    hash_otp: str

def generate_otp():
    """Generate a 6-digit OTP."""
    return str(random.randint(100000, 999999))

def hash_otp(otp):
    return hashlib.md5(otp.encode()).hexdigest()

def get_current_ist_time():
    """Get current IST time."""
    return datetime.now(ist)

def send_otp_sms(phone_number: str, otp: str):
    """Send OTP via SMS Gateway API."""
    try:
        message = f"Hi! Your Vaigai Meter Auto OTP is {otp}. Use this code to verify your number. Thanks for choosing Vaigai Meter Auto !"

        payload = {
            "APIKey": API_KEY,
            "senderid": SENDER_ID,
            "channel": "2",
            "DCS": "0",
            "flashsms": "0",
            "number": phone_number,
            "text": message,
            "route": "1"
        }
        response = requests.get(SMS_API_URL, params=payload)

        if response.status_code != 200:
            logging.error(f"SMS sending failed: {response.text}")
            raise HTTPException(status_code=500, detail="Failed to send SMS")

        logging.info(f"OTP sent successfully to {phone_number}")
        return True
    except Exception as e:
        logging.error(f"Error sending SMS: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to send SMS: {str(e)}")

def _is_test_credential(phone_number: str, otp: str) -> bool:
    """Check if provided credentials match test credentials."""
    return (phone_number == TEST_PHONE_NUMBER and otp == TEST_OTP)

async def customer_otp_verify(app: FastAPI):
   
    @app.post("/Customer/PhoneVerify")
    async def phone_verify(request: PhoneVerificationRequest):
        """Handle phone verification and OTP sending."""
        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                try:
                    # Ensure correct phone number format
                    if not request.phone_number.startswith("+91"):
                        request.phone_number = "+91" + request.phone_number
                   
                    # Get current time for this operation
                    current_time = get_current_ist_time()
                   
                    # Handle test phone number - don't send real SMS
                    if ENABLE_TEST_MODE and request.phone_number == TEST_PHONE_NUMBER:
                        # Store test OTP in database for consistency
                        hashed_test_otp = hash_otp(TEST_OTP)
                       
                        await cursor.execute("SELECT otp FROM CustomerAuth WHERE phone_number = %s", (request.phone_number,))
                        existing_user = await cursor.fetchone()
                       
                        if existing_user:
                            # Update existing OTP with current time
                            await cursor.execute("UPDATE CustomerAuth SET otp = %s, created_at = %s WHERE phone_number = %s",
                                                (hashed_test_otp, current_time, request.phone_number))
                        else:
                            # Insert new OTP entry with current time
                            await cursor.execute("INSERT INTO CustomerAuth (phone_number, otp, created_at) VALUES (%s, %s, %s)",
                                                (request.phone_number, hashed_test_otp, current_time))
                       
                        await connection.commit()
                       
                        return {
                            "status": "success",
                            "message": "OTP sent successfully"
                        }
                   
                    # Check if phone number already exists
                    await cursor.execute("SELECT otp FROM CustomerAuth WHERE phone_number = %s", (request.phone_number,))
                    existing_user = await cursor.fetchone()
                   
                    # Generate and send OTP
                    otp = generate_otp()
                    hashed_otp = hash_otp(otp)
                   
                    if existing_user:
                        # Update existing OTP with current time
                        await cursor.execute("UPDATE CustomerAuth SET otp = %s, created_at = %s WHERE phone_number = %s",
                                            (hashed_otp, current_time, request.phone_number))
                    else:
                        # Insert new OTP entry with current time
                        await cursor.execute("INSERT INTO CustomerAuth (phone_number, otp, created_at) VALUES (%s, %s, %s)",
                                            (request.phone_number, hashed_otp, current_time))
                   
                    await connection.commit()
                   
                    send_otp_sms(request.phone_number, otp)
                   
                    return {
                        "status": "success",
                        "message": "OTP sent successfully"
                    }
                   
                except Exception as e:
                    await connection.rollback()
                    logging.error(f"Error in phone verification: {str(e)}")
                    raise HTTPException(status_code=500, detail=str(e))

    @app.post("/Customer/authotpverify")
    async def auth_otp_verify(request: AuthOTPRequest):
        """Verify OTP and authenticate user."""
        if not request.phone_number.startswith("+91"):
            request.phone_number = "+91" + request.phone_number

        # Check for test credentials first (server-side only)
        if ENABLE_TEST_MODE and request.phone_number == TEST_PHONE_NUMBER:
            test_otp_hash = hash_otp(TEST_OTP)
            if request.hash_otp == test_otp_hash:
                return {
                    "status": "success",
                    "message": "OTP verified successfully",
                    "data": {
                        "phone_number": request.phone_number,
                        "create_at": get_current_ist_time(),
                        "is_test": True
                    }
                }
            else:
                raise HTTPException(status_code=400, detail="Invalid OTP")

        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                try:
                    await cursor.execute("SELECT otp, created_at FROM CustomerAuth WHERE phone_number = %s", (request.phone_number,))
                    user_data = await cursor.fetchone()
                   
                    if not user_data:
                        raise HTTPException(status_code=404, detail="Phone number not registered.")

                    # Check OTP expiration (60 seconds)
                    otp_created_time = user_data['created_at']
                    current_time = get_current_ist_time()
                    
                    # Convert to timezone-aware datetime if the stored time is naive
                    if otp_created_time.tzinfo is None:
                        otp_created_time = ist.localize(otp_created_time)
                    
                    # Calculate time difference
                    time_difference = current_time - otp_created_time
                    
                    # Check if OTP is expired (more than 60 seconds old)
                    if time_difference.total_seconds() > 60:
                        raise HTTPException(status_code=400, detail="OTP expired. Please request a new OTP.")

                    # Check if OTP matches
                    if user_data['otp'] != request.hash_otp:
                        raise HTTPException(status_code=400, detail="Invalid OTP")

                    await connection.commit()

                    return {
                        "status": "success",
                        "message": "OTP verified successfully",
                        "data": {
                            "phone_number": request.phone_number,
                            "create_at": user_data["created_at"]
                        }
                    }
                except HTTPException as http_error:
                    print("HTTPException raised:", http_error)
                    raise http_error
                except Exception as e:
                    logging.error(f"Error in OTP verification: {str(e)}")
                    raise HTTPException(status_code=500, detail=str(e))