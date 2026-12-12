from django.db import models
from django.shortcuts import render
from django.views.generic.base import TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from .helpers import get_all_gigs_over_time_stats, get_emails_for_date, get_emails_for_all_bands
from .util import dateconverter
from band.util import _get_active_bands, _get_inactive_bands, _get_active_band_members, \
    _get_joiners, _get_orphan_bands, _get_orphan_members
from member.models import Member
from band.models import Band
import json
from datetime import datetime, timedelta
from go3.settings import URL_BASE
from django import VERSION as django_version
from sys import version as python_version

# Create your views here.
class AllStatsView(LoginRequiredMixin, TemplateView):
    template_name = 'stats/stats.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['url_base'] = URL_BASE
        context['the_stats'] = []
        context['the_stats'].append(['Members Joined This Week', [_get_joiners(days=7).count()]])
        context['the_stats'].append(['Active Bands Count', [_get_active_bands().count()]])
        context['the_stats'].append(['Active Member Count',[_get_active_band_members().count()]])
        context['the_stats'].append(['Orphan Members', [_get_orphan_members().count()]])
        context['the_stats'].append(['Bands with 0/1 Members', [_get_orphan_bands().count()]])
        context['the_stats'].append(['Inactive Bands', [len(_get_inactive_bands())]])
        context['the_stats'].append(['Emails Sent Today',[get_emails_for_date(datetime.now().date())]])
        context['the_stats'].append(['Emails Sent Yesterday',[get_emails_for_date((datetime.now().date())-timedelta(days=1))]])

        # get the gigs over time data
        context['gigs_over_time_data'] = json.dumps(get_all_gigs_over_time_stats(), default=dateconverter)

        # get the email totals for all bands
        data = get_emails_for_all_bands(10)
        y = [f'{x[0].name} ({x[2]} today, {x[1]} all time)' for x in data]
        context['the_stats'].append(['Top Emailing Bands',y])

        context['django_version'] = django_version
        context['python_version'] = python_version

        return context

