"""Teaching-presence exceptions require cancellation evidence for every lesson."""
from types import SimpleNamespace
from src.services.emergency_attendance import teachers_with_cancelled_day


def test_only_fully_cancelled_teachers_are_exempt():
    entries = [SimpleNamespace(teacher_id='primary', co_teacher_id='support'),
               SimpleNamespace(teacher_id='other', co_teacher_id='support')]
    snapshot = SimpleNamespace(day='Monday', originals=entries,
        surviving=[entries[1]], changes=[{'occurrence_id':'Monday:0','kind':'cancelled'},
                                        {'occurrence_id':'Monday:1','kind':'unchanged'}])
    assert teachers_with_cancelled_day(snapshot) == {'primary'}
    snapshot.surviving = []
    snapshot.changes[1]['kind'] = 'cancelled'
    assert teachers_with_cancelled_day(snapshot) == {'primary', 'support', 'other'}


def test_missing_baseline_or_unexplained_removal_is_not_exempt():
    snapshot = SimpleNamespace(day='Monday', originals=[], surviving=[], changes=[])
    assert teachers_with_cancelled_day(snapshot) == set()
    snapshot.originals = [SimpleNamespace(teacher_id='primary', co_teacher_id='support')]
    assert teachers_with_cancelled_day(snapshot) == set()
