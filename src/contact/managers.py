from django.db.models import QuerySet


class SubscriberQuerySet(QuerySet):

    def subscribe(self, name, email, opt_out=False, valid=False):
        """
        Return the subscriber of the e-mail, creating it when it does not exist.

        An existing subscriber is returned untouched: whoever left the list (``opt_out``) is not subscribed again
        by someone typing their e-mail, and ``valid`` is only set by the e-mail owner confirming the address.
        """
        email = email.strip().lower()
        subscriber = self.filter(email__iexact=email).order_by('pk').first()
        if subscriber is None:
            subscriber = self.model(email=email, name=name, opt_out=opt_out, valid=valid)
            subscriber.save()

        return subscriber

    def subscribers(self, newsletter):
        """Returns active subscribers excluding the ones that received the last newsletter."""
        return self.filter(opt_out=False, valid=True).exclude(last_newsletter=newsletter)


class NewsletterQuerySet(QuerySet):

    def newsletters(self):
        """Return only itens marked as newsletters"""
        return self.filter(newsletter_type='0')
