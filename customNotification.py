from fastapi import FastAPI, HTTPException, BackgroundTasks, Query
from pydantic import BaseModel
from typing import List, Optional
from contextlib import asynccontextmanager
import aiomysql
import configparser
from datetime import datetime
import firebase_admin
from firebase_admin import credentials, messaging
import asyncio
import database

config = configparser.ConfigParser()
config.read("config.cfg")
DB_CONFIG = config['database']

# New message model for broadcast
class BroadcastMessage(BaseModel):
    title: str
    body: str
    data: Optional[dict] = None

class NotificationResponse(BaseModel):
    id: int
    title: str
    body: str
    timestamp: datetime
    
# Define the response model
class APIConfigResponse(BaseModel):
    BaseURL: str
    SockeUrl: str
    RideHistory: str
    CustomerProfileUpdate: str
    CustomerNotification: str
    nearbyAutosUrl: str
    swapDriver: str
    bookingUrl: str
    url: str
    checktripstatus: str
    apiKey: str
    googleapi: str

async def save_notification(connection, message: BroadcastMessage):
    """Save notification details to the database"""
    async with connection.cursor() as cursor:
        query = """
        INSERT INTO CustomNotification 
        (Title, Body, timestamp) 
        VALUES (%s, %s, %s)
        """
        await cursor.execute(
            query, 
            (message.title, message.body, datetime.now())
        )
        await connection.commit()
        return cursor.lastrowid

async def send_fcm_message(fcm_token: str, message: BroadcastMessage):
    """Helper function to send FCM message to a single token"""
    try:
        app = firebase_admin.get_app("booking_app")
        message_data = messaging.Message(
            notification=messaging.Notification(
                title=message.title,
                body=message.body,
            ),
            data=message.data,
            token=fcm_token,
        )
        response = messaging.send(message_data, app=app)
        return response
    except Exception as e:
        print(f"Error send_fcm_message ->  sending message to token {fcm_token}: {str(e)}")
        return None

async def broadcast_to_customers(message: BroadcastMessage):
    """Background task to send messages to all customers"""
    try:
        async for connection in database.get_db():
            # First save the notification details
            notification_id = await save_notification(connection, message)
            
            async with connection.cursor() as cursor:
                # Fetch all customer FCM tokens
                await cursor.execute("SELECT customerFCM FROM customerInfo WHERE customerFCM IS NOT NULL")
                tokens = await cursor.fetchall()
                
                # Send messages concurrently
                tasks = [
                    send_fcm_message(token['customerFCM'], message)
                    for token in tokens
                    if token['customerFCM']
                ]
                
                results = await asyncio.gather(*tasks, return_exceptions=True)
                
                # Count successful sends
                successful_sends = sum(1 for r in results if r is not None)
                return {
                    "notification_id": notification_id,
                    "total_customers": len(tokens),
                    "successful_sends": successful_sends,
                    "failed_sends": len(tokens) - successful_sends
                }
    except Exception as e:
        print(f"Error in broadcast: {str(e)}")
        raise

async def notification_routes(app: FastAPI):
    @app.post("/Customer/CustomNotification/", response_model=dict)
    async def broadcast_message(message: BroadcastMessage, background_tasks: BackgroundTasks):
        try:
            # Start the broadcast in the background
            result = await broadcast_to_customers(message)
            
            return {
                "status": "success",
                "message": "Broadcast initiated",
                "notification_id": result["notification_id"],
                "stats": {
                    "total_customers": result["total_customers"],
                    "successful_sends": result["successful_sends"],
                    "failed_sends": result["failed_sends"]
                }
            }
            
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to initiate broadcast: {str(e)}"
            )
        
    @app.get("/Customer/CustomNotification/", response_model=List[NotificationResponse])
    async def get_all_notifications():
        """Fetch all notifications from the database"""
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    query = """
                    SELECT 
                        id,
                        Title as title,
                        Body as body,
                        timestamp
                    FROM CustomNotification 
                    ORDER BY timestamp DESC
                    """
                    await cursor.execute(query)
                    notifications = await cursor.fetchall()
                    return notifications
                    
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to fetch notifications: {str(e)}"
            )

    # Helper function to fetch API config from the database
    async def get_api_config():
        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                # Query to fetch the configuration data from the database
                await cursor.execute("SELECT * FROM api_url LIMIT 1")
                result = await cursor.fetchone()
                return result

    # API endpoint to get the configuration data
    @app.get("/config/apiurls", response_model=APIConfigResponse)
    async def api_url():
        api_config = await get_api_config()
        
        if api_config:
            return APIConfigResponse(
                BaseURL=api_config['base_url'],
                SockeUrl=api_config['socket_url'],
                RideHistory=api_config['ride_history'],
                CustomerProfileUpdate=api_config['customer_profile_update'],
                CustomerNotification=api_config['customer_notification'],
                nearbyAutosUrl=api_config['nearby_autos_url'],
                swapDriver=api_config['swap_driver'],
                bookingUrl=api_config['booking_url'],
                url=api_config['url'],
                checktripstatus=api_config['check_trip_status'],
                apiKey=api_config['api_key'],
                googleapi=api_config['google_api']
            )
        else:
            raise HTTPException(status_code=404, detail="API configuration not found")
