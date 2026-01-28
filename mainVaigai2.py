import uvicorn
from fastapi import FastAPI, Depends
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
import configparser
import firebase_admin
from firebase_admin import credentials
import os
import logging
import asyncio
import aiomysql
from fastapi.responses import PlainTextResponse
# Import database functions
import database

# Import all route modules
from booking import *
from info import *
from driverLocatioUpdate import *
from customNotification import *
from billingdetails import *
from updates import *
from goto import *
from deleteAccount import *
from otpverify import *
from bookingActivity import *
from CustomerLoginOtp import*

SHOW_ALL_LOGS = True


class ExcludeEndpointFilter(logging.Filter):
    def filter(self, record):
        if SHOW_ALL_LOGS:
            return True
        return all(
            endpoint not in record.getMessage()
            for endpoint in ["/checkFullTripStatus", "/Driver/LocationUpdate/","/Driver/TripRoutes/"]
        )

# Apply the filter to hide unwanted logs
logging.getLogger("uvicorn.access").addFilter(ExcludeEndpointFilter())


# Load configuration
config = configparser.ConfigParser()
config.read("config.cfg")

# Consolidated lifespan context manager
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize Firebase
    cred = credentials.Certificate(config['firebase']['credential_file'])
    if not firebase_admin._apps:
        meter_app = firebase_admin.initialize_app(cred)

    booking_cred = credentials.Certificate(config['firebase']['booking_file'])
    if "booking_app" not in firebase_admin._apps:
        booking_app = firebase_admin.initialize_app(booking_cred, name="booking_app")

    FIREBASE_APPS = {
        "primary": meter_app,
        "secondary": booking_app,
    }

    # Setup logging
    log_directory = config['logging']['directory']
    if not os.path.exists(log_directory):
        os.makedirs(log_directory)

    logging.basicConfig(
        filename=os.path.join(log_directory, config['logging']['filename']),
        level=getattr(logging, config['logging']['level']),
        format="%(asctime)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    print("🔵 Initializing DB_POOL...")
    await database.init_db_pool()

    # Setup routes
    await info_routes(app)
    await setup_api_routes(app)
    await driver_location_update(app)
    await notification_routes(app)
    await billing_routes(app)
    await update_routes(app)
    await initialize_goto_endpoints(app)
    await otp_verify(app)
    await bookingactivity(app)
    await customer_otp_verify(app)
    await delete_account(app)

    yield  # Allow app to run

    print("🛑 Closing DB_POOL...")
    await database.close_db_pool()
    print("✅ Server shutdown completed.")

# Create FastAPI app with lifespan
app = FastAPI(lifespan=lifespan)

# Add middlewares
app.add_middleware(HTTPSRedirectMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# Mount static files
app.mount("/profile_images", StaticFiles(directory="profile_images"), name="profile_images")

# Define endpoints for DB pool testing
@app.get("/test-pool")
async def test_db_connection(db: aiomysql.DictCursor = Depends(database.get_db)):
    """Hold the connection to see pool usage"""
    await db.execute("SELECT CONNECTION_ID();")
    result = await db.fetchone()
    return {"connection_id": result["CONNECTION_ID()"]}

@app.get("/pool/status", response_class=PlainTextResponse)
async def get_pool_status(token: str = Query(...)):
        if token != "141124":
            response = PlainTextResponse("Invalid URL", status_code=403)
            # Add CORS headers even to error responses
            response.headers["Access-Control-Allow-Origin"] = "https://bookingprimetech.com:5000"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            return response
            # return PlainTextResponse("Invalid URL", status_code=403)
   
       
       
        if database.DB_POOL is None:
            response = PlainTextResponse("Pool is NOT initialized", status_code=200)
            response.headers["Access-Control-Allow-Origin"] = "https://bookingprimetech.com:5000"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            return response
            # return PlainTextResponse("Pool is NOT initialized", status_code=200)
       
        try:
            # Access pool attributes
            pool_size = database.DB_POOL.size        # Total created in pool
            pool_freesize = database.DB_POOL.freesize  # Free (unused) connections
            pool_maxsize = database.DB_POOL.maxsize    # Maximum pool size
            pool_minsize = database.DB_POOL.minsize
          
            used_connections = pool_size - pool_freesize
           
            # Construct plain text response
            response_text = (
                f"Status: Pool is running\n"
                f"Total_Connections_Created: {pool_size}\n"
                f"Available_Connections: {pool_freesize}\n"
                f"Used_Connections: {used_connections}\n"
                f"Min_Connections: {pool_minsize}\n"
                f"Max_Connections: {pool_maxsize}"
            )
            response = PlainTextResponse(response_text, status_code=200)
            response.headers["Access-Control-Allow-Origin"] = "https://bookingprimetech.com:5000"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            return response
            # return PlainTextResponse(response_text, status_code=200)
           
        except Exception as e:
            error_text = f"Error accessing pool data: {str(e)}"
            response = PlainTextResponse(error_text, status_code=500)
            response.headers["Access-Control-Allow-Origin"] = "https://bookingprimetech.com:5000"
            response.headers["Access-Control-Allow-Credentials"] = "true"
            return response
            # return PlainTextResponse(error_text, status_code=500)

# Main entry point
if __name__ == "__main__":
    uvicorn.run(
        "mainVaigai2:app",
        host=config["server"]["host"],
        port=int(config["server"]["port"]),
        ssl_keyfile=config["server"]["ssl_keyfile"],
        ssl_certfile=config["server"]["ssl_certfile"],
        workers = 4
    )






