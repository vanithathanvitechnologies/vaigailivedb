from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from contextlib import asynccontextmanager
import aiomysql
import configparser
from datetime import datetime, timezone
import math
from fastapi.responses import JSONResponse
from urllib.parse import unquote
import traceback
import pytz
import database

config = configparser.ConfigParser()
config.read("config.cfg")
DB_CONFIG = config['database']

# Request model
class SaveGoToAddressRequest(BaseModel):
    CurrentPhoneNumber: str
    GoLat: float
    GoLang: float
    GoToAddress: str

class GetGoToAddressRequest(BaseModel):
    CurrentPhoneNumber: str

class UpdatePrimaryAddressRequest(BaseModel):
    phoneNumber: str
    address: str

class DeleteAddressRequest(BaseModel):
    phoneNumber: str
    address: str

# Pydantic model to parse input data
class GotoRequest(BaseModel):
    phonenumber: str
    gotostatus: str

async def initialize_goto_endpoints(app: FastAPI):
    @app.post("/Driver/saveGoToAddress/")
    async def save_goto_address(request: SaveGoToAddressRequest):
        phone_number = request.CurrentPhoneNumber
        address = request.GoToAddress
        lat = request.GoLat
        long = request.GoLang

        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # Check if the driver exists based on phone number
                    select_query = """
                    SELECT address1, address2, address3, is_primary_address 
                    FROM driverLiveLocation 
                    WHERE PhoneNumber = %s
                    LIMIT 1
                    """
                    await cursor.execute(select_query, (phone_number,))
                    result = await cursor.fetchone()

                    if not result:
                        return JSONResponse(
                            status_code=404, 
                            content={"detail": f"Driver with phone number {phone_number} not found"}
                        )
                    
                    # Handle dictionary-style result
                    addresses = {
                        'address1': result['address1'] if isinstance(result, dict) else result[0],
                        'address2': result['address2'] if isinstance(result, dict) else result[1],
                        'address3': result['address3'] if isinstance(result, dict) else result[2],
                        'is_primary_address': result['is_primary_address'] if isinstance(result, dict) else result[3]
                    }                    
                    # Check if address already exists and update that slot
                    existing_slot = None
                    for i in range(1, 4):
                        field = f'address{i}'
                        value = addresses[field]
                        if value and isinstance(value, str) and value.strip().lower() == address.strip().lower():
                            existing_slot = i
                            break

                    local_tz = pytz.timezone('Asia/Kolkata')  

                    # # Get the current local time
                    # current_time = datetime.now(local_tz)
                    if existing_slot:
                        # Update existing address slot with new coordinates
                        update_query = f"""
                        UPDATE driverLiveLocation 
                        SET go_lat{existing_slot} = %s, 
                            go_long{existing_slot} = %s, 
                            timeStamp = %s
                        WHERE PhoneNumber = %s
                        """
                        await cursor.execute(
                            update_query, 
                            (lat, long, datetime.now(local_tz), phone_number)
                        )
                        await connection.commit()
                        return JSONResponse(
                            status_code=200, 
                            content={"message": f"Updated existing address in slot {existing_slot}"}
                        )

                    # Find first empty slot
                    update_field = None
                    for i in range(1, 4):
                        field = f'address{i}'
                        value = addresses[field]
                        if value is None or (isinstance(value, str) and value.strip() == ''):
                            update_field = i
                            break

                    if update_field is None:
                        return JSONResponse(
                            status_code=400, 
                            content={"detail": "All address slots are already filled"}
                        )

                    # Set primary address if it's the first address (slot 1) or no primary exists
                    set_primary = update_field == 1 or not addresses['is_primary_address']

                    # Prepare and execute update query
                    update_query = f"""
                    UPDATE driverLiveLocation 
                    SET address{update_field} = %s, 
                        go_lat{update_field} = %s, 
                        go_long{update_field} = %s, 
                        {f'is_primary_address = %s, is_primary_lat = %s, is_primary_long = %s,' if set_primary else ''}
                        timeStamp = %s
                    WHERE PhoneNumber = %s
                    """

                    params = [address, lat, long]
                    if set_primary:
                        params.extend([address, lat, long])
                    params.extend([datetime.now(timezone.utc), phone_number])
                    
                    await cursor.execute(update_query, params)
                    await connection.commit()

                    message = "GoTo address saved successfully"
                    if set_primary:
                        message += " and set as primary address"
                    message += f" in slot {update_field}"
                    
                    return JSONResponse(
                        status_code=200, 
                        content={"message": message}
                    )

        except Exception as e:
            print(f"Error: {str(e)}")
            traceback.print_exc()  # Add this to get the full error traceback
            return JSONResponse(
                status_code=500, 
                content={"detail": f"Internal server error: {str(e)}"}
            )

    # Get GoToAddress API
    @app.post("/Driver/getGoToAddress/")
    async def get_goto_address(request: GetGoToAddressRequest):
        phone_number = request.CurrentPhoneNumber.strip()     
        if not phone_number.startswith("+"):
            phone_number = f"+{phone_number.strip()}"
        
        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    query = """
                    SELECT d.address1, d.address2, d.address3, is_primary_address
                    FROM driverLiveLocation d
                    WHERE d.PhoneNumber = %s
                    """
                    await cursor.execute(query, (phone_number,))
                    result = await cursor.fetchone()
                    addresses = {
                        "address1": result["address1"],
                        "address2": result["address2"],
                        "address3": result["address3"],
                        "is_primary_address": result["is_primary_address"]
                    }
                    return JSONResponse(status_code=200, content={"data": addresses})

        except Exception as e:
            return JSONResponse(status_code=500, content={"detail": f"Internal server error: {str(e)}"})

    # Update Primary Address API
    @app.post("/Driver/updatePrimaryAddress")
    async def update_primary_address(request: UpdatePrimaryAddressRequest):
        phone_number = request.phoneNumber
        address = request.address

        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First verify address exists
                    check_query = """
                    SELECT 1 FROM driverLiveLocation 
                    WHERE PhoneNumber = %s 
                    AND (address1 = %s OR address2 = %s OR address3 = %s)
                    """
                    await cursor.execute(check_query, (phone_number, address, address, address))
                    if not await cursor.fetchone():
                        return JSONResponse(
                            content={"detail": "Address not found for this driver"}
                        )

                    update_query = """
                    UPDATE driverLiveLocation 
                    SET is_primary_address = CASE 
                        WHEN address1 = %s THEN address1
                        WHEN address2 = %s THEN address2
                        WHEN address3 = %s THEN address3
                        ELSE is_primary_address
                    END,
                    is_primary_lat = CASE 
                        WHEN address1 = %s THEN go_lat1
                        WHEN address2 = %s THEN go_lat2
                        WHEN address3 = %s THEN go_lat3
                        ELSE is_primary_lat
                    END,
                    is_primary_long = CASE 
                        WHEN address1 = %s THEN go_long1
                        WHEN address2 = %s THEN go_long2
                        WHEN address3 = %s THEN go_long3
                        ELSE is_primary_long
                    END
                    WHERE PhoneNumber = %s
                    """
                    await cursor.execute(
                        update_query, 
                        (address, address, address, address, address, address, address, address, address, phone_number)
                    )
                    await connection.commit()

                    return JSONResponse(
                        status_code=200, 
                        content={"message": "Primary address updated successfully"}
                    )

        except Exception as e:
            print(f"Error: {str(e)}")
            return JSONResponse(
                status_code=500, 
                content={"detail": f"Internal server error: {str(e)}"}
            )

    @app.post("/Driver/deleteAddress")
    async def delete_address(request: DeleteAddressRequest):
        phone_number = request.phoneNumber
        address = request.address

        try:
            async for connection in database.get_db():
                async with connection.cursor() as cursor:
                    # First verify address exists
                    check_query = """
                    SELECT address1, address2, address3, 
                        go_lat1, go_long1, 
                        go_lat2, go_long2, 
                        go_lat3, go_long3,
                        is_primary_address, is_primary_lat, is_primary_long
                    FROM driverLiveLocation
                    WHERE PhoneNumber = %s
                    """
                    await cursor.execute(check_query, (phone_number,))
                    result = await cursor.fetchone()

                    if not result or (result["address1"] is None and result["address2"] is None and result["address3"] is None):
                        return JSONResponse(
                            status_code=404,
                            content={"detail": "No addresses found for the given phone number"}
                        )

                    # Collect all non-None addresses and their coordinates
                    all_addresses = [
                        (result["address1"], result["go_lat1"], result["go_long1"]),
                        (result["address2"], result["go_lat2"], result["go_long2"]),
                        (result["address3"], result["go_lat3"], result["go_long3"])
                    ]

                    # Remove the address to be deleted
                    filtered_addresses = [addr for addr in all_addresses if addr[0] != address and addr[0] is not None]

                    # Repack addresses to ensure continuous filling from the start
                    updated_addresses = filtered_addresses + [(None, None, None)] * (3 - len(filtered_addresses))

                    # Check if the address being deleted was the primary address
                    is_primary_was_deleted = result["is_primary_address"] == address

                    # Update query to handle primary address logic
                    update_query = """
                    UPDATE driverLiveLocation
                    SET 
                        address1 = %s, go_lat1 = %s, go_long1 = %s,
                        address2 = %s, go_lat2 = %s, go_long2 = %s,
                        address3 = %s, go_lat3 = %s, go_long3 = %s,
                        is_primary_address = CASE 
                            WHEN %s THEN 
                                CASE 
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    ELSE NULL
                                END
                            ELSE is_primary_address
                        END,
                        is_primary_lat = CASE 
                            WHEN %s THEN 
                                CASE 
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    ELSE NULL
                                END
                            ELSE is_primary_lat
                        END,
                        is_primary_long = CASE 
                            WHEN %s THEN 
                                CASE 
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    WHEN %s IS NOT NULL THEN %s
                                    ELSE NULL
                                END
                            ELSE is_primary_long
                        END
                    WHERE PhoneNumber = %s
                    """

                    params = [
                        # Address 1
                        updated_addresses[0][0], updated_addresses[0][1], updated_addresses[0][2],
                        # Address 2
                        updated_addresses[1][0], updated_addresses[1][1], updated_addresses[1][2],
                        # Address 3
                        updated_addresses[2][0], updated_addresses[2][1], updated_addresses[2][2],
                        # Primary address logic
                        is_primary_was_deleted,
                        updated_addresses[0][0], updated_addresses[0][0],
                        updated_addresses[1][0], updated_addresses[1][0],
                        updated_addresses[2][0], updated_addresses[2][0],
                        # Primary latitude logic
                        is_primary_was_deleted,
                        updated_addresses[0][1], updated_addresses[0][1],
                        updated_addresses[1][1], updated_addresses[1][1],
                        updated_addresses[2][1], updated_addresses[2][1],
                        # Primary longitude logic
                        is_primary_was_deleted,
                        updated_addresses[0][2], updated_addresses[0][2],
                        updated_addresses[1][2], updated_addresses[1][2],
                        updated_addresses[2][2], updated_addresses[2][2],
                        # Phone number
                        phone_number
                    ]

                    await cursor.execute(update_query, params)
                    await connection.commit()

                    return JSONResponse(
                        status_code=200,
                        content={"message": "Address deleted and primary address updated successfully"}
                    )

        except Exception as e:
            print(f"Error: {str(e)}")
            return JSONResponse(
                status_code=500,
                content={"detail": f"Internal server error: {str(e)}"}
            )

    @app.post("/Driver/goto/")
    async def update_goto_status(request: GotoRequest):
        phone_number = request.phonenumber
        goto_status = request.gotostatus

        # Validate input: we now expect goto_status to be a string '0' or '1'
        if goto_status not in ["0", "1"]:
            return JSONResponse(status_code=400, content={"detail": "Invalid goto status"})

        # Convert goto_status to int before storing in the database
        goto_status_int = int(goto_status)

        # Use async context manager to interact with the DB
        async for connection in database.get_db():
            async with connection.cursor() as cursor:
                # Fetch the driver's current goto_count and goto_status
                await cursor.execute("""
                    SELECT goto_count, goto_status, is_primary_address 
                    FROM driverLiveLocation 
                    WHERE PhoneNumber = %s
                """, (phone_number,))
                driver = await cursor.fetchone()

                if driver is None:
                    return JSONResponse(status_code=404, content={"detail": "Driver not found"})
                
                # Check if is_primary_address has a value
                if not driver['is_primary_address']:
                    return JSONResponse(status_code=200, content={"detail": "Please update the goto place"})
            
                # Check if goto_count has reached the limit
                if driver['goto_count'] >= 2:
                    return JSONResponse(status_code=200, content={"detail": "Maximum Goto count reached for today"})

                # Update the goto_status (as an int) and increment goto_count
                await cursor.execute("""
                    UPDATE driverLiveLocation
                    SET goto_status = %s
                    WHERE PhoneNumber = %s
                """, (goto_status_int, phone_number))
                await connection.commit()

                # Return the updated goto_count and goto_status
                return {"goto_count": driver['goto_count'], "goto_status": driver['goto_status']}
