from flask import Flask, request, jsonify, send_from_directory
from flask_socketio import SocketIO, emit, join_room, leave_room
from flask_cors import CORS
from datetime import datetime
import mysql.connector.pooling
import logging
import os
from typing import Dict
from dataclasses import dataclass
from math import radians, cos, sin, asin, sqrt
import uuid
import ssl
import time
import threading
import hashlib
import base64
import pytz
import signal

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Handle SIGPIPE error
signal.signal(signal.SIGPIPE, signal.SIG_IGN)

app = Flask(__name__)
# CORS(app, resources={r"/*": {"origins": "*"}})
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading', engineio_logger=True)
active_trips = {}
driver_room_tracking = {}
last_emission_time = {}

# Construct full URL for the driver image using IP and port
server_ip = "0.0.0.0"
server_port = "5003"

PROFILE_IMAGES_FOLDER = os.path.abspath("./profile_images")

@socketio.on_error_default
def default_error_handler(e):
    """Global error handler for all namespaces"""
    if isinstance(e, BrokenPipeError):
        logger.error(f"Broken pipe error handled gracefully: {e}")
    else:
        logger.error(f"SocketIO error: {str(e)}")

@dataclass
class ClientSession:
    session_id: str
    created_at: datetime = datetime.now()
    last_update: datetime = datetime.now()

def dehash_otp(hashed_otp):
    # Try all possible 4-digit OTPs
    for i in range(10000):
        otp = f"{i:04d}"  # Format as 4-digit string
        if hashlib.md5(otp.encode()).hexdigest() == hashed_otp:
            return otp
    return None

def get_base64_image(image_path):
    with open(f".{image_path}", "rb") as image_file:
        return base64.b64encode(image_file.read()).decode('utf-8')
   
