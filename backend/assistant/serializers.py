from rest_framework import serializers

from .models import Access, Attachment, Conversation, Turn


class AccessUpdate(serializers.ModelSerializer):
    monthly_requests = serializers.IntegerField(min_value=0, max_value=1000000, required=False)

    class Meta:
        model = Access
        fields = ["enabled", "monthly_requests"]


class FileInfo(serializers.ModelSerializer):
    class Meta:
        model = Attachment
        fields = ["id", "name", "pages", "size", "truncated"]


class TurnInfo(serializers.ModelSerializer):
    files = FileInfo(source="input_files", many=True)
    state = serializers.CharField(source="usage.state")
    model = serializers.CharField(source="usage.model")

    class Meta:
        model = Turn
        fields = ["id", "question", "answer", "effort", "files", "state", "model", "sources"]


class ConversationInfo(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "title", "updated_at"]


class Prompt(serializers.Serializer):
    request_id = serializers.UUIDField()
    conversation_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    last_turn_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    question = serializers.CharField(max_length=12000)
    model = serializers.CharField(max_length=128)
    effort = serializers.ChoiceField(choices=["", "low", "medium", "high"], default="")
    files = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63-1),
                                  max_length=3, default=list)
