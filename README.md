# Vaigai Meter Auto Booking System

A FastAPI-based real-time auto/taxi booking system with driver tracking, trip management, and Firebase integration.

## System Architecture

The system consists of several key components:

- **FastAPI Backend Server**: Handles all API endpoints and business logic
- **Firebase Integration**: For real-time notifications and messaging
- **MySQL Database**: Stores trip, driver, and customer information
- **SSL/HTTPS Support**: Secure communication with SSL certificates

## Core Features

1. **Trip Management**
   - Create new trip bookings
   - Real-time driver assignment based on proximity
   - OTP verification for trip start
   - Trip status tracking (Pending, Accepted, Started, Completed)
   - Trip route tracking

2. **Driver Location Management**
   - Real-time driver location updates
   - Duty status tracking (OnDuty, OffDuty, InTrip)
   - Automatic nearest driver assignment

3. **Real-time Notifications**
   - Firebase Cloud Messaging (FCM) integration
   - Driver notifications for new trips
   - Customer notifications for trip updates

## Project Structure

<!-- ```
vaigaiMeterAuto/
├── main.py                 # Main application entry point
├── appRoutes.py           # Trip management and booking routes
├── driverLocatioUpdate.py # Driver location tracking
├── info.py               # Additional information routes
├── webRoutes.py          # Web-specific routes
├── config.cfg            # Configuration file
├── server.json           # Firebase credentials
└── keys/                 # SSL certificates
    ├── server.crt
    ├── server.key
    └── rootca.crt
``` -->
```
vaigaiMeterAuto/
├── mainVaigai.py                    # Main FastAPI entry point
├── driverLocatioUpdate.py
├── customNotification.py
├── webRoutes.py
├── appRoutes.py
├── info.py
├── updates.py
├── billingdetails.py
├── config.cfg
├── server.json
└── tripUpdates.py                  # SocketIo
```
## Setup Requirements

1. Python 3.7+
2. MySQL Database
3. Firebase Admin SDK
4. SSL Certificates

## Configuration

The system uses a `config.cfg` file for configuration:

```ini
[server]
host = your_host
port = your_port
ssl_keyfile = path_to_ssl_key
ssl_certfile = path_to_ssl_cert

[database]
host = your_db_host
user = your_db_user
password = your_db_password
db = your_database_name

[firebase]
credential_file = path_to_firebase_credentials

[logging]
directory = logs
filename = api.log
level = INFO
```

## API Endpoints

### Trip Management
- `POST /Booking/Create/`: Create a new trip booking
- `POST /Booking/Response/`: Handle driver's response to trip request
- `POST /Booking/Response/otpverify/`: Verify trip start OTP
- `POST /cancel_trip/`: Cancel an ongoing trip
- `POST /Driver/TripRoutes/`: Update trip route coordinates

### Driver Location
- `POST /Driver/LocationUpdate/`: Update driver's current location and status

## Security Features

1. HTTPS/SSL encryption for all communications
2. OTP verification for trip starts
3. Secure database connections
4. Firebase authentication for notifications

## Database Schema

The system uses several key tables:

1. **trips**: Stores trip information
   - Customer details
   - Driver details
   - Trip status
   - Location coordinates
   - OTP verification

2. **driverLiveLocation**: Tracks driver locations
   - Real-time coordinates
   - Duty status
   - Last update timestamp
   - FCM tokens

3. **trip_routes**: Stores trip route history
   - Trip ID
   - Coordinates
   - Timestamps

## Error Handling

The system includes comprehensive error handling for:
- Invalid OTP verification
- Driver unavailability
- Trip cancellations
- Database connection issues
- Invalid location updates

## Logging

System logs are maintained in the `logs` directory:
