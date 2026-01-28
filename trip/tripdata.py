import uvicorn
from fastapi import FastAPI, Request, Form, HTTPException, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.middleware.cors import CORSMiddleware
import hashlib
import secrets
from typing import Optional, List, Dict, Any
from fastapi import Cookie, Response
import aiomysql
import configparser
import os
from typing import List
from datetime import datetime, timedelta
from pydantic import BaseModel
from fastapi import Request
from contextlib import asynccontextmanager


app = FastAPI()

# Security
security = HTTPBasic()

config = configparser.ConfigParser()
config.read("config.cfg")

# Serve static files and templates
templates = Jinja2Templates(directory="templates")

# User database (in memory)
USERS = {
    "vaiGaimeTer": {
        "username": "vaiGaimeTer",
        "password": hashlib.sha256("T1E4C1H1".encode()).hexdigest(),
        "role": "admin"
    },
    "vaigaimeterauto": {
        "username": "vaigaimeterauto",
        "password": hashlib.sha256("Tamil2k01".encode()).hexdigest(),
        "role": "user"
    }
}

# Session storage (in memory)
sessions = {}

SESSION_EXPIRY_MINUTES = 10  # Set session expiry to 30 minutes

origins = [ # Allow this origin
    "*"
    # You can add more origins here, or use ["*"] to allow all origins (use with caution)
]

# Add CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],  # Specify the methods you need
    allow_headers=["*"],
    expose_headers=["*"]
)

DB_CONFIG = config['database']

# Pydantic model for trip stats
class TripStats(BaseModel):
    completed_trips: int
    declined_trips: int
    customer_declined: int
    driver_declined: int
    not_attend: int
    total_trips: int
    current_date: str
    last_updated: str
    customer_declined_details: List[Dict[str, str]]
    driver_declined_details: List[Dict[str,str]]
    not_attend_details: List[Dict[str, Any]]

@asynccontextmanager
async def get_db_connection():
    conn = await aiomysql.connect(**DB_CONFIG, cursorclass=aiomysql.DictCursor)
    try:
        yield conn
    finally:
        conn.close()

async def get_current_user(session_token: Optional[str] = Cookie(None)):
    if not session_token or session_token not in sessions:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = sessions[session_token]
    
    # Check if the session has expired
    if session["expires_at"] < datetime.utcnow():
        del sessions[session_token]  # Remove expired session
        raise HTTPException(status_code=401, detail="Session expired, please log in again")

    return session["user"]

@app.get("/", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.post("/login")
async def login(username: str = Form(...), password: str = Form(...)):
    # Hash the provided password
    hashed_password = hashlib.sha256(password.encode()).hexdigest()
    
    # Check if user exists and password is correct
    user = USERS.get(username)
    if not user or user["password"] != hashed_password:
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    
    # Create session token
    token = secrets.token_urlsafe(32)

    # Store session with expiration time
    sessions[token] = {
        "user": user,
        "expires_at": datetime.utcnow() + timedelta(minutes=SESSION_EXPIRY_MINUTES)
    }
    
    # Create response with redirect
    response = RedirectResponse(url="/dashboard/tripstatus", status_code=303)
    response.set_cookie(key="session_token", value=token, httponly=True)
    
    return response

@app.get("/logout")
async def logout(response: Response, session_token: Optional[str] = Cookie(None)):
    if session_token and session_token in sessions:
        del sessions[session_token]  # Remove session from memory
    
    response = RedirectResponse(url="/dashboard/", status_code=303)
    response.delete_cookie(key="session_token")
    return response


@app.get("/tripstatus", response_class=HTMLResponse)
async def read_root(request: Request, current_user: dict = Depends(get_current_user)):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "current_user": current_user
    })

@app.get("/pool", response_class=HTMLResponse)
async def get_pool(request: Request, current_user: dict = Depends(get_current_user)):
    print(f"DEBUG: current_user={current_user}")
    # Only admin can access pool status
    if current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Not authorized")
    return templates.TemplateResponse("pool.html", {"request": request, "current_user": current_user})

