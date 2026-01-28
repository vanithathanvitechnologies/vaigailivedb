# from tripUpdates import app, socketio

# if __name__ == '__main__':
#     port = 8003
#     host = 'bookingprimetech.com'
#     socketio.run(
#         app,
#         host=host,
#         port=port,
#         ssl_context=(
#             '/root/vaigaiMeterAuto/keys/2ae2dd2512dd130d.crt',
#             '/root/vaigaiMeterAuto/keys/server.key'
#         ),
#         debug=False,
#         log_output=True,
#         use_reloader=False
#     )












# from tripUpdates import app, socketio  # Replace 'paste' with your actual filename

# if __name__ == '__main__':
#     socketio.run(
#         app,
#         host='0.0.0.0',
#         port=8003,
#         ssl_context=(
#             '/root/vaigaiMeterAuto/keys/2ae2dd2512dd130d.crt',
#             '/root/vaigaiMeterAuto/keys/server.key'
#         ),
#         debug=False,
#         allow_unsafe_werkzeug=True,  # Added this parameter
#         log_output=True,
#         use_reloader=False  # Disable auto-reloader in production
#     )






from tripUpdates import app, socketio  # Replace 'paste' with your actual filename

if __name__ == "__main__":
    socketio.run(
        app,
        host="127.0.0.1",
        port=5003,
        debug=False,
        use_reloader=False
    )


# # config.py
# import os
# from tripUpdates import app, socketio

# # SSL Configuration
# cert_path = "/root/vaigaiMeterAuto/keys/2ae2dd2512dd130d.crt"  # Replace with actual path
# key_path = "/root/vaigaiMeterAuto/keys/server.key"      # Replace with actual path

# # Socket.IO Configuration
# socketio_config = {
#     'ping_timeout': 60,
#     'ping_interval': 25,
#     'max_http_buffer_size': 1e8,
#     'cors_allowed_origins': "*",
#     'async_mode': 'gevent',
#     'ssl_context': (cert_path, key_path)
# }

# # Gunicorn Configuration
# bind = "0.0.0.0:8003"
# workers = 4
# worker_class = "geventwebsocket.gunicorn.workers.GeventWebSocketWorker"
# keepalive = 32
# timeout = 120
# keyfile = key_path
# certfile = cert_path
# ssl_version = 2  # Use TLS
# worker_connections = 1000
# accesslog = "/var/log/gunicorn/access.log"
# errorlog = "/var/log/gunicorn/error.log"
# loglevel = "info"

# if __name__ == '__main__':
#     socketio.run(
#         app,
#         host='0.0.0.0',
#         port=8003,
#         **socketio_config
#     )
