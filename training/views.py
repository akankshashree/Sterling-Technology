import json
import re
import uuid
from datetime import datetime, timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from accounts.models import User
from accounts.permissions import management_required, trainer_or_director_required
from accounts.services import log_audit
from core.excel_utils import build_excel_buffer
from core.pdf_utils import build_pdf_response_buffer, styled_data_table
from training.forms import (
    CourseForm,
    SchoolForm,
    SessionLogForm,
    SubstituteTrainerForm,
    TrainingSessionForm,
)
from training.models import Course, School, SessionAssignment, SessionLog, TrainingSession
from training.services import (
    check_trainer_clash,
    notify_session_changed,
    notify_trainer_assigned,
)


@management_required
def school_list_view(request):
    form = SchoolForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        school = form.save()
        log_audit(request.user, 'SCHOOL_CREATED', 'School', school.pk, f'Added school {school.name}.', request=request)
        messages.success(request, f'School "{school.name}" added.')
        return redirect('training:school_list')
    schools = School.objects.all()
    return render(request, 'training/school_list.html', {
        'schools': schools,
        'form': form,
        'page_title': 'Schools',
    })


@management_required
def school_edit_view(request, pk):
    school = get_object_or_404(School, pk=pk)
    form = SchoolForm(request.POST or None, instance=school)
    if request.method == 'POST' and form.is_valid():
        form.save()
        log_audit(request.user, 'SCHOOL_UPDATED', 'School', school.pk, f'Updated school {school.name}.', request=request)
        messages.success(request, f'School "{school.name}" updated.')
        return redirect('training:school_list')
    return render(request, 'training/school_edit.html', {
        'school': school,
        'form': form,
        'page_title': f'Edit School — {school.name}',
    })


@management_required
def course_list_view(request):
    form = CourseForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        course = form.save()
        log_audit(request.user, 'COURSE_CREATED', 'Course', course.pk, f'Added course {course.name}.', request=request)
        messages.success(request, f'Course "{course.name}" added.')
        return redirect('training:course_list')
    courses = Course.objects.all()
    return render(request, 'training/course_list.html', {
        'courses': courses,
        'form': form,
        'page_title': 'Courses',
    })


@management_required
def course_edit_view(request, pk):
    course = get_object_or_404(Course, pk=pk)
    form = CourseForm(request.POST or None, instance=course)
    if request.method == 'POST' and form.is_valid():
        form.save()
        log_audit(request.user, 'COURSE_UPDATED', 'Course', course.pk, f'Updated course {course.name}.', request=request)
        messages.success(request, f'Course "{course.name}" updated.')
        return redirect('training:course_list')
    return render(request, 'training/course_edit.html', {
        'course': course,
        'form': form,
        'page_title': f'Edit Course — {course.name}',
    })


@trainer_or_director_required
def my_sessions_view(request):
    """TRN-08: Trainer sees upcoming assigned sessions (and recent sessions needing log)."""
    today = timezone.localdate()
    qs = TrainingSession.objects.filter(
        assignments__trainer=request.user,
    ).select_related('school', 'course').prefetch_related('assignments__trainer', 'log').distinct()

    upcoming = qs.filter(date__gte=today).order_by('date', 'start_time')
    past = qs.filter(date__lt=today).order_by('-date', '-start_time')[:20]
    return render(request, 'training/my_sessions.html', {
        'upcoming': upcoming,
        'past': past,
        'page_title': 'My Training Sessions',
    })


