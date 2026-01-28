from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import requests
import random
import logging
from mysql.connector import Error
from datetime import datetime
import configparser
import database
import hashlib

# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

DB_CONFIG = config['database']

# SMS Gateway API Configuration
SMS_API_URL = config["otp"]["api_url"]
API_KEY = config["otp"]["Customer_api_key"]
SENDER_ID = "VA1GAI"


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

def send_otp_sms(phone_number: str, otp: str):
    """Send OTP via SMS Gateway API."""
    try:
        #message = f"Hi! Your OTP is {otp}. Use this code to verify your number. Thanks for choosing TechordPrime!"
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
async def otp_verify(app: FastAPI):
    @app.post("/driver/PhoneVerify")
    async def phone_verify(request: PhoneVerificationRequest):
        """Handle phone verification and OTP sending."""
        async for connection in database.get_db():  # Correct async generator usage
            async with connection.cursor() as cursor:
                try:
                    # Ensure correct phone number format
                    if not request.phone_number.startswith("+91"):
                        request.phone_number = "+91" + request.phone_number
                    # Check if phone number already exists
                    await cursor.execute("SELECT otp FROM authentication WHERE phone_number = %s", (request.phone_number,))
                    existing_user = await cursor.fetchone()

                    # Generate and send OTP
                    otp = generate_otp()
                    hashed_otp = hash_otp(otp)
                    
                    if existing_user:
                        # Update existing OTP
                        await cursor.execute(
                            "UPDATE authentication SET otp = %s, created_at = %s WHERE phone_number = %s",
                            (hashed_otp, datetime.now(), request.phone_number)
                        )
                    else:
                        # Insert new OTP entry
                        await cursor.execute(
                            "INSERT INTO authentication (phone_number, otp, created_at) VALUES (%s, %s, %s)",
                            (request.phone_number, hashed_otp, datetime.now())
                        )

                    await connection.commit()  # Ensure commit is awaited
                    send_otp_sms(request.phone_number, otp)
                    
                    return {
                        "status": "success",
                        "message": "OTP sent successfully"
                    }
                except Exception as e:
                    await connection.rollback()  # Ensure rollback is awaited
                    logging.error(f"Error in phone verification: {str(e)}")
                    raise HTTPException(status_code=500, detail=str(e))

    @app.post("/driver/authotpverify")
    async def auth_otp_verify(request: AuthOTPRequest):
        """Verify OTP and authenticate user."""
        if not request.phone_number.startswith("+91"):
            request.phone_number = "+91" + request.phone_number

        async for connection in database.get_db(): 
            async with connection.cursor() as cursor:

                try:
                    await cursor.execute("SELECT otp FROM authentication WHERE phone_number = %s", (request.phone_number,))
                    user_data = await cursor.fetchone()
                    if not user_data:
                        raise HTTPException(status_code=404, detail="Phone number not registered.")

                    if user_data['otp'] != request.hash_otp:
                        raise HTTPException(status_code=400, detail="Invalid OTP")
                    await connection.commit()

                    return {
                        "status": "success",
                        "message": "OTP verified successfully",
                        "data": {
                            "phone_number": request.phone_number
                        }
                    }
                except HTTPException as http_error:
                    print("HTTPException raised:", http_error)
                    raise http_error
                except Exception as e:
                    logging.error(f"Error in OTP verification: {str(e)}")
                    raise HTTPException(status_code=500, detail=str(e))
