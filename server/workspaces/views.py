from django.db.models import Count, Q
from drf_spectacular.utils import extend_schema
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .access import WorkspaceMixin
from .models import Membership
from .serializers import MemberSerializer, OverviewSerializer


class OverviewView(WorkspaceMixin, APIView):
    @extend_schema(responses=OverviewSerializer)
    def get(self, request, workspace_slug):
        customers = self.workspace.customers.aggregate(
            active=Count("id", filter=Q(archived_at=None)),
            archived=Count("id", filter=~Q(archived_at=None)),
        )
        data = {
            "active_customers": customers["active"],
            "archived_customers": customers["archived"],
            "active_plans": self.workspace.plans.filter(archived_at=None).count(),
            "recent_activity": self.workspace.activity.select_related("actor")[:8],
        }
        return Response(OverviewSerializer(data).data)


class MemberListView(WorkspaceMixin, ListAPIView):
    queryset = Membership.objects.select_related("user").order_by("user__name", "id")
    serializer_class = MemberSerializer
