{% load i18n %}{% autoescape off %}
Subject: New Band Declined: {{ proto.name }}

Hi there! Your request to create a band "{{ proto.name }}" on the Gig-o-Matic has been denied. If you have any questions, please contact superuser@gig-o-matic.com

Thanks,
Team Gig-o-Matic{% endautoescape %}