@login_required
def session_timetable_view(request):
    """TRN-07 / TRN-10: Calendar and timetable view by day, week, school, and trainer."""
    if not (request.user.is_management or request.user.is_trainer):
        raise PermissionDenied('Only trainers and the Director can view the training timetable.')

    today = timezone.localdate()
    mode = request.GET.get('mode', 'week')
    date_str = request.GET.get('date', today.isoformat())
    school_id = request.GET.get('school', '').strip()
    trainer_id = request.GET.get('trainer', '').strip()
    status_filter = request.GET.get('status', '').strip()

    try:
        anchor_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        anchor_date = today

    qs = TrainingSession.objects.select_related('school', 'course').prefetch_related('assignments__trainer', 'log')
    if not request.user.is_management:
        qs = qs.filter(assignments__trainer=request.user).distinct()

    if mode == 'day':
        start_d = end_d = anchor_date
    elif mode == 'week':
        start_d = anchor_date - timedelta(days=anchor_date.weekday())
        end_d = start_d + timedelta(days=6)
    else:
        start_d = anchor_date.replace(day=1)
        next_m = (start_d + timedelta(days=32)).replace(day=1)
        end_d = next_m - timedelta(days=1)

    qs = qs.filter(date__gte=start_d, date__lte=end_d)
    if school_id:
        qs = qs.filter(school_id=school_id)
    if trainer_id:
        qs = qs.filter(assignments__trainer_id=trainer_id).distinct()
    if status_filter:
        qs = qs.filter(status=status_filter)

    return render(request, 'training/timetable.html', {
        'sessions': qs.order_by('date', 'start_time'),
        'mode': mode,
        'anchor_date': anchor_date,
        'start_d': start_d,
        'end_d': end_d,
        'schools': School.objects.filter(is_active=True),
        'trainers': User.objects.filter(is_trainer=True, is_active=True),
        'selected_school': school_id,
        'selected_trainer': trainer_id,
        'selected_status': status_filter,
        'statuses': TrainingSession.Status.choices,
        'page_title': 'Training Timetable',
    })


def _school_map_config(request):
    """Addresses the school map on the session form talks to (all free, no API key)."""
    return {
        'dataUrl': reverse('training:school_map_data'),
        'addUrl': reverse('training:school_quick_add'),
        'searchUrl': reverse('training:school_search'),
        'csrf': get_token(request),
        'nominatimUrl': 'https://nominatim.openstreetmap.org/search',
        'overpassUrl': 'https://overpass-api.de/api/interpreter',
    }


@trainer_or_director_required
def session_create_view(request):
    form = TrainingSessionForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        weeks = form.cleaned_data.get('repeat_weeks') or 1
        trainers = list(form.cleaned_data.get('trainers') or [])
        rec_group = str(uuid.uuid4()) if weeks > 1 else ''
        base_date = form.cleaned_data['date']

        from training.school_search import default_course
        general_course = default_course(Course)
        created_sessions = []
        with transaction.atomic():
            for w in range(weeks):
                sess = TrainingSession(
                    location_type=form.cleaned_data['location_type'],
                    school=form.cleaned_data['school'],
                    place=form.cleaned_data['place'],
                    date=base_date + timedelta(weeks=w),
                    start_time=form.cleaned_data['start_time'],
                    end_time=form.cleaned_data['end_time'],
                    course=general_course,
                    class_batch=form.cleaned_data['class_batch'],
                    status=form.cleaned_data.get('status') or TrainingSession.Status.SCHEDULED,
                    recurrence_group=rec_group,
                    created_by=request.user,
                )
                sess.full_clean()
                sess.save()
                for tr in trainers:
                    SessionAssignment.objects.create(
                        session=sess,
                        trainer=tr,
                        assigned_by=request.user,
                    )
                created_sessions.append(sess)

        for sess in created_sessions:
            for tr in trainers:
                notify_trainer_assigned(tr, sess)

        log_audit(
            request.user,
            'SESSION_CREATED',
            'TrainingSession',
            created_sessions[0].pk,
            f'Scheduled {len(created_sessions)} session(s) for {created_sessions[0].course.name}.',
            request=request,
        )
        messages.success(request, f'Scheduled {len(created_sessions)} training session(s).')
        return redirect('training:session_detail', pk=created_sessions[0].pk)

    return render(request, 'training/session_form.html', {
        'form': form,
        'is_edit': False,
        'school_map_config': _school_map_config(request),
        'page_title': 'Schedule Training Session',
    })


