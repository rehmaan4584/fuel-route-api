from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    """Validates the incoming request body for POST /api/route/."""

    start = serializers.CharField(max_length=200)
    finish = serializers.CharField(max_length=200)