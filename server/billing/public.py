"""The two parts of the API that work without signing in:

a customer's payment page and Paystack's webhook.
"""

import hashlib
import json

from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import payments, paystack
from .models import PaymentEvent
from .serializers import InvoiceLineSerializer
from .services import BillingError
from .views import BillingErrorMixin

MAX_WEBHOOK_BYTES = 256 * 1024


class PayableInvoiceSerializer(serializers.Serializer):
    """Only what the customer already has on their invoice."""

    seller = serializers.CharField(source="workspace.name")
    number = serializers.CharField(source="label")
    customer_name = serializers.CharField()
    status = serializers.ChoiceField(choices=["open", "paid", "void"])
    currency = serializers.CharField()
    total_minor = serializers.IntegerField()
    due_on = serializers.DateField()
    lines = InvoiceLineSerializer(many=True)
    can_pay = serializers.SerializerMethodField()

    def get_can_pay(self, invoice) -> bool:
        return payments.can_pay_online(invoice)


class CheckoutSerializer(serializers.Serializer):
    url = serializers.URLField()


class PayView(BillingErrorMixin, APIView):
    """A page that customers open without an account.

    No cookies are read here, so there is no session for another site to
    misuse.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "pay_page"

    def invoice(self):
        invoice = payments.invoice_from_token(self.kwargs["token"])
        if invoice is None:
            raise Http404
        return invoice

    @extend_schema(responses=PayableInvoiceSerializer)
    def get(self, request, token):
        return Response(PayableInvoiceSerializer(self.invoice()).data)


class PayCheckView(PayView):
    http_method_names = ["post", "options"]
    throttle_scope = "pay_action"

    @extend_schema(request=None, responses=PayableInvoiceSerializer)
    def post(self, request, token):
        """The customer is back from Paystack.

        Ask Paystack, not the browser, whether they paid.
        """
        try:
            payments.check_invoice(self.invoice())
        except paystack.ProviderUnavailableError:
            pass  # A job asks again later. Show what is known now.
        return Response(PayableInvoiceSerializer(self.invoice()).data)


class PayCheckoutView(PayView):
    http_method_names = ["post", "options"]
    throttle_scope = "pay_action"

    @extend_schema(request=None, responses=CheckoutSerializer)
    def post(self, request, token):
        try:
            url = payments.start_checkout(self.invoice())
        except paystack.ProviderUnavailableError as error:
            raise BillingError(
                "The payment service is not answering. Try again in a minute."
            ) from error
        return Response({"url": url})


# Paystack has no cookie. The signature proves who sent the message.
@csrf_exempt
@require_POST
def paystack_webhook(request):
    """Check the signature, note the message and answer at once.

    A job does the work.
    """
    if not paystack.configured():
        raise Http404
    if len(request.body) > MAX_WEBHOOK_BYTES:
        return HttpResponse(status=413)
    if not paystack.signature_is_valid(request.body, request.headers):
        return HttpResponse(status=401)
    try:
        message = json.loads(request.body)
        name, data = message["event"], message["data"]
        reference = (
            data.get("transaction_reference")
            if name.startswith("refund.")
            else data.get("reference")
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return HttpResponse(status=400)
    if isinstance(reference, str) and reference:
        try:
            with transaction.atomic():
                # The rest of the message holds personal details we have
                # no need to keep.
                PaymentEvent.objects.create(
                    name=name[:60],
                    reference=reference[:100],
                    fingerprint=hashlib.sha256(request.body).hexdigest(),
                )
        except IntegrityError:
            # Paystack repeats messages. This one is already noted.
            pass
    return HttpResponse(status=200)
