"""Useful mixins for page models"""

from typing import Any, Literal, override

from django.conf import settings
from django.contrib import messages
from django.db.models import Model, QuerySet
from django.core.paginator import InvalidPage
from django.core.paginator import Page as PaginationPage
from django.core.paginator import Paginator
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.generic.dates import DateMixin as BaseDateMixin
from django.views.generic.dates import DayMixin as BaseDayMixin
from django.views.generic.dates import MonthMixin as BaseMonthMixin
from django.views.generic.dates import WeekMixin as BaseWeekMixin
from django.views.generic.dates import YearMixin as BaseYearMixin
from django.views.generic.dates import _date_from_string, timezone_today

from wagtail_blocks.filters import FieldsFilter, OrderingFilter, SearchFilter


class ComponentMixin:
    """
    A mixin for adding inclusion component templates for page models.
    This allows pages to render differently for example when showing
    search results.
    """

    component_template: str

    def get_component_template(self) -> str:
        """
        Return component template used for inclusion

        Returns:
            str: Path to component template.
        """

        return self.component_template


class FilterMixin:
    """Add filtering support"""

    filter_fields = {"id"}
    known_query_parameters = frozenset(
        ["limit", "offset", "fields", "order", "search", "search_operator"]
    )

    # SearchFilter needs to be last, as SearchResults querysets cannot be filtered further
    filter_backends = [FieldsFilter, OrderingFilter, SearchFilter]

    @classmethod
    def get_filter_fields(cls, model: Model) -> set[str]:
        """
        Returns fields used for filtering.

        Args:
            model (Model): Model class.

        Returns:
            list[str]: Filter fields.
        """

        return set(cls.filter_fields).union(set(getattr(model, "filter_fields", ())))

    @classmethod
    def get_available_fields(
        cls, model: Model, db_fields_only: bool = False
    ) -> set[str]:
        """
        Returns a list of all the fields.

        Args:
            model (Model): Model class.
            db_fields_only (bool, optional): Whether to exclude non-database fields. Defaults to `False`. Setting `db_fields_only` to `True` will remove all fields that do not have an underlying column in the database.

        Returns:
            set: A set of available fields.
        """

        fields = cls.get_filter_fields(model)

        if db_fields_only:
            # Get list of available database fields then remove any fields in our
            # list that isn't a database field
            database_fields = set()
            for field in model._meta.get_fields():
                database_fields.add(field.name)

                if hasattr(field, "attname"):
                    database_fields.add(field.attname)

            fields = {field for field in fields if field in database_fields}

        return fields

    def check_query_parameters(self, request: HttpRequest) -> None:
        """
        Ensure that only valid query parameters are included in the URL.

        Args:
            request (HttpRequest): Http request.

        Raises:
            BadRequestError: If request.GET contains unknown parameters.
        """

        query_parameters = set(request.GET.keys())

        # All query parameters must be either a database field or an operation
        allowed_query_parameters = self.filter_fields.union(self.known_query_parameters)
        unknown_parameters = query_parameters - allowed_query_parameters

        if unknown_parameters and settings.DEBUG:
            messages.info(
                request,
                f"DEBUG: Query parameter is not an operation or a recognized field: {', '.join(sorted(unknown_parameters))}",
            )

    def filter_queryset(self, queryset: QuerySet, request: HttpRequest) -> QuerySet:
        """
        Given a queryset, filter it with whichever filter backend is in use.

        Args:
            queryset (QuerySet): QuerySet ro filter.

        Returns:
            QuerySet: Filtered queryset.
        """

        for backend in list(self.filter_backends):
            queryset = backend().filter_queryset(request, queryset, self)

        return queryset


