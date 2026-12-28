from django.core import mail
from django.test import TestCase
from django.urls import reverse
from lib.template_test import MISSING, flag_missing_vars
from django.test import Client
from gig.tests import GigTestBase

class BandRequestTest(GigTestBase):

    @flag_missing_vars
    def test_band_request(self):

        c = Client()
        c.force_login(self.joeuser)

        post_body = {'name': 'New Band',
                     'hometown': 'New Town',
                     'description': "Cool new band!!!!!",
                     'how_heard': "Word of Mouth"}
        response = c.post(reverse('new-band-request'), post_body)
        self.assertEqual(response.status_code, 200)

        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.subject, 'Gig-o-Matic New Band Request')
        for v in post_body.values():
            self.assertIn(v, message.body)
        self.assertNotIn(MISSING, message.body)
