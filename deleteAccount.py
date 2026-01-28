from fastapi import FastAPI, HTTPException, BackgroundTasks, Query, Request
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
import database

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# Load the configuration file
config = configparser.ConfigParser()
config.read("config.cfg")

DB_CONFIG = config['database']

class DeleteAccount(BaseModel):
    phonenumber: str

async def delete_account(app: FastAPI):
    @app.post("/deleteaccount")
    async def delete_account(data: DeleteAccount):
        phonenumber = data.phonenumber
        try:
            logger.info(f"Received request to delete account with phone number: {phonenumber}")

            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the phone number exists in the drivers table
                    logger.debug(f"Checking drivers table for phone number: {phonenumber}")
                    await cursor.execute("SELECT profile_image_path FROM DriverInfo WHERE driverPhoneNumber = %s", (phonenumber,))
                    driver = await cursor.fetchone()

                    if driver:
                            # Retrieve the image path for the specific column
                        image_path = driver.get('profile_image_path') if driver.get('profile_image_path') else None
                        logger.debug(f"Processing image at path: {image_path}")

                        if image_path and os.path.exists(image_path):
                            try:
                                os.remove(image_path)  # Delete the specific image
                                logger.debug(f"Deleted image file: {image_path}")
                            except Exception as e:
                                logger.error(f"Error deleting image file {image_path}: {str(e)}")
                        # Delete from drivers table
                        logger.info(f"Deleting from drivers table for phone number: {phonenumber}")
                        await cursor.execute("DELETE FROM DriverInfo WHERE driverPhoneNumber = %s", (phonenumber,))
                        await connection.commit()
                        return JSONResponse(
                            status_code=200,
                            content={"message": "User deleted successfully", "deleted_from": "DriverInfo"}
                        )

                    # Check if the phone number exists in the customers table
                    logger.debug(f"Checking customers table for phone number: {phonenumber}")
                    await cursor.execute("SELECT profile_image_path FROM customerInfo WHERE customerPhoneNumber = %s", (phonenumber,))
                    customer = await cursor.fetchone()

                    if customer:
                        # Retrieve and delete customer image if it exists
                        image_path = customer.get('profile_image_path')
                        logger.debug(f"Retrieved customer image path: {image_path}")

                        if image_path and os.path.exists(image_path):
                            try:
                                os.remove(image_path)
                                logger.info(f"Deleted customer image file: {image_path}")
                            except Exception as e:
                                logger.error(f"Error deleting customer image file {image_path}: {str(e)}")
                                raise HTTPException(status_code=500, detail=f"Failed to delete customer image file: {image_path}")
                        # Delete from customers table
                        logger.info(f"Deleting from customers table for phone number: {phonenumber}")
                        print(f"Deleting from customers table for phone number: {phonenumber}")
                        await cursor.execute("DELETE FROM customerInfo WHERE customerPhoneNumber = %s", (phonenumber,))
                        await connection.commit()
                        return JSONResponse(
                            status_code=200,
                            content={"message": "User deleted successfully", "deleted_from": "customers"}
                        )

                    # Check if the phone number exists in the AdminInfo table
                    logger.debug(f"Checking AdminInfo table for phone number: {phonenumber}")
                    await cursor.execute("SELECT profile_image_path FROM AdminInfo WHERE PhoneNumber = %s", (phonenumber,))
                    admin = await cursor.fetchone()

                    if admin:
                        # Delete Admin image if it exists
                        image_path = admin.get('profile_image_path')
                        logger.debug(f"Retrieved Admin image path: {image_path}")

                        if image_path and os.path.exists(image_path):
                            try:
                                os.remove(image_path)
                                logger.info(f"Deleted Admin image file: {image_path}")
                            except Exception as e:
                                logger.error(f"Error deleting Admin image file {image_path}: {str(e)}")
                                raise HTTPException(status_code=500, detail=f"Failed to delete Admin image file: {image_path}")

                        # Delete Admin record
                        logger.info(f"Deleting Admin with phone number: {phonenumber}")
                        await cursor.execute("DELETE FROM AdminInfo WHERE PhoneNumber = %s", (phonenumber,))
                        await connection.commit()
                        return JSONResponse(
                            status_code=200,
                            content={"message": "User deleted successfully", "deleted_from": "AdminInfo"}
                        )


                    # Check if the phone number exists in the SuperAdmin table
                    logger.debug(f"Checking SuperAdmin table for phone number: {phonenumber}")
                    await cursor.execute("SELECT profile_image_path FROM SuperAdmin WHERE phoneNumber = %s", (phonenumber,))
                    superadmin = await cursor.fetchone()

                    if superadmin:
                        # Delete SuperAdmin image if it exists
                        image_path = superadmin.get('profile_image_path')
                        logger.debug(f"Retrieved SuperAdmin image path: {image_path}")

                        if image_path and os.path.exists(image_path):
                            try:
                                os.remove(image_path)
                                logger.info(f"Deleted SuperAdmin image file: {image_path}")
                            except Exception as e:
                                logger.error(f"Error deleting SuperAdmin image file {image_path}: {str(e)}")
                                raise HTTPException(status_code=500, detail=f"Failed to delete SuperAdmin image file: {image_path}")

                        # Delete SuperAdmin record
                        logger.info(f"Deleting SuperAdmin with phone number: {phonenumber}")
                        await cursor.execute("DELETE FROM SuperAdmin WHERE phoneNumber = %s", (phonenumber,))
                        await connection.commit()
                        logger.info("SuperAdmin deleted successfully")
                        return JSONResponse(
                            status_code=200,
                            content={"message": "User deleted successfully", "deleted_from": "SuperAdmin"}
                        )

                    # If not found in either table
                    logger.warning(f"No user found with the phone number: {phonenumber}")
                    return JSONResponse(
                        status_code=404,
                        content={"error": "No user found with the given phone number"}
                    )
                    
        except Exception as e:
            logger.error(f"Error while deleting account: {str(e)}")
            print(f"Error while deleting account: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={"error": "An error occurred while deleting the account", "details": str(e)}
            )

    