class PaginationMixin:
    """Mixin providing reusable pagination behavior for views and page models."""

    kwargs = {}
    request = None
    allow_empty = True
    paginate_by = None
    paginate_orphans = 0
    paginator_class = Paginator
    page_kwarg = "page"
    pagination_context_object_name: str | None = None
    ordering_fields = None

    def paginate_queryset(
        self,
        queryset: QuerySet,
        page_size: int,
        *args,
        **kwargs,
    ) -> tuple[Paginator, PaginationPage, QuerySet, bool]:
        """
        Paginate the queryset.

        Args:
            queryset (QuerySet): QuerySet to be paginated.
            page_size (int): Number of items per page.

        Raises:
            Http404: If `page` url kwarg is not provided.
            Http404: If `page_number` is invalid.

        Returns:
            Tuple[Paginator, Page, QuerySet, bool]: Paginator, page, object list, and pagination state.
        """

        paginator = self.get_paginator(
            queryset,
            page_size,
            orphans=self.get_paginate_orphans(),
            allow_empty_first_page=self.get_allow_empty(),
        )
        page_kwarg = self.page_kwarg
        kw_args = self.kwargs if self.kwargs else kwargs
        request = self.request if self.request else kwargs.get("request")
        page = kw_args.get(page_kwarg) or request.GET.get(page_kwarg) or 1  # type: ignore
        try:
            page_number = int(page)
        except ValueError:
            if page == "last":
                page_number = paginator.num_pages
            else:
                raise Http404(
                    _("Page is not “last”, nor can it be converted to an int.")
                )
        try:
            page = paginator.page(page_number)
            return (paginator, page, page.object_list, page.has_other_pages())
        except InvalidPage as e:
            raise Http404(
                _("Invalid page (%(page_number)s): %(message)s")
                % {"page_number": page_number, "message": str(e)}
            )

    def get_paginate_by(self, queryset: QuerySet) -> int | None:
        """
        Return the number of items per page, or ``None`` when pagination is disabled.

        Args:
            queryset (QuerySet): Queryset.

        Returns:
            Optional[int]: Number of items per page.
        """

        return self.paginate_by

    def get_paginator(
        self,
        queryset: QuerySet,
        per_page: int,
        orphans: int = 0,
        allow_empty_first_page: bool = True,
        **kwargs,
    ) -> Paginator:
        """
        Return the paginator instance used by this view.

        Args:
            queryset (QuerySet): QuerySet to paginate.
            per_page (int): Number of items per page.
            orphans (int, optional): Maximum number of orphan items allowed on the last page. Defaults to 0.
            allow_empty_first_page (bool, optional): Whether to allow 1st page to be empty. Defaults to True.

        Returns:
            Paginator: Paginator instance.
        """

        return self.paginator_class(
            queryset,
            per_page,
            orphans=orphans,
            allow_empty_first_page=allow_empty_first_page,
            **kwargs,
        )

    def get_paginate_orphans(self) -> int:
        """
        Return the maximum number of orphan items allowed on the last page.

        Returns:
            int: Max number of orphans.
        """

        return self.paginate_orphans

    def get_allow_empty(self) -> bool:
        """
        Return whether empty result lists should be displayed instead of raising 404.

        Returns:
            bool: Whether empty result lists should be displayed.
        """

        return self.allow_empty

    def get_pagination_context(
        self,
        queryset: QuerySet,
        context_obj_name: str | None = None,
        *args,
        **kwargs,
    ) -> dict[str, Any]:
        """
        Build the pagination context for a queryset and return it.

        Args:
            queryset (QuerySet): QuerySet to be paginated.
            context_obj_name (str, optional): Pagination object list context name. Defaults to None.

        Returns:
            dict[str, Any]: Pagination context.
        """

        page_size = self.get_paginate_by(queryset)
        if page_size:
            paginator, page, queryset, is_paginated = self.paginate_queryset(
                queryset, page_size, *args, **kwargs
            )
            context = {
                "paginator": paginator,
                "page_obj": page,
                "is_paginated": is_paginated,
                "object_list": queryset,
            }
        else:
            context = {
                "paginator": None,
                "page_obj": None,
                "is_paginated": False,
                "object_list": queryset,
            }

        context_name = context_obj_name or self.pagination_context_object_name
        if context_name:
            context[context_name] = context.get("object_list", queryset)

        return context


class ChildrenPaginationMixin(FilterMixin, PaginationMixin):
    """Mixin that provides pagination context for a page model's child pages."""

    pagination_context_object_name = "children"

    def get_pagination_queryset(self) -> Any:
        """
        Return queryset that will be used for pagination.

        Returns:
            QuerySet[Page]: Queryset for pagination.
        """

        return self.get_children().live().public()

    def get_context(self, request: HttpRequest, *args, **kwargs) -> dict[str, Any]:
        """
        Add paginated child page context to the page context.

        Args:
            request (HttpRequest): HTTP request.

        Returns:
            dict[str, Any]: Updated page context with pagination metadata.
        """

        queryset = self.get_pagination_queryset()

        self.check_query_parameters(request)
        queryset = self.filter_queryset(queryset, request)

        return {
            **super().get_context(request, *args, **kwargs),  # type: ignore
            **self.get_pagination_context(queryset, request=request),
        }