@login_required
def session_edit_view(request, pk):
    session = get_object_or_404(TrainingSession, pk=pk)
    is_assigned = session.assignments.filter(trainer=request.user).exists()
    if not (request.user.is_management or is_assigned or session.created_by_id == request.user.id):
        raise PermissionDenied('You do not have permission to edit this training session.')
    form = TrainingSessionForm(request.POST or None, instance=session)
    form.fields.pop('repeat_weeks', None)

    if request.method == 'POST' and form.is_valid():
        trainers = list(form.cleaned_data.get('trainers') or [])
        with transaction.atomic():
            session = form.save()
            existing_ids = set(session.assignments.values_list('trainer_id', flat=True))
            new_ids = {t.id for t in trainers}
            session.assignments.exclude(trainer_id__in=new_ids).delete()
            newly_added = []
            for tr in trainers:
                if tr.id not in existing_ids:
                    SessionAssignment.objects.create(
                        session=session,
                        trainer=tr,
                        assigned_by=request.user,
                    )
                    newly_added.append(tr)

        for tr in newly_added:
            notify_trainer_assigned(tr, session)
        notify_session_changed(session, f'Session "{session.course.name}" details were updated by the Director.')
        log_audit(
            request.user,
            'SESSION_UPDATED',
            'TrainingSession',
            session.pk,
            f'Updated session #{session.pk} ({session.course.name}).',
            request=request,
        )
        messages.success(request, 'Training session updated.')
        return redirect('training:session_detail', pk=session.pk)

    return render(request, 'training/session_form.html', {
        'form': form,
        'session': session,
        'is_edit': True,
        'school_map_config': _school_map_config(request),
        'page_title': f'Edit Session — {session.course.name}',
    })


@login_required
def session_detail_view(request, pk):
    session = get_object_or_404(
        TrainingSession.objects.select_related('school', 'course', 'created_by')
        .prefetch_related('assignments__trainer'),
        pk=pk,
    )
    is_assigned = session.assignments.filter(trainer=request.user).exists()
    if not (request.user.is_management or is_assigned or session.created_by_id == request.user.id):
        raise PermissionDenied('You do not have access to this training session.')

    existing_log = getattr(session, 'log', None)
    log_form = SessionLogForm(instance=existing_log)
    sub_form = SubstituteTrainerForm()

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'record_log':
            log_form = SessionLogForm(request.POST, instance=existing_log)
            if log_form.is_valid():
                with transaction.atomic():
                    slog = log_form.save(commit=False)
                    slog.session = session
                    slog.recorded_by = request.user
                    slog.save()
                    session.status = slog.outcome_status
                    session.save(update_fields=['status'])
                log_audit(
                    request.user,
                    'SESSION_LOGGED',
                    'TrainingSession',
                    session.pk,
                    f'{request.user.full_name} recorded status {slog.outcome_status} for session #{session.pk}.',
                    request=request,
                )
                messages.success(request, 'Session log saved.')
                return redirect('training:session_detail', pk=session.pk)

        elif action == 'assign_substitute' and request.user.is_management:
            sub_form = SubstituteTrainerForm(request.POST)
            if sub_form.is_valid():
                sub_trainer = sub_form.cleaned_data['trainer']
                err = check_trainer_clash(
                    sub_trainer, session.date, session.start_time, session.end_time, exclude_session_id=session.pk
                )
                if err:
                    messages.error(request, f'Cannot assign substitute: {err}')
                else:
                    SessionAssignment.objects.update_or_create(
                        session=session,
                        trainer=sub_trainer,
                        defaults={'is_substitute': True, 'assigned_by': request.user},
                    )
                    notify_trainer_assigned(sub_trainer, session, is_substitute=True)
                    log_audit(
                        request.user,
                        'SUBSTITUTE_ASSIGNED',
                        'TrainingSession',
                        session.pk,
                        f'Assigned {sub_trainer.full_name} as substitute for session #{session.pk}.',
                        request=request,
                    )
                    messages.success(request, f'{sub_trainer.full_name} assigned as substitute trainer.')
                    return redirect('training:session_detail', pk=session.pk)

    return render(request, 'training/session_detail.html', {
        'session': session,
        'existing_log': existing_log,
        'log_form': log_form,
        'sub_form': sub_form,
        'page_title': f'{session.course.name} — {session.date:%d-%m-%Y}',
    })


