from fastapi import FastAPI, HTTPException, BackgroundTasks, Query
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

def get_network_url(profile_image_path, server_ip, server_port):
    """Helper function to convert local path to network URL"""
    if profile_image_path:
        return f"https://{server_ip}:{server_port}{profile_image_path}"
    return None

class CustomerProfileUpdate(BaseModel):
    phoneNumber: str
    customerName: Optional[str] = None
    profileImage: Optional[str] = None

class AdminProfileUpdate(BaseModel):
    phoneNumber: str
    newPhoneNumber: Optional[str] = None
    AdminName: Optional[str] = None
    profileImage: Optional[str] = None
    adminId: Optional[str] = None
    adminAutoNumber: Optional[str] = None

class DriverProfileUpdate(BaseModel):
    phoneNumber: str  # Current phone number
    newPhonenumber: Optional[str] = None  # New phone number
    driverName: Optional[str] = None
    profileImage: Optional[str] = None
    inCharge: Optional[str] = None
    approval_status: Optional[str] = None
    AutoNumber: Optional[str] = None
    driver_id: Optional[str] = None  # Driver ID

class ProfileImageRequest(BaseModel):
    profile_image: str
    phone_number: str

class DriverApprovalUpdate(BaseModel):
    phoneNumber: str
    approval_status: str

class PhoneNumberRequest(BaseModel):
    phoneNumber: str
    
class UpdateFCMRequest(BaseModel):
    PhoneNumber: str
    FcmToken: str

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

