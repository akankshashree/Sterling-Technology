"""
Q10 / Q11: One-time CSV import helpers for employees, schools, courses, leave types, and holidays.
"""
import csv
import io
from datetime import datetime
from decimal import Decimal, InvalidOperation
from django.db import transaction

from accounts.models import User
from employees.models import EmployeeProfile
from leave.models import Holiday, LeaveType
from training.models import Course, School


def _parse_date(val):
    val = (val or '').strip()
    if not val:
        return None
    for fmt in ('%d-%m-%Y', '%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    raise ValueError(f'Invalid date "{val}". Use DD-MM-YYYY or YYYY-MM-DD.')


def _parse_decimal(val, default='0'):
    val = (val or '').strip()
    if not val:
        return Decimal(default)
    try:
        return Decimal(val)
    except InvalidOperation:
        raise ValueError(f'Invalid number "{val}".')


def import_csv_data(entity_type, file_obj):
    raw = file_obj.read().decode('utf-8-sig')
    reader = csv.DictReader(io.StringIO(raw))
    created_count = 0
    updated_count = 0

    with transaction.atomic():
        for row_num, row in enumerate(reader, start=2):
            row = {k.strip().lower(): (v.strip() if v else '') for k, v in row.items() if k}

            if entity_type == 'employees':
                email = row.get('email', '').lower()
                full_name = row.get('full_name', '')
                if not email or not full_name:
                    raise ValueError(f'Row {row_num}: email and full_name are required.')
                is_trainer = row.get('is_trainer', '').lower() in ('1', 'true', 'yes')
                user, created = User.objects.get_or_create(
                    email=email,
                    defaults={
                        'full_name': full_name,
                        'phone': row.get('phone') or None,
                        'role': User.Role.EMPLOYEE,
                        'is_trainer': is_trainer,
                        'must_change_password': True,
                    },
                )
                if created:
                    user.set_password(row.get('temp_password') or 'Sterling@123')
                    user.save()
                    created_count += 1
                else:
                    user.full_name = full_name
                    user.is_trainer = is_trainer
                    user.save()
                    updated_count += 1
                profile, _ = EmployeeProfile.objects.get_or_create(user=user)
                if row.get('employee_code'):
                    profile.employee_code = row['employee_code']
                if row.get('designation'):
                    profile.designation = row['designation']
                if row.get('date_of_joining'):
                    profile.date_of_joining = _parse_date(row['date_of_joining'])
                profile.save()

            elif entity_type == 'schools':
                name = row.get('name', '')
                if not name:
                    raise ValueError(f'Row {row_num}: name is required.')
                _, created = School.objects.update_or_create(
                    name=name,
                    defaults={
                        'address': row.get('address', ''),
                        'contact_person': row.get('contact_person', ''),
                        'phone': row.get('phone', ''),
                        'email': row.get('email', ''),
                    },
                )
                created_count += 1 if created else 0
                updated_count += 0 if created else 1

            elif entity_type == 'courses':
                code = row.get('code', '')
                name = row.get('name', '')
                if not code or not name:
                    raise ValueError(f'Row {row_num}: code and name are required.')
                _, created = Course.objects.update_or_create(
                    code=code,
                    defaults={
                        'name': name,
                        'duration_hours': _parse_decimal(row.get('duration_hours'), '1.0'),
                        'fee_amount': _parse_decimal(row.get('fee_amount'), '0.00'),
                        'description': row.get('description', ''),
                    },
                )
                created_count += 1 if created else 0
                updated_count += 0 if created else 1

            elif entity_type == 'leave_types':
                code = row.get('code', '')
                name = row.get('name', '')
                if not code or not name:
                    raise ValueError(f'Row {row_num}: code and name are required.')
                is_paid = row.get('is_paid', 'true').lower() in ('1', 'true', 'yes')
                _, created = LeaveType.objects.update_or_create(
                    code=code,
                    defaults={
                        'name': name,
                        'default_annual_quota': _parse_decimal(row.get('default_annual_quota'), '12.0'),
                        'is_paid': is_paid,
                    },
                )
                created_count += 1 if created else 0
                updated_count += 0 if created else 1

            elif entity_type == 'holidays':
                name = row.get('name', '')
                d = _parse_date(row.get('date', ''))
                if not name or not d:
                    raise ValueError(f'Row {row_num}: name and date are required.')
                _, created = Holiday.objects.update_or_create(
                    date=d,
                    defaults={
                        'name': name,
                        'is_optional': row.get('is_optional', '').lower() in ('1', 'true', 'yes'),
                    },
                )
                created_count += 1 if created else 0
                updated_count += 0 if created else 1
            else:
                raise ValueError('Unknown import type.')

    return created_count, updated_count