class YearMixin(BaseYearMixin):
    """Customized year mixin to be used with `Page` models."""

    @override
    def get_year(self, request: HttpRequest, *args, **kwargs) -> str | None:
        """
        Return the year for which this view should display data.

        Args:
            request (HttpRequest): Http request to get the `year` from.

        Returns:
            str: Given year or `None`.
        """

        return self.year if self.year else kwargs.get("year") or request.GET.get("year")


class MonthMixin(BaseMonthMixin):
    """Customized month mixin to be used with `Page` models."""

    @override
    def get_month(self, request: HttpRequest, *args, **kwargs) -> str | None:
        """
        Return the month for which this view should display data.

        Args:
            request (HttpRequest): Http request to get the `month` from.

        Returns:
            str: Given month or `None`.
        """

        return (
            self.month
            if self.month
            else kwargs.get("month") or request.GET.get("month")
        )


class WeekMixin(BaseWeekMixin):
    """Customized week mixin to be used with `Page` models."""

    @override
    def get_week(self, request: HttpRequest, *args, **kwargs) -> str | None:
        """
        Return the week for which this view should display data.

        Args:
            request (HttpRequest): Http request to get the `week` from.

        Returns:
            str: Given week or `None`.
        """

        return self.week if self.week else kwargs.get("week") or request.GET.get("week")


class DayMixin(BaseDayMixin):
    """Customized day mixin to be used with `Page` models."""

    @override
    def get_day(self, request: HttpRequest, *args, **kwargs) -> str | None:
        """
        Return the day for which this view should display data.

        Args:
            request (HttpRequest): Http request to get the `day` from.

        Returns:
            str: Given day or `None`.
        """

        return self.day if self.day else kwargs.get("day") or request.GET.get("day")


class DateMixin(BaseDateMixin):
    """Customized date mixin to work with page models."""

    @property
    @override
    def uses_datetime_field(self) -> bool:
        """
        Return `True` if the date field is a `DateTimeField` and `False`
        if it's a `DateField`.

        Returns:
            bool: Used field type.
        """

        return True


DateListOrdering = Literal["ASC", "DESC"]
DateListPeriod = Literal["year", "month", "day"]
DatedItems = tuple[QuerySet | None, QuerySet, dict[str, Any]]


class DateListMixin(
    PaginationMixin, YearMixin, MonthMixin, WeekMixin, DayMixin, DateMixin
):
    """Archive functionality for page models."""

    make_object_list = False
    ordering: DateListOrdering | None = None
    date_list_period: DateListPeriod = "year"

    def get_date_list_context(
        self, request: HttpRequest, *args, **kwargs
    ) -> dict[str, Any]:
        """
        Get date list template context.

        Args:
            request (HttpRequest): Http request.

        Returns:
            dict[str, Any]: Date list template context.
        """

        date_list, object_list, extra_context = self.get_dated_items(
            request, *args, **kwargs
        )
        return {"date_list": date_list, "object_list": object_list, **extra_context}

    def get_dated_items(self, request: HttpRequest, *args, **kwargs) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        year = self.get_year(request, *args, **kwargs)
        month = self.get_month(request, *args, **kwargs)
        week = self.get_week(request, *args, **kwargs)
        day = self.get_day(request, *args, **kwargs)

        if day:
            return self.get_day_dated_items(request, *args, **kwargs)
        elif week:
            return self.get_week_dated_items(request, *args, **kwargs)
        elif month:
            return self.get_month_dated_items(request, *args, **kwargs)
        elif year:
            return self.get_year_dated_items(request, *args, **kwargs)
        else:
            return self.get_index_dated_items(request, *args, **kwargs)

    def get_make_object_list(self) -> bool:
        """
        Return `True` if this view should contain the full list of objects in the given year.

        Returns:
            bool: Whether to include all items in the year on not.
        """

        return self.make_object_list

    def get_ordering(self) -> str:
        """
        Return the field or fields to use for ordering the queryset; use the date field by default.

        Returns:
            str: Field name used for ordering.
        """

        return f"-{self.get_date_field()}" if self.ordering is None else self.ordering

    def get_dated_queryset(self, queryset: QuerySet, **lookup) -> QuerySet:
        """
        Get a queryset properly filtered according to `allow_future` and any extra lookup kwargs.

        Args:
            queryset (QuerySet): Given queryset.

        Raises:
            Http404: _description_

        Returns:
            QuerySet: Dated queryset.
        """

        qs = queryset.filter(**lookup)
        date_field = self.get_date_field()
        allow_future = self.get_allow_future()
        allow_empty = self.get_allow_empty()
        paginate_by = self.get_paginate_by(qs)

        if not allow_future:
            now = timezone.now() if self.uses_datetime_field else timezone_today()
            qs = qs.filter(**{f"{date_field}__lte": now})

        if not allow_empty:
            # When pagination is enabled, it's better to do a cheap query
            # than to load the unpaginated queryset in memory.
            is_empty = not qs if paginate_by is None else not qs.exists()
            if is_empty:
                raise Http404(
                    _("No %(verbose_name_plural)s available")
                    % {
                        "verbose_name_plural": qs.model._meta.verbose_name_plural,
                    }
                )

        return qs

    def get_date_list_period(
        self, period: DateListPeriod | None = None
    ) -> DateListPeriod:
        """
        Get the aggregation period for the list of dates.

        Returns:
            str: `year`, `month`, or `day`
        """

        return period if period else self.date_list_period

    def get_date_list(
        self,
        queryset: QuerySet,
        date_type: DateListPeriod | None = None,
        ordering: DateListOrdering = "DESC",
    ) -> QuerySet:
        """
        Get a date list by calling `queryset.dates/datetimes()`, checking
        along the way for empty lists that aren't allowed.

        Args:
            queryset (QuerySet): Given queryset.
            date_type (DateListPeriod, optional): Period used for aggregation. Defaults to None.
            ordering (DateListOrdering, optional): Ordering. Defaults to "DESC".

        Raises:
            Http404: _description_

        Returns:
            QuerySet: Date list.
        """

        allow_empty = self.get_allow_empty()
        date_field = self.get_date_field()
        if date_type is None:
            date_type = self.get_date_list_period()

        if self.uses_datetime_field:
            date_list = queryset.datetimes(date_field, date_type, ordering)
        else:
            date_list = queryset.dates(date_field, date_type, ordering)

        if date_list is not None and not date_list and not allow_empty:
            raise Http404(
                _("No %(verbose_name_plural)s available")
                % {
                    "verbose_name_plural": queryset.model._meta.verbose_name_plural,
                }
            )

        return date_list

    def get_date_list_queryset(self) -> QuerySet:
        """
        Initial queryset used in `get_index_dated_items`.

        Raises:
            NotImplementedError: _description_

        Returns:
            QuerySet: Queryset.
        """

        raise NotImplementedError

    def get_date_object_queryset(
        self, request: HttpRequest, queryset: QuerySet | None = None, *args, **kwargs
    ) -> QuerySet:
        """
        Get the filtered queryset by date to get the object.

        Args:
            request (HttpRequest): Http request.
            queryset (QuerySet, optional): Given queryset. Defaults to `None`.

        Raises:
            Http404: _description_

        Returns:
            QuerySet: Filtered queryset.
        """

        year = self.get_year(request, *args, **kwargs)
        month = self.get_month(request, *args, **kwargs)
        day = self.get_day(request, *args, **kwargs)
        date = _date_from_string(
            year,
            self.get_year_format(),
            month,
            self.get_month_format(),
            day,
            self.get_day_format(),
        )

        # Use a custom queryset if provided
        qs = self.get_date_list_queryset() if queryset is None else queryset

        if not self.get_allow_future() and date > timezone.datetime.date.today():
            raise Http404(
                _(
                    "Future %(verbose_name_plural)s not available because "
                    "%(class_name)s.allow_future is False."
                )
                % {
                    "verbose_name_plural": qs.model._meta.verbose_name_plural,
                    "class_name": self.__class__.__name__,
                }
            )

        # Filter down a queryset from self.queryset using the date from the URL.
        lookup_kwargs = self._make_single_date_lookup(date)
        qs = qs.filter(**lookup_kwargs)

        return qs

    # `get_dated_items` variants
    def get_index_dated_items(
        self, request: HttpRequest, *args, **kwargs
    ) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request for archive index.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        qs = self.get_dated_queryset(self.get_date_list_queryset())
        date_list = self.get_date_list(qs, ordering="DESC")

        if not date_list or not self.get_make_object_list():
            qs = qs.none()

        return (date_list, qs, {})

    def get_year_dated_items(self, request: HttpRequest, *args, **kwargs) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request for year archive.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        year = self.get_year(request, *args, **kwargs)

        date_field = self.get_date_field()
        date = _date_from_string(year, self.get_year_format())

        since = self._make_date_lookup_arg(date)
        until = self._make_date_lookup_arg(self._get_next_year(date))
        lookup_kwargs = {f"{date_field}__gte": since, f"{date_field}__lt": until}

        qs = self.get_dated_queryset(self.get_date_list_queryset(), **lookup_kwargs)
        date_list = self.get_date_list(qs, date_type="month")

        if not self.get_make_object_list():
            # We need this to be a queryset since parent classes introspect it
            # to find information about the model.
            qs = qs.none()

        return (
            date_list,
            qs,
            {
                "year": date,
                "next_year": self.get_next_year(date),
                "previous_year": self.get_previous_year(date),
            },
        )

    def get_month_dated_items(
        self, request: HttpRequest, *args, **kwargs
    ) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request for month archive.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        year = self.get_year(request, *args, **kwargs)
        month = self.get_month(request, *args, **kwargs)

        date_field = self.get_date_field()
        date = _date_from_string(
            year, self.get_year_format(), month, self.get_month_format()
        )

        since = self._make_date_lookup_arg(date)
        until = self._make_date_lookup_arg(self._get_next_month(date))
        lookup_kwargs = {f"{date_field}__gte": since, f"{date_field}__lt": until}

        qs = self.get_dated_queryset(self.get_date_list_queryset(), **lookup_kwargs)
        date_list = self.get_date_list(qs, date_type="day")

        return (
            date_list,
            qs,
            {
                "month": date,
                "next_month": self.get_next_month(date),
                "previous_month": self.get_previous_month(date),
            },
        )

    def get_week_dated_items(self, request: HttpRequest, *args, **kwargs) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request for year archive.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        year = self.get_year(request, *args, **kwargs)
        week = self.get_week(request, *args, **kwargs)

        date_field = self.get_date_field()
        week_format = self.get_week_format()
        week_choices = {"%W": "1", "%U": "0", "%V": "1"}
        try:
            week_start = week_choices[week_format]
        except KeyError:
            raise ValueError(
                f"Unknown week format '{week_format}'. Choices are: {', '.join(sorted(week_choices))}"
            )
        year_format = self.get_year_format()
        if week_format == "%V" and year_format != "%G":
            raise ValueError(
                "ISO week directive '%s' is incompatible with the year "
                "directive '%s'. Use the ISO year '%%G' instead."
                % (
                    week_format,
                    year_format,
                )
            )
        date = _date_from_string(year, year_format, week_start, "%w", week, week_format)
        since = self._make_date_lookup_arg(date)
        until = self._make_date_lookup_arg(self._get_next_week(date))
        lookup_kwargs = {f"{date_field}__gte": since, f"{date_field}__lt": until}

        qs = self.get_dated_queryset(self.get_date_list_queryset(), **lookup_kwargs)

        return (
            None,
            qs,
            {
                "week": date,
                "next_week": self.get_next_week(date),
                "previous_week": self.get_previous_week(date),
            },
        )

    def get_day_dated_items(self, request: HttpRequest, *args, **kwargs) -> DatedItems:
        """
        Return (date_list, items, extra_context) for this request for year archive.

        Args:
            request (HttpRequest): Http request.

        Returns:
            DatedItems: A tuple of `date_list`, `items` and `extra_context`.
        """

        year = self.get_year(request, *args, **kwargs)
        month = self.get_month(request, *args, **kwargs)
        day = self.get_day(request, *args, **kwargs)

        date = _date_from_string(
            year,
            self.get_year_format(),
            month,
            self.get_month_format(),
            day,
            self.get_day_format(),
        )
        lookup_kwargs = self._make_single_date_lookup(date)
        qs = self.get_dated_queryset(self.get_date_list_queryset(), **lookup_kwargs)

        return (
            None,
            qs,
            {
                "day": date,
                "previous_day": self.get_previous_day(date),
                "next_day": self.get_next_day(date),
                "previous_month": self.get_previous_month(date),
                "next_month": self.get_next_month(date),
            },
        )
