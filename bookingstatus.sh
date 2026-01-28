gunicorn --worker-class gevent -w 4 -b bookingprimetech.com:5003 --certfile='/root/vaigaiMeterAuto/keys/fullchain.crt' --keyfile='/root/vaigaiMeterAuto/keys/server.key' config:app
