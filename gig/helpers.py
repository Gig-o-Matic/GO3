"""
    This file is part of Gig-o-Matic

    Gig-o-Matic is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""

import datetime
from django.http import HttpResponse, HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from django.utils.formats import date_format, time_format
from django.utils.translation import gettext_lazy as _
from django.utils.timezone import template_localtime, now
from django.db.models import Q
from .models import Gig, Plan, GigComment
from .util import PlanStatusChoices
from band.models import Section, Assoc, AssocStatusChoices
from stats.tasks import register_sent_emails
from gig.util import PlanStatusChoices
from lib.email import prepare_email, send_messages_async
from lib.translation import join_trans
from django_q.tasks import async_task
from datetime import timedelta
from collections import Counter
import uuid
import calendar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from go3.settings import URL_BASE

def band_editor_required(func):
    def decorated(request, pk, *args, **kw):
        g = get_object_or_404(Gig, pk=pk)
        if not (g.band.is_editor(request.user) or (request.user==g.contact)):
            return HttpResponseForbidden()
        return func(request, g, *args, **kw)
    return decorated

def plan_editor_required(func):
    def decorated(request, pk, *args, **kw):
        p = get_object_or_404(Plan, pk=pk)
        is_self = (request.user == p.assoc.member)
        is_band_admin = Assoc.objects.filter(
            member=request.user, band=p.assoc.band, is_admin=True).count() == 1
        if not (is_self or is_band_admin or request.user.is_superuser):
            return HttpResponseForbidden()

        return func(request, p, *args, **kw)
    return decorated

def plan_band_admin_required(func):
    """ Like plan_editor_required, but attendance can only be taken by a band admin
        (or superuser) -- not by the member themselves. """
    def decorated(request, pk, *args, **kw):
        # Imported lazily: a module-load import creates a circular dependency
        # (member.helpers -> band.helpers -> gig.helpers).
        from member.helpers import has_band_admin
        p = get_object_or_404(Plan, pk=pk)
        if not has_band_admin(request.user, p.assoc.band):
            return HttpResponseForbidden()
        return func(request, p, *args, **kw)
    return decorated


@login_required
@plan_editor_required
def update_plan(request, plan, val):
    if plan.gig.plans_locked and not plan.assoc.band.is_admin(request.user):
        return HttpResponseForbidden()
    plan.set_status(val) # this will also set the plan 'dirty'
    plan.save()
    return render(request, 'gig/plan_icon.html', {'plan_value': val})

@login_required
@plan_editor_required
def update_plan_feedback(request, plan, val):
    plan.feedback_value = val
    plan.save()
    return HttpResponse(status=204)

@login_required
@plan_editor_required
def update_plan_comment(request, plan):
    plan.comment = request.POST['value'][:200]
    plan.save()
    return HttpResponse()

@login_required
@plan_editor_required
def update_plan_section(request, plan, val):
    plan.plan_section = get_object_or_404(Section, pk=val)
    plan.save()
    return HttpResponse(status=204)

@login_required
@plan_band_admin_required
def toggle_attendance(request, plan):
    """ Toggle whether a member attended the gig. Band-admin only; persists per tap
        via htmx and returns the refreshed roster row fragment. """
    plan.attended = not plan.attended
    plan.save()

    # Record who most recently changed attendance for this gig, and when.
    gig = plan.gig
    gig.attendance_taken_by = request.user
    gig.attendance_taken_at = now()
    gig.save()

    # Return only the checkmark icon: the row element stays put so its (JS-managed)
    # visibility/filter state isn't disturbed by the swap.
    return render(request, 'gig/attendance_check.html', {'plan': plan})


# @login_required
def update_plan_default_section(assoc):
    """
    the default section of the member assoc has changed, so update any plans that aren't overriding
    """
    Plan.objects.filter(assoc=assoc, plan_section=None).update(section=assoc.default_section)

def date_format_func(dt, fmt):
    # Returns lambdas that the template will evaluate in the correct
    # language context
    return lambda: date_format(template_localtime(dt), fmt) if dt else _('not set')

def date_diff(latest, previous):
    if latest and previous and latest.date == previous.date:
        return (date_format_func(latest, 'TIME_FORMAT')(),
                date_format_func(previous, 'TIME_FORMAT')())
    return (date_format_func(latest, 'SHORT_DATETIME_FORMAT')(),
            date_format_func(previous, 'SHORT_DATETIME_FORMAT')())

def generate_changes(latest, previous):
    if not previous:
        return []

    changes = []
    diff = latest.diff_against(previous)
    if 'status' in diff.changed_fields:
        # The historical copy only gets properties, it appears
        changes.append((_('Status'), Gig.status_string(latest), Gig.status_string(previous)))
    if 'contact' in diff.changed_fields:
        changes.append((_('Contact'),
                       latest.contact.display_name if latest.contact else '??',
                       previous.contact.display_name if previous.contact else '??'))

    # when dates were simpler this code used to put text into the email saying what the times had changed to. But since
    # we have full-day events and all kinds of permutations, let's just skip this and readdress another time
    # if 'date' in diff.changed_fields:
    #     changes.append((_('Call Time'), *date_diff(latest.date, previous.date)))
    # if 'setdate' in diff.changed_fields:
    #     changes.append((_('Set Time'), *date_diff(latest.setdate, previous.setdate)))
    # if 'enddate' in diff.changed_fields:
    #     changes.append((_('End Time'), *date_diff(latest.enddate, previous.enddate)))

    check = [x in diff.changed_fields for x in ['is_full_day', 'date', 'setdate', 'enddate', 'datenotes']]
    if True in check:
        changes.append((_('Date/Time'), _('(See below.)'), None))

    if 'address' in diff.changed_fields:
        changes.append((_('Address'), _('(See below.)'), None))

    if 'postgig' in diff.changed_fields:
        changes.append((_('Post-gig Plans'), _('(See below.)'), None))

    if 'details' in diff.changed_fields:
        changes.append((_('Details'), _('(See below.)'), None))

    if 'setlist' in diff.changed_fields:
        changes.append((_('Set List'),  _('(See below.)'), None))

    if 'dress' in diff.changed_fields:
        changes.append((_('What To Wear'), _('(See below.)'), None))

    return changes

def is_single_day(gig):
    end = gig.enddate or gig.setdate
    if not end:
        return True
    return (end - gig.date) < datetime.timedelta(days=1)

def email_from_plan(plan, template, dates=None):
    gig = plan.gig
    latest_record = gig.history.latest()
    changes = generate_changes(latest_record, latest_record.prev_record)
    member = plan.assoc.member
    contact_name, contact_email = ((gig.contact.display_name, gig.contact.email)
                                    if gig.contact else ('??', None))
    context = {
        'gig': gig,
        'changes': changes,
        'changes_title': join_trans(_(', '), (c[0] for c in changes)),
        'single_day': is_single_day(gig),
        'contact_name': contact_name,
        'plan': plan,
        'status': plan.status,
        'status_label': PlanStatusChoices(plan.status).label,
        'dates': dates,
        **PlanStatusChoices.__members__,
    }
    return prepare_email(member.as_email_recipient(), template, context, reply_to=[contact_email])

def send_emails_from_plans(plans_query, template, dates=None):
    contactable = plans_query.filter(assoc__status=AssocStatusChoices.CONFIRMED,
                                     assoc__email_me=True)
    # if the plan is for a gig that did not invite occasionals, select only members that are not
    # occasional
    contactable = contactable.filter(Q(gig__invite_occasionals=True) | Q(assoc__is_occasional=False))
    send_messages_async(email_from_plan(p, template, dates) for p in contactable)

    # do this as a counter even though any specific call of this will be for a single band.
    if contactable.count():
        register_sent_emails(contactable.first().gig.band, contactable.count())

def send_email_from_gig(gig, template, dates=None, only_answered=False):
    if only_answered:
        plans = gig.member_plans.filter(status__in=[
                                            PlanStatusChoices.DEFINITELY,
                                            PlanStatusChoices.PROBABLY,
                                            PlanStatusChoices.DONT_KNOW
                                        ])
    else:
        plans = gig.member_plans

    if plans:
        send_emails_from_plans(plans, template, dates)

def send_reminder_email(gig):
    undecided = gig.member_plans.filter(status__in=(PlanStatusChoices.NO_PLAN, PlanStatusChoices.DONT_KNOW))
    send_emails_from_plans(undecided, 'email/gig_reminder.md')


def notify_new_gig(gig, created, dates=None, only_answered=False):
    if dates:
        async_task('gig.helpers.send_email_from_gig', gig, 
                   'email/new_gig_series.md', dates=dates, only_answered=only_answered)
    else:
        async_task('gig.helpers.send_email_from_gig', gig,
                   'email/new_gig.md' if created else 'email/edited_gig.md',
                   only_answered=only_answered
                   )

def _prepare_plans_for_watcher_email(plans):
    the_data = {}
    for plan in plans:
        band = plan.gig.band
        gig = plan.gig
        if not band in the_data:
            the_data[band] = {}
        if not gig in the_data[band]:
            the_data[band][gig] = []
        the_data[band][gig].append([plan.assoc.member.display_name,PlanStatusChoices.choices[plan.status][1]])
        
    # convert this into a list of list of lists
    final_data = []
    for band, band_gigs in the_data.items():
        giglist = []
        for gig, plan_list in band_gigs.items():
            giglist.append([gig, plan_list])
        final_data.append([band, giglist])
    return final_data

def send_watcher_email(member, plans):
    # organize the plans for ease of presentation:
    # [
    #     [band, [
    #              [gig [[plan member, plan value], plan]],
    #              [gig [plan, plan]],
    #            ]
    #     ],
    # ]

    plans = plans.order_by('gig__band','gig__date','gig')

    the_data = _prepare_plans_for_watcher_email(plans)

    context = {
        # 'plans': [[p.gig, p.assoc.member, PlanStatusChoices.choices[p.status][1]] for p in plans],
        'data' : the_data,
        'url_base' : URL_BASE,
    }

    # since the plans might involve different bands from different places, use the
    # member's timezone for now. Eventually localize each gig to its own zone.
    try:
        zone = ZoneInfo(member.preferences.current_timezone)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        zone = plans.first().gig.band.timezone

    with timezone.override(zone):
        msg = prepare_email(member.as_email_recipient(), 'email/watcher_email.md', context)
    send_messages_async([msg])

@login_required
@band_editor_required
def gig_lock_plans(request, gig):
    gig.plans_locked = True
    gig.save()
    return redirect('gig-detail', pk=gig.id)

@login_required
@band_editor_required
def gig_unlock_plans(request, gig):
    gig.plans_locked = False
    gig.save()
    return redirect('gig-detail', pk=gig.id)

@login_required
@band_editor_required
def gig_toggle_watching(request, gig):
    if request.user in gig.watchers.all():
        gig.watchers.remove(request.user)
    else:
        gig.watchers.add(request.user)
    gig.save()
    return render(request, 'gig/watching.html', {'gig':gig})

@login_required
@band_editor_required
def gig_untrash(request, gig):
    gig.trashed_date = None
    gig.save()
    return redirect('gig-detail', pk=gig.id)

@login_required
@band_editor_required
def gig_trash(request, gig):
    gig.trashed_date = now()
    gig.save()
    return redirect('gig-detail', pk=gig.id)

@login_required
@band_editor_required
def gig_archive(request, gig):
    gig.is_archived = True
    gig.save()
    return redirect('gig-detail', pk=gig.id)

@login_required
@band_editor_required
def gig_remind(request, gig):
    gig.was_reminded = True
    gig.save()
    send_reminder_email(gig)
    return HttpResponse()


def create_gig_series(the_gig, number_to_copy, period):
    """ create a series of copies of a gig spaced out over time """

    if not number_to_copy:
        return

    # step through local wall-clock times so the copies keep their times across clock changes
    zone = ZoneInfo(the_gig.band.timezone)
    def _local(dt):
        return dt.astimezone(zone).replace(tzinfo=None)

    delta = None
    day_of_month = None

    last_date = _local(the_gig.date)
    if period == 'day':
        delta = timedelta(days=1)
    elif period == 'week':
        delta = timedelta(weeks=1)
    else:
        day_of_month = last_date.day

    set_delta = (_local(the_gig.setdate) - last_date) if the_gig.setdate else None
    end_delta = (_local(the_gig.enddate) - last_date) if the_gig.enddate else None

    the_dates = [the_gig.date]

    for _ in range(1, number_to_copy):
        if period == 'day' or period == 'week':
            last_date = last_date + delta
        else:
            yr = last_date.year
            mo = last_date.month+1
            if mo > 12:
                mo = 1
                yr += 1
            # figure out last day of next month
            last_date = last_date.replace(month=mo, day=min(calendar.monthrange(yr,mo)[1], day_of_month), year=yr)

        the_gig.date = last_date.replace(tzinfo=zone)

        if set_delta is not None:
            the_gig.setdate = (last_date + set_delta).replace(tzinfo=zone)

        if end_delta is not None:
            the_gig.enddate = (last_date + end_delta).replace(tzinfo=zone)

        the_gig.id = None
        the_gig.pk = None
        the_gig._state.adding = True
        the_gig.cal_feed_id = uuid.uuid4()
        the_gig.save()
        the_dates.append(the_gig.date)

    # return the list of dates for all the gigs
    return the_dates

@login_required
def delete_gig_comment(request, pk):
    comment = get_object_or_404(GigComment, pk=pk)
    if comment.member == request.user or request.user.is_superuser:
        # we are allowed to delete the comment
        comment.member = None
        comment.text = _('(Deleted by the author)')
        comment.save()

    # now just return all the comments
    context = {}
    context['gig'] = comment.gig
    try:
        context['comments'] = GigComment.objects.filter(
            gig__id=comment.gig.id).order_by('created_date')
    except GigComment.DoesNotExist:
        context['comments'] = None
    return render(request, 'gig/gig_comments.html', context=context)

