from collections.abc import Mapping

from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied


class LinkedModelSerializer(serializers.ModelSerializer):
    """Protect links to disabled modules, including clears that bypass DRF's related queryset lookup."""

    linked_modules = {}

    def to_internal_value(self, data):
        if isinstance(data, Mapping):
            for field, module in self.linked_modules.items():
                if field not in data or (self.instance is None and data[field] is None):
                    continue
                if module not in self.context["request"].modules:
                    raise PermissionDenied("关联功能已关闭，请保留原有关联", code="module_disabled")
        return super().to_internal_value(data)