@app.get("/api/trip-stats", response_model=TripStats)
async def get_trip_stats(current_user: dict = Depends(get_current_user)):
    async with get_db_connection() as connection:
        try:
            async with connection.cursor(aiomysql.DictCursor) as cursor:
                query = """
                SELECT
                    SUM(CASE WHEN DriverTripStatus = 'Completed' THEN 1 ELSE 0 END) as completed_trips,
                    SUM(CASE WHEN DriverTripStatus = 'Declined' THEN 1 ELSE 0 END) as declined_trips,
                    SUM(CASE WHEN finalDeclained = 'Customer' THEN 1 ELSE 0 END) as customer_declined,
                    SUM(CASE WHEN finalDeclained = 'Driver' THEN 1 ELSE 0 END) as driver_declined,
                    SUM(CASE WHEN finalDeclained = 'Not_Attend' THEN 1 ELSE 0 END) as not_attend,
                    SUM(CASE WHEN DriverTripStatus IN ('Completed', 'Declined') OR finalDeclained = 'Not_Attend' THEN 1 ELSE 0 END) AS total_trips,
                    MAX(timestamp) as last_updated,
                    DATE(NOW()) as `current_date`
                FROM trips
                WHERE DATE(
                    CASE 
                        WHEN timestamp LIKE '% %,% %' THEN STR_TO_DATE(timestamp, '%a, %b %d, %Y %H:%i:%s') 
                        ELSE timestamp
                    END
                ) = CURDATE();
                """
                await cursor.execute(query)
                stats = await cursor.fetchone()
                print("Trip stats:",stats)
                
                # Get customer declined details
                customer_details_query = """
                SELECT CustomerName, PhoneNumber
                FROM trips
                WHERE finalDeclained = 'Customer'
                AND DATE(
                    CASE 
                        WHEN timestamp LIKE '% %,% %' THEN STR_TO_DATE(timestamp, '%a, %b %d, %Y %H:%i:%s') 
                        ELSE timestamp
                    END
                ) = CURDATE();
                """
                await cursor.execute(customer_details_query)
                customer_declined_details = await cursor.fetchall()
                print("customer declined details", customer_declined_details)

                declined_details_query = """
                SELECT DriverName, DriverPhoneNumber
                FROM trips
                WHERE finalDeclained = 'Driver'
                AND DATE(
                    CASE 
                        WHEN timestamp LIKE '% %,% %' THEN STR_TO_DATE(timestamp, '%a, %b %d, %Y %H:%i:%s') 
                        ELSE timestamp
                    END
                ) = CURDATE();
                """
                await cursor.execute(declined_details_query)
                declined_details_query = await cursor.fetchall()
                print("driver declined details", declined_details_query)

                # Get not attend details
                not_attend_query = """
                SELECT t.TripId, t.CustomerName, t.PhoneNumber
                FROM trips t
                WHERE t.finalDeclained = 'Not_Attend'
                AND DATE(
                    CASE 
                        WHEN t.timestamp LIKE '% %,% %' THEN STR_TO_DATE(t.timestamp, '%a, %b %d, %Y %H:%i:%s') 
                        ELSE t.timestamp
                    END
                ) = CURDATE();
                """
                await cursor.execute(not_attend_query)
                not_attend_trips = await cursor.fetchall()
                
                # Enhanced not_attend_details with driver history
                not_attend_details = []
                
                for trip in not_attend_trips:
                    trip_id = trip.get('TripId')
                    
                    # Fetch driver history for this trip
                    driver_history_query = """
                    SELECT 
                        first_driver, first_ride_type,
                        second_driver, second_ride_type,
                        third_driver, third_ride_type,
                        fourth_driver, fourth_ride_type,
                        fifth_driver, fifth_ride_type
                    FROM trip_driver_history
                    WHERE TripId = %s
                    """
                    await cursor.execute(driver_history_query, (trip_id,))
                    driver_history = await cursor.fetchone()
                    
                    # Combine trip info with driver history
                    trip_details = {
                        'CustomerName': trip.get('CustomerName', 'Unknown'),
                        'PhoneNumber': trip.get('PhoneNumber', 'Unknown'),
                        'TripId': trip_id
                    }
                    
                    if driver_history:
                        trip_details.update({
                            'drivers': [{
                                'driver': driver_history.get('first_driver'),
                                'ride_type': driver_history.get('first_ride_type')
                            }, {
                                'driver': driver_history.get('second_driver'),
                                'ride_type': driver_history.get('second_ride_type')
                            }, {
                                'driver': driver_history.get('third_driver'),
                                'ride_type': driver_history.get('third_ride_type')
                            }, {
                                'driver': driver_history.get('fourth_driver'),
                                'ride_type': driver_history.get('fourth_ride_type')
                            }, {
                                'driver': driver_history.get('fifth_driver'),
                                'ride_type': driver_history.get('fifth_ride_type')
                            }]
                        })
                        # Filter out empty drivers
                        trip_details['drivers'] = [d for d in trip_details['drivers'] if d['driver']]
                    else:
                        trip_details['drivers'] = []
                        
                    not_attend_details.append(trip_details)
                
                now = datetime.now()
                
                # Handle possible None results
                if not stats:
                    return TripStats(
                        completed_trips=0,
                        declined_trips=0,
                        customer_declined=0,
                        driver_declined=0,
                        not_attend=0,
                        total_trips=0,
                        current_date=now.strftime('%B %d, %Y'),
                        last_updated=now.strftime('%Y-%m-%d %H:%M:%S'),
                        customer_declined_details=[],
                        not_attend_details=[]
                    )
                
                # Get current_date, handle if it's a string or datetime
                current_date = stats.get('current_date')
                if isinstance(current_date, str):
                    current_date_str = current_date
                elif hasattr(current_date, 'strftime'):
                    current_date_str = current_date.strftime('%B %d, %Y')
                else:
                    current_date_str = now.strftime('%B %d, %Y')
                
                # Get last_updated, handle if it's a string or datetime
                last_updated = stats.get('last_updated')
                if isinstance(last_updated, str):
                    last_updated_str = last_updated
                elif hasattr(last_updated, 'strftime'):
                    last_updated_str = last_updated.strftime('%Y-%m-%d %H:%M:%S')
                else:
                    last_updated_str = now.strftime('%Y-%m-%d %H:%M:%S')
                
                formatted_stats = {
                    'completed_trips': int(stats.get('completed_trips') or 0),
                    'declined_trips': int(stats.get('declined_trips') or 0),
                    'customer_declined':int(stats.get('customer_declined') or 0),
                    'driver_declined':int(stats.get('driver_declined') or 0),
                    'not_attend':int(stats.get('not_attend') or 0),
                    'total_trips': int(stats.get('total_trips') or 0),
                    'current_date': current_date_str,
                    'last_updated': last_updated_str,
                    'customer_declined_details':customer_declined_details,
                    'driver_declined_details':declined_details_query,
                    'not_attend_details':not_attend_details
                }
                print("formatted_stats", formatted_stats)
                
                return TripStats(**formatted_stats)
                
        except aiomysql.Error as e:
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=config['server']['host'],
        port=int(config['server']['port']),
        ssl_keyfile=config['server']['ssl_keyfile'],
        ssl_certfile=config['server']['ssl_certfile']
    )
