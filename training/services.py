"""
Training services: trainer clash detection (TRN-05) and notifications (NTF-02).
"""
from accounts.models import Notification
from accounts.services import notify_user
from leave.services import is_user_on_approved_leave
from training.models import SessionAssignment, TrainingSession


def check_trainer_clash(trainer, session_date, start_time, end_time, exclude_session_id=None):
    """
    TRN-05: Return a human-readable error message if the trainer is:
      1) Not marked as a trainer,
      2) On approved leave on session_date, or
      3) Already assigned to an overlapping non-cancelled session on session_date.
    Returns None if the trainer is available.
    """
    if not trainer.is_trainer:
        return f'{trainer.full_name} is not marked as a trainer.'

    if is_user_on_approved_leave(trainer, session_date):
        return f'{trainer.full_name} is on approved leave on {session_date:%d-%m-%Y}.'

    overlapping = SessionAssignment.objects.filter(
        trainer=trainer,
        session__date=session_date,
        session__start_time__lt=end_time,
        session__end_time__gt=start_time,
    ).exclude(
        session__status=TrainingSession.Status.CANCELLED
    ).select_related('session__course', 'session__school')

    if exclude_session_id:
        overlapping = overlapping.exclude(session_id=exclude_session_id)

    conflict = overlapping.first()
    if conflict:
        s = conflict.session
        where = s.school.name if s.school else s.place
        return (
            f'{trainer.full_name} is already booked for {s.course.name} at {where} '
            f'({s.start_time:%H:%M}–{s.end_time:%H:%M} on {s.date:%d-%m-%Y}).'
        )
    return None


def notify_trainer_assigned(trainer, session, is_substitute=False):
    """NTF-02: Notify trainer when assigned to a session."""
    where = session.school.name if session.school else session.place
    role_txt = 'as a substitute trainer ' if is_substitute else ''
    notify_user(
        trainer,
        title=f'Assigned to {session.course.name}',
        message=(
            f'You have been assigned {role_txt}to {session.course.name} at {where} '
            f'on {session.date:%d-%m-%Y} ({session.start_time:%H:%M}–{session.end_time:%H:%M}).'
        ),
        link=f'/training/sessions/{session.pk}/',
        category=Notification.Category.TRAINING,
        send_email=True,
    )


def notify_session_changed(session, summary):
    """NTF-02: Notify all assigned trainers when a session changes."""
    for assignment in session.assignments.select_related('trainer'):
        notify_user(
            assignment.trainer,
            title=f'Session updated: {session.course.name}',
            message=f'{summary}\nDate: {session.date:%d-%m-%Y} ({session.start_time:%H:%M}–{session.end_time:%H:%M}).',
            link=f'/training/sessions/{session.pk}/',
            category=Notification.Category.TRAINING,
            send_email=True,
        )