class LocationTrackingServer:
    def __init__(self):
        # Database configuration
        self.db_config = {
            'host': os.getenv('DB_HOST', 'localhost'),
            'user': os.getenv('DB_USER', 'root'),
            'password': os.getenv('DB_PASSWORD', 'Vaigai#2025@DB!'),
            'database': os.getenv('DB_NAME', 'vaigai_meter_db'),
            'pool_name': 'mypool',
            'pool_size': 32
        }
       
        # Active sessions storage
        self.sessions: Dict[str, ClientSession] = {}
        self.connection_pool = self._create_db_pool()

    def _create_db_pool(self):
        try:
            return mysql.connector.pooling.MySQLConnectionPool(**self.db_config)
        except Exception as e:
            logger.error(f"Failed to create database pool: {e}")
            raise
       
    def calculate_distance(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """
        Calculate the great circle distance between two points
        using the Haversine formula
        """
        try:
            # Convert string coordinates to float
            lat1, lon1, lat2, lon2 = map(float, [lat1, lon1, lat2, lon2])
           
            # Convert decimal degrees to radians
            lat1, lon1, lat2, lon2 = map(radians, [lat1, lon1, lat2, lon2])
           
            # Haversine formula
            dlat = lat2 - lat1
            dlon = lon2 - lon1
            a = sin(dlat/2)**2 + cos(lat1) * cos(lat2) * sin(dlon/2)**2
            c = 2 * asin(sqrt(a))
            r = 6371  # Radius of earth in kilometers
            return c * r
        except ValueError:
            logger.error("Error converting coordinates to float")
            return float('inf')

    def get_nearby_autos(self, lat: float, lon: float, radius_km: float = 5) -> list:
        """Get up to 5 nearest autos within specified radius"""
        try:
            current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with self.connection_pool.get_connection() as conn:
                with conn.cursor(dictionary=True) as cursor:
                    query = """
                    SELECT
                        PhoneNumber,
                        driverLatitude,
                        driverLongitude,
                        timeStamp
                    FROM driverLiveLocation
                    WHERE DutyStatus = 'OnDuty'
                    """
                    cursor.execute(query)
                    all_drivers = cursor.fetchall()
                   
                    # Filter drivers within radius
                    nearby_drivers = []
                    for driver in all_drivers:
                        distance = self.calculate_distance(
                            lat, lon,
                            driver['driverLatitude'],
                            driver['driverLongitude']
                        )
                        if distance <= radius_km:
                            driver['distance'] = round(distance, 2)
                            nearby_drivers.append({
                                'phoneNumber': driver['PhoneNumber'],
                                'latitude': driver['driverLatitude'],
                                'longitude': driver['driverLongitude'],
                                'distance': driver['distance'],
                                'lastUpdate': driver['timeStamp']
                            })
                    # Sort by distance and return only the 5 nearest drivers
                    return sorted(nearby_drivers, key=lambda x: x['distance'])[:5]
        except Exception as e:
            logger.error(f"Database error while fetching nearby autos: {e}")
            return []

    def _validate_coordinates(self, lat: float, lon: float) -> bool:
        """Validate if coordinates are within reasonable bounds"""
        try:
            lat, lon = float(lat), float(lon)
            return 9.31 <= lat <= 10.16 and 77.15 <= lon <= 78.25
        except ValueError:
            return False
   
    def check_driver_status(self, trip_id, user_sid):
        """Continuously check if the driver's status is accepted and emit the driver's location."""
        try:
            while True:
                # Check if trip is still active
                if trip_id not in active_trips:
                    logger.info(f"Trip {trip_id} no longer active, stopping status check")
                    return
           
                if trip_id not in active_trips or user_sid not in active_trips[trip_id]:
                    logger.info(f"User {user_sid} no longer in trip {trip_id}, stopping status check")
                    return

                try:
                    with self.connection_pool.get_connection() as conn:
                        with conn.cursor(dictionary=True) as cursor:
                            query = """
                            SELECT *
                            FROM trips
                            WHERE TripId = %s AND DriverTripStatus IN ('Accepted', 'Started', 'Completed', 'Pending','Cancelled', 'Declined')
                            """
                            cursor.execute(query, (trip_id,))
                            result = cursor.fetchone()                        
                            if result:
                                # Use current_status directly without showing 'Cancelled'
                                display_status = result['DriverTripStatus']

                                # Check again if session is active before emitting
                                if trip_id in active_trips and user_sid in active_trips[trip_id]:
                                    try:
                                        dehashed_otp = dehash_otp(result['OTP'])
                                        cursor.execute(
                                            """
                                            SELECT profile_image_path
                                            FROM DriverInfo
                                            WHERE driverPhoneNumber = %s
                                            """,
                                            (result['DriverPhoneNumber'],)
                                        )
                                        driver_info = cursor.fetchone()
                                        driver_image_path = driver_info['profile_image_path'] if driver_info else None
                                       
                                        driver_image_url = (
                                            f"https://{server_ip}:{server_port}{driver_image_path}"
                                            if driver_image_path else f"https://{server_ip}:{server_port}/profile_images/default_profile.jpg"
                                        )

                                        driver_data = {
                                            'type': 'driver_location',
                                            'trip_id': trip_id,
                                            'Driverlatitude': result['DriverLat'],
                                            'Driverlongitude': result['DriverLong'],
                                            'PickupLat': result['StartLat'],
                                            'PickupLong': result['StartLong'],
                                            'DropLat': result['EndLat'],
                                            'DropLong': result['EndLong'],
                                            'OTP': dehashed_otp,
                                            'StartAddress': result['StartAddress'],
                                            'EndAddress': result['EndAddress'],
                                            'DriverPhoneNumber': result['DriverPhoneNumber'],
                                            'DriverName': result['DriverName'],
                                            'AutoNumber': result['AutoNumber'],
                                            'status': display_status,
                                            'driver_image': driver_image_url,
                                            'tripkm': result['TripKM'],
                                            'tripduration': result['TripDuration'],
                                            'tripfare': result['TotalFare'],
                                            'is_Arrived': result['is_Arrived']
                                        }
                                       
                                        try:
                                            socketio.emit('trip_updates', driver_data, room=trip_id)
                                        except BrokenPipeError:
                                            logger.error(f"Broken pipe error when emitting to trip {trip_id}")
                                            return  # Exit the thread
                                        except Exception as emit_error:
                                            logger.error(f"Error emitting trip updates: {emit_error}")
                                            return
                                   
                                    except Exception as emit_error:
                                        logger.error(f"Error emitting trip updates: {emit_error}")
                                        return
                               
                                else:
                                    logger.info(f"Trip {trip_id} or user {user_sid} became inactive during processing")
                                    return
                            else:
                                # Trip is no longer active, stop checking
                                logger.info(f"Trip {trip_id} no longer active in database")
                                return
                except mysql.connector.errors.PoolError:
                    logger.error(f"Database connection pool error for trip {trip_id}")
                    time.sleep(2)  # Wait before retry
                    continue
                except mysql.connector.Error as db_err:
                    logger.error(f"Database error for trip {trip_id}: {db_err}")
                    time.sleep(2)  # Wait before retry
                    continue

                # Add a reasonable sleep to avoid tight loops
                time.sleep(5)
        except Exception as e:
            logger.error(f"Error checking driver status for trip {trip_id}: {e}")
            return

location_server = LocationTrackingServer()

@app.route('/Connect', methods=['POST'])
def connect():
    """Create a new session"""
    session_id = str(uuid.uuid4())
    location_server.sessions[session_id] = ClientSession(session_id=session_id)
   
    return jsonify({
        "status": "connected",
        "session_id": session_id
    })

@app.route('/nearbyAutos', methods=['POST'])
def get_nearby_autos():
    """Get nearby autos based on provided coordinates"""
    try:
        data = request.get_json()
       
        if not data:
            return jsonify({
                "status": "error",
                "message": "No data provided"
            }), 400
       
        lat = data.get('latitude')
        lon = data.get('longitude')
       
        if not all([lat, lon]):
            return jsonify({
                "status": "error",
                "message": "Missing coordinates"
            }), 400
       
        if not location_server._validate_coordinates(lat, lon):
            return jsonify({
                "status": "error",
                "message": "Invalid coordinates"
            }), 400
       
        # Get the nearby autos
        nearby_autos_list = location_server.get_nearby_autos(lat, lon)
       
        # Convert the list to a dictionary with autoId as the key
        nearby_autos_dict = {auto['phoneNumber']: auto for auto in nearby_autos_list}
   
        return jsonify({
            "nearbyAutos": nearby_autos_dict
        })
   
    except Exception as e:
        logger.error(f"Error processing request: {e}")
        return jsonify({
            "status": "error",
            "message": "Internal server error"
        }), 500        
       
   
@app.route('/profile_images/<path:filename>')
def serve_profile_image(filename):
    """Serve images from the profile_images folder."""
    try:
        return send_from_directory(PROFILE_IMAGES_FOLDER, filename)
    except FileNotFoundError:
        logger.error(f"Image not found: {filename}")
        return "Image not found", 404

@socketio.on('connect')
def handle_connect():
    logger.info(f'Client connected: {request.sid}')
    emit('message', {'data': 'Connected to the server'})

# Add error handlers
@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal error: {error}")
    return jsonify({"error": "Internal server error"}), 500

@socketio.on_error()
def error_handler(e):
    logger.error(f"SocketIO error: {str(e)}")
   
@socketio.on_error_default
def default_error_handler(e):
    logger.error(f"SocketIO default error: {str(e)}")

@socketio.on('disconnect')
def handle_disconnect(sid=None):
    try:
        if sid is None:
            sid = request.sid
        logger.info(f'Client disconnected: {sid}')
        # Handle driver room cleanup
        drivers_to_remove = []
        for driver, sessions in list(driver_room_tracking.items()):
            if sid in sessions:
                sessions.remove(sid)
                leave_room(f"driver_{driver}")
                if not sessions:
                    drivers_to_remove.append(driver)

        # Remove empty driver rooms
        for driver in drivers_to_remove:
            del driver_room_tracking[driver]

        # Handle active trips cleanup
        trips_to_remove = []
        for trip_id, participants in list(active_trips.items()):
            if sid in participants:
                participants.remove(sid)
                leave_room(trip_id)
                if not participants:
                    trips_to_remove.append(trip_id)
           
        # Remove empty trips
        for trip_id in trips_to_remove:    
            del active_trips[trip_id]

    except Exception as e:
        logger.error(f"Error in disconnect handler: {e}")

@socketio.on('leave_trip')
def handle_leave_trip(data):
    try:
        trip_id = data.get('trip_id')
        if not trip_id:
            emit('error', {'message': 'Trip ID is required'})
            return

        # Leave the room
        leave_room(trip_id)
       
        # Remove from tracking
        if trip_id in active_trips and request.sid in active_trips[trip_id]:
            active_trips[trip_id].remove(request.sid)
            if not active_trips[trip_id]:
                del active_trips[trip_id]
       
       
        logger.info(f'Client {request.sid} left trip {trip_id}')
       
    except Exception as e:
        logger.error(f'Error in handle_leave_trip: {str(e)}')
        emit('error', {'message': 'Failed to leave trip'})

@socketio.on('trip_message')
def handle_trip_message(data):
    try:
        trip_id = data.get('trip_id')
        message = data.get('message')
       
        if not trip_id or not message:
            emit('error', {'message': 'Trip ID and message are required'})
            return
       
        logger.info(f'Message sent in trip {trip_id}')
       
    except Exception as e:
        logger.error(f'Error in handle_trip_message: {str(e)}')
        emit('error', {'message': 'Failed to send message'})
   
@socketio.on('TripUpdates')
def handle_join_trip(data):
    try:
        trip_id = data.get('trip_id')
        if not trip_id:
            emit('error', {'message': 'Trip ID is required'})
            return

        # Join the room for this trip
        join_room(trip_id)

        # Track participant
        if trip_id not in active_trips:
            active_trips[trip_id] = set()
        active_trips[trip_id].add(request.sid)

        logger.info(f'Client {request.sid} joined trip {trip_id}')
       
        # Check current driver status in the database
        with location_server.connection_pool.get_connection() as conn:
            with conn.cursor(dictionary=True) as cursor:
                query = """
                SELECT * FROM trips WHERE TripId = %s
                """
                cursor.execute(query, (trip_id,))
                trip_data = cursor.fetchone()                
                if trip_data:
                    # Send immediate update regardless of status
                    dehashed_otp = dehash_otp(trip_data['OTP'])
                    # Search for profile image in multiple tables
                    phone_number = trip_data['DriverPhoneNumber']
                    profile_query = """
                    SELECT profile_image_path
                    FROM DriverInfo
                    WHERE driverPhoneNumber = %s
                    UNION ALL
                    SELECT profile_image_path
                    FROM AdminInfo
                    WHERE PhoneNumber = %s
                    UNION ALL
                    SELECT profile_image_path
                    FROM SuperAdmin
                    WHERE phoneNumber = %s
                    LIMIT 1
                    """
                    cursor.execute(profile_query, (phone_number, phone_number, phone_number))
                    driver_info = cursor.fetchone()
                    driver_image_path = driver_info['profile_image_path'] if driver_info else None

                    driver_image_url = (
                        f"https://{server_ip}:{server_port}{driver_image_path}"
                        if driver_image_path else f"https://{server_ip}:{server_port}/profile_images/default_profile.jpg"
                    )

                    initial_update = {
                        'type': 'driver_location',
                        'trip_id': trip_id,
                        'Driverlatitude': trip_data['DriverLat'],
                        'Driverlongitude': trip_data['DriverLong'],
                        'PickupLat': trip_data['StartLat'],
                        'PickupLong': trip_data['StartLong'],
                        'DropLat': trip_data['EndLat'],
                        'DropLong': trip_data['EndLong'],
                        'OTP': dehashed_otp,
                        'StartAddress': trip_data['StartAddress'],
                        'EndAddress': trip_data['EndAddress'],
                        'DriverPhoneNumber': trip_data['DriverPhoneNumber'],
                        'DriverName': trip_data['DriverName'],
                        'AutoNumber': trip_data['AutoNumber'],
                        'status': trip_data['DriverTripStatus'],
                        'driver_image': driver_image_url,
                        'tripkm': trip_data['TripKM'],
                        'tripduration': trip_data['TripDuration'],
                        'tripfare': trip_data['TotalFare'],
                        'is_Arrived': trip_data['is_Arrived']
                    }
                   
                    if request.sid in active_trips.get(trip_id, []):
                        emit('trip_updates', initial_update)
                   
                   
                    thread = threading.Thread(
                        target=location_server.check_driver_status,
                        args=(trip_id, request.sid),
                        daemon=True
                    )
                    thread.start()
           
    except Exception as e:
        logger.error(f'Error in handle_join_trip: {str(e)}')
        emit('error', {'message': 'Failed to join trip'})
        return {'error': 'Failed to join trip'}

@socketio.on('location_update')
def handle_driver_update(data):
    try:
        driver_phone_number = data.get('phoneNumber')
        latitude = data.get('latitude')
        longitude = data.get('longitude')
        driver_room = f"driver_{driver_phone_number}"
        current_time = time.time()
        if driver_phone_number not in driver_room_tracking or request.sid not in driver_room_tracking[driver_phone_number]:
            join_room(driver_room)
            if driver_phone_number not in driver_room_tracking:
                driver_room_tracking[driver_phone_number] = set()
            driver_room_tracking[driver_phone_number].add(request.sid)
        if not all([driver_phone_number, latitude, longitude]):
            emit('driver_error', {'message': 'Phone number, latitude, and longitude are required'})
            return
       
        # Validate coordinates
        try:
            lat, lon = float(latitude), float(longitude)
            if not (9.31 <= lat <= 10.16 and 77.15 <= lon <= 78.25):
                emit('driver_error', {'message': 'Invalid coordinates'})
                return
        except ValueError:
            emit('driver_error', {'message': 'Invalid coordinate format'})
            return
        if (driver_phone_number not in last_emission_time or
            current_time - last_emission_time[driver_phone_number] >= 10):
            response = {
                "trip_id": "abc123",
                "driver_name": "John Doe",
                "start_time": "2023-04-20T10:00:00Z",
                "end_time": "2023-04-20T10:30:00Z",
                "distance": 5.2,
                "fare": 12.50
            }
            if request.sid in driver_room_tracking.get(driver_phone_number, []):
                emit('trip_updates', response, room=driver_room)
           
            # Update the last emission time for this driver
            last_emission_time[driver_phone_number] = current_time

        # Database connection and operations
        with location_server.connection_pool.get_connection() as conn:
            with conn.cursor(dictionary=True) as cursor:
                # Validate driver exists
                cursor.execute(
                    "SELECT Id, driverName FROM DriverInfo WHERE driverPhoneNumber = %s",
                    (driver_phone_number,)
                )
                driver = cursor.fetchone()
               
                if not driver:
                    emit('driver_error', {'message': 'Driver not found'})
                    return
               
                # Create driver-specific room
                driver_room = f"driver_{driver_phone_number}"
                join_room(driver_room)
               
                # Update driver's live location
                cursor.execute("""
                    INSERT INTO driverLiveLocation
                    (Id, driverLatitude, driverLongitude, timeStamp)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                    driverLatitude = %s,
                    driverLongitude = %s,
                    timeStamp = %s
                """, (
                    driver['Id'], lat, lon, datetime.now(),
                    lat, lon, datetime.now()
                ))
               
                # Check for new trips for this driver
                cursor.execute("""
                    SELECT TripId, StartAddress, EndAddress, StartLat, StartLong,
                           EndLat, EndLong, CustomerName, CustomerPhoneNumber,
                           DriverTripStatus, OTP
                    FROM trips
                    WHERE DriverPhoneNumber = %s
                    AND DriverTripStatus IN ('Pending', 'Accepted')
                """, (driver_phone_number,))
                active_trips = cursor.fetchall()
               
                # Commit location update
                conn.commit()
               
                # Prepare response
                response = {
                    'location_status': 'updated',
                    'trips': []
                }
               
                # Process and prepare trip notifications
                for trip in active_trips:
                    # Dehash OTP
                    dehashed_otp = dehash_otp(trip['OTP']) if trip['OTP'] else None
                   
                    # Fetch driver's profile image
                    cursor.execute(
                        """
                        SELECT profile_image_path
                        FROM DriverInfo
                        WHERE driverPhoneNumber = %s
                        """,
                        (driver_phone_number,)
                    )
                    driver_info = cursor.fetchone()
                    driver_image_path = driver_info['profile_image_path'] if driver_info else None
                    driver_image_base64 = get_base64_image(driver_image_path) if driver_image_path else None
                   
                    trip_notification = {
                        'trip_id': trip['TripId'],
                        'start_address': trip['StartAddress'],
                        'end_address': trip['EndAddress'],
                        'pickup_lat': trip['StartLat'],
                        'pickup_long': trip['StartLong'],
                        'drop_lat': trip['EndLat'],
                        'drop_long': trip['EndLong'],
                        'customer_name': trip['CustomerName'],
                        'customer_phone': trip['CustomerPhoneNumber'],
                        'status': trip['DriverTripStatus'],
                        'otp': dehashed_otp,
                        'driver_image': driver_image_base64
                    }
                   
                    response['trips'].append(trip_notification)
                   
                    # Send individual trip notifications
                    socketio.emit('new_trip', trip_notification, room=driver_room)
               
                logger.info(f'Driver {driver_phone_number} location updated with {len(active_trips)} active trips')
               
                return response
   
    except Exception as e:
        logger.error(f'Error in driver update: {str(e)}')
        emit('driver_error', {'message': 'Update failed'})
