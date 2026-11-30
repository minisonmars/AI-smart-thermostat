"""Constants for AI Smart Thermostat."""

from datetime import timedelta

DOMAIN = "ai_thermostat"
UPDATE_INTERVAL = timedelta(minutes=5)
STORAGE_VERSION = 1

SUBENTRY_ROOM = "room"

# Main entry (house and boiler)
CONF_NEST = "nest_entity"
CONF_OUTDOOR = "outdoor_sensor"
CONF_FLOW = "flow_temp_sensor"
CONF_RETURN = "return_temp_sensor"
CONF_IDLE_SETPOINT = "idle_setpoint"
CONF_CALL_OFFSET = "call_offset"
CONF_MAX_SETPOINT = "max_setpoint"
CONF_MIN_NEST_INTERVAL = "min_nest_interval"
CONF_OCCUPANT_DISTANCES = "occupant_distance_sensors"
CONF_TRAVEL_SPEED = "travel_speed_mph"
CONF_TRAVEL_MARGIN = "travel_margin"

DEFAULT_IDLE_SETPOINT = 15.0
DEFAULT_CALL_OFFSET = 1.0
DEFAULT_MAX_SETPOINT = 24.0
DEFAULT_MIN_NEST_INTERVAL = 5  # minutes between Nest changes
DEFAULT_TRAVEL_SPEED = 30  # mph, average door to door
DEFAULT_TRAVEL_MARGIN = 30  # minutes: time to notice you are heading home + be warm early

# Away: nobody nearer home than this for this long.
HOME_RADIUS_KM = 0.2
AWAY_DELAY = timedelta(minutes=15)

# Room subentry
CONF_NAME = "name"
CONF_TEMP_SENSOR = "temperature_sensor"  # one entity id, or a list of them
CONF_TEMP_COMBINE = "temperature_combine"
CONF_HUMIDITY_SENSORS = "humidity_sensors"
CONF_TRVS = "trvs"
CONF_TRV_EXTERNAL_TEMP = "trv_external_temperature"
CONF_OPENINGS = "opening_sensors"
CONF_SCHEDULE = "schedule"
CONF_PROGRAM_PREFIX = "program_"  # program_mon ... program_sun
CONF_COMFORT = "comfort_temp"
CONF_ECO = "eco_temp"
CONF_AREA_M2 = "floor_area"
CONF_RADIATOR_W = "radiator_watts"
CONF_WINDOWS = "windows"
CONF_EXTERNAL_DOORS = "external_doors"
CONF_NEST_ROOM = "nest_in_this_room"

DEFAULT_COMFORT = 20.0
DEFAULT_ECO = 16.0

# How a room with more than one temperature sensor turns them into one reading.
COMBINE_AVERAGE = "average"
COMBINE_COLDEST = "coldest"
COMBINE_OPTIONS = [COMBINE_AVERAGE, COMBINE_COLDEST]
DEFAULT_COMBINE = COMBINE_AVERAGE

# Outdoor temperature used for the "heat needed on a cold day" estimate.
# About -3 degC is a common UK design figure for southern/eastern England.
DESIGN_OUTDOOR_TEMP = -3.0
