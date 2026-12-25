from rest_framework import serializers

from core.ai_gateway import MODEL_ID

from .models import Attachment, Conversation, Turn


class FileInfo(serializers.ModelSerializer):
    class Meta:
        model = Attachment
        fields = ["id", "name", "pages", "size", "truncated"]


class TurnInfo(serializers.ModelSerializer):
    files = FileInfo(source="input_files", many=True)
    pictures = FileInfo(many=True)
    state = serializers.CharField(source="usage.state")
    model = serializers.CharField(source="usage.model")

    class Meta:
        model = Turn
        fields = ["id", "question", "answer", "effort", "files", "pictures", "state", "model", "sources"]


class ConversationInfo(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "title", "updated_at"]


class Prompt(serializers.Serializer):
    request_id = serializers.UUIDField()
    conversation_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    last_turn_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    question = serializers.CharField(max_length=12000)
    model = serializers.RegexField(MODEL_ID, max_length=128)
    effort = serializers.ChoiceField(choices=["", "none", "minimal", "low", "medium", "high", "xhigh", "max"], default="")
    files = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63-1),
                                  max_length=3, default=list)