@management_required
def training_report_view(request):
    """TRN-12 / FIN-09: Sessions by trainer, school, month; missed/cancelled sessions; Excel & PDF export."""
    today = timezone.localdate()
    month_str = request.GET.get('month', f'{today.year}-{today.month:02d}')
    try:
        y_str, m_str = month_str.split('-')
        year, month = int(y_str), int(m_str)
    except ValueError:
        year, month = today.year, today.month

    qs = TrainingSession.objects.filter(date__year=year, date__month=month).select_related('school', 'course')
    by_trainer = (
        SessionAssignment.objects.filter(session__date__year=year, session__date__month=month)
        .values('trainer__full_name')
        .annotate(
            total=Count('id'),
            completed=Count('id', filter=Q(session__status=TrainingSession.Status.COMPLETED)),
            cancelled=Count('id', filter=Q(session__status=TrainingSession.Status.CANCELLED)),
        )
        .order_by('trainer__full_name')
    )
    by_school = (
        qs.values('school__name')
        .annotate(
            total=Count('id'),
            completed=Count('id', filter=Q(status=TrainingSession.Status.COMPLETED)),
            cancelled=Count('id', filter=Q(status=TrainingSession.Status.CANCELLED)),
        )
        .order_by('school__name')
    )
    missed_cancelled = qs.filter(
        status__in=[TrainingSession.Status.CANCELLED, TrainingSession.Status.RESCHEDULED]
    ).order_by('date', 'start_time')

    export_fmt = request.GET.get('export')
    if export_fmt == 'excel':
        buf = build_excel_buffer([
            {
                'title': 'By Trainer',
                'headers': ['Trainer', 'Total Sessions', 'Completed', 'Cancelled'],
                'rows': [[r['trainer__full_name'], r['total'], r['completed'], r['cancelled']] for r in by_trainer],
            },
            {
                'title': 'By School',
                'headers': ['School', 'Total Sessions', 'Completed', 'Cancelled'],
                'rows': [[r['school__name'] or 'In-house / Online', r['total'], r['completed'], r['cancelled']] for r in by_school],
            },
            {
                'title': 'Missed or Cancelled',
                'headers': ['Date', 'Course', 'School/Place', 'Status'],
                'rows': [
                    [s.date.strftime('%d-%m-%Y'), s.course.name, s.school.name if s.school else s.place, s.get_status_display()]
                    for s in missed_cancelled
                ],
            },
        ])
        resp = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="training_report_{year}_{month:02d}.xlsx"'
        return resp

    if export_fmt == 'pdf':
        def builder(styles):
            elements = [Paragraph(f'Sessions by Trainer ({month:02d}-{year})', styles['SectionHeading'])]
            t_rows = [['Trainer', 'Total', 'Completed', 'Cancelled']] + [
                [r['trainer__full_name'], str(r['total']), str(r['completed']), str(r['cancelled'])]
                for r in by_trainer
            ]
            elements.append(styled_data_table(t_rows, col_widths=[88 * mm, 30 * mm, 30 * mm, 30 * mm], right_align_cols=[1, 2, 3]))
            elements.append(Spacer(1, 14))
            elements.append(Paragraph(f'Sessions by School ({month:02d}-{year})', styles['SectionHeading']))
            s_rows = [['School', 'Total', 'Completed', 'Cancelled']] + [
                [r['school__name'] or 'In-house / Online', str(r['total']), str(r['completed']), str(r['cancelled'])]
                for r in by_school
            ]
            elements.append(styled_data_table(s_rows, col_widths=[88 * mm, 30 * mm, 30 * mm, 30 * mm], right_align_cols=[1, 2, 3]))
            return elements

        buf = build_pdf_response_buffer('Training Report', f'Period: {month:02d}-{year}', builder)
        resp = HttpResponse(buf.getvalue(), content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="training_report_{year}_{month:02d}.pdf"'
        return resp

    return render(request, 'training/report.html', {
        'month_str': month_str,
        'by_trainer': by_trainer,
        'by_school': by_school,
        'missed_cancelled': missed_cancelled,
        'total_sessions': qs.count(),
        'page_title': 'Training Reports',
    })


# ----------------------------------------------------------------------------- school map
_OSM_REF = re.compile(r'^(node|way|relation)/\d{1,15}$')


def _school_json(school):
    return {
        'id': school.pk,
        'name': school.name,
        'address': school.address,
        'district': school.district,
        'lat': float(school.latitude) if school.latitude is not None else None,
        'lng': float(school.longitude) if school.longitude is not None else None,
        'osm_ref': school.osm_ref,
    }


@trainer_or_director_required
def school_map_data_view(request):
    """Every active school, for the pins and the search on the Schedule Session map."""
    return JsonResponse({'schools': [_school_json(s) for s in School.objects.filter(is_active=True)]})


def _clean_coord(value, low, high):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number, 6) if low <= number <= high else None


