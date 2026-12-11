import unittest

from src.domain.enums import RoomType, RoomUsageMode
from src.ui.school_settings_page import _compute_room_ids


class TestSchoolSettingsRoomIds(unittest.TestCase):
    def test_existing_room_ids_remain_stable(self):
        rows = [
            {
                "id": "ROOM_A1",
                "name": "1",
                "room_type": RoomType.CLASSROOM.value,
                "is_lab": False,
                "usage_mode": RoomUsageMode.SECTION_HOME.value,
                "assigned_section_id": "A1",
                "supported_subject_ids": [],
            },
            {
                "id": "ROOM_A2",
                "name": "2",
                "room_type": RoomType.CLASSROOM.value,
                "is_lab": False,
                "usage_mode": RoomUsageMode.SECTION_HOME.value,
                "assigned_section_id": "A2",
                "supported_subject_ids": [],
            },
        ]

        self.assertEqual(_compute_room_ids(rows), ["ROOM_A1", "ROOM_A2"])

    def test_new_room_gets_generated_id_without_touching_existing_one(self):
        rows = [
            {
                "id": "ROOM_A1",
                "name": "1",
                "room_type": RoomType.CLASSROOM.value,
                "is_lab": False,
                "usage_mode": RoomUsageMode.GENERAL.value,
                "assigned_section_id": "",
                "supported_subject_ids": [],
            },
            {
                "id": "",
                "name": "2",
                "room_type": RoomType.CLASSROOM.value,
                "is_lab": False,
                "usage_mode": RoomUsageMode.SECTION_HOME.value,
                "assigned_section_id": "A2",
                "supported_subject_ids": [],
            },
        ]

        self.assertEqual(_compute_room_ids(rows), ["ROOM_A1", "ROOM_A2"])


if __name__ == "__main__":
    unittest.main()
