from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import List, Optional
from contextlib import asynccontextmanager
import aiomysql
import configparser
from datetime import datetime
import logging
import os
from pathlib import Path
import base64
from urllib.parse import unquote
import database

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

UPLOAD_DIR = Path("./profile_images")
UPLOAD_DIR.mkdir(exist_ok=True)

DEFAULT_IMAGE_PATH = "/profile_images/default_profile.jpg"

DB_CONFIG = config['database']

# Driver Models
class DriverInfoCreate(BaseModel):
    driver_name: str
    phone_number: str
    driver_id: str
    driver_profile: str
    incharge: str
    AutoNumber: str
    approval_status: str

class DriverInfoResponse(BaseModel):
    Id: int
    driverName: str
    driverPhoneNumber: str
    driver_id: str
    profile_image_path: str
    inCharge: str
    class Config:
        from_attributes = True
    
class AdminInfoCreate(BaseModel):
    admin_name: str
    phone_number: str
    admin_id: str
    admin_profile: str
    AutoNumber: str
    approval_status: str

class DriverApprovalUpdate(BaseModel):
    phoneNumber: str
    approval_status: str
    
class AdminInfoResponse(BaseModel):
    Id: int
    adminName: str
    PhoneNumber: str
    adminId: str
    profile_image_path: str
    AutoNumber: str
    class Config:
        from_attributes = True

# Customer Models
class CustomerInfoCreate(BaseModel):
    CustomerName: str
    PhoneNumber: str
    FcmToken: str
    ProfileImage: Optional[str] = None

class CustomerInfoResponse(BaseModel):
    id: int
    CustomerName: str
    PhoneNumber: str
    FcmToken: str
    ProfileImagePath: str
    
    class Config:
        from_attributes = True

class AllDataResponse(BaseModel):
    status: str = "success"
    admins: List[dict]
    drivers: List[dict]
    message: str = "Data retrieved successfully"




def save_profile_image(base64_image: str, phone_number: str, user_type: str = "customer") -> str:
    """
    Decode base64 image and save it with the user's phone number as filename.
    Returns the file path where the image was saved.
    """
    try:
        # Remove any potential base64 header
        if ',' in base64_image:
            base64_image = base64_image.split(',')[1]
        
        # Clean phone number for filename (remove special characters)
        clean_phone = ''.join(c for c in phone_number if c.isalnum())
        
        # Create filename with timestamp to avoid overwrites
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{user_type}_{clean_phone}.jpg"
        filepath = UPLOAD_DIR / filename
        
        # Decode and save the image
        image_data = base64.b64decode(base64_image)
        with open(filepath, 'wb') as f:
            f.write(image_data)

        return_path = f"/{UPLOAD_DIR}/{filename}"
        
        logger.info(f"Successfully saved profile image: {filepath}")
        return return_path
    
    except Exception as e:
        logger.error(f"Error saving profile image: {e}")
        raise HTTPException(status_code=400, detail="Invalid image data")

def sort_by_admin_id(admin):
    """Helper function to sort admins by ID, ignoring 'UK' prefix"""
    admin_id = admin['adminId']
    # Remove 'UK' prefix if present for sorting purposes
    if isinstance(admin_id, str) and admin_id.upper().startswith('UK'):
        return admin_id[2:]
    return admin_id

def sort_by_driver_id(driver):
    """Helper function to sort drivers by ID, ignoring 'UK' prefix"""
    driver_id = driver['driver_id']
    # Remove 'UK' prefix if present for sorting purposes
    if isinstance(driver_id, str) and driver_id.upper().startswith('UK'):
        return driver_id[2:]
    return driver_id

def get_network_url(profile_image_path, server_ip, server_port):
    """Helper function to convert local path to network URL"""
    if profile_image_path:
        return f"https://{server_ip}:{server_port}{profile_image_path}"
    return None

