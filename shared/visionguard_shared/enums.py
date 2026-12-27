from enum import StrEnum


class Severity(StrEnum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


class EventCategory(StrEnum):
    PRESENCE = "presence"
    HEAD_POSE = "head_pose"
    GAZE = "gaze"
    MULTIPLE_FACES = "multiple_faces"
    PHONE = "phone"
    SYSTEM = "system"


class EventType(StrEnum):
    FACE_DETECTED = "FACE_DETECTED"
    FACE_NOT_DETECTED = "FACE_NOT_DETECTED"
    HEAD_TURN_LEFT = "HEAD_TURN_LEFT"
    HEAD_TURN_RIGHT = "HEAD_TURN_RIGHT"
    HEAD_DOWN = "HEAD_DOWN"
    HEAD_UP = "HEAD_UP"
    LOOKING_AWAY = "LOOKING_AWAY"
    MULTIPLE_FACES = "MULTIPLE_FACES"
    PHONE_DETECTED = "PHONE_DETECTED"
    CAMERA_DISCONNECTED = "CAMERA_DISCONNECTED"
    MONITORING_INTERRUPTED = "MONITORING_INTERRUPTED"


CATEGORY_BY_TYPE: dict[EventType, EventCategory] = {
    EventType.FACE_DETECTED: EventCategory.PRESENCE,
    EventType.FACE_NOT_DETECTED: EventCategory.PRESENCE,
    EventType.HEAD_TURN_LEFT: EventCategory.HEAD_POSE,
    EventType.HEAD_TURN_RIGHT: EventCategory.HEAD_POSE,
    EventType.HEAD_DOWN: EventCategory.HEAD_POSE,
    EventType.HEAD_UP: EventCategory.HEAD_POSE,
    EventType.LOOKING_AWAY: EventCategory.GAZE,
    EventType.MULTIPLE_FACES: EventCategory.MULTIPLE_FACES,
    EventType.PHONE_DETECTED: EventCategory.PHONE,
    EventType.CAMERA_DISCONNECTED: EventCategory.SYSTEM,
    EventType.MONITORING_INTERRUPTED: EventCategory.SYSTEM,
}


class SessionState(StrEnum):
    AWAITING_CONSENT = "awaiting_consent"
    ACTIVE = "active"
    ENDED = "ended"
    DECLINED = "declined"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"
