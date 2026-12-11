from enum import Enum


class Day(str, Enum):
    MONDAY = "Monday"
    TUESDAY = "Tuesday"
    WEDNESDAY = "Wednesday"
    THURSDAY = "Thursday"
    FRIDAY = "Friday"

    @classmethod
    def list(cls) -> list[str]:
        return [member.value for member in cls]


class ConstraintType(str, Enum):
    UNAVAILABLE = "unavailable"
    MANDATORY_OFF = "mandatory_off"
    MAX_CONTINUOUS_HOURS = "max_continuous_hours"
    MIN_DAILY_HOURS = "min_daily_hours"
    MAX_DAILY_HOURS = "max_daily_hours"
    TEACHER_DAILY_HOURS_TARGET = "teacher_daily_hours_target"
    MAX_GAPS_PER_WEEK = "max_gaps_per_week"
    NO_GAPS_DAILY = "no_gaps_daily"
    SPECIFIC_PERIOD_OFF = "specific_period_off"
    SUBJECT_UNAVAILABLE = "subject_unavailable"
    SECTION_UNAVAILABLE = "section_unavailable"
    ROOM_UNAVAILABLE = "room_unavailable"
    ROOM_REQUIRED = "room_required"
    LAB_REQUIRED = "lab_required"
    SUBJECT_SPREAD = "subject_spread"
    AVOID_LAST_PERIOD = "avoid_last_period"
    AVOID_FIRST_PERIOD = "avoid_first_period"
    MAX_DAILY_SUBJECT_REPETITION = "max_daily_subject_repetition"
    BALANCE_DAILY_LOAD = "balance_daily_load"
    PREFER_CONSECUTIVE_LAB = "prefer_consecutive_lab"
    MIN_DAYS_BETWEEN_SUBJECT = "min_days_between_subject"
    TEACHER_DAY_OFF = "teacher_day_off"
    SECTION_EARLY_FINISH = "section_early_finish"
    TEACHER_FAIR_DISTRIBUTION = "teacher_fair_distribution"
    TEACHER_MAX_PERIOD = "teacher_max_period"
    TEACHER_NO_GAPS = "teacher_no_gaps"
    TEACHER_AVOID_FIRST_PERIOD = "teacher_avoid_first_period"
    TEACHER_CONSECUTIVE_SUBJECT = "teacher_consecutive_subject"
    TEACHER_BREAK_AFTER_CONSECUTIVE = "teacher_break_after_consecutive"
    TEACHER_SECTION_DAY = "teacher_section_day"
    TEACHER_DESIRED_GAPS = "teacher_desired_gaps"
    TEACHER_MAX_GAPS = "teacher_max_gaps"
    TEACHER_START_PERIOD = "teacher_start_period"
    STAFF_NO_OVERLAP = "staff_no_overlap"
    SCHOOL_EARLY_FINISH = "school_early_finish"
    LESSON_ADJACENCY = "lesson_adjacency"
    SECTION_SUBJECT_SEQUENCE = "section_subject_sequence"
    SUBJECT_SET_DAILY_LIMIT = "subject_set_daily_limit"
    TEACHER_TIME_REGION_DAYS = "teacher_time_region_days"


class ActionType(str, Enum):
    CREATE_TEACHER = "create_teacher"
    UPDATE_TEACHER = "update_teacher"
    DELETE_TEACHER = "delete_teacher"
    CREATE_SUBJECT = "create_subject"
    UPDATE_SUBJECT = "update_subject"
    DELETE_SUBJECT = "delete_subject"
    CREATE_SECTION = "create_section"
    UPDATE_SECTION = "update_section"
    DELETE_SECTION = "delete_section"
    CREATE_ROOM = "create_room"
    UPDATE_ROOM = "update_room"
    DELETE_ROOM = "delete_room"
    CREATE_ASSIGNMENT = "create_assignment"
    UPDATE_ASSIGNMENT = "update_assignment"
    DELETE_ASSIGNMENT = "delete_assignment"
    CREATE_CONSTRAINT = "create_constraint"
    UPDATE_CONSTRAINT = "update_constraint"
    DELETE_CONSTRAINT = "delete_constraint"
    UPDATE_SCHOOL_CONFIG = "update_school_config"
    UPDATE_SOLVER_RULES = "update_solver_rules"
    SET_TEACHER_WORKLOAD_TARGET = "set_teacher_workload_target"
    GENERATE_SCHEDULE = "generate_schedule"


class AssignmentType(str, Enum):
    A = "A"
    B = "B"
    C = "C"
    A_B = "A/B"


class SchoolType(str, Enum):
    GYMNASIUM = "gymnasium"
    GEL = "gel"
    EPAL = "epal"
    OTHER = "other"


class RoomType(str, Enum):
    CLASSROOM = "classroom"
    LAB = "lab"
    GYM = "gym"
    MULTIPURPOSE = "multipurpose"
    OTHER = "other"


class RoomUsageMode(str, Enum):
    GENERAL = "general"
    SECTION_HOME = "section_home"
    SUBJECT_SPECIFIC = "subject_specific"
    MIXED = "mixed"


class ConstraintScope(str, Enum):
    TEACHER = "teacher"
    SUBJECT = "subject"
    SECTION = "section"
    ROOM = "room"
    GLOBAL = "global"


class ValidationSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class ReviewSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