async def info_routes(app: FastAPI):
    @app.post("/Driver/Info/", response_model=DriverInfoResponse)
    async def create_driver_info(driver_info: DriverInfoCreate):
        logger.info(f"Attempting to create driver info for phone: {driver_info.phone_number}")
        
        try:
            profile_image_path = None
            if driver_info.driver_profile:
                profile_image_path = save_profile_image(
                    driver_info.driver_profile,
                    driver_info.phone_number
                )

            async for connection in database.get_db():
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    # Check if driver already exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (driver_info.phone_number,)
                    )
                    existing_driver = await cursor.fetchone()
                    logger.info(f"Existing driver check result: {existing_driver}")

                    if existing_driver:
                        logger.info(f"Driver already exists with phone: {driver_info.phone_number}")
                        return JSONResponse(
                            status_code=409,  # HTTP 409 Conflict
                            content={
                                "status": "error",
                                "message": "Driver already exists",
                                "driver_phone": driver_info.phone_number,
                                "existing_driver_details": {
                                    "name": existing_driver["driverName"],
                                    "driver_id": existing_driver["driver_id"],
                                    "phone_number": existing_driver["driverPhoneNumber"],
                                    "approval_status": existing_driver["approval_status"],
                                    "incharge": existing_driver["inCharge"]
                                    
                                }
                            }
                        )

                    # Insert new driver info
                    try:
                        if profile_image_path:
                            await cursor.execute(
                                """
                                INSERT INTO DriverInfo (
                                    driverName, driverPhoneNumber, driver_id, profile_image_path, inCharge, AutoNumber, approval_status
                                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                                """,
                                (
                                    driver_info.driver_name,
                                    driver_info.phone_number,
                                    driver_info.driver_id,
                                    profile_image_path,
                                    driver_info.incharge,
                                    driver_info.AutoNumber,
                                    driver_info.approval_status
                                )
                            )
                        else:
                            await cursor.execute(
                                """
                                INSERT INTO DriverInfo (
                                    driverName, driverPhoneNumber, driver_id, AutoNumber, approval_status
                                ) VALUES (%s, %s, %s, %s, %s)
                                """,
                                (
                                    driver_info.driver_name,
                                    driver_info.phone_number,
                                    driver_info.driver_id,
                                    driver_info.AutoNumber,
                                    driver_info.approval_status
                                )
                            )
                        await connection.commit()
                        logger.info(f"Successfully inserted new driver with phone: {driver_info.phone_number}")
                        
                        # Get the inserted record
                        await cursor.execute(
                            "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                            (driver_info.phone_number,)
                        )
                        new_driver = await cursor.fetchone()
                        
                        if not new_driver:
                            raise HTTPException(
                                status_code=500,
                                detail="Driver was inserted but could not be retrieved"
                            )
                        
                        return DriverInfoResponse(**new_driver)

                    except aiomysql.Error as e:
                        logger.error(f"Database error during driver insertion: {e}")
                        raise HTTPException(
                            status_code=500,
                            detail=f"Database error: {str(e)}"
                        )

        except aiomysql.Error as e:
            logger.error(f"Database error: {e}")
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error in create_driver_info: {e}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )
        

    @app.get("/Customer/Info/", response_model=CustomerInfoResponse)
    async def get_customer_info(phoneNumber: str, server_ip: str = "bookingprimetech.com", server_port: str = "5002"):
        cleaned_phone_number = f"+{phoneNumber.strip()}"
        logger.info(f"Fetching customer info for phone number: {cleaned_phone_number}")        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Retrieve customer information based on the phone number
                    await cursor.execute(
                        "SELECT * FROM customerInfo WHERE customerPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    customer = await cursor.fetchone()
                    logger.info(f"Query result: {customer}")
                    
                    # Early return with 404 if no customer found
                    if customer is None:
                        logger.info(f"No customer found for phone number: {cleaned_phone_number}")
                        return JSONResponse(
                            status_code=404,
                            content={"detail": "Customer with this phone number does not exist"}
                        )
                    
                    profile_image_path = customer['profile_image_path']
                    # Generate network URL for profile image
                    if not profile_image_path or profile_image_path == DEFAULT_IMAGE_PATH:
                        profile_image_url = get_network_url(DEFAULT_IMAGE_PATH, server_ip, server_port)
                    else:
                        profile_image_url = get_network_url(profile_image_path, server_ip, server_port)
                    # We only reach here if customer exists
                    logger.info(f"Customer found: {customer}")
                    return CustomerInfoResponse(
                        id=customer['Id'],
                        CustomerName=customer['customerName'],
                        PhoneNumber=customer['customerPhoneNumber'],
                        FcmToken=customer['customerFCM'],
                        ProfileImagePath=profile_image_url
                    )

        except aiomysql.Error as e:
            logger.error(f"Database error while fetching customer info: {e}")
            return JSONResponse(
                status_code=500,
                content={"detail": "Database error occurred while fetching customer information"}
            )
        except Exception as e:
            logger.error(f"Unexpected error in get_customer_info: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={"detail": "An unexpected error occurred while processing your request"}
            )

    @app.post("/Customer/Info/", response_model=CustomerInfoResponse)
    async def create_or_update_customer_info(customer_info: CustomerInfoCreate):
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Handle profile image
                    profile_image_path = DEFAULT_IMAGE_PATH
                    if customer_info.ProfileImage:
                        profile_image_path = save_profile_image(
                            customer_info.ProfileImage,
                            customer_info.PhoneNumber,
                            "customer"
                        )

                    # Check if customer already exists
                    await cursor.execute(
                        "SELECT * FROM customerInfo WHERE customerPhoneNumber = %s",
                        (customer_info.PhoneNumber,)
                    )
                    existing_customer = await cursor.fetchone()
                    
                    if existing_customer:
                        # Update existing customer info
                        await cursor.execute(
                            """
                            UPDATE customerInfo 
                            SET customerName = %s, 
                                customerFCM = %s,
                                profile_image_path = %s 
                            WHERE customerPhoneNumber = %s
                            """,
                            (
                                customer_info.CustomerName,
                                customer_info.FcmToken,
                                profile_image_path,
                                customer_info.PhoneNumber
                            )
                        )
                        await connection.commit()
                        
                        # Fetch the updated record
                        await cursor.execute(
                            """
                            SELECT * 
                            FROM customerInfo 
                            WHERE customerPhoneNumber = %s
                            """,
                            (customer_info.PhoneNumber,)
                        )
                        updated_customer = await cursor.fetchone()                        
                        return CustomerInfoResponse(
                            id=updated_customer['Id'],
                            CustomerName=updated_customer['customerName'],
                            PhoneNumber=updated_customer['customerPhoneNumber'],
                            FcmToken=updated_customer['customerFCM'],
                            ProfileImagePath=updated_customer['profile_image_path']
                        )
                    
                    else:
                        # Insert new customer info
                        await cursor.execute(
                            """
                            INSERT INTO customerInfo (
                                customerName, customerPhoneNumber, customerFCM, profile_image_path
                            ) VALUES (%s, %s, %s, %s)
                            """,
                            (
                                customer_info.CustomerName,
                                customer_info.PhoneNumber,
                                customer_info.FcmToken,
                                profile_image_path
                            )
                        )
                        await connection.commit()
                        
                        # Get the newly inserted record
                        await cursor.execute(
                            """
                            SELECT * 
                            FROM customerInfo 
                            WHERE customerPhoneNumber = %s
                            """,
                            (customer_info.PhoneNumber,)
                        )
                        new_customer = await cursor.fetchone()                       
                        return CustomerInfoResponse(
                            id=new_customer['Id'],
                            CustomerName=new_customer['customerName'],
                            PhoneNumber=new_customer['customerPhoneNumber'],
                            FcmToken=new_customer['customerFCM'],
                            ProfileImagePath=new_customer['profile_image_path']
                        )

        except HTTPException as e:
            raise e
        except Exception as e:
            print(f"Error: {e}")
            raise HTTPException(status_code=500, detail="Internal Server Error")

    @app.post("/Admin/Info/", response_model=AdminInfoResponse)
    async def create_admin_info(admin_info: AdminInfoCreate):
        logger.info(f"Attempting to create admin info for phone: {admin_info.phone_number}")
        try:
            # Handle profile image if provided
            profile_image_path = None
            if admin_info.admin_profile:
                profile_image_path = save_profile_image(
                    admin_info.admin_profile,
                    admin_info.phone_number
                )
            
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if admin already exists
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (admin_info.phone_number,)
                    )
                    existing_admin = await cursor.fetchone()
                    logger.info(f"Existing admin check result: {existing_admin}")

                    if existing_admin:
                        logger.info(f"Admin already exists with phone: {admin_info.phone_number}")
                        # Update existing admin
                        await cursor.execute(
                            """
                            UPDATE AdminInfo 
                            SET adminName = %s, 
                                adminId = %s,
                                profile_image_path = %s,
                                AutoNumber = %s
                            WHERE PhoneNumber = %s
                            """,
                            (
                                admin_info.admin_name,
                                admin_info.admin_id,
                                profile_image_path,
                                admin_info.AutoNumber,
                                admin_info.phone_number
                            )
                        )
                        await connection.commit()
                        
                        # Fetch the updated record
                        await cursor.execute(
                            "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                            (admin_info.phone_number,)
                        )
                        updated_admin = await cursor.fetchone()
                        return AdminInfoResponse(**updated_admin)

                    # Insert new admin info
                    try:
                        await cursor.execute(
                            """
                            INSERT INTO AdminInfo (
                                adminName, PhoneNumber, adminId, profile_image_path, AutoNumber
                            ) VALUES (%s, %s, %s, %s, %s)
                            """,
                            (
                                admin_info.admin_name,
                                admin_info.phone_number,
                                admin_info.admin_id,
                                profile_image_path,
                                admin_info.AutoNumber
                            )
                        )
                        await connection.commit()
                        logger.info(f"Successfully inserted new admin with phone: {admin_info.phone_number}")
                        
                        # Get the inserted record
                        await cursor.execute(
                            "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                            (admin_info.phone_number,)
                        )
                        new_admin = await cursor.fetchone()
                        
                        if not new_admin:
                            raise HTTPException(
                                status_code=500,
                                detail="Admin was inserted but could not be retrieved"
                            )
                        
                        return AdminInfoResponse(**new_admin)
                        
                    except aiomysql.Error as e:
                        logger.error(f"Database error during admin insertion: {e}")
                        raise HTTPException(
                            status_code=500,
                            detail=f"Database error: {str(e)}"
                        )

        except aiomysql.Error as e:
            logger.error(f"Database error: {e}")
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        except Exception as e:
            logger.error(f"Unexpected error in create_admin_info: {e}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )
    
    @app.get("/ViewAdmins/Info/")
    async def get_all_admin_info():
        """
        Handler to retrieve all admin information, sorted by admin ID.
        Returns a comprehensive list of all admins and their details.
        """
        logger.info("Fetching all admin information")
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch all admin data
                    await cursor.execute(
                        """
                        SELECT 
                            Id,
                            adminName,
                            PhoneNumber,
                            adminId,
                            profile_image_path,
                            AutoNumber
                        FROM AdminInfo
                        """
                    )
                    admins = await cursor.fetchall()
                    
                    if not admins:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "No admins found in the system",
                                "data": {
                                    "total_admins": 0,
                                    "admins": []
                                }
                            }
                        )
                    
                    
                    # Sort admins by admin_id
                    sorted_admins = sorted(admins, key=sort_by_admin_id)
                    
                    # Format admin data
                    admin_list = [
                        {
                            "id": admin['Id'],
                            "adminName": admin['adminName'],
                            "phoneNumber": admin['PhoneNumber'],
                            "adminId": admin['adminId'],
                            "profileImage": admin.get('profile_image_path', DEFAULT_IMAGE_PATH),
                            "autoNumber": admin['AutoNumber']
                        }
                        for admin in sorted_admins
                    ]
                    
                    # Prepare the final response
                    response_data = {
                        "status": "success",
                        "message": "Successfully retrieved all admin information",
                        "data": {
                            "total_admins": len(admins),
                            "admins": admin_list
                        }
                    }
                    
                    return JSONResponse(
                        status_code=200,
                        content=response_data
                    )

        except aiomysql.Error as e:
            logger.error(f"Database error while fetching all admin info: {e}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "Database error occurred while fetching admin information",
                    "error": str(e)
                }
            )
        except Exception as e:
            logger.error(f"Unexpected error in get_all_admin_info: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "An unexpected error occurred while processing your request",
                    "error": str(e)
                }
            )
            
    @app.get("/Admin/fetchall/")
    async def get_all_info():
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch all admin and driver data
                    await cursor.execute("SELECT * FROM AdminInfo")
                    admins = await cursor.fetchall()
                    
                    await cursor.execute("SELECT * FROM DriverInfo")
                    drivers = await cursor.fetchall()
                    
                    # Organize drivers under each admin
                    admin_dict = {}
                    for admin in admins:
                        phone_number = admin['PhoneNumber']
                        admin_dict[phone_number] = {
                            "phoneNumber": phone_number,
                            "Name": admin['adminName'],
                            "Id": admin['adminId'],
                            "AutoNumber": admin['AutoNumber'],
                            "DriverDetails": {}
                        }

                    # Add drivers to respective admins
                    for driver in drivers:
                        incharge_phone = driver['inCharge']  # Assuming 'inCharge' field links to the admin phone
                        if incharge_phone in admin_dict:
                            driver_phone = driver['driverPhoneNumber']
                            admin_dict[incharge_phone]["DriverDetails"][driver_phone] = {
                                "phoneNumber": driver_phone,
                                "Name": driver['driverName'],
                                "Id": driver['driver_id'],
                                "AutoNumber": driver['AutoNumber']
                            }
                    return admin_dict  # Return data structured like Admin.json

        except aiomysql.Error as e:
            logger.error(f"Database error in get_all_info: {e}")
            raise HTTPException(status_code=500, detail="Database error occurred")
        except Exception as e:
            logger.error(f"Unexpected error in get_all_info: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail="Unexpected error occurred")

    @app.get("/Admin/Info/")
    async def get_admin_info(phoneNumber: str = Query(..., description="Admin's phone number")):
        cleaned_phone_number = f"+{phoneNumber.strip()}"
        logger.info(f"Fetching admin info and associated drivers for phone number: {phoneNumber}")
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First, fetch the admin information
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    admin = await cursor.fetchone()
                    
                    if not admin:
                        raise HTTPException(
                            status_code=404,
                            detail="Admin with this phone number does not exist"
                        )
                    
                    # Then, fetch all drivers where this admin is in charge
                    await cursor.execute(
                        """
                        SELECT * FROM DriverInfo 
                        WHERE inCharge = %s AND approval_status = 'Approved'
                        """,
                        (cleaned_phone_number,)
                    )
                    drivers = await cursor.fetchall()

                    # Sort the drivers by their ID using the helper function
                    drivers.sort(key=sort_by_driver_id)

                    # Structure the response
                    response = {
                        "adminInfo": {
                            "phoneNumber": admin['PhoneNumber'],
                            "Name": admin['adminName'],
                            "Id": admin['adminId'],
                            "AutoNumber": admin['AutoNumber'],
                            "ProfileImage": admin.get('profile_image_path', None)
                        },
                        "drivers": [
                            {
                                "phoneNumber": driver['driverPhoneNumber'],
                                "Name": driver['driverName'],
                                "Id": driver['driver_id'],
                                "AutoNumber": driver['AutoNumber'],
                                "ProfileImage": driver.get('profile_image_path', None),
                                "ApprovalStatus": driver['approval_status']
                            }
                            for driver in drivers
                        ]
                    }
                    
                    return JSONResponse(
                        status_code=200,
                        content=response
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while fetching admin info: {e}")
            raise HTTPException(
                status_code=500,
                content={"detail": "Database error occurred while fetching admin information"}
            )
        except Exception as e:
            logger.error(f"Unexpected error in get_admin_info: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.get("/Admin/pending-requests/")
    async def get_pending_requests():
        logger.info("Fetching all pending driver requests")
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch all drivers with pending approval status
                    await cursor.execute(
                        """
                        SELECT 
                            d.*, 
                            a.adminName as inChargeName,
                            a.AutoNumber as adminAutoNumber
                        FROM DriverInfo d
                        LEFT JOIN AdminInfo a ON d.inCharge = a.PhoneNumber
                        WHERE d.approval_status = 'pending'
                        """
                    )
                    pending_drivers = await cursor.fetchall()
                    
                    if not pending_drivers:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "No pending requests found",
                                "requests": []
                            }
                        )
                    
                    # Structure the response
                    pending_requests = []
                    for driver in pending_drivers:
                        request = {
                            "driverInfo": {
                                "phoneNumber": driver['driverPhoneNumber'],
                                "name": driver['driverName'],
                                "driverId": driver['driver_id'],
                                "autoNumber": driver['AutoNumber'],
                                "profileImage": driver.get('profile_image_path', None),
                                "approvalStatus": driver['approval_status'],
                                "requestDate": driver.get('created_at', None),  # If you have this field
                            },
                            "assignedAdmin": {
                                "phoneNumber": driver['inCharge'],
                                "name": driver['inChargeName'],
                                "autoNumber": driver['adminAutoNumber']
                            } if driver['inCharge'] else None
                        }
                        pending_requests.append(request)
                    
                    response = {
                        "status": "success",
                        "message": f"Found {len(pending_requests)} pending requests",
                        "requests": pending_requests
                    }
                    
                    return JSONResponse(
                        status_code=200,
                        content=response
                    )
                    
        except aiomysql.Error as e:
            logger.error(f"Database error while fetching pending requests: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while fetching pending requests"
            )
        except Exception as e:
            logger.error(f"Unexpected error in get_pending_requests: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.get("/Admin/deleted-requests/")
    async def get_deleted_requests():
        logger.info("Fetching all deleted driver requests")
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Fetch all drivers with deleted approval status
                    await cursor.execute(
                        """
                        SELECT 
                            d.*, 
                            a.adminName as inChargeName,
                            a.AutoNumber as adminAutoNumber
                        FROM DriverInfo d
                        LEFT JOIN AdminInfo a ON d.inCharge = a.PhoneNumber
                        WHERE d.approval_status = 'deleted'
                        """
                    )
                    deleted_drivers = await cursor.fetchall()
                    
                    if not deleted_drivers:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "No deleted requests found",
                                "requests": []
                            }
                        )
                    
                    # Structure the response
                    deleted_requests = []
                    for driver in deleted_drivers:
                        request = {
                            "driverInfo": {
                                "phoneNumber": driver['driverPhoneNumber'],
                                "name": driver['driverName'],
                                "driverId": driver['driver_id'],
                                "autoNumber": driver['AutoNumber'],
                                "profileImage": driver.get('profile_image_path', None),
                                "approvalStatus": driver['approval_status'],
                                "requestDate": driver.get('created_at', None),  # If you have this field
                            },
                            "assignedAdmin": {
                                "phoneNumber": driver['inCharge'],
                                "name": driver['inChargeName'],
                                "autoNumber": driver['adminAutoNumber']
                            } if driver['inCharge'] else None
                        }
                        deleted_requests.append(request)
                    
                    response = {
                        "status": "success",
                        "message": f"Found {len(deleted_requests)} deleted requests",
                        "requests": deleted_requests
                    }
                    
                    return JSONResponse(
                        status_code=200,
                        content=response
                    )
                    
        except aiomysql.Error as e:
            logger.error(f"Database error while fetching deleted requests: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while fetching deleted requests"
            )
        except Exception as e:
            logger.error(f"Unexpected error in get_deleted_requests: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/Admin/Request/Update/")
    async def update_driver_status(request: DriverApprovalUpdate):
        """
        Update the approval status of a driver or delete the driver record if the status is 'declined'.
        """
        logger.info(f"Admin updating approval status for driver: {request.phoneNumber}")
       
        # Validate approval status
        valid_statuses = ['Approved', 'pending', 'rejected', 'Deleted', 'declined']
        if request.approval_status.lower() not in [s.lower() for s in valid_statuses]:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid approval status. Must be one of: {', '.join(valid_statuses)}"
            )
       
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (request.phoneNumber,)
                    )
                    driver = await cursor.fetchone()
                   
                    if not driver:
                        raise HTTPException(
                            status_code=404,
                            detail="Driver with this phone number does not exist"
                        )
                   
                    if request.approval_status.lower() == "declined":
                        # Delete the driver record
                        await cursor.execute(
                            "DELETE FROM DriverInfo WHERE driverPhoneNumber = %s",
                            (request.phoneNumber,)
                        )
                        await connection.commit()
                       
                        logger.info(f"Driver record deleted for phone number: {request.phoneNumber}")
                       
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": f"Driver record deleted successfully for phone number: {request.phoneNumber}"
                            }
                        )
                    else:
                        # Update the approval status
                        await cursor.execute(
                            """
                            UPDATE DriverInfo
                            SET approval_status = %s
                            WHERE driverPhoneNumber = %s
                            """,
                            (request.approval_status, request.phoneNumber)
                        )
                        await connection.commit()
                       
                        logger.info(f"Approval status updated to '{request.approval_status}' for driver: {request.phoneNumber}")
                       
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": f"Approval status updated successfully to '{request.approval_status}'",
                                "driver": {
                                    "phoneNumber": request.phoneNumber,
                                    "approval_status": request.approval_status
                                }
                            }
                        )
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while updating driver status: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while updating driver status"
            )
        except Exception as e:
            logger.error(f"Unexpected error in /Admin/Request/Update/: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )






