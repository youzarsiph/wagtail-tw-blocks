from typing import Any

from django.conf import settings
from django.contrib import messages
from django.db import models
from django.db.models import QuerySet
from django.http import HttpRequest
from modelsearch.backends import get_search_backend
from modelsearch.backends.base import FilterFieldError, OrderByFieldError
from rest_framework.filters import BaseFilterBackend
from taggit.managers import TaggableManager


def parse_boolean(value: str) -> bool:
    """
    Convert str values to bool.

    Args:
        value (str): str value.

    Returns:
        bool: Converted value.
    """

    return bool(value)


def debug_message(request: HttpRequest, message: str) -> None:
    """
    Adds a message to request if `settings.DEBUG` is `True`.

    Args:
        request (HttpRequest): Http request.
        message (str): Debug message.
    """

    if settings.DEBUG:
        messages.info(request, message)


class FieldsFilter(BaseFilterBackend):
    """Filter querysets by fields."""

    def filter_queryset(
        self, request: HttpRequest, queryset: QuerySet, view: Any
    ) -> QuerySet:
        """
        Perform field level filtering on the result set. Eg: `?title=James Joyce`

        Args:
            request (HttpRequest): Http request.
            queryset (QuerySet): Queryset to filter.
            view (Any): View handling the filtering.

        Returns:
            QuerySet: Filtered queryset.
        """

        fields = set(view.get_available_fields(queryset.model, db_fields_only=True))

        # Locale is a database field, but we provide a separate filter for it
        if "locale" in fields:
            fields.discard("locale")

        for field_name, value in request.GET.items():
            if not value:
                continue

            if field_name in fields:
                try:
                    field = queryset.model._meta.get_field(field_name)
                except LookupError:
                    field = None

                # Convert value into python
                try:
                    if isinstance(field, (models.BooleanField)):
                        value = parse_boolean(value)
                    elif isinstance(field, (models.IntegerField, models.AutoField)):
                        value = int(value)
                    elif isinstance(field, models.ForeignKey):
                        value = field.target_field.get_prep_value(value)
                except ValueError as e:
                    debug_message(
                        request,
                        f"field filter error. '{value}' is not a valid value for {field_name} ({e!s})",
                    )

                if "\x00" in str(value):
                    debug_message(
                        request,
                        f"field filter error. null characters are not allowed for {field_name}",
                    )

                if isinstance(field, TaggableManager):
                    for tag in value.split(","):
                        queryset = queryset.filter(**{field_name + "__name": tag})

                    # Stick a message on the queryset to indicate that tag filtering has been performed
                    # This will let the do_search method know that it must raise an error as searching
                    # and tag filtering at the same time is not supported
                    queryset._filtered_by_tag = True
                else:
                    queryset = queryset.filter(**{field_name: value})

        return queryset


class OrderingFilter(BaseFilterBackend):
    """Order querysets by fields."""

    def filter_queryset(
        self, request: HttpRequest, queryset: QuerySet, view: Any
    ) -> QuerySet:
        """
        Apply ordering to the result set with support for:

        - Multiple fields. Eg: `?order=title` or `?order=title,created_at`
        - Reverse ordering. Eg: `?order=-title`
        - Random ordering. Eg: `?order=random`

        Args:
            request (HttpRequest): Http request.
            queryset (QuerySet): Queryset to filter.
            view (Any): View handling the filtering.

        Returns:
            QuerySet: Filtered queryset.
        """

        order_param = request.GET.get("order")

        if not order_param:
            return queryset

        order_by_list = order_param.split(",")

        # Handle random ordering separately
        if "random" in order_by_list:
            if len(order_by_list) > 1:
                debug_message(
                    request, "random ordering cannot be combined with other fields"
                )

            if "offset" in request.GET:
                debug_message(request, "random ordering with offset is not supported")

            return queryset.order_by("?")

        allowed_fields = view.get_available_fields(queryset.model, db_fields_only=True)
        validated_fields = []

        for field in order_by_list:
            field_name = field.lstrip("-")
            if field_name not in allowed_fields:
                debug_message(request, f"cannot order by '{field}' (unknown field)")
            validated_fields.append(field)

        try:
            return queryset.order_by(*validated_fields)
        except FieldError:
            debug_message(request, f"cannot order by '{order_param}' (invalid field)")


class SearchFilter(BaseFilterBackend):
    """Search querysets"""

    def filter_queryset(
        self, request: HttpRequest, queryset: QuerySet, view: Any
    ) -> QuerySet:
        """
        Perform a full-text search on the result set. Eg: `?search=James`

        Args:
            request (HttpRequest): Http request.
            queryset (QuerySet): Queryset to filter.
            view (Any): View handling the filtering.

        Returns:
            QuerySet: Filtered queryset.
        """

        search_query = request.GET.get("search")
        if not search_query:
            return queryset

        # Searching and filtering by tag at the same time is not supported
        if getattr(queryset, "_filtered_by_tag", False):
            debug_message(
                request, "filtering by tag with a search query is not supported"
            )

        search_operator = request.GET.get("search_operator", None)
        order_by_relevance = "order" not in request.GET

        sb = get_search_backend()
        try:
            queryset = sb.search(
                search_query,
                queryset,
                operator=search_operator,
                order_by_relevance=order_by_relevance,
            )
        except FilterFieldError as e:
            debug_message(
                request,
                f"cannot filter by '{e.field_name}' while searching (field is not indexed)",
            )
        except OrderByFieldError as e:
            debug_message(
                request,
                f"cannot order by '{e.field_name}' while searching (field is not indexed)",
            )

        return queryset
