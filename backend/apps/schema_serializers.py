"""Reusable response-only serializers for OpenAPI documentation."""
from rest_framework import serializers


class DetailResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()


class MessageResponseSerializer(serializers.Serializer):
    message = serializers.CharField()


class CountResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()


class MarkedReadResponseSerializer(serializers.Serializer):
    marked_read = serializers.IntegerField()


class BooleanResultResponseSerializer(serializers.Serializer):
    created = serializers.BooleanField(required=False)
    revoked = serializers.BooleanField(required=False)