@trainer_or_director_required
@require_POST
def school_quick_add_view(request):
    """Add (or find) a school while scheduling a session: picked on the map, or typed by hand."""
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return JsonResponse({'error': 'Invalid request.'}, status=400)

    name = ' '.join(str(data.get('name') or '').split())[:180]
    if not name:
        return JsonResponse({'error': 'Please type the school name.'}, status=400)
    address = str(data.get('address') or '').strip()[:500]
    district = ' '.join(str(data.get('district') or '').split())[:80]
    osm_ref = str(data.get('osm_ref') or '').strip()
    if osm_ref and not _OSM_REF.match(osm_ref):
        osm_ref = ''
    lat = _clean_coord(data.get('lat'), -90, 90)
    lng = _clean_coord(data.get('lng'), -180, 180)
    if lat is None or lng is None:
        lat = lng = None

    def reply(school, created):
        return JsonResponse({'created': created, **_school_json(school)})

    if osm_ref:
        found = School.objects.filter(osm_ref=osm_ref).first()
        if found:
            if not found.is_active:
                return JsonResponse({'error': f'"{found.name}" is switched off. Ask the Director to turn it on.'}, status=409)
            return reply(found, False)

    same_name = School.objects.filter(name__iexact=name).first()
    if same_name:
        if not same_name.is_active:
            return JsonResponse({'error': f'"{same_name.name}" is switched off. Ask the Director to turn it on.'}, status=409)
        if not osm_ref:
            return reply(same_name, False)           # typed by hand: it already exists, just use it
        if same_name.latitude is None and not same_name.osm_ref:
            # Same school typed earlier without a location: pin it now.
            same_name.osm_ref, same_name.latitude, same_name.longitude = osm_ref, lat, lng
            same_name.district = same_name.district or district
            same_name.save(update_fields=['osm_ref', 'latitude', 'longitude', 'district'])
            return reply(same_name, False)
        # Another school with the same name elsewhere: keep both, tell them apart.
        tag = district or (f'{lat:.2f}, {lng:.2f}' if lat is not None else osm_ref)
        name = f'{name[:150]} ({tag})'

    try:
        with transaction.atomic():
            school = School.objects.create(
                name=name, address=address, district=district, osm_ref=osm_ref, latitude=lat, longitude=lng,
            )
    except IntegrityError:                            # someone added the same name a moment ago
        school = School.objects.filter(name__iexact=name).first()
        if school is None or not school.is_active:
            return JsonResponse({'error': 'Could not add this school. Please try again.'}, status=409)
        return reply(school, False)

    log_audit(
        request.user, 'SCHOOL_ADDED', 'School', school.pk,
        f'{request.user.full_name} added school "{school.name}" '
        f'({"from the map" if osm_ref else "typed by hand"}) while scheduling a session.',
        request=request,
    )
    return reply(school, True)


@trainer_or_director_required
def school_search_view(request):
    """Suggestions for the school search box: your own list first, then OpenStreetMap."""
    from training.school_search import search_schools
    q = ' '.join((request.GET.get('q') or '').split())[:80]
    if len(q) < 3:
        return JsonResponse({'results': [], 'osm_ok': True})
    return JsonResponse(search_schools(q, School))
