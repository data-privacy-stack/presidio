"""Nigeria-specific recognizers."""

from .ng_nin_recognizer import NgNinRecognizer
from .ng_phone_number_recognizer import NgPhoneNumberRecognizer
from .ng_vehicle_registration_recognizer import NgVehicleRegistrationRecognizer

__all__ = [
    "NgNinRecognizer",
    "NgPhoneNumberRecognizer",
    "NgVehicleRegistrationRecognizer",
]
