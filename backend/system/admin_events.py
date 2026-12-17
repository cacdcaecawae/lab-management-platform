from django.db.models import Count, Max, Q
from rest_framework import serializers
from rest_framework.views import APIView

from accounts.models import ResearchGroup
from core import audit
from core.models import AdminEvent
from core.pagination import Pagination
from core.params import day_param, plain_int
from core.permissions import IsSuperuser


class Filters(serializers.Serializer):
    actor = serializers.CharField(max_length=64, required=False)
    target = serializers.CharField(max_length=64, required=False)
    group = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    action = serializers.ChoiceField(choices=list(audit.ACTIONS), required=False)
    outcome = serializers.ChoiceField(choices=list(audit.OUTCOMES), required=False)
    batch = serializers.RegexField(r"^[a-f0-9]{24}$", required=False)


class AdminEventsView(APIView):
    permission_classes = [IsSuperuser]

    def get(self, request):
        params = request.query_params
        filters = Filters(data=params)
        filters.is_valid(raise_exception=True)
        start, end = day_param(params, "from"), day_param(params, "to")
        if start and end and end < start:
            raise serializers.ValidationError("结束日期不能早于开始日期")
        visible = AdminEvent.objects.filter(at__gte=audit.cutoff())
        query = visible
        if start:
            query = query.filter(at__date__gte=start)
        if end:
            query = query.filter(at__date__lte=end)
        for key, value in filters.validated_data.items():
            if key in ("actor", "target"):
                ident = plain_int(value.removeprefix("#"))
                key, value = (key + "_id", ident) if ident else (key + "__icontains", value)
            elif key == "group":
                key = "group_id"
            query = query.filter(**{key: value})
        batch = filters.validated_data.get("batch")
        if not batch:
            # Group before pagination. Matching one member must still let ops inspect the whole batch.
            latest = query.exclude(batch="").order_by().values("batch").annotate(last=Max("pk")).values("last")
            query = query.filter(Q(batch="") | Q(pk__in=latest))
        pager = Pagination()
        page = pager.paginate_queryset(query.values(
            "id", "at", "actor_id", "actor", "group_id", "group", "target_id", "target",
            "action", "outcome", "changes", "batch",
        ), request)
        if not batch:
            batches = {row["batch"]: {} for row in page if row["batch"]}
            totals = visible.filter(batch__in=batches).order_by().values("batch", "outcome").annotate(n=Count("pk"))
            for item in totals:
                batches[item["batch"]][item["outcome"]] = item["n"]
            for row in page:
                if row["batch"]:
                    row["totals"] = batches[row["batch"]]
        response = pager.get_paginated_response(page)
        response.data.update(actions=audit.ACTIONS, outcomes=audit.OUTCOMES,
                             groups=list(ResearchGroup.objects.order_by("id").values("id", "name")))
        response["Cache-Control"] = "no-store"
        return response
