{% load i18n %}{% autoescape off %}
Subject: New Band: {{ band.name }}

Hi there! Your band, "{{ band.name }}," has been approved and created on the Gig-o-Matic. You should be able to access the band [here]({{url_base}}/band/{{band.id}}). You are set as the band admin, so on the band page you will have "edit" and "invite" buttons. Let us know if you need help getting set up further.

Enjoy,
Team Gig-o-Matic{% endautoescape %}
