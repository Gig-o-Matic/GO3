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

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from go3.colors import the_colors
from .util import BandStatusChoices, AssocStatusChoices
from member.util import MemberStatusChoices, AgendaChoices
from django.apps import apps
from django.utils import timezone
import pytz
import uuid
from go3.settings import LANGUAGES, URL_BASE
from django.utils.translation import gettext_lazy as _


class Band(models.Model):
    name = models.CharField(max_length=200)
    hometown = models.CharField(max_length=200, null=True, blank=True)

    shortname = models.CharField(max_length=200, null=True, blank=True)
    condensed_name = models.CharField(max_length=200, null=True, blank=True)

    website = models.CharField(max_length=200, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    images = models.TextField(null=True, blank=True)
    member_links = models.TextField(null=True, blank=True)
    thumbnail_img = models.CharField(max_length=500, null=True, blank=True)

    timezone = models.CharField(max_length=200, default='UTC', choices=[
                                (x, x) for x in pytz.common_timezones])

    # # sent to new members when they join
    new_member_message = models.TextField(
        max_length=500, null=True, blank=True)

    share_gigs = models.BooleanField(default=True)
    anyone_can_manage_gigs = models.BooleanField(default=True)
    anyone_can_create_gigs = models.BooleanField(default=True)
    send_updates_by_default = models.BooleanField(default=True)
    invite_occasionals_by_default = models.BooleanField(default=True)
    gig_discussions_enabled = models.BooleanField(default=True)
    
    simple_planning = models.BooleanField(default=False)
    plan_feedback = models.TextField(max_length=500, blank=True, null=True)

    @property
    def feedback_strings(self):
        return str(self.plan_feedback).split('\n')

    status = models.IntegerField(
        choices=BandStatusChoices.choices, default=BandStatusChoices.ACTIVE)

    creation_date = models.DateField(auto_now_add=True)
    last_activity = models.DateTimeField(auto_now=True)

    # # determines whether this band shows up in the band navigator - useful for hiding test bands
    # show_in_nav = models.BooleanField(default=True)

    # # flags to determine whether to recompute calendar feeds
    # band_cal_feed_dirty = models.BooleanField(default=True)
    pub_cal_feed_dirty = models.BooleanField(default=True)
    pub_cal_feed_id = models.UUIDField(
        unique=True, default=uuid.uuid4, editable=False)

    default_language = models.CharField(
        choices=LANGUAGES, max_length=200, default='en-US')

    def has_member(self, member):
        return member and not member.is_anonymous and self.assocs.filter(member=member, status=AssocStatusChoices.CONFIRMED).count() == 1

    def is_admin(self, member):
        not_anon = not member.is_anonymous
        is_confirmed = self.assocs.filter(member=member, status=AssocStatusChoices.CONFIRMED, is_admin=True).count() == 1
        is_super = member.is_superuser
        return member and (is_super or (not_anon and is_confirmed))

    def is_editor(self, member):
        return member and not member.is_anonymous and (self.is_admin(member) or member.is_superuser)

    @property
    def shortname_or_name(self):
        return self.shortname if self.shortname else self.name

    @property
    def all_assocs(self):
        return self.assocs.filter(member__status=MemberStatusChoices.ACTIVE).order_by(Lower('member__display_name'))

    @property
    def confirmed_assocs(self):
        return self.assocs.filter(status=AssocStatusChoices.CONFIRMED, 
                                  member__status=MemberStatusChoices.ACTIVE).order_by(Lower('member__display_name'))

    @property
    def confirmed_members(self):
        return apps.get_model('member', 'Member').objects.filter(assocs__status=AssocStatusChoices.CONFIRMED, 
                                                                 assocs__band=self, 
                                                                 status=MemberStatusChoices.ACTIVE).order_by(Lower('display_name'))

    @property
    def band_admins(self):
        return self.confirmed_assocs.filter(is_admin=True)

    @property
    def trash_gigs(self):
        return self.gigs.filter(trashed_date__isnull=False)

    @property
    def archive_gigs(self):
        return self.gigs.filter(is_archived=True)

    @property
    def past_gigs(self):
        the_date = timezone.now()
        return self.gigs.filter(
            Q(is_archived=True) |
            (Q(enddate=None) & Q(date__lt=the_date)) |
            (~Q(enddate=None) & Q(enddate__lt=the_date))
        ).order_by('date')

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse("band-detail", kwargs={"pk": self.pk})

    def get_public_url(self):
        return f'{URL_BASE}/band/pub/{self.condensed_name}'

    def __str__(self):
        return str(self.name)

    class Meta:
        ordering = ['name']



class SectionManager(models.Manager):
    def populated(self):
        # find out if there are any members in the default section
        s = self.all().filter(is_default=True).first()
        if Assoc.objects.filter(default_section=s).count():
            return self.all()
        else:
            return self.all().filter(is_default=False)


class Section(models.Model):
    name = models.CharField(max_length=100, blank=True, null=True)
    order = models.IntegerField(default=None)
    band = models.ForeignKey(
        Band, related_name="sections", on_delete=models.CASCADE)

    is_default = models.BooleanField(default=False)

    objects = SectionManager()

    def save(self, *args, **kwargs):
        if self.order is None:
            band_sections = Section.objects.filter(band=self.band, is_default=False)
            if band_sections.count() == 0:
                self.order = 0
            else:
                self.order = band_sections.aggregate(models.Max('order'))['order__max']+1
        return super().save(*args, **kwargs)

    @property
    def display_name(self):
        if self.is_default:
            return _("No Section")
        return self.name

    def __str__(self):
        return '{0} in {1}'.format(self.name if self.name else 'No Section', self.band.name)

    class Meta:
        ordering = ['order']
        constraints = [
            models.UniqueConstraint(
                fields=['band_id', 'order'],
                name="%(app_label)s_%(class)s_unique",
                deferrable=models.Deferrable.DEFERRED,
            )
        ]


class MemberAssocManager(models.Manager):
    """ functions on the Assoc class that are queries for members """

    def confirmed_count(self, member):
        """ returns the asocs for bands we're confirmed for """
        return super().get_queryset().filter(member=member, status=AssocStatusChoices.CONFIRMED).count()

    def confirmed_assocs(self, member):
        """ returns the asocs for bands we're confirmed for """
        return super().get_queryset().filter(member=member, member__status=MemberStatusChoices.ACTIVE, status=AssocStatusChoices.CONFIRMED)

    def add_gig_assocs(self, member):
        """ return the assocs for bands the member can create gigs for """
        return super().get_queryset().filter(
            Q(member=member) & Q(status=AssocStatusChoices.CONFIRMED) & (
                Q(member__is_superuser=True) | Q(is_admin=True) | Q(
                    band__anyone_can_create_gigs=True)
            )
        )


class Assoc(models.Model):
    band = models.ForeignKey(
        Band, related_name="assocs", on_delete=models.CASCADE)
    member = models.ForeignKey(
        "member.Member", verbose_name="member", related_name="assocs", on_delete=models.CASCADE)
    default_section = models.ForeignKey(
        Section, null=True, blank=True, related_name="default_assocs", on_delete=models.DO_NOTHING)

    status = models.IntegerField(
        choices=AssocStatusChoices.choices, default=AssocStatusChoices.NOT_CONFIRMED)

    is_admin = models.BooleanField(default=False)
    is_occasional = models.BooleanField(default=False)
    is_alum = models.BooleanField(default=False)

    join_date = models.DateField(auto_now_add=True)

    @property
    def is_confirmed(self):
        return self.status == AssocStatusChoices.CONFIRMED

    @property
    def is_pending(self):
        return self.status == AssocStatusChoices.PENDING

    @property
    def section(self):
        if self.default_section is None:
            return self.band.sections.get(is_default=True)
        else:
            return self.default_section

    # default_section_index = ndb.IntegerProperty( default=None )

    is_multisectional = models.BooleanField(default=False)
    # commitment_number = ndb.IntegerProperty(default=0)
    # commitment_total = ndb.IntegerProperty(default=0)
    color = models.IntegerField(default=0)

    @property
    def colorval(self):
        return the_colors[int(self.color)]

    email_me = models.BooleanField(default=True)
    hide_from_schedule = models.BooleanField(default=False)

    objects = models.Manager()
    member_assocs = MemberAssocManager()

    def __str__(self):
        return "{0} in {1} ({2})".format(self.member, self.band, self.status)

class ProtoBand(models.Model):
    name = models.CharField(max_length=200, null=False, blank=False)
    hometown = models.CharField(max_length=200, null=False, blank=False)
    description = models.TextField(null=False, blank=False)
    how_heard = models.TextField(null=False, blank=False)
    default_language = models.CharField(choices=LANGUAGES, max_length=200, default='en-US')
    timezone = models.CharField(max_length=200, default='UTC', 
                                choices=[(x, x) for x in pytz.common_timezones])
    requester = models.ForeignKey("member.Member", verbose_name="member",null=True,
                                  related_name="requested_bands", on_delete=models.CASCADE)
    creation_date = models.DateField(auto_now_add=True)
    