async def update_routes(app: FastAPI):
    @app.post("/SuperAdmin/updateAdmin/")
    async def update_admin_by_superadmin(update_info: DriverApprovalUpdate):
        logger.info(f"Updating approval status for driver: {update_info.phoneNumber}")
        
        # Validate approval status - case insensitive comparison
        valid_statuses = ['approved', 'pending', 'rejected', 'deleted']  # Added 'deleted' based on other endpoints
        if update_info.approval_status.lower() not in [s.lower() for s in valid_statuses]:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid approval status. Must be one of: {', '.join(valid_statuses)}"
            )
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (update_info.phoneNumber,)
                    )
                    driver = await cursor.fetchone()
                    
                    if not driver:
                        raise HTTPException(
                            status_code=404,
                            detail="Driver with this phone number does not exist"
                        )
                    
                    # Update the approval status - store in lowercase for consistency
                    await cursor.execute(
                        """
                        UPDATE DriverInfo 
                        SET approval_status = %s
                        WHERE driverPhoneNumber = %s
                        """,
                        (
                            update_info.approval_status.lower(),
                            update_info.phoneNumber
                        )
                    )
                    await connection.commit()
                    
                    # Fetch the updated record
                    await cursor.execute(
                        """
                        SELECT d.*, a.adminName as inChargeName
                        FROM DriverInfo d
                        LEFT JOIN AdminInfo a ON d.inCharge = a.PhoneNumber
                        WHERE d.driverPhoneNumber = %s
                        """,
                        (update_info.phoneNumber,)
                    )
                    updated_driver = await cursor.fetchone()
                    
                    response = {
                        "status": "success",
                        "message": f"Driver status updated successfully to {update_info.approval_status}",
                        "driver": {
                            "phoneNumber": updated_driver['driverPhoneNumber'],
                            "name": updated_driver['driverName'],
                            "driverId": updated_driver['driver_id'],
                            "autoNumber": updated_driver['AutoNumber'],
                            "profileImage": updated_driver.get('profile_image_path', None),
                            "approvalStatus": updated_driver['approval_status'],
                            "assignedAdmin": {
                                "phoneNumber": updated_driver['inCharge'],
                                "name": updated_driver['inChargeName']
                            } if updated_driver['inCharge'] else None
                        }
                    }
                    
                    return JSONResponse(
                        status_code=200,
                        content=response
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
            logger.error(f"Unexpected error in update_driver_status: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )
    
    @app.post("/Customer/Profile/Update/")
    async def update_customer_profile(profile_update: CustomerProfileUpdate, server_ip: str = "bookingprimetech.com", server_port: str = "5002"):
        """
        Update customer profile details. Allows updating name and/or profile image.
        At least one of customerName or profileImage must be provided.
        """
        logger.info(f"Updating profile for customer: {profile_update.phoneNumber}")
        
        # Validate that at least one update field is provided
        if not profile_update.customerName and not profile_update.profileImage:
            raise HTTPException(
                status_code=400,
                detail="At least one of customerName or profileImage must be provided"
            )
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if customer exists
                    await cursor.execute(
                        "SELECT * FROM customerInfo WHERE customerPhoneNumber = %s",
                        (profile_update.phoneNumber,)
                    )
                    customer = await cursor.fetchone()
                    
                    if not customer:
                        raise HTTPException(
                            status_code=404,
                            detail="Customer with this phone number does not exist"
                        )
                    
                    update_fields = []
                    update_values = []
                    
                    # Handle name update if provided
                    if profile_update.customerName:
                        update_fields.append("customerName = %s")
                        update_values.append(profile_update.customerName)
                    
                    # Initialize profile_image_path with a default value
                    profile_image_path = DEFAULT_IMAGE_PATH
                    # Handle profile image update if provided
                    if profile_update.profileImage:
                        try:
                            profile_image_path = save_profile_image(
                                profile_update.profileImage,
                                profile_update.phoneNumber,
                                "customer"
                            )
                            update_fields.append("profile_image_path = %s")
                            update_values.append(profile_image_path)
                        except Exception as e:
                            logger.error(f"Error saving profile image: {e}")
                            raise HTTPException(
                                status_code=400,
                                detail="Failed to process profile image"
                            )
                    
                    # Add phone number for WHERE clause
                    update_values.append(profile_update.phoneNumber)
                    
                    # Construct and execute update query
                    update_query = f"""
                        UPDATE customerInfo 
                        SET {', '.join(update_fields)}
                        WHERE customerPhoneNumber = %s
                    """
                    await cursor.execute(update_query, update_values)
                    await connection.commit()
                    
                    # Fetch updated customer info
                    await cursor.execute(
                        "SELECT * FROM customerInfo WHERE customerPhoneNumber = %s",
                        (profile_update.phoneNumber,)
                    )
                    updated_customer = await cursor.fetchone()
                    # Generate network URL for profile image
                    profile_image_url = get_network_url(profile_image_path, server_ip, server_port)
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Profile updated successfully",
                            "customer": {
                                "id": updated_customer['Id'],
                                "customerName": updated_customer['customerName'],
                                "phoneNumber": updated_customer['customerPhoneNumber'],
                                "profileImage": profile_image_url,
                                "fcmToken": updated_customer['customerFCM']
                            }
                        }
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while updating customer profile: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while updating customer profile"
            )
        except Exception as e:
            logger.error(f"Unexpected error in update_customer_profile: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/Admin/Profile/Update/")
    async def update_admin_profile(profile_update: AdminProfileUpdate):
        logger.info(f"Updating profile for admin: {profile_update.phoneNumber}")

        # Ensure at least one field is being updated
        if not any([profile_update.AdminName, profile_update.profileImage, profile_update.adminId, profile_update.newPhoneNumber, profile_update.adminAutoNumber]):
            raise HTTPException(
                status_code=400,
                detail="At least one of AdminName, profileImage, adminId, or newPhonenumber must be provided"
            )
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if admin exists
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (profile_update.phoneNumber,)
                    )
                    admin = await cursor.fetchone()
                    
                    if not admin:
                        raise HTTPException(
                            status_code=404,
                            detail="Admin with this phone number does not exist"
                        )
                    
                    update_fields = []
                    update_values = []
                    
                    # Update admin name
                    if profile_update.AdminName:
                        update_fields.append("AdminName = %s")
                        update_values.append(profile_update.AdminName)
                    
                    # Update profile image
                    if profile_update.profileImage:
                        try:
                            profile_image_path = save_profile_image(
                                profile_update.profileImage,
                                profile_update.phoneNumber,
                                "admin"
                            )
                            update_fields.append("profile_image_path = %s")
                            update_values.append(profile_image_path)
                        except Exception as e:
                            logger.error(f"Error saving profile image: {e}")
                            raise HTTPException(
                                status_code=400,
                                detail="Failed to process profile image"
                            )
                    
                    # Update admin ID
                    if profile_update.adminId:
                        update_fields.append("adminId = %s")
                        update_values.append(profile_update.adminId)
                    
                    # Handle new phone number
                    if profile_update.newPhoneNumber:
                        update_fields.append("PhoneNumber = %s")
                        update_values.append(profile_update.newPhoneNumber)
                    
                    if profile_update.adminAutoNumber:
                        logger.debug(f"Updating AutoNumber to: {profile_update.adminAutoNumber}")
                        update_fields.append("AutoNumber = %s")
                        update_values.append(profile_update.adminAutoNumber)
                    # Add current phone number for WHERE clause
                    update_values.append(profile_update.phoneNumber)
                    # Construct and execute the update query
                    update_query = f"""
                        UPDATE AdminInfo 
                        SET {', '.join(update_fields)}
                        WHERE PhoneNumber = %s
                    """
                    await cursor.execute(update_query, update_values)
                    logger.debug(f"Executing query: {update_query} with values {update_values}")
                    await connection.commit()
                    
                    # Fetch updated admin info
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (profile_update.newPhoneNumber or profile_update.phoneNumber,)
                    )
                    updated_admin = await cursor.fetchone()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Admin profile updated successfully",
                            "Admin": {
                                "id": updated_admin['adminId'],
                                "AdminName": updated_admin['adminName'],
                                "phoneNumber": updated_admin['PhoneNumber'],
                                "profileImage": updated_admin.get('profile_image_path', DEFAULT_IMAGE_PATH),
                                "adminAutoNumber":updated_admin['AutoNumber']
                            }
                        }
                    )
        except aiomysql.Error as e:
            logger.error(f"Database error while updating admin profile: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while updating admin profile"
            )
        except Exception as e:
            logger.error(f"Unexpected error in update_admin_profile: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/Driver/Profile/Update/")
    async def update_driver_profile(profile_update: DriverProfileUpdate):
        """
        Update driver profile details. Allows updating name, profile image, phone number,
        inCharge, approval_status, AutoNumber, and driver_id.
        """
        logger.info(f"Updating profile for driver: {profile_update.phoneNumber}")
        # Ensure at least one update field is provided
        if not any([
            profile_update.driverName,
            profile_update.profileImage,
            profile_update.newPhonenumber,
            profile_update.inCharge,
            profile_update.approval_status,
            profile_update.AutoNumber,
            profile_update.driver_id
        ]):
            raise HTTPException(
                status_code=400,
                detail="At least one field must be provided for update"
            )
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (profile_update.phoneNumber,)
                    )
                    driver = await cursor.fetchone()
                    
                    if not driver:
                        raise HTTPException(
                            status_code=404,
                            detail="Driver with this phone number does not exist"
                        )
                    
                    update_fields = []
                    update_values = []
                    
                    # Update driver's name
                    if profile_update.driverName:
                        update_fields.append("driverName = %s")
                        update_values.append(profile_update.driverName)
                    
                    # Update profile image
                    if profile_update.profileImage:
                        try:
                            profile_image_path = save_profile_image(
                                profile_update.profileImage,
                                profile_update.phoneNumber,
                                "driver"
                            )
                            update_fields.append("profile_image_path = %s")
                            update_values.append(profile_image_path)
                        except Exception as e:
                            logger.error(f"Error saving profile image: {e}")
                            raise HTTPException(
                                status_code=400,
                                detail="Failed to process profile image"
                            )
                    
                    # Update phone number
                    if profile_update.newPhonenumber:
                        update_fields.append("driverPhoneNumber = %s")
                        update_values.append(profile_update.newPhonenumber)
                    
                    # Update inCharge
                    if profile_update.inCharge:
                        update_fields.append("inCharge = %s")
                        update_values.append(profile_update.inCharge)
                    
                    # Update approval status
                    if profile_update.approval_status:
                        update_fields.append("approval_status = %s")
                        update_values.append(profile_update.approval_status)
                    
                    # Update AutoNumber
                    if profile_update.AutoNumber:
                        update_fields.append("AutoNumber = %s")
                        update_values.append(profile_update.AutoNumber)
                    
                    # Update driver ID
                    if profile_update.driver_id:
                        update_fields.append("driver_id = %s")
                        update_values.append(profile_update.driver_id)
                    
                    # Add current phone number for WHERE clause
                    update_values.append(profile_update.phoneNumber)
                    
                    # Construct and execute the update query
                    update_query = f"""
                        UPDATE DriverInfo 
                        SET {', '.join(update_fields)}
                        WHERE driverPhoneNumber = %s
                    """
                    await cursor.execute(update_query, update_values)
                    await connection.commit()
                    
                    # Fetch updated driver info
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (profile_update.newPhonenumber or profile_update.phoneNumber,)
                    )
                    updated_driver = await cursor.fetchone()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Driver profile updated successfully",
                            "driver": {
                                "id": updated_driver['Id'],
                                "driverName": updated_driver['driverName'],
                                "phoneNumber": updated_driver['driverPhoneNumber'],
                                "profileImage": updated_driver.get('profile_image_path', DEFAULT_IMAGE_PATH),
                                "inCharge": updated_driver['inCharge'],
                                "approval_status": updated_driver['approval_status'],
                                "AutoNumber": updated_driver['AutoNumber'],
                                "driver_id": updated_driver['driver_id']
                            }
                        }
                    )
        except aiomysql.Error as e:
            logger.error(f"Database error while updating driver profile: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while updating driver profile"
            )
        except Exception as e:
            logger.error(f"Unexpected error in update_driver_profile: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/upload-profile-image/")
    async def upload_driver_image(request: ProfileImageRequest, server_ip: str = "bookingprimetech.com", server_port: str = "5002"):
        """
        Endpoint to upload or update a user's profile image.
        Requires the user's phone number and the image in base64 format.
        """
        logger.info(f"Uploading image for user: {request.phone_number}")
        
        try:
            # Save the profile image
            try:
                profile_image_path = save_profile_image(request.profile_image, request.phone_number, user_type="user")
                logger.info(f"Profile image saved at: {profile_image_path}")
            except Exception as e:
                logger.error(f"Error saving profile image: {str(e)}")
                raise HTTPException(
                    status_code=500,
                    detail="Failed to save profile image"
                )
            
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check DriverInfo table
                    await cursor.execute(
                        """
                        SELECT profile_image_path, 'driver' as user_type 
                        FROM DriverInfo 
                        WHERE driverPhoneNumber = %s
                        """,
                        (request.phone_number,)
                    )
                    result = await cursor.fetchone()
                    
                    if result:
                        user_type = "driver"
                    else:
                        # Check AdminInfo table
                        await cursor.execute(
                            """
                            SELECT profile_image_path, 'admin' as user_type 
                            FROM AdminInfo 
                            WHERE phoneNumber = %s
                            """,
                            (request.phone_number,)
                        )
                        result = await cursor.fetchone()
                        
                        if result:
                            user_type = "admin"
                        else:
                            # Check SuperAdmin table
                            await cursor.execute(
                                """
                                SELECT profile_image_path, 'superadmin' as user_type 
                                FROM SuperAdmin 
                                WHERE phoneNumber = %s
                                """,
                                (request.phone_number,)
                            )
                            result = await cursor.fetchone()
                            
                            if result:
                                user_type = "superadmin"
                    
                    # If no user is found in any table
                    if not result:
                        raise HTTPException(
                            status_code=404,
                            detail="User with this phone number does not exist in any table"
                        )
                    
                    # Update the profile image path for the identified user
                    if user_type == "driver":
                        await cursor.execute(
                            """
                            UPDATE DriverInfo
                            SET profile_image_path = %s
                            WHERE driverPhoneNumber = %s
                            """,
                            (profile_image_path, request.phone_number)
                        )
                    elif user_type == "admin":
                        await cursor.execute(
                            """
                            UPDATE AdminInfo
                            SET profile_image_path = %s
                            WHERE phoneNumber = %s
                            """,
                            (profile_image_path, request.phone_number)
                        )
                    elif user_type == "superadmin":
                        await cursor.execute(
                            """
                            UPDATE SuperAdmin
                            SET profile_image_path = %s
                            WHERE phoneNumber = %s
                            """,
                            (profile_image_path, request.phone_number)
                        )
                    
                    await connection.commit()
                    
                    # Construct the network URL for the saved image
                    network_image_url = f"https://{server_ip}:{server_port}/{profile_image_path}"
                    logger.info(f"Image uploaded successfully for {user_type}: {request.phone_number}")
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": f"{user_type.capitalize()} profile image uploaded and updated successfully",
                            "profile_image_path": network_image_url,
                            "phone_number": request.phone_number
                        }
                    )
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while uploading and updating profile image: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while uploading profile image"
            )
        except Exception as e:
            logger.error(f"Unexpected error in upload_driver_image: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/delete-profile-image/")
    async def delete_profile_image(request: PhoneNumberRequest, server_ip: str = "bookingprimetech.com", server_port: str = "5002"):
        """
        Endpoint to delete a user's profile image and set it back to default.
        Requires the user's phone number.
        """
        logger.info(f"Deleting profile image for user: {request.phoneNumber}")
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check DriverInfo table
                    await cursor.execute(
                        """
                        SELECT profile_image_path, 'driver' as user_type 
                        FROM DriverInfo 
                        WHERE driverPhoneNumber = %s
                        """,
                        (request.phoneNumber,)
                    )
                    result = await cursor.fetchone()
                    
                    if result:
                        user_type = "driver"
                    else:
                        # Check AdminInfo table
                        await cursor.execute(
                            """
                            SELECT profile_image_path, 'admin' as user_type 
                            FROM AdminInfo 
                            WHERE PhoneNumber = %s
                            """,
                            (request.phoneNumber,)
                        )
                        result = await cursor.fetchone()
                        
                        if result:
                            user_type = "admin"
                        else:
                            # Check SuperAdmin table
                            await cursor.execute(
                                """
                                SELECT profile_image_path, 'superadmin' as user_type 
                                FROM SuperAdmin 
                                WHERE phoneNumber = %s
                                """,
                                (request.phoneNumber,)
                            )
                            result = await cursor.fetchone()
                            
                            if result:
                                user_type = "superadmin"
                    
                    # If no user is found in any table
                    if not result:
                        raise HTTPException(
                            status_code=404,
                            detail="User with this phone number does not exist in any table"
                        )
                    
                    # Update the profile image path to default for the identified user
                    if user_type == "driver":
                        await cursor.execute(
                            """
                            UPDATE DriverInfo
                            SET profile_image_path = %s
                            WHERE driverPhoneNumber = %s
                            """,
                            (DEFAULT_IMAGE_PATH, request.phoneNumber)
                        )
                    elif user_type == "admin":
                        await cursor.execute(
                            """
                            UPDATE AdminInfo
                            SET profile_image_path = %s
                            WHERE PhoneNumber = %s
                            """,
                            (DEFAULT_IMAGE_PATH, request.phoneNumber)
                        )
                    elif user_type == "superadmin":
                        await cursor.execute(
                            """
                            UPDATE SuperAdmin
                            SET profile_image_path = %s
                            WHERE phoneNumber = %s
                            """,
                            (DEFAULT_IMAGE_PATH, request.phoneNumber)
                        )
                    
                    await connection.commit()
                    
                    # Construct the network URL for the default image
                    network_image_url = f"https://{server_ip}:{server_port}/{DEFAULT_IMAGE_PATH}"
                    logger.info(f"Profile image reset to default for {user_type}: {request.phoneNumber}")
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": f"{user_type.capitalize()} profile image reset to default successfully",
                            "profile_image_path": network_image_url,
                            "phoneNumber": request.phoneNumber
                        }
                    )
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while resetting profile image: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while resetting profile image"
            )
        except Exception as e:
            logger.error(f"Unexpected error in delete_profile_image: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )
            
    @app.post("/SuperAdmin/updateFieldIncharge/")
    async def update_field_incharge(request: PhoneNumberRequest):
        logger.info(f"Updating field incharge for: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s", 
                        (cleaned_phone_number,)
                    )
                    driver = await cursor.fetchone()
                    
                    if not driver:
                        raise HTTPException(
                            status_code=404, 
                            detail="Driver with this phone number does not exist"
                        )

                    # Update the incharge field
                    await cursor.execute(
                        "UPDATE DriverInfo SET inCharge = 'No Incharge', approval_status = 'Deleted' WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    await connection.commit()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Field incharge updated successfully"
                        }
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while updating field incharge: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while updating field incharge"
            )
        except Exception as e:
            logger.error(f"Unexpected error in update_field_incharge: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )
    
    @app.post("/SuperAdmin/deleteAdmin/")
    async def delete_admin_and_update_driver(request: PhoneNumberRequest):
        logger.info(f"Deleting admin and updating associated drivers: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the admin exists
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    admin = await cursor.fetchone()
                    
                    if not admin:
                        raise HTTPException(
                            status_code=404,
                            detail="No admin found with this phone number"
                        )

                    # If admin exists, first update any drivers they were in charge of
                    await cursor.execute(
                        """
                        UPDATE DriverInfo 
                        SET inCharge = 'No Incharge', approval_status = 'Deleted' 
                        WHERE inCharge = %s
                        """,
                        (cleaned_phone_number,)
                    )
                    
                    # Then delete the admin
                    await cursor.execute(
                        "DELETE FROM AdminInfo WHERE PhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    await connection.commit()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Admin deleted successfully and associated drivers updated"
                        }
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while deleting admin: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while deleting admin"
            )
        except Exception as e:
            logger.error(f"Unexpected error in delete_admin_and_update_driver: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/SuperAdmin/deleteDriver/")
    async def delete_driver_by_superadmin(request: PhoneNumberRequest):
        logger.info(f"Super admin deleting driver: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    driver = await cursor.fetchone()
                    
                    if not driver:
                        raise HTTPException(
                            status_code=404,
                            detail="Driver with this phone number does not exist"
                        )

                    # Delete the driver
                    await cursor.execute(
                        "DELETE FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    await connection.commit()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Driver deleted successfully"
                        }
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while deleting driver: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while deleting driver"
            )
        except Exception as e:
            logger.error(f"Unexpected error in delete_driver_by_superadmin: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/Admin/deleteDriver/")
    async def delete_driver_by_admin(request: PhoneNumberRequest):
        logger.info(f"Admin removing driver assignment: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    driver = await cursor.fetchone()
                    
                    if not driver:
                        raise HTTPException(
                            status_code=404,
                            detail="Driver with this phone number does not exist"
                        )

                    # Update the driver's incharge
                    await cursor.execute(
                        "UPDATE DriverInfo SET inCharge = 'No Incharge',approval_status = 'Deleted' WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    await connection.commit()
                    
                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "Driver assignment removed successfully"
                        }
                    )
                    
        except HTTPException as e:
            raise e
        except aiomysql.Error as e:
            logger.error(f"Database error while removing driver assignment: {e}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while removing driver assignment"
            )
        except Exception as e:
            logger.error(f"Unexpected error in delete_driver_by_admin: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="An unexpected error occurred while processing your request"
            )

    @app.post("/checkrole/")
    async def check_role(request: PhoneNumberRequest, server_ip: str = "bookingprimetech.com", server_port: str = "5002"):
        logger.info(f"Checking role for phone number: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check in SuperAdminInfo table
                    await cursor.execute(
                        "SELECT * FROM SuperAdmin WHERE phoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    superadmin = await cursor.fetchone()
                    
                    if superadmin:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "role": "superadmin",
                                "userInfo": {
                                    "name": superadmin['Name'],
                                    "phoneNumber": superadmin['phoneNumber'],
                                    "id": superadmin['Id'],
                                    "autoNumber": superadmin['AutoNumber'],
                                    "profileImage": get_network_url(superadmin.get('profile_image_path', None), server_ip, server_port)
                                }
                            }
                        )

                    # Check in AdminInfo table
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    admin = await cursor.fetchone()
                    
                    if admin:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "role": "admin",
                                "userInfo": {
                                    "name": admin['adminName'],
                                    "phoneNumber": admin['PhoneNumber'],
                                    "id": admin['adminId'],
                                    "autoNumber": admin['AutoNumber'],
                                    "profileImage": get_network_url(admin.get('profile_image_path', None), server_ip, server_port)
                                }
                            }
                        )

                    # Check in DriverInfo table
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    driver = await cursor.fetchone()
                    
                    if driver:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "role": "driver",
                                "userInfo": {
                                    "name": driver['driverName'],
                                    "phoneNumber": driver['driverPhoneNumber'],
                                    "id": driver['driver_id'],
                                    "autoNumber": driver['AutoNumber'],
                                    "profileImage": get_network_url(driver.get('profile_image_path', None), server_ip, server_port),
                                    "approvalStatus": driver['approval_status'],
                                    "inCharge": driver['inCharge']
                                }
                            }
                        )

                    # If no matching record found in any table
                    return JSONResponse(
                        status_code=404,
                        content={
                            "status": "error",
                            "message": "No user found with this phone number",
                            "role": None
                        }
                    )

        except aiomysql.Error as e:
            logger.error(f"Database error while checking role: {e}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "Database error occurred while checking role",
                    "error": str(e)
                }
            )
        except Exception as e:
            logger.error(f"Unexpected error in check_role: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "An unexpected error occurred while processing your request",
                    "error": str(e)
                }
            )

    @app.post("/validateuser/")
    async def validate_user(request: PhoneNumberRequest):
        logger.info(f"Validating user for phone number: {request.phoneNumber}")
        cleaned_phone_number = f"{request.phoneNumber.strip()}"
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check in SuperAdmin table
                    await cursor.execute(
                        "SELECT * FROM SuperAdmin WHERE phoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    superadmin = await cursor.fetchone()
                    
                    if superadmin:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "exists"
                            }
                        )

                    # Check in AdminInfo table
                    await cursor.execute(
                        "SELECT * FROM AdminInfo WHERE PhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    admin = await cursor.fetchone()
                    
                    if admin:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "exists"
                            }
                        )

                    # Check in DriverInfo table
                    await cursor.execute(
                        "SELECT * FROM DriverInfo WHERE driverPhoneNumber = %s",
                        (cleaned_phone_number,)
                    )
                    driver = await cursor.fetchone()
                    
                    if driver:
                        return JSONResponse(
                            status_code=200,
                            content={
                                "status": "success",
                                "message": "exists"
                            }
                        )

                    # If no matching record found in any table
                    return JSONResponse(
                        status_code=404,
                        content={
                            "status": "error",
                            "message": "User does not exist"
                        }
                    )

        except aiomysql.Error as e:
            logger.error(f"Database error while validating user: {e}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "Database error occurred while validating user",
                    "error": str(e)
                }
            )
        except Exception as e:
            logger.error(f"Unexpected error in validate_user: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": "An unexpected error occurred while processing your request",
                    "error": str(e)
                }
            )

    @app.post("/Customer/UpdateFCM/")
    async def update_fcm_token(request: UpdateFCMRequest):
        """Update customer's FCM token if the phone number exists."""
        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                try:
                    # Check if the phone number exists
                    await cursor.execute(
                        "SELECT 1 FROM customerInfo WHERE customerPhoneNumber = %s",
                        (request.PhoneNumber,)
                    )
                    customer_exists = await cursor.fetchone()

                    if not customer_exists:
                        return JSONResponse(
                            status_code=404,
                            content={
                                "status": "failed",
                                "message": "Customer not found."
                            }
                        )

                    # Update FCM Token
                    await cursor.execute(
                        "UPDATE customerInfo SET customerFCM = %s WHERE customerPhoneNumber = %s",
                        (request.FcmToken, request.PhoneNumber)
                    )

                    await connection.commit()  # Save changes

                    return JSONResponse(
                        status_code=200,
                        content={
                            "status": "success",
                            "message": "FCM token updated successfully"
                        }
                    )

                except Exception as e:
                    print(f"Error updating FCM: {e}")
                    return JSONResponse(
                        status_code=500,
                        content={
                            "status": "error",
                            "message": "Internal Server Error",
                            "details": str(e)
                        }
                    )